"""Local MCP transport for one staged TraceRibbon Explorer package."""
import asyncio
import json
from pathlib import Path
import secrets
import sys

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.stdio import stdio_server

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from flowpilot_core.explorer import Explorer
from flowpilot_core.store import MapError
from flowpilot_core.project import Project

binding = json.loads((BASE / "binding.json").read_text(encoding="utf-8"))
universal = binding == {"mode": "workspace"}
fixed = None if universal else Explorer(**binding)
server = Server("flowpilot-explorer")
URI = "ui://flowpilot-explorer/map.html"
MIME = "text/html;profile=mcp-app"
commands = ('open', 'refresh', 'explain', 'trace', 'debug', 'impact', 'present', 'export')
sessions = {}


def start(project):
    project.store.check_root()
    doc, changes = project.refresh()
    app = Explorer(project.store.root, doc['project_id'])
    app._bind(doc)
    return app, app.summary() | {'parsed': changes['parsed']}


def open_canvas(arguments):
    if not universal:
        if arguments:
            raise MapError('invalid_request')
        if not sessions:
            sessions[secrets.token_hex(32)] = fixed
        return dict(token=next(iter(sessions)), map=fixed.refresh())

    if set(arguments) - {'workspace', 'command', 'target', 'destination'}:
        raise MapError('invalid_request')
    command = arguments.get('command', 'open')
    target = arguments.get('target', '')
    destination = arguments.get('destination', '')
    if (command not in commands or any(not isinstance(v, str) or len(v) > 160 for v in (target, destination))
            or (destination and (command != 'trace' or not target.strip()))
            or (target and command in ('refresh', 'export'))):
        raise MapError('invalid_command')
    root = arguments.get('workspace')
    if not isinstance(root, str) or not root or root.startswith(('\\\\', '//')):
        raise MapError('invalid_root')
    path = Path(root)
    if (not path.is_absolute() or '..' in path.parts or path == path.parent
            or path == Path.home() or path.is_relative_to(BASE) or '.flowpilot' in path.parts):
        raise MapError('invalid_root')
    project = Project(path)
    token = secrets.token_hex(32)
    result = dict(token=token, command=command, target=target.strip(), destination=destination.strip())
    if project.read() is None:
        session = project
        result['confirm'] = str(project.store.root)
    else:
        session, result['map'] = start(project)
    if len(sessions) >= 16:
        oldest = next(iter(sessions))
        prior = sessions.pop(oldest)
        if isinstance(prior, Explorer):
            prior.runs.close()
    sessions[token] = session
    return result


def interact(token, operation, version, args):
    app = sessions.get(token)
    if not app or not isinstance(version, dict) or not isinstance(args, dict):
        raise MapError('invalid_request')
    if isinstance(app, Project):
        if operation != 'initialize' or args or version or app.read() is not None:
            raise MapError('reopen_workspace')
        sessions[token], summary = start(app)
        return summary
    if operation == 'refresh' and not args:
        if version.get('project_id') != app.expected:
            raise MapError('wrong_project')
        return app.refresh()
    return app.action(operation, version, args)


@server.list_resources()
async def resources():
    return [types.Resource(uri=URI, name="TraceRibbon Explorer", mimeType=MIME)]


@server.list_resource_templates()
async def templates():
    # The canvas is a single static resource with no templated URLs.
    return []


@server.read_resource()
async def resource(uri):
    if str(uri) != URI:
        raise ValueError("unknown_resource")
    return [ReadResourceContents(content=(BASE / "canvas.html").read_text(encoding="utf-8"),
                                 mime_type=MIME)]


@server.list_tools()
async def tools():
    options = {}
    if universal:
        options = dict(workspace=dict(type='string', description="Absolute active Codex workspace folder"),
                       command=dict(type='string', enum=list(commands)),
                       target=dict(type='string', maxLength=160), destination=dict(type='string', maxLength=160))
    fields = {"token": {"type": "string"}, "operation": {"type": "string"},
              "version": {"type": "object"}, "args": {"type": "object"}}
    number = {"type": "integer", "minimum": 1, "maximum": 8}
    stop = {"type": "object", "additionalProperties": False,
            "required": ["source", "title", "claim", "why"],
            "properties": {"source": number, "supports": {"type": "array", "items": number},
                           **{key: {"type": "string", "maxLength": limit}
                              for key, limit in [("title", 100), ("claim", 600), ("why", 240)]}}}
    return [
        types.Tool(name="propose_function_summary",
                   description="Return a short unverified explanation for an explicitly reviewed "
                               "Function Canvas ticket. Cite visible lines. No files are changed.",
                   inputSchema={"type": "object", "required": ["ticket", "text", "lines"],
                                "additionalProperties": False,
                                "properties": {"ticket": {"type": "string"},
                                               "text": {"type": "string", "maxLength": 600},
                                               "lines": {"type": "array", "minItems": 1, "maxItems": 8,
                                                         "items": {"type": "integer", "minimum": 1}}}}),
        types.Tool(name="propose_walkthrough",
                   description="Stage a static draft only for a user-approved TraceRibbon ticket. "
                               "Use evidence numbers from the message. Never save or execute code.",
                   inputSchema={"type": "object", "required": ["ticket", "stops"],
                                "additionalProperties": False,
                                "properties": {"ticket": {"type": "string"},
                                               "stops": {"type": "array", "items": stop,
                                                         "minItems": 1, "maxItems": 8}}}),
        types.Tool(name="open_map", description="Open a TraceRibbon canvas for the active Python workspace." if universal else "Open the bound Python map.",
                   inputSchema={"type": "object", "properties": options, "required": ["workspace"] if universal else [], "additionalProperties": False},
                   _meta={"ui": {"resourceUri": URI}}),
        types.Tool(name="map_action", description="Private explorer interactions.",
                   inputSchema={"type": "object", "properties": fields, "required": list(fields),
                                "additionalProperties": False},
                   _meta={"ui": {"visibility": ["app"]}}),
    ]


@server.call_tool(validate_input=False)
async def dispatch(name, arguments):
    try:
        if name == "open_map":
            data = open_canvas(arguments)
        elif name == "propose_function_summary":
            explorer = next((app for app in sessions.values() if isinstance(app, Explorer)
                             and app.function_ticket and app.function_ticket["ticket"] == arguments.get("ticket")), None)
            if explorer is None:
                raise MapError("expired_request")
            explorer.propose_function_summary(**arguments)
            return types.CallToolResult(content=[types.TextContent(
                type="text", text="Suggestion available. Choose Check explanation in the same Function Canvas.")])
        elif name == "propose_walkthrough":
            explorer = next((app for app in sessions.values() if isinstance(app, Explorer)
                             and app.pending and app.pending['ticket'] == arguments.get('ticket')), None)
            if explorer is None:
                raise MapError('expired_request')
            explorer.propose(**arguments)
            return types.CallToolResult(content=[types.TextContent(
                type="text", text="Draft staged. Choose Check draft in the same map to review it.")])
        elif name == "map_action" and set(arguments) == {"token", "operation", "version", "args"}:
            data = interact(**arguments)
        else:
            raise MapError("invalid_request")
        # Only the component receives private data. Never echo source into the tool transcript.
        return types.CallToolResult(content=[types.TextContent(type="text", text="TraceRibbon ready.")],
                                    _meta={"explorer": data})
    except (MapError, TypeError, KeyError, ValueError, OSError) as exc:
        code = str(exc) if isinstance(exc, MapError) else "invalid_request"
        return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=code)])


async def main():
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
