"""Windows integration check using real CLIs, disposable profiles and a loopback model double."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from delivery import BASE, Trial, opened
from flowpilot_core import bundle
from flowpilot_core.commands import MARKET
from flowpilot_core.claude_plugin import COMMANDS, GRAPH_TOOL, TOOL
from flowpilot_core.project import Project


class Model(BaseHTTPRequestHandler):
    """Provide one deterministic tool call after the real CLI expands a slash command."""
    def handle(self):
        # Claude Code can drop a speculative loopback connection before sending a request.
        try:
            super().handle()
        except ConnectionResetError:
            if getattr(self, 'requestline', None):
                raise

    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['content-length'])))
        self.send_response(200)
        if 'count_tokens' in self.path:
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"input_tokens":10}')
            return
        last = data.get('messages', [{}])[-1].get('content', [])
        args = self.server.args
        use = (self.server.tool in {t.get('name') for t in data.get('tools', [])}
               and 'tool_result' not in str(last) and 'command `'+self.server.command+'`' in str(last))
        block = (dict(type='tool_use', id='toolu_1234', name=self.server.tool, input=args)
                 if use else dict(type='text', text='Done'))
        reason = 'tool_use' if use else 'end_turn'
        body = dict(id='msg_1234', type='message', role='assistant', content=[block],
                    model=data['model'], stop_reason=reason, stop_sequence=None,
                    usage=dict(input_tokens=12, output_tokens=11))
        if not data.get('stream'):
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())
            return
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()

        def event(key, **kwargs):
            payload = json.dumps(dict(type=key, **kwargs))
            self.wfile.write(f'event: {key}\ndata: {payload}\n\n'.encode())

        event('message_start', message=dict(body, content=[], stop_reason=None))
        event('content_block_start', index=0, content_block=dict(block, input={}) if use else dict(type='text', text=''))
        event('content_block_delta', index=0,
              delta=dict(type='input_json_delta', partial_json=json.dumps(args)) if use else dict(type='text_delta', text='Done'))
        event('content_block_stop', index=0)
        event('message_delta', delta=dict(stop_reason=reason, stop_sequence=None), usage=dict(output_tokens=11))
        event('message_stop')


def exercise(work, model):
    trial = Trial(work)
    cli = os.environ.get('TRACERIBBON_CLAUDE') or shutil.which('claude')
    if not cli:
        raise RuntimeError('Set TRACERIBBON_CLAUDE to the CLI to run this check.')
    env = {k: v for k, v in trial.env.items() if not k.startswith(('ANTHROPIC_', 'CLAUDE_'))}
    env.update(TRACERIBBON_CLAUDE=cli, TRACERIBBON_CODEX=trial.cli, TRACERIBBON_PYTHON=sys.executable,
               CLAUDE_CONFIG_DIR=str(work / 'Claude profile'), DISABLE_AUTOUPDATER='1',
               ANTHROPIC_BASE_URL='http://127.0.0.1:'+str(model.server_port), ANTHROPIC_API_KEY='local-test',
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', ENABLE_TOOL_SEARCH='false')

    def run(*cmd, cwd=work):
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, encoding='utf-8', timeout=150)
        assert proc.returncode == 0, (cmd[1:3], proc.stderr[-360:])
        return proc.stdout

    def manage(action, host):
        result = run(str(BASE / 'traceribbon.cmd'), action, '--host', host)
        print(action, host, result.strip().splitlines()[-1], flush=True)

    def invoke(root, command, **args):
        model.command = command
        model.tool = GRAPH_TOOL if command == 'graph' else TOOL
        model.args = args if command == 'graph' else dict(command=command, **args)
        prompt = ' '.join(['/traceribbon:'+command, *args.values()])
        stream = run(cli, '-p', prompt, '--verbose', '--output-format', 'stream-json',
                     '--no-session-persistence', '--setting-sources', 'user', '--allowedTools', model.tool,
                     '--max-turns', '3', cwd=root)
        events = [json.loads(row) for row in stream.splitlines()]
        initial = next(e for e in events if e.get('subtype') == 'init')
        assert {'traceribbon:'+c for c in (*COMMANDS, 'graph')} <= set(initial['slash_commands'])
        results = [b for e in events if e['type'] == 'user' for b in e['message']['content']
                   if isinstance(b, dict) and b.get('type') == 'tool_result']
        assert len(results) == 1 and not results[0].get('is_error'), (command, str(results)[:250])
        content = results[0]['content']
        reply = json.loads(content if isinstance(content, str) else content[0]['text'])
        assert reply['evidence'] == 'static'
        assert 'SECRET_LITERAL' not in stream and 'snapshot_id' not in str(reply)
        print(prompt, 'passed', flush=True)
        if command == 'graph':
            assert reply['question'] == args['question']
            return reply
        assert reply['command'] == command
        return reply['result']

    print(run(cli, '--version').strip(), flush=True)
    manage('install', 'both')
    manage('install', 'claude')
    manage('doctor', 'both')
    root = work / 'Example A'
    root.mkdir()
    (root / 'demo.py').write_text('def fee(): return "SECRET_LITERAL"\ndef checkout(): return fee()\n')
    Project(root).refresh()
    assert invoke(root, 'open')['python_files'] == 1
    assert invoke(root, 'refresh')['reparsed'] == 0
    assert invoke(root, 'explain', target='demo.fee')['steps']
    assert invoke(root, 'trace', target='demo.checkout', destination='demo.fee')['paths'] == 1
    assert invoke(root, 'impact', target='demo.fee')['callers'][0]['call_line'] == 2
    cited = invoke(root, 'graph', question='callers', target='demo.fee')
    assert cited['links'][0]['path'] == 'demo.py' and cited['links'][0]['line'] == 2
    assert invoke(root, 'debug')['scripts'] == ['demo.py']
    assert invoke(root, 'present')['tours'] == 0
    assert 'canvas' in invoke(root, 'export')['next']
    # Keep both installations present. The fixture edits stand in for editor saves.
    package = trial.home / 'plugins/cache' / MARKET / bundle.NAME / bundle.COMMAND_VERSION
    script = root / 'demo.py'
    scene = root / 'Light.tscn'
    handler = root / 'switch.gd'
    handler.write_text('extends Node\nfunc turn_on():\n    pass\n')
    scene.write_text('[gd_scene format=3]\n[ext_resource type="Script" path="res://switch.gd" id="1"]\n'
                     '[node name="Lamp" type="Node"]\nscript = ExtResource("1")\n'
                     '[connection signal="pressed" from="." to="." method="turn_on"]\n')

    def settle(view, **args):
        assert view.action('sync', **args)['state'] == 'pending'
        time.sleep(.8)
        assert view.action('sync', **args)['state'] == 'changed'
        summary = view.action('refresh')
        view.version = summary['version']
        return summary

    with opened(trial, package, root, 0, workspace=True) as view:
        fee = view.find('demo.fee')
        saved = view.action('pin', symbol_id=fee['id'])
        view.version = saved['version']
        # Codex-side burst. Claude reads the new saved version without a refresh command.
        original = script.read_bytes()
        script.write_bytes(b'\n' + original)
        assert view.action('sync')['state'] == 'pending'
        script.write_bytes(b'\n\n' + original)
        assert settle(view)['parsed'] == 1
        assert view.version['revision'] == saved['version']['revision'] + 1
        assert invoke(root, 'graph', question='callers', target='demo.fee')['links'][0]['line'] == 4
        # Claude-side save while the Codex canvas still has the previous map and scene.
        view.action('web', layer='godot', key='godot-file:Light.tscn')
        script.write_bytes(b'\n' + original)
        handler.write_text('extends Node\n\nfunc turn_on():\n    pass\n')
        assert invoke(root, 'open')['reparsed'] == 1
        signals = invoke(root, 'graph', question='signals', target='Light.tscn')
        assert signals['links'][0]['receiver']['line'] == 3
        view.action('unpin', key=saved['pins'][0]['key'], error='stale_snapshot')
        assert settle(view, layer='godot')['pins'] == saved['pins']
        assert view.find('demo.fee')['line'] == 2
        got = view.tool('graph_query', dict(question='signals', target='Light.tscn'))
        assert json.loads(got['content'][0]['text']) == signals
    with opened(trial, package, root, 0, workspace=True) as again:
        assert again.summary['pins'] == saved['pins']
        assert again.find('demo.fee')['line'] == 2
    print('Cross-host burst, stale save, Python and Godot citations, restart and pin passed', flush=True)
    manage('update', 'claude')
    manage('uninstall', 'codex')
    manage('doctor', 'claude')
    other = work / 'Example B'
    other.mkdir()
    (other / 'Robot.gd').write_text('func move():\n    pass\n')
    Project(other).refresh()
    assert invoke(other, 'open', target='Robot.gd')['file']['name'] == 'Robot.gd'
    manage('install', 'codex')
    manage('uninstall', 'claude')
    manage('doctor', 'codex')
    manage('uninstall', 'codex')
    assert all((p / '.flowpilot/project.json').exists() for p in (root, other))
    print('Independent removal and saved maps passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Model) as model:
        threading.Thread(target=model.serve_forever, daemon=True).start()
        try:
            exercise(Path(tmp).resolve(), model)
        finally:
            model.shutdown()
