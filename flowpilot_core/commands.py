"""Manage local TraceRibbon plugins for Codex and Claude Code."""
import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flowpilot_core import bundle
from flowpilot_core.store import MapError

MARKET = 'flowpilot-workspaces'
PLUGIN = bundle.NAME + '@' + MARKET
HOME = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').resolve()
BUILDS = HOME / MARKET
ERRORS = (OSError, ValueError, KeyError, subprocess.SubprocessError, MapError, RuntimeError)


def run(argv):
    proc = subprocess.run(argv, capture_output=True, encoding='utf-8', timeout=35)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip()[-450:] or f'{argv[0]} returned {proc.returncode}')
    return proc.stdout.strip()


def find_cli():
    override = os.environ.get('TRACERIBBON_CODEX') or os.environ.get('FLOWPILOT_CODEX')
    if override:
        return str(Path(override).resolve(strict=True))
    try:
        folder = run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                      '(Get-AppxPackage -Name OpenAI.Codex).InstallLocation'])
        cli = Path(folder) / 'app/resources/codex.exe'
        if folder and cli.is_file():
            return str(cli)
    except ERRORS:
        pass
    cli = shutil.which('codex.exe')
    if not cli:
        raise RuntimeError('Install Codex Desktop or set TRACERIBBON_CODEX to the Codex CLI executable.')
    return cli


def interpreter_check():
    try:
        if version('mcp') == '1.28.1' and sys.version_info >= (3, 11):
            return
    except PackageNotFoundError:
        pass
    raise RuntimeError('Use Python 3.11+ with mcp==1.28.1. Set TRACERIBBON_PYTHON to its python.exe.')


def stage():
    """Use the Windows venv launcher to avoid relying on the Desktop process PATH."""
    interpreter_check()
    home = Path(sys.base_prefix)
    launcher = home / 'Lib/venv/scripts/nt/python.exe'
    if not launcher.is_file():
        raise RuntimeError('The selected Python has no Windows venv launcher.')
    BUILDS.mkdir(parents=True, exist_ok=True)
    release = BUILDS / uuid.uuid4().hex
    market = bundle.build(None, release, universal=True, marketplace=MARKET)
    package = market / bundle.NAME
    shutil.copyfile(launcher, package / 'python.exe')
    (package / 'pyvenv.cfg').write_text(f'home = {home}\ninclude-system-site-packages = true\n', encoding='utf-8')
    config = package / 'mcp.json'
    settings = json.loads(config.read_text(encoding='utf-8'))
    settings['mcpServers'][bundle.NAME]['command'] = './python.exe'
    config.write_text(json.dumps(settings, indent=2), encoding='utf-8')
    # A virtualenv can have different dependencies from its base interpreter.
    # Check the actual launcher before touching a working registration.
    try:
        smoke(package)
    except ERRORS as exc:
        raise RuntimeError('Private Python launcher failed. Choose a base Python or Conda environment '
                           f'with mcp==1.28.1 using TRACERIBBON_PYTHON. {exc}') from exc
    return market


def smoke(package):
    result = run([str(package / 'python.exe'), '-I', '-B', '-c',
                  "import runpy,sys,importlib.metadata as m; runpy.run_path(sys.argv[1]); print(m.version('mcp'))",
                  str(package / 'server.py')])
    if result != '1.28.1':
        raise RuntimeError('The launcher needs mcp==1.28.1.')


