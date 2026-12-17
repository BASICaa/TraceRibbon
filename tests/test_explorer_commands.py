"""Universal MCP package tests with no real user profile or model turn."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from flowpilot_core.bundle import build, COMMAND_VERSION


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_universal_workspace_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            package = build(None, work / 'plugin', universal=True)
            self.assertEqual(json.loads((package / 'binding.json').read_text()), {'mode': 'workspace'})
            self.assertEqual(json.loads((package / 'plugin.json').read_text())['version'], COMMAND_VERSION)
            skill = package / 'skills/traceribbon/SKILL.md'
            self.assertEqual(skill.read_bytes(), (Path(__file__).resolve().parents[1] / 'explorer/COMMANDS.md').read_bytes())
            self.assertIn('name: traceribbon', skill.read_text(encoding='utf-8'))
            interface = json.loads((package / 'plugin.json').read_text())['extensions']['com.openai']['interface']
            self.assertEqual(interface['displayName'], 'TraceRibbon Explorer')
            self.assertIn('TraceRibbon', (package / 'canvas.html').read_text(encoding='utf-8'))
            self.assertIn('TraceRibbon', (package / 'flowpilot_core/reader.html').read_text(encoding='utf-8'))
            params = StdioServerParameters(command=sys.executable, cwd=package,
                                            args=['-I', '-B', '-u', str(package / 'server.py')])
            async with stdio_client(params) as streams, ClientSession(*streams) as client:
                await client.initialize()

                async def invoke(name='open_map', error=None, **args):
                    reply = await client.call_tool(name, args)
                    if error:
                        self.assertTrue(reply.isError)
                        self.assertEqual(reply.content[0].text, error)
                        self.assertFalse(reply.meta)
                        return
                    self.assertFalse(reply.isError, reply.content)
                    self.assertEqual(reply.content[0].text, 'TraceRibbon ready.')
                    return reply.meta['explorer']

                for bad in ('.', str(work.parent.parent.anchor), str(package), str(Path.home())):
                    await invoke(workspace=bad, error='invalid_root')
                await invoke(workspace=str(work), command='execute', error='invalid_command')
                await invoke(workspace=str(work), command='explain', destination='fee', error='invalid_command')
                await invoke(workspace=str(work), extra='test', error='invalid_request')
                self.assertFalse((work / '.flowpilot').exists())
                opened = []
                for name in ('Example A', 'Example B'):
                    root = work / name
                    root.mkdir()
                    (root / 'test.py').write_text('raise RuntimeError("never execute")\n')
                    pending = await invoke(workspace=str(root), command='debug')
                    self.assertEqual(pending['confirm'], str(root))
                    self.assertFalse((root / '.flowpilot').exists())
                    summary = await invoke('map_action', token=pending['token'], operation='initialize',
                                           version={}, args={})
                    self.assertEqual(summary['parsed'], 1)
                    self.assertEqual(summary['project'], name)
                    opened.append((pending['token'], summary['version']))
                for (token, version), (_, foreign) in zip(opened, reversed(opened)):
                    for op in ('refresh', 'search'):
                        await invoke('map_action', token=token, version=foreign, operation=op, args={},
                                     error='wrong_project')
                    latest = await invoke('map_action', token=token, version=version, operation='refresh', args={})
                    self.assertEqual(latest['version'], version)
                    self.assertEqual(latest['parsed'], 0)
                self.assertFalse((package / '.flowpilot').exists())

class InstallerTests(unittest.TestCase):
    def test_preflight_leaves_installed_version(self):
        from unittest.mock import patch
        from flowpilot_core import commands
        with patch.object(commands, 'find_cli', return_value='codex.exe'), \
             patch.object(commands, 'stage', side_effect=RuntimeError('missing launcher')):
            manager = commands.Installer()
            with patch.object(manager, 'source', return_value=Path('old')), \
                 patch.object(manager, 'installed', return_value={'enabled': True}), \
                 patch.object(manager, 'check_conflicts'), patch.object(manager, 'remove') as remove:
                with self.assertRaisesRegex(RuntimeError, 'missing launcher'):
                    manager.execute('update')
                remove.assert_not_called()

    def test_failed_registration_restores_previous_source(self):
        from unittest.mock import patch, call
        from flowpilot_core import commands
        old, new = Path('old'), Path('new')
        with patch.object(commands, 'find_cli', return_value='codex.exe'), \
             patch.object(commands, 'stage', return_value=new):
            manager = commands.Installer()
            with patch.object(manager, 'source', side_effect=[old, new, None]), \
                 patch.object(manager, 'installed', return_value={'enabled': True}), \
                 patch.object(manager, 'check_conflicts'), patch.object(manager, 'remove') as remove, \
                 patch.object(manager, 'register', side_effect=[RuntimeError('failed install'), None]) as add:
                with self.assertRaisesRegex(RuntimeError, 'failed install'):
                    manager.execute('update')
                self.assertEqual(add.call_args_list, [call(new), call(old)])
                self.assertEqual(remove.call_count, 2)
