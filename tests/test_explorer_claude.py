"""Claude's installed MCP entry point, with only synthetic project data."""
import json
from pathlib import Path
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from flowpilot_core.claude_plugin import build, COMMANDS, TOOL


class ClaudeWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_terminal_commands_and_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            package = build(work / "local marketplace") / "traceribbon"
            folder = work / "Project A"
            folder.mkdir()
            (folder / "demo.py").write_text(
                'def fee(): return "SECRET_LITERAL"\ndef checkout(): return fee()\n'
                'raise RuntimeError("never execute")\n')
            (folder / "Player.gd").write_text("func walk():\n    pass\n")
            manifest = json.loads((package / ".claude-plugin/plugin.json").read_text())
            mcp = manifest["mcpServers"]["traceribbon"]
            organize = (package / "skills/arrange/SKILL.md").read_text(encoding="utf-8")
            for term in ("disable-model-invocation: true", "Use no tools", "ticket", "lanes", "$ARGUMENTS"):
                self.assertIn(term, organize)
            self.assertNotIn(TOOL, organize)
            for command in COMMANDS:
                skill = (package / "skills" / command / "SKILL.md").read_text()
                self.assertIn(TOOL, skill)
                self.assertIn("command `" + command + "`", skill)
            params = StdioServerParameters(command=mcp["command"], cwd=package,
                    args=[s.replace("${CLAUDE_PLUGIN_ROOT}", str(package)) for s in mcp["args"]],
                    env={"CLAUDE_PROJECT_DIR": str(work)})
            roots = []

            async def list_roots(ctx):
                return types.ListRootsResult(roots=roots)
            approvals = []
            expected_folder = folder

            async def consent(ctx, request):
                self.assertIn(str(expected_folder / ".flowpilot"), request.message)
                approvals.append(True)
                if len(approvals) == 1:
                    return types.ElicitResult(action="decline")
                return types.ElicitResult(action="accept", content={"create": True})

            async with stdio_client(params) as streams, ClientSession(*streams, elicitation_callback=consent, list_roots_callback=list_roots) as client:
                await client.initialize()
                self.assertEqual([tool.name for tool in (await client.list_tools()).tools], ["workspace", "graph_query"])

                async def invoke(command, error=None, **args):
                    reply = await client.call_tool("workspace", dict(command=command, **args))
                    text = reply.content[0].text
                    self.assertFalse(reply.meta)
                    if error:
                        self.assertTrue(reply.isError)
                        self.assertEqual(text, error)
                        return
                    self.assertFalse(reply.isError, text)
                    for marker in ("SECRET_LITERAL", "token", "never execute", "project_id", "snapshot_id", str(folder)):
                        self.assertNotIn(marker, text)
                    return json.loads(text)["result"]

                await invoke("open", error="invalid_request", workspace=str(work))
                await invoke("run", error="invalid_command")
                await invoke("open", error="select_one_workspace")
                roots.append(types.Root(uri=folder.as_uri()))
                roots.append(types.Root(uri=work.as_uri()))
                await invoke("open", error="select_one_workspace")
                roots.pop()
                await invoke("open", error="invalid_request", create=True)
                await invoke("open", error="creation_declined")
                self.assertFalse((folder / ".flowpilot").exists())
                self.assertEqual((await invoke("open"))["python_files"], 1)
                self.assertEqual((await invoke("open", target="Player.gd"))["file"]["name"], "Player.gd")
                self.assertEqual((await invoke("refresh"))["reparsed"], 0)
                self.assertEqual((await invoke("explain", target="demo.fee"))["steps"][0]["kind"], "Return")
                path = await invoke("trace", target="demo.checkout", destination="demo.fee")
                self.assertEqual([row["name"] for row in path["path"]], ["demo.checkout", "demo.fee"])
                self.assertEqual((await invoke("impact", target="demo.fee"))["callers"][0]["call_line"], 2)
                self.assertEqual((await invoke("debug"))["scripts"], ["demo.py"])
                self.assertEqual((await invoke("present"))["tours"], 0)
                self.assertIn("canvas", (await invoke("export"))["next"])
                self.assertEqual((await invoke("open", target="unknown"))["matches"], 0)
                self.assertEqual(len(approvals), 2)
                self.assertFalse((package / ".flowpilot").exists())
                self.assertFalse((work / ".flowpilot").exists())
                other = work / "Project B"
                other.mkdir()
                expected_folder = other
                roots[:] = [types.Root(uri=other.as_uri())]
                self.assertEqual((await invoke("open", target="demo.fee"))["matches"], 0)
                self.assertEqual(len(approvals), 3)
