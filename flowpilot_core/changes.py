"""One private change review per Explorer session. No source writes or launches."""
from collections import Counter, defaultdict
import secrets

from .project import _sources
from .store import MapError, digest


def _capture(app, ids):
    """Fingerprint selected lines and every intervening byte independently.

    A function can grow without making later definitions look edited. A change to
    a neighbouring function, import or comment must still count as outside.
    """
    files = app.index['files']
    names = Counter((s['path'], s['name']) for s in app.symbols.values())
    groups = defaultdict(list)
    targets = {}
    for key in ids:
        symbol = app.symbols.get(key)
        if not symbol:
            targets[key] = dict(status='missing')
        elif names[symbol['path'], symbol['name']] != 1:
            targets[key] = dict(status='ambiguous')
        else:
            groups[symbol['path']].append(symbol)

    outside = {}

    def capture(path, raw, _):
        if path not in groups:
            return
        lines = raw.splitlines(keepends=True)
        end = 0
        parts = []
        for symbol in sorted(groups[path], key=lambda s: s['line']):
            start = symbol['line'] - 1
            if start < end:
                raise MapError('overlapping_scope')
            parts.append(digest(b''.join(lines[end:start])))
            end = len(lines) if symbol['kind'] == 'module' else symbol['end']
            key = symbol['id']
            parts.append(key)
            targets[key] = dict(hash=digest(b''.join(lines[start:end])))
        parts.append(digest(b''.join(lines[end:])))
        outside[path] = parts

    snapshot, skipped = _sources(app.project.store, capture)
    if snapshot != app.version['snapshot_id']:
        raise MapError('source_changed')
    # Only the bounded excerpts the author chose live in memory, never in the map.
    resolved = [key for key, item in targets.items() if 'hash' in item]
    if resolved:
        for excerpt in app._excerpts(resolved):
            targets[excerpt['id']]['excerpt'] = excerpt
    return dict(snapshot=snapshot, targets=targets, outside=outside, skipped=skipped,
                files={p: f['hash'] for p, f in files.items()})


def _diff(base, current):
    files, targets = [], []
    for path in sorted(base['files'].keys() | current['files'].keys()):
        old, new = base['files'].get(path), current['files'].get(path)
        if old == new:
            continue
        kind = 'added' if old is None else 'removed' if new is None else 'modified'
        outside = path not in base['outside'] or base['outside'][path] != current['outside'].get(path)
        files.append(dict(path=path, kind=kind, outside=outside))
    for key in base['ids']:
        old, new = base['targets'][key], current['targets'][key]
        status = new.get('status') or ('modified' if old['hash'] != new['hash'] else 'unchanged')
        targets.append(dict(id=key, status=status, before=old['excerpt'], after=new.get('excerpt')))
    return dict(before=base['run'], snapshot=current['snapshot'], targets=targets, files=files,
                coverage_changed=base['skipped'] != current['skipped'])


def _calls(run):
    return {e['symbol'] for e in run['events'] if e['kind'] == 'call' and e['symbol']}


def _verdict(base, diff, run):
    """Report one observed outcome. Never accept a client-supplied result."""
    if not diff['entry_id']:
        return 'case_changed'
    if diff['coverage_changed'] or any(f['outside'] for f in diff['files']):
        return 'outside'
    if not diff['files']:
        return 'unchanged'
    if run['id'] == base['run']['id']:
        return 'needs_run'
    if run['entry'] != base['run']['entry']:
        return 'different_case'
    if run.get('stale') or run['snapshot'] != diff['snapshot']:
        return 'stale'
    if run['state'] != 'passed':
        return run['state']
    if run['incomplete'] or run.get('cleanup_warning'):
        return 'incomplete'
    edited = {t['id'] for t in diff['targets'] if t['status'] == 'modified'}
    if not edited or not edited <= base['calls'] & _calls(run):
        return 'unobserved'
    return 'passed'


def _summary(run):
    return {key: run[key] for key in ('id', 'state', 'snapshot', 'entry', 'failure', 'incomplete')}


def outcome_text(line):
    location = f' at test line {line}' if line else ''
    return f'Before · Failed{location}. After · Passed. The same test reached the linked code on both runs.'


def reviewed_outcome(stop, snapshot):
    record = stop.get('comparison')
    if (not record or stop['status'] != 'current' or record['after'] != snapshot
            or not set(record['linked']).intersection(stop['anchors'])):
        return None
    return outcome_text(record['line'])


class Changes:
    baseline = None
    _result_review = None

    def _stop_result(self, route_id, stop, *, preview, ticket=None):
        report = self.changes('report')
        if report.get('verdict') != 'passed' or stop['status'] != 'current':
            raise MapError('verified_case_required')
        linked = [t['id'] for t in report['targets']
                  if t['status'] == 'modified' and t['id'] in stop['anchors']]
        if not linked:
            raise MapError('unrelated_stop')
        before, after = report['before'], report['after']
        failure = before['failure']
        line = failure['line'] if failure and failure['path'] == before['entry'] else None
        binding = (self.version, route_id, stop['id'], before['id'], after['id'])
        if preview:
            token = secrets.token_hex(18)
            self._result_review = (token, binding)
            return dict(ticket=token, outcome=outcome_text(line), entry=before['entry'])
        if self._result_review != (ticket, binding):
            raise MapError('preview_required')
        self._result_review = None
        # The saved record has no path, source, values, messages or trace.
        stop['comparison'] = dict(before=before['snapshot'], after=after['snapshot'],
                                  linked=linked, line=line)

    def changes(self, command, **args):
        if command == 'begin':
            return self._begin(**args)
        if command == 'clear':
            self.baseline = None
            return {}
        if command == 'report':
            if not self.baseline:
                return {}
            current = _capture(self, self.baseline['ids'])
            return self._comparison(self.baseline, current)
        raise MapError('invalid_action')

    def _comparison(self, base, current):
        result = _diff(base, current)
        path = base['run']['entry']
        same = base['files'][path] == current['files'].get(path)
        result['entry_id'] = self.modules.get(path) if same else None
        run = self.runs.action(self, 'status')
        result['after'] = None if run['id'] == base['run']['id'] else _summary(run)
        result['verdict'] = _verdict(base, result, run)
        return result

    def _begin(self, ids, run_id):
        if self.baseline:
            raise MapError('comparison_active')
        run = self.runs.action(self, 'status')
        if (run['state'] != 'failed' or run['id'] != run_id or run['incomplete']
                or run.get('stale') or run['snapshot'] != self.version['snapshot_id']):
            raise MapError('failure_required')
        self._scope(ids)
        base = _capture(self, ids)
        if any('status' in target for target in base['targets'].values()):
            raise MapError('ambiguous_symbol')
        base['ids'] = list(ids)
        base['run'] = _summary(run)
        base['calls'] = _calls(run)
        self.baseline = base
        return self._comparison(base, base)
