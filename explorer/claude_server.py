"""Claude Code terminal adapter. Only bounded static metadata leaves the service."""
import asyncio
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from urllib.request import url2pathname

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from flowpilot_core.sessions import COMMANDS, TARGET_LIMIT, WorkspaceSessions
from flowpilot_core import evidence
from flowpilot_core.store import MapError
from flowpilot_core.sync import TerminalSync

server = Server("traceribbon")
sessions = WorkspaceSessions(BASE)
lock = asyncio.Lock()
monitor = None
LIMIT = 8


@server.list_tools()
async def tools():
    text = {"type": "string", "maxLength": TARGET_LIMIT}
    return [types.Tool(name="workspace", description=(
        "Run one TraceRibbon command in the active Claude Code project. Returns limited static "
        "metadata only. No script execution, source edits, or file exports."),
        inputSchema={"type": "object", "additionalProperties": False, "required": ["command"],
                     "properties": {"command": {"type": "string", "enum": list(COMMANDS)},
                                    "target": text, "destination": text}}),
            types.Tool(name="graph_query", description=evidence.DESCRIPTION, inputSchema=evidence.SCHEMA)]


def location(item):
    return {k: item[k][:180] if isinstance(item[k], str) else item[k]
            for k in ("name", "path", "line", "end", "type") if k in item}


def report(call, summary, command, target, destination):
    if command == "refresh" or (command == "open" and not target):
        areas = call("browse", level="areas")
        return dict(project=summary["project"][:120], revision=summary["version"]["revision"],
                    python_files=summary["files"], definitions=summary["definitions"],
                    reparsed=summary["parsed"], godot_files=areas["godot"], web=areas["web"],
                    dotnet=areas["dotnet"], partial=areas["limited"])
    if command in ("present", "export"):
        routes = summary["routes"]
        return dict(tours=len(routes), stops=sum(r["count"] for r in routes),
                    review_needed=sum(r["reviews"] for r in routes),
                    next="Use the canvas to review stops and present or export. No file was written.")
    if command == "debug":
        entries = call("run", command="entries", query=target)
        return dict(matches=entries["total"], scripts=[i["path"][:180] for i in entries["items"][:LIMIT]],
                    next="Review and approve a trusted Python entry in the canvas. No script was run.")
    if command in ("open", "explain") and target.lower().endswith((".tscn", ".gd", ".tres", ".godot")):
        path = target.replace("\\", "/").removeprefix("res://").removeprefix("./")
        graph = call("web", layer="godot", key="godot-file:"+path)
        return dict(file=location(graph["focus"]), relationships=graph["total"],
                    neighbors=[location(i) for i in graph["items"] if not i.get("anchor")],
                    partial=bool(graph["partial"] or graph["invalid"] or graph["omitted"]))

    def resolve(query):
        rows = call("search", query=query)
        exact = [i for i in rows["items"] if i["name"] == query or
                 (i["kind"] == "module" and i["path"] == query)]
        if query and len(exact) == 1 and rows["total"] == len(rows["items"]):
            return exact[0], None
        return None, dict(matches=rows["total"], candidates=[location(i) for i in rows["items"][:LIMIT]],
                          next="Specify a unique qualified Python name or relative module path.")

    item, choices = resolve(target)
    if choices:
        return choices
    key = item["id"]
    result = dict(definition=location(item))
    if command == "trace":
        end, choices = resolve(destination)
        if choices:
            return dict(result, destination=choices)
        route = call("route", source=key, target=end["id"])
        return dict(result, paths=route["alternatives"], reason=route.get("reason"),
                    path=[location(i) for i in route["items"]] if route["alternatives"] else [])
    if command == "impact":
        impact = call("impact", symbol_id=key, depth=2)
        return dict(result, callers=[dict(location(i["caller"]), call_line=i["line"], depth=i["level"])
                                     for i in impact["paths"][:LIMIT]],
                    partial=impact["limited"] or len(impact["paths"]) > LIMIT)
    if command == "explain" and item["kind"] in ("function", "method"):
        outline = call("function", symbol_id=key)
        result["steps"] = [dict(kind=s["kind"], line=s["line"]) for s in outline["steps"][:16]]
        result["partial"] = outline["limited"] or len(outline["steps"]) > 16
    info = call("inspect", symbol_id=key)
    return dict(result, links=[dict(direction=i["direction"], status=i["status"], line=i["line"],
                                    path=i["path"][:180], peer=location(i["peer"]) if i["peer"] else None)
                               for i in info["links"][:LIMIT]],
                limited=info["limited"] or len(info["links"]) > LIMIT)


