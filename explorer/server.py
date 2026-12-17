"""Local MCP transport for one staged TraceRibbon Explorer package."""
import asyncio
import json
from pathlib import Path
import sys

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.stdio import stdio_server

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
from flowpilot_core.sessions import COMMANDS, TARGET_LIMIT, WorkspaceSessions
from flowpilot_core import evidence, organization
from flowpilot_core.store import MapError

binding = json.loads((BASE / "binding.json").read_text(encoding="utf-8"))
universal = binding == {"mode": "workspace"}
sessions = WorkspaceSessions(BASE, fixed=None if universal else binding)
server = Server("flowpilot-explorer")
URI = "ui://flowpilot-explorer/map.html"
MIME = "text/html;profile=mcp-app"
proposal_messages = {
    "propose_arrangement": "Layout staged. Choose Check layout in Arrange to review it. No changes applied.",
    "propose_node_descriptions": "Suggestions ready. Choose Check descriptions in the canvas.",
    "propose_function_summary": "Suggestion available. Choose Check explanation in the same Function Canvas.",
    "propose_walkthrough": "Draft staged. Choose Check draft in the same map to review it.",
}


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
                       command=dict(type='string', enum=list(COMMANDS)),
                       target=dict(type='string', maxLength=TARGET_LIMIT), destination=dict(type='string', maxLength=TARGET_LIMIT))
    fields = {"token": {"type": "string"}, "operation": {"type": "string"},
              "version": {"type": "object"}, "args": {"type": "object"}}
    number = {"type": "integer", "minimum": 1, "maximum": 8}
    stop = {"type": "object", "additionalProperties": False,
            "required": ["source", "title", "claim", "why"],
            "properties": {"source": number, "supports": {"type": "array", "items": number},
                           **{key: {"type": "string", "maxLength": limit}
                              for key, limit in [("title", 100), ("claim", 600), ("why", 240)]}}}
    return [
        types.Tool(name="graph_query", description=evidence.DESCRIPTION, inputSchema=evidence.SCHEMA),
        types.Tool(name="propose_arrangement",
                   description="Stage numbered lanes for an approved TraceRibbon layout ticket. Never applies edits.",
                   inputSchema=organization.SCHEMA),
        types.Tool(name="propose_node_descriptions",
                   description="Return one concise suggestion per node in an approved TraceRibbon preview, in order.",
                   inputSchema={"type": "object", "required": ["ticket", "descriptions"], "additionalProperties": False,
                                "properties": {"ticket": {"type": "string"}, "descriptions": {
                                    "type": "array", "minItems": 1, "maxItems": 24,
                                    "items": {"type": "string", "maxLength": 100}}}}),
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
        types.Tool(name="open_map", description="Open the active workspace in TraceRibbon for Python, Godot, web or .NET. For Godot, optionally target a relative scene or script path." if universal else "Open the bound project map.",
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
            data = sessions.open(arguments)
        elif name == "graph_query":
            return types.CallToolResult(content=[types.TextContent(type="text", text=sessions.graph_query(arguments))])
        elif name in proposal_messages:
            sessions.propose(name.removeprefix("propose_"), **arguments)
            return types.CallToolResult(content=[types.TextContent(type="text", text=proposal_messages[name])])
        elif name == "map_action" and set(arguments) == {"token", "operation", "version", "args"}:
            data = sessions.action(**arguments)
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
        try:
            await server.run(reader, writer, server.create_initialization_options())
        finally:
            sessions.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