class Installer:
    restart = 'Restart Codex Desktop and type "traceribbon open" in a workspace.'
    removed = 'TraceRibbon workspace plugin removed. Project maps and local builds are preserved.'

    def stage(self):
        return stage()

    def install_entry(self):
        self.plugin('add', PLUGIN, '--json')

    def __init__(self):
        self.cli = find_cli()

    def plugin(self, *args):
        return run([self.cli, 'plugin', *args])

    def source(self):
        markets = json.loads(self.plugin('marketplace', 'list', '--json'))['marketplaces']
        for item in markets:
            if item['name'] == MARKET:
                root = Path(item['root']).resolve()
                if root.parent != BUILDS or uuid.UUID(root.name).hex != root.name:
                    raise RuntimeError('Marketplace name already in use. The other registration was left alone.')
                return root
        return None

    def check_conflicts(self):
        config = HOME / 'config.toml'
        if config.is_file():
            plugins = tomllib.loads(config.read_text(encoding='utf-8-sig')).get('plugins', {})
            for name, info in plugins.items():
                if name.startswith(bundle.NAME + '@') and name != PLUGIN and info.get('enabled', True):
                    raise RuntimeError('Disable the older Explorer in Codex Plugins first: ' + name)

    def installed(self):
        entries = json.loads(self.plugin('list', '--marketplace', MARKET, '--json'))['installed']
        return next((e for e in entries if e['pluginId'] == PLUGIN), None)

    def verify(self, source, entry):
        if not source or not entry:
            raise RuntimeError('TraceRibbon is not installed. Run traceribbon install.')
        if not entry['enabled']:
            raise RuntimeError('Enable TraceRibbon Explorer in Codex Plugins.')
        package = source / bundle.NAME
        installed = HOME / 'plugins/cache' / MARKET / bundle.NAME / entry['version']
        if Path(entry['source']['path']).resolve() != package:
            raise RuntimeError('Unexpected marketplace source. Check Codex Plugins.')
        for path in package.rglob('*'):
            if path.is_file() and (installed / path.relative_to(package)).read_bytes() != path.read_bytes():
                raise RuntimeError('Installed files differ from the build. Run traceribbon update.')
        smoke(installed)
        print(f"TraceRibbon {entry['version']} enabled. Local Python launcher OK. MCP 1.28.1.")
        if entry['version'] != bundle.COMMAND_VERSION:
            print('Source version differs. Run traceribbon update.')

    def register(self, source):
        self.plugin('marketplace', 'add', str(source))
        self.install_entry()
        self.verify(source, self.installed())

    def remove(self):
        if self.source() is None:
            return
        if self.installed():
            self.plugin('remove', PLUGIN)
        self.plugin('marketplace', 'remove', MARKET)

    def execute(self, command):
        if command == 'doctor':
            print(run([self.cli, '--version']), '| Installer Python', sys.executable)
        old = self.source()
        if command == 'uninstall':
            self.remove()
            print(self.removed)
            return
        self.check_conflicts()
        entry = self.installed() if old else None
        if command == 'doctor' or (command == 'install' and entry):
            self.verify(old, entry)
            return
        if command == 'update' and not entry:
            raise RuntimeError('Run traceribbon install first.')
        new = self.stage()
        try:
            if old:
                self.remove()
            self.register(new)
        except ERRORS as failure:
            # Only undo this operation's own new source.
            try:
                if self.source() == new:
                    self.remove()
                if old and entry:
                    active = self.source()
                    if active is None:
                        self.register(old)
                    elif active == old and not self.installed():
                        self.install_entry()
            except ERRORS as recovery:
                raise RuntimeError(f'{failure} Recovery needs attention: {recovery}. Previous build: {old}') from failure
            raise
        print(self.restart)


def main():
    if sys.argv[1:2] == ['canvas']:
        from flowpilot_core.standalone import launch
        parser = argparse.ArgumentParser(prog='traceribbon canvas', description='Open one local project in a browser.')
        parser.add_argument('folder', type=Path, nargs='?', default=Path.cwd())
        parser.add_argument('--no-browser', action='store_true', help='Print the private launch link instead.')
        options = parser.parse_args(sys.argv[2:])
        try:
            return launch(options.folder, options.no_browser)
        except ERRORS as exc:
            parser.exit(1, f'TraceRibbon: {exc}\n')
    parser = argparse.ArgumentParser(prog='traceribbon', description=__doc__,
                                     epilog='Open a local browser with traceribbon canvas [folder] [--no-browser].')
    parser.add_argument('command', choices=['install', 'doctor', 'update', 'uninstall'])
    parser.add_argument('--host', choices=['codex', 'claude', 'both'], default='codex')
    args = parser.parse_args()
    try:
        hosts = []
        if args.host in ('codex', 'both'):
            hosts.append(Installer())
        if args.host in ('claude', 'both'):
            from flowpilot_core.claude_plugin import ClaudeInstaller
            hosts.append(ClaudeInstaller())
        for host in hosts:
            host.execute(args.command)
    except ERRORS as exc:
        parser.exit(1, f'TraceRibbon: {exc}\n')


if __name__ == '__main__':
    main()
