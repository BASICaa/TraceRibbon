"""Install and exercise local packages with a disposable Codex home on Windows."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from flowpilot_core import bundle
from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project

MARKET = 'flowpilot-trial'
PLUGIN = bundle.NAME + '@' + MARKET


def files(root):
    return {f.relative_to(root): f.read_bytes() for f in root.rglob('*') if f.is_file()}


class Trial:
    def __init__(self, work):
        self.home = work / 'Codex data'
        self.home.mkdir()
        self.cli = shutil.which('codex.exe')
        if not self.cli:
            raise RuntimeError('Put the Windows Codex CLI with plugin support on PATH.')
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('OPENAI_', 'CODEX_'))}
        self.env['CODEX_HOME'] = str(self.home)
        self.env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + os.environ['PATH']
        print(self.command('--version'))

    def command(self, *args):
        result = subprocess.run([self.cli, *args], cwd=self.home, env=self.env, timeout=25,
                                capture_output=True, encoding='utf-8')
        if result.returncode:
            raise RuntimeError(f'{args} failed: {result.stderr[:600]}')
        return result.stdout.strip()

    def installed(self):
        return json.loads(self.command('plugin', 'list', '--marketplace', MARKET, '--json'))['installed']

    def install(self, market):
        self.command('plugin', 'marketplace', 'add', str(market))
        result = json.loads(self.command('plugin', 'add', PLUGIN, '--json'))
        package = market / bundle.NAME
        version = json.loads((package / 'plugin.json').read_text())['version']
        assert result['pluginId'] == PLUGIN and result['version'] == version, result
        location = Path(result['installedPath']).resolve(strict=True)
        assert location.is_relative_to(self.home) and files(location) == files(package)
        entry, = self.installed()
        assert entry['pluginId'] == PLUGIN and entry['version'] == version and entry['enabled']
        print('Enabled', PLUGIN, version, 'with', len(files(location)), 'matching files')
        return location

    def remove(self):
        self.command('plugin', 'remove', PLUGIN)
        assert not self.installed()
        self.command('plugin', 'marketplace', 'remove', MARKET)
        assert MARKET not in (self.home / 'config.toml').read_text(encoding='utf-8')


class Canvas:
    """Exercise the installed plugin over Codex stdio. No conversation turn is sent."""

    def __init__(self, process):
        self.process = process
        self.responses = queue.Queue()
        self.seq = 0
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            response = json.loads(line)
            if 'id' in response:
                self.responses.put(response)
        self.responses.put(None)

    def call(self, method, **params):
        self.seq += 1
        request = dict(method=method)
        if method != 'initialized':
            request.update(id=self.seq, params=params)
        self.process.stdin.write(json.dumps(request) + '\n')
        self.process.stdin.flush()
        if 'id' not in request:
            return
        response = self.responses.get(timeout=25)
        assert response and response.get('id') == self.seq and 'result' in response, (method, response and response.get('error'))
        return response['result']

    def open(self, package, project, parsed, workspace):
        self.call('initialize', clientInfo=dict(name='flowpilot_trial', version=bundle.VERSION),
                  capabilities=dict(experimentalApi=True))
        self.call('initialized')
        thread = self.call('thread/start', cwd=str(project), ephemeral=True,
                           approvalPolicy='never', sandbox='read-only')
        self.thread = thread['thread']['id']
        status = self.call('mcpServerStatus/list', threadId=self.thread, serverName=bundle.NAME)
        server, = status['data']
        tools = server['tools']
        assert server['name'] == bundle.NAME and 'open_map' in tools, 'Codex cannot load the plugin tools'
        assert tools['map_action']['_meta']['ui']['visibility'] == ['app']
        uri = tools['open_map']['_meta']['ui']['resourceUri']
        canvas, = self.call('mcpServer/resource/read', threadId=self.thread, server=bundle.NAME, uri=uri)['contents']
        assert canvas['text'] == (package / 'canvas.html').read_text(encoding='utf-8')
        if workspace:
            schema = tools['open_map']['inputSchema']
            assert schema['required'] == ['workspace']
            assert len(schema['properties']['command']['enum']) == 8
        result = self.tool('open_map', dict(workspace=str(project), command='open') if workspace else {})
        data = result['_meta']['explorer']
        self.token = data['token']
        self.python = package / 'python.exe' if workspace else Path(sys.executable)
        if 'confirm' in data:
            assert workspace and data['confirm'] == str(project) and not (project / '.flowpilot').exists()
            self.version = {}
            self.summary = self.action('initialize')
        else:
            self.summary = data['map']
        self.version = self.summary['version']
        doc = Project(project).read()
        assert self.summary['project'] == project.name and self.summary['parsed'] == parsed
        assert self.version == dict(project_id=doc['project_id'],
                                    snapshot_id=doc['index']['snapshot_id'], revision=doc['revision'])
        print('Codex opened', project.name, self.summary['files'], 'files,',
              self.summary['definitions'], 'definitions,', parsed, 'reparsed')

    def tool(self, name, args):
        return self.call('mcpServer/tool/call', threadId=self.thread, server=bundle.NAME,
                         tool=name, arguments=args)

    def action(self, operation, *, version=None, error=None, **args):
        reply = self.tool('map_action', dict(token=self.token, operation=operation,
                                             version=version or self.version, args=args))
        if error:
            assert reply['isError'] and reply['content'] == [dict(type='text', text=error)]
            assert not reply.get('_meta') and not reply.get('structuredContent')
            return
        assert not reply.get('isError') and reply['content'][0]['text'] == 'TraceRibbon ready.'
        return reply['_meta']['explorer']

    def find(self, name):
        hit = self.action('search', query=name)['items'][0]
        assert hit['name'] == name
        return hit

    def check_failure(self, entry, symbol):
        item, = self.action('run', command='entries', query=entry)['items']
        preview = self.action('run', command='preview', symbol_id=item['id'])
        assert preview['entry'] == entry and preview['snapshot'] == self.version['snapshot_id']
        assert Path(preview['argv'][0]).samefile(self.python)
        # Approve only the fixed scripts written by this test in its own temporary projects.
        self.action('run', command='approve', ticket=preview['ticket'])
        for _ in range(120):
            result = self.action('run', command='status')
            if result['state'] != 'running':
                break
            time.sleep(.05)
        assert result['state'] == 'failed' and not result['incomplete'], result['state']
        assert result['failure'] == dict(path=entry, line=3)
        assert any(e['symbol'] == symbol and e['kind'] == 'call' for e in result['events'])
        print('Observed expected assertion failure in', entry, 'line 3 and the selected function call.')


@contextmanager
def opened(trial, package, project, parsed=0, *, workspace=False):
    with subprocess.Popen([trial.cli, 'app-server', '--stdio'], cwd=project, env=trial.env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding='utf-8') as process:
        try:
            view = Canvas(process)
            view.open(package, project, parsed, workspace)
            yield view
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()


def prepare_shop(work):
    shop = work / 'Trial shop'
    shutil.copytree(BASE / 'study/fixtures/delivery', shop)
    (shop / 'test_delivery.py').write_text('from orders import estimate, checkout\n\n'
                                          'assert estimate(55) == checkout(55, 8)\n')
    doc, _ = Project(shop).refresh()
    app = Explorer(shop, doc['project_id'])
    app.refresh()
    fee = app.search('parcel.fee')['items'][0]['id']
    app.pin(fee)
    app.walk('create', question='What changed?', audience='Developer', title='Fee',
             claim='Depends on amount.', why='Check credit.', ids=[fee], note='Private delivery note')
    return shop


def exercise(work):
    trial = Trial(work)
    shop = prepare_shop(work)
    before = files(shop)
    # A version-only stand-in keeps the check independent of old build artifacts.
    with patch.object(bundle, 'VERSION', '0.7.99'):
        old = bundle.build(shop, work / 'Previous market', marketplace=MARKET)
    first = trial.install(old)
    with opened(trial, first, shop) as previous:
        assert len(previous.summary['routes']) == 1
        assert previous.summary['pins'][0]['name'] == 'parcel.fee'
    assert files(shop) == before

    current = bundle.build(shop, work / 'Current market', marketplace=MARKET)
    trial.remove()
    latest = trial.install(current)
    with opened(trial, latest, shop) as demo:
        assert previous.summary == demo.summary
        fee = demo.find('parcel.fee')
        assert len(demo.action('inspect', symbol_id=fee['id'])['links']) == 2
        demo.check_failure('test_delivery.py', fee['id'])
    trial.remove()
    assert files(shop) == before
    print('Upgrade and removal preserved all source, private notes, pins and walkthrough data.')

    # Work on a private copy of the interpreter's parser. Never index the live Python install.
    parser = work / 'Parser'
    copy = parser / 'tomllib'
    copy.mkdir(parents=True)
    for name in ('__init__.py', '_parser.py', '_re.py', '_types.py'):
        shutil.copyfile(Path(sysconfig.get_path('stdlib')) / 'tomllib' / name, copy / name)
    (parser / 'verify_parser.py').write_text("from tomllib import loads\n\nassert loads('count=3')['count'] == 4\n")
    alternate = bundle.build(parser, work / 'Parser market', marketplace=MARKET)
    other = trial.install(alternate)
    with opened(trial, other, parser) as view:
        assert not view.summary['routes'] and not view.summary['pins']
        assert view.version['project_id'] != demo.version['project_id']
        assert view.action('search', query='parcel.fee')['total'] == 0
        view.action('inspect', symbol_id=fee['id'], version=demo.version, error='wrong_project')
        loads = view.find('tomllib._parser.loads')
        view.check_failure('verify_parser.py', loads['id'])
        saved = view.action('pin', symbol_id=loads['id'])
        saved = view.action('save', version=saved['version'], kind='explanation',
                            ids=[loads['id']], text='Local parser explanation')
        source = copy / '_parser.py'
        source.write_bytes(b'\n' + source.read_bytes())
        view.action('inspect', symbol_id=loads['id'], version=saved['version'], error='stale_snapshot')

    with opened(trial, other, parser, parsed=1) as fresh:
        assert fresh.version['project_id'] == view.version['project_id']
        assert fresh.version['snapshot_id'] != view.version['snapshot_id']
        assert fresh.summary['pins'] == saved['pins']
        info = fresh.action('inspect', symbol_id=loads['id'])
        assert info['item']['line'] == loads['line'] + 1
        assert info['explanations'][0]['text'] == 'Local parser explanation'
        assert fresh.action('run', command='status')['state'] == 'empty'
    parser_files = files(parser)
    trial.remove()

    with opened(trial, trial.install(current), shop) as back:
        assert demo.summary == back.summary
        back.action('inspect', version=fresh.version, symbol_id=loads['id'], error='wrong_project')
        assert back.action('search', query='tomllib')['total'] == 0
    trial.remove()
    assert files(shop) == before and files(parser) == parser_files
    print('Two-way isolation, stale refusal, one-file refresh, preserved work and final removal passed.')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='TraceRibbon release ') as tmp:
        exercise(Path(tmp).resolve())
