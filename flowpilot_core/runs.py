"""Private, one-use permission for a single Python script in the bound map."""
import builtins
import json
import os
import secrets
import subprocess
import threading
import sys
import tempfile
from pathlib import Path
from time import monotonic

from . import values, runtime
from .project import _sources
from .store import MapError

TIME_LIMIT = 5
EVENT_LIMIT = runtime.LIMIT
TTL = 120
WORKER = Path(__file__).with_name('trace_worker.py')


class RunSession:
    def __init__(self):
        self.captures = []
        self.pending = None
        self.last = None
        self.process = None
        self.lock = threading.RLock()

    def close(self, *, reset=True):
        with self.lock:
            if reset:
                self.captures.clear()
            if self.process is not None:
                self.cancel(None, self.last['id'])
            if self.pending:
                self.pending['directory'].cleanup()
                self.pending = None

    def action(self, app, command, **args):
        actions = {'entries': self.entries, 'preview': self.preview,
                   'approve': self.approve, 'deny': self.deny, 'status': self.status, 'cancel': self.cancel,
                   'frame': self.frame, 'forget': self.forget,
                   'value_review': self.value_review, 'value_consent': self.value_consent,
                   'visits': self.visits, 'compare_values': self.compare_values, 'value_check': self.value_check}
        if command not in actions:
            raise MapError('invalid_action')
        with self.lock:
            return actions[command](app, **args)

    @staticmethod
    def entries(app, query='', offset=0):
        if not isinstance(query, str) or len(query) > 160 or type(offset) != int or offset < 0:
            raise MapError('invalid_query')
        items = [dict(id=key, path=path) for path, key in sorted(app.modules.items())
                 if query.casefold() in path.casefold() and 'diagnostic' not in app.index['files'][path]]
        return dict(total=len(items), items=items[offset:offset+24])

    def preview(self, app, symbol_id):
        entry = app.symbol(symbol_id)
        path = entry['path']
        if entry['kind'] != 'module' or 'diagnostic' in app.index['files'][path]:
            raise MapError('invalid_scope')
        app.project._fresh(app.version['snapshot_id'])
        if self.process is not None:
            raise MapError('busy')
        self.close(reset=False)
        if Path(tempfile.gettempdir()).resolve().is_relative_to(app.project.store.root):
            raise MapError('invalid_scope')
        directory = tempfile.TemporaryDirectory(prefix='flowpilot-run-')
        argv = [sys.executable, '-I', '-B', '-S', str(WORKER), path]
        ticket = secrets.token_hex(24)
        self.pending = dict(directory=directory, ticket=ticket, version=app.version.copy(),
                            deadline=monotonic()+TTL, argv=argv)
        return dict(ticket=ticket, argv=argv.copy(), cwd=directory.name, entry=path,
                    snapshot=app.version['snapshot_id'], files=len(app.index['files']),
                    timeout=TIME_LIMIT, limit=EVENT_LIMIT, expires=TTL)

    def value_review(self, app, **args):
        return values.review(self, app, **args)

    def value_consent(self, app, **args):
        return values.consent(self, app, **args)

    def visits(self, app, **args):
        return values.visits(self, app, **args)

    def compare_values(self, app, **args):
        return values.compare(self, app, **args)

    def value_check(self, app, run_id):
        values.current(self, app, run_id)
        return dict(current=True)

    def forget(self, app):
        if self.process is not None:
            raise MapError('busy')
        self.captures.clear()
        if self.pending:
            self.pending.pop('capture', None)
            self.pending.pop('review', None)
        return dict(cleared=True)

    def consume(self, ticket):
        pending = self.pending
        if not pending or not isinstance(ticket, str) or not secrets.compare_digest(ticket, pending['ticket']):
            raise MapError('preview_required')
        self.pending = None
        return pending

    def deny(self, app, ticket):
        self.consume(ticket)['directory'].cleanup()
        return dict(state='denied')

    def approve(self, app, ticket):
        request = self.consume(ticket)
        directory = request['directory']
        try:
            if monotonic() >= request['deadline'] or app.version != request['version']:
                raise MapError('expired_request')
            # Stage the exact bytes used for comparison, never reopen the user's
            # entry point by path after checking the hash.
            sources = {}
            snapshot, _ = _sources(app.project.store, lambda path, raw, _: sources.update({path: raw}))
            if snapshot != request['version']['snapshot_id']:
                raise MapError('source_changed')
            root = Path(directory.name)
            if root.resolve(strict=True) != root or any(root.iterdir()):
                raise MapError('invalid_scope')
            for path, raw in sources.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as output:
                    output.write(raw)
            if monotonic() >= request['deadline']:
                raise MapError('expired_request')
            request["files"]={p:dict(info,line_count=len(sources[p].splitlines())) for p,info in app.index["files"].items()}
            return self.launch(app, request)
        except BaseException:
            directory.cleanup()
            raise

    def launch(self, app, request):
        run = dict(id=secrets.token_hex(16), entry=request['argv'][-1], snapshot=app.version['snapshot_id'],
                   state='running', events=[], incomplete=True, failure=None, duration_ms=0)
        plan = request.get('capture')
        if not plan:
            self.captures.clear()
        else:
            self.captures = [c for c in self.captures if c['run'] is self.last]
        self.last = run
        env = {k: os.environ[k] for k in ('SystemRoot', 'WINDIR', 'PATH', 'LANG') if k in os.environ}
        cwd = request['directory'].name
        env.update(TEMP=cwd, TMP=cwd, TMPDIR=cwd)
        try:
            self.process = subprocess.Popen(request['argv'], cwd=cwd, env=env, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError:
            request['directory'].cleanup()
            run['state'] = 'start_failed'
            return run.copy()
        thread = threading.Thread(target=self.collect, args=(self.process, request['directory'], run,
                                  request['files'], monotonic(), plan), daemon=False)
        try:
            thread.start()
        except RuntimeError:
            self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None
            request['directory'].cleanup()
            run['state'] = 'start_failed'
        return run.copy()

    def collect(self, process, directory, run, files, started, plan):
        result = dict(state='incomplete')
        try:
            config = dict(paths=list(files), limit=EVENT_LIMIT)
            if plan:
                config['capture'] = values.worker_scope(plan)
            raw, _ = process.communicate(json.dumps(config).encode(), timeout=TIME_LIMIT)
            if process.returncode == 0 and len(raw) <= 512000:
                result = decode_trace(raw, files, plan)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            result = dict(state='timeout')
        except (ValueError, KeyError, TypeError, IndexError, OSError, RuntimeError):
            result = dict(state='incomplete')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            try:
                directory.cleanup()
            except OSError:
                result['cleanup_warning'] = True
            with self.lock:
                if run['state'] == 'canceling':
                    result = dict(state='canceled', cleanup_warning=result.get('cleanup_warning', False))
                samples=result.pop('observations',None)
                run.update(result, duration_ms=round((monotonic()-started)*1000))
                if run["state"]!="canceled":
                    finalize_trace(run,files)
                    if samples is not None:
                        self.captures.append(dict(run=run,policy=plan,samples={
                            i:v for i,v in samples.items() if i<len(run["events"]) and not run["events"][i].get("gap")
                        }))
                self.process = None

    def cancel(self, app, run_id):
        if not self.last or run_id != self.last['id']:
            raise MapError('unknown_reference')
        if self.process and self.process.poll() is None:
            self.last['state'] = 'canceling'
            self.process.kill()
        return self.last.copy()

    def frame(self, app, run_id, index):
        """Revalidate the local recording before advancing, without re-sending the trace."""
        run = self.last
        if not run or run_id != run['id'] or self.process is not None:
            raise MapError('unknown_reference')
        if type(index) is not int or not 0 <= index < len(run['events']):
            raise MapError('invalid_scope')
        app.project._fresh(run['snapshot'])
        return dict(index=index)

    def status(self, app):
        if not self.last:
            return dict(state='empty')
        run = self.last.copy()
        run['has_values'] = any(c['run'] is self.last for c in self.captures)
        run['can_forget'] = bool(self.captures)
        if self.process is None:
            try:
                app.project._fresh(run['snapshot'])
            except MapError:
                run.pop('timeline',None)
                run.update(stale=True, events=[], failure=None, incomplete=True)
        return run


def finalize_trace(run,files):
    """Project only validated frames. Reserve the last slot for a terminal gap."""
    run["timeline"]=runtime.python_trace(run,files)
    for index,event in enumerate(run["timeline"]["events"]):
        if event["kind"]=="gap" and event["reason"]!="unobserved":
            del run["events"][index:]
            run.update(incomplete=True,failure=None)
            for frame in run["events"]:
                for key in ("into","out","over"):
                    if frame.get(key,-1)>=index:
                        frame.pop(key)
            break


def decode_trace(raw, files, plan=None):
    payload = json.loads(raw)
    if not isinstance(payload, list) or len(payload) != (5 if plan else 4):
        raise ValueError()
    state, clipped, events, failure = payload[:4]
    if state not in ('passed', 'failed') or type(clipped) != bool or len(events) > EVENT_LIMIT:
        raise ValueError()
    paths = list(files)
    result = []
    for kind, file, number, parent, line, first, name, exception in events:
        if kind not in ('call', 'return', 'line', 'exception', 'unwind', 'resume'):
            raise ValueError()
        if not all(type(n) is int and n > 0 for n in (number, line, first)) or (
                parent is not None and type(parent) != int) or type(file) != int or file < 0:
            raise ValueError()
        path = paths[file]
        symbols = files[path]['symbols']
        matches = [s for s in symbols if (s['kind'] == 'module' and name == '<module>') or
                   (s['kind'] != 'module' and s['line'] == first and s['name'].split('.')[-1] == name)]
        symbol = matches[0]['id'] if len(matches) == 1 else None
        error = vars(builtins).get(exception)
        safe_type = exception if isinstance(error, type) and issubclass(error, BaseException) else None
        event = dict(kind=kind, invocation=number, parent=parent, path=path, line=line,
                     symbol=symbol, exception=safe_type)
        if kind == 'call' and symbol:
            event.update(name=matches[0]['name'], category=matches[0]['kind'], area=path.rpartition('/')[0])
        result.append(event)
    project_frames(result)
    location = None
    if failure is not None:
        file, line = failure
        if type(file) != int or file < 0 or type(line) != int:
            raise ValueError()
        location = dict(path=paths[file], line=line)
    record = dict(state=state, incomplete=clipped or not result, events=result, failure=location)
    if plan:
        record['observations'] = values.validate(payload[4], result, plan)
    return record


def project_frames(events):
    """Use event offsets to distinguish repeated and recursive visits to one symbol."""
    active, seen = {}, set()
    for i, event in enumerate(events):
        number, parent, kind = event['invocation'], event['parent'], event['kind']
        if kind == 'call':
            if number in seen:
                raise ValueError('duplicate invocation')
            seen.add(number)
            active[number] = i
        start = active.get(number)
        caller = active.get(parent)
        if start is None or any(events[start][k] != event[k] for k in ('symbol', 'parent', 'path')):
            raise ValueError('unmatched invocation')
        event['frame'] = start
        # A callback entered through an unobserved frame has no confirmed caller.
        if not event['symbol'] or (parent is not None and
                                  (caller is None or caller == start or not events[caller]['symbol'])):
            event['gap'] = True
        elif kind == 'call' and parent is None and len(active) > 1:
            event['gap'] = True
        elif caller is not None and kind in ('call', 'return', 'unwind'):
            event['edge'] = caller
        if kind in ('return', 'unwind'):
            del active[number]

    # Step out lands on the next recorded event in this specific parent invocation.
    # A truncated tail has no synthetic return or step target.
    upcoming, child = {}, {}
    for i in reversed(range(len(events))):
        event = events[i]
        number, parent = event['invocation'], event['parent']
        if number in child:
            event['into'] = child[number]
        if parent in upcoming:
            event['out'] = upcoming[parent]
        if event['kind'] == 'call' and parent is not None:
            child[parent] = i
        upcoming[number] = i
