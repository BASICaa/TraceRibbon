"""Run the actual Windows launcher in a disposable profile and open two workspaces."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from delivery import BASE, Trial, files, opened
from flowpilot_core import bundle
from flowpilot_core.commands import MARKET


def exercise(work):
    trial = Trial(work)
    env = dict(trial.env, TRACERIBBON_CODEX=trial.cli, TRACERIBBON_PYTHON=sys.executable)
    # The Desktop server must be able to launch using the private venv launcher alone.
    trial.env['PATH'] = trial.env['PATH'].split(';', 1)[-1]

    def command(name, error=None):
        p = subprocess.run([str(BASE / 'traceribbon.cmd'), name], cwd=work, env=env, timeout=60,
                           capture_output=True, encoding='utf-8')
        if error:
            assert p.returncode and error in p.stderr, (p.returncode, p.stderr)
        else:
            assert p.returncode == 0, p.stderr
            print(name, p.stdout.splitlines()[0])

    command('doctor', 'not installed')
    config = trial.home / 'config.toml'
    config.write_text('[plugins."flowpilot-explorer@flowpilot-m5"]\nenabled = true\n')
    before = config.read_bytes()
    command('install', 'Disable the older Explorer')
    assert config.read_bytes() == before
    config.write_text('[plugins."flowpilot-explorer@flowpilot-m5"]\nenabled = false\n')
    command('install')
    package = trial.home / 'plugins/cache' / MARKET / bundle.NAME / bundle.COMMAND_VERSION
    assert (package / 'skills/traceribbon/SKILL.md').exists()
    assert (package / 'python.exe').is_file()
    installed = files(package)
    command('install')
    assert installed == files(package)
    command('doctor')
    a = work / 'Example A'
    shutil.copytree(BASE / 'study/fixtures/delivery', a)
    (a / 'test_delivery.py').write_text('from orders import estimate, checkout\n\n'
                                        'assert estimate(55) == checkout(55, 8)\n')
    b = work / 'Example B'
    b.mkdir()
    (b / 'tools.py').write_text('def twice(x): return x + x\n')
    with opened(trial, package, a, 4, workspace=True) as first:
        catalog = first.call('skills/list', cwds=[str(a)], forceReload=True)
        assert any(skill['name'] == bundle.NAME + ':traceribbon' and skill['enabled']
                   for group in catalog['data'] for skill in group['skills'])
        print('Codex discovered the enabled traceribbon command skill')
        fee = first.find('parcel.fee')
        graph = first.tool('graph_query', dict(question='callers', target='parcel.fee'))
        assert not graph.get('_meta') and not graph.get('isError')
        cited = json.loads(graph['content'][0]['text'])
        assert cited['evidence'] == 'static' and cited['definition']['path'] == 'parcel.py'
        assert any(row['path'] == 'orders.py' and row['line'] == 4 for row in cited['links'])
        print('Codex graph citation passed')
        first.check_failure('test_delivery.py', fee['id'])
        saved = first.action('pin', symbol_id=fee['id'])
    with opened(trial, package, b, 1, workspace=True) as other:
        assert not other.summary['pins'] and not other.summary['routes']
        other.action('inspect', symbol_id=fee['id'], version=first.version, error='wrong_project')
        assert not other.action('search', query='parcel.fee')['total']
        assert other.find('tools.twice')['path'] == 'tools.py'
    print('Workspace isolation passed')
    source = a / 'parcel.py'
    source.write_bytes(b'\n' + source.read_bytes())
    with opened(trial, package, a, 1, workspace=True) as changed:
        assert changed.summary['pins'] == saved['pins']
        assert changed.find('parcel.fee')['line'] == fee['line'] + 1
        assert changed.version['snapshot_id'] != first.version['snapshot_id']
        assert changed.version['project_id'] == first.version['project_id']
    projects = files(a), files(b)
    command('update')
    with opened(trial, package, a, workspace=True) as fresh:
        assert fresh.version == changed.version and fresh.summary['pins'] == saved['pins']
    command('uninstall')
    command('uninstall')
    assert MARKET not in config.read_text() and 'flowpilot-m5' in config.read_text()
    assert projects == (files(a), files(b))
    print('Lifecycle passed: install, repeat, doctor, update, uninstall and saved author data')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='TraceRibbon command ') as tmp:
        exercise(Path(tmp).resolve())