async def confirm(folder):
    ctx = server.request_context
    if not ctx.session.check_client_capability(types.ClientCapabilities(elicitation={})):
        raise MapError("confirmation_unavailable")
    answer = await ctx.session.elicit_form(
        f"Create a local TraceRibbon map in {folder}\\.flowpilot? This indexes Python and lists companion files.",
        {"type": "object", "properties": {"create": {"type": "boolean", "title": "Create map"}},
         "required": ["create"]}, related_request_id=ctx.request_id)
    return answer.action == "accept" and (answer.content or {}).get("create") is True


async def workspace():
    # Ask the host for the live workspace on every command. The package directory,
    # environment of the launching shell and model arguments are not authoritative.
    client = server.request_context.session
    if not client.check_client_capability(types.ClientCapabilities(roots={})):
        raise MapError("workspace_unavailable")
    roots = (await client.list_roots()).roots
    if len(roots) != 1:
        raise MapError("select_one_workspace")
    uri = urlsplit(str(roots[0].uri))
    if uri.scheme != "file" or uri.netloc or uri.query or uri.fragment:
        raise MapError("invalid_root")
    return url2pathname(uri.path)


async def synchronize():
    """Run only for the lifetime of this MCP process. Never send a tool response."""
    global monitor
    delay = 3
    while True:
        await asyncio.sleep(delay)
        delay = 3
        async with lock:
            if monitor is None:
                continue
            try:
                if await asyncio.to_thread(monitor.tick) == "pending":
                    delay = .8
            except (MapError, OSError, ValueError):
                monitor = None
                print("TraceRibbon sync paused. Run /traceribbon:refresh to retry.", file=sys.stderr)


async def invoke(arguments, root):
    global monitor
    opened = sessions.open(dict(arguments, workspace=root))
    token = opened["token"]
    try:
        if "confirm" in opened:
            if not await confirm(opened["confirm"]):
                raise MapError("creation_declined")
            summary = sessions.action(token, "initialize", {}, {})
        else:
            summary = opened["map"]

        def call(operation, **args):
            return sessions.action(token, operation, summary["version"], args)

        monitor = TerminalSync(sessions._workspace(root), summary["version"])
        data = report(call, summary, opened["command"], opened["target"], opened["destination"])
        return json.dumps(dict(command=opened["command"], evidence="static", result=data))
    finally:
        sessions.close(token)


@server.call_tool(validate_input=False)
async def dispatch(name, arguments):
    global monitor
    try:
        async with lock:
            if name == "workspace":
                if not isinstance(arguments, dict) or set(arguments) - {"command", "target", "destination"}:
                    raise MapError("invalid_request")
                if arguments.get("command") not in COMMANDS:
                    raise MapError("invalid_command")
            try:
                root = await workspace()
            except Exception:
                monitor = None
                raise
            if monitor and Path(root) != monitor.project.store.root:
                monitor = None
            if name == "graph_query":
                text = sessions.graph_query(arguments, host_root=root)
            elif name == "workspace":
                text = await invoke(arguments, root)
            else:
                raise MapError("invalid_request")
        return [types.TextContent(type="text", text=text)]
    except (MapError, ValueError, TypeError, KeyError, OSError) as exc:
        code = str(exc) if isinstance(exc, MapError) else "invalid_request"
        return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=code)])


async def main():
    async with stdio_server() as (reader, writer):
        worker = asyncio.create_task(synchronize())
        try:
            await server.run(reader, writer, server.create_initialization_options())
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            sessions.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
