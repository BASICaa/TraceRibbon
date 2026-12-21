"""Stage the shared runtime and its Codex distribution."""
import argparse
import base64
import json
from pathlib import Path
import re
import shutil

from .project import Project
from .store import MapError

BASE = Path(__file__).resolve().parents[1]
# Preserve the installed plugin identity so upgrades reuse the same registration.
NAME = "flowpilot-explorer"
VERSION = "0.8.0"
COMMAND_VERSION = "0.9.0"


def stage_runtime(dest, *, host_name, version, bridge):
    """Build from trusted adapter assets only. No workspace files or host manifest."""
    if not re.fullmatch(r"[A-Za-z0-9 .-]+", host_name) or not re.fullmatch(r"[0-9A-Za-z.+-]+", version):
        raise MapError("invalid_host")
    stage_core(dest)
    stage_canvas(dest, host_name, version, bridge)


def stage_core(dest):
    """Create a new host package with only the Python engine and parser dependencies."""
    dest.mkdir(mode=0o700)
    (dest / "flowpilot_core").mkdir()
    for name in ("__init__", "analysis", "project", "store", "layouts", "organization", "explorer", "sessions", "sync", "evidence", "walkthrough", "portable", "navigation", "semantic", "capabilities", "http_edges", "effects", "subsystems", "web", "godot", "dotnet", "vue", "resources", "function_view", "outline", "runs", "runtime", "godot_probe", "values", "trace_worker", "changes"):
        shutil.copyfile(BASE / "flowpilot_core" / (name + ".py"), dest / "flowpilot_core" / (name + ".py"))
    # Optional local wheels, with the same interpreter and architecture as the builder.
    parsers = BASE / ".venv/web"
    if parsers.is_dir():
        requirements = (BASE / "plugin/web-requirements.txt").read_text().splitlines()
        if (parsers / "tree_sitter_c_sharp").is_dir():
            requirements.extend((BASE / "plugin/dotnet-requirements.txt").read_text().splitlines())
        for requirement in requirements:
            module, parser_version = requirement.replace("-", "_").split("==")
            info = parsers / f"{module}-{parser_version}.dist-info"
            license_file = next(info.rglob("LICENSE"), None)
            if not license_file:
                raise MapError("missing_web_parser")
            target = dest / module
            target.mkdir()
            for pattern in ("__init__.py", "_binding*.pyd", "_binding*.so"):
                for file in (parsers / module).glob(pattern):
                    shutil.copyfile(file, target / file.name)
            shutil.copyfile(license_file, target / "LICENSE")
    shutil.copyfile(BASE / "flowpilot_core/reader.html", dest / "flowpilot_core/reader.html")


def render_canvas(host_name, version, bridge):
    assets = BASE / "explorer"
    html = (assets / "canvas.html").read_text(encoding="utf-8")
    for name in ("studio.css", "studio.js", "interface.css", "graph.css", "arrange.css", "arrange.js", "function.css", "walkthrough.css", "interface.js",
                 "graph.js", "path-groups.js", "views.js", "organize.js", "web.js", "function.js", "walkthrough.js", "navigation.js", "runs.js", "replay.js", "values.js", "changes.js", "share.js", "commands.js", "captions.js", "sync.js"):
        html = html.replace(f"/* {name} */", (assets / name).read_text(encoding="utf-8"))
    html = html.replace("/* host.js */", bridge)
    return html.replace("__HOST_NAME__", host_name).replace("__EXPLORER_VERSION__", version)


def stage_canvas(dest, host_name, version, bridge):
    assets = BASE / "explorer"
    html = render_canvas(host_name, version, bridge)
    (dest / "canvas.html").write_text(html, encoding="utf-8")
    # The detached editor runs as its own file, with no MCP bridge or root binding.
    editor = (assets / "detached.html").read_text(encoding="utf-8")
    template = base64.b64encode((dest / "flowpilot_core/reader.html").read_bytes()).decode("ascii")
    (dest / "detached.html").write_text(editor.replace("__READER__", template), encoding="utf-8")


def build(root, destination, *, marketplace=None, universal=False):
    if marketplace is not None and not re.fullmatch(r'[a-z][a-z0-9-]{0,62}', marketplace):
        raise MapError('invalid_marketplace')
    if universal and root is not None:
        raise MapError("unexpected_root")
    project = None if universal else Project(root)
    version = COMMAND_VERSION if universal else VERSION
    dest = Path(destination).resolve()
    if dest.exists() or (project and dest.is_relative_to(project.store.root)) or dest.is_relative_to(BASE):
        raise MapError("choose_new_folder_outside_project")
    if not dest.parent.is_dir():
        raise MapError("missing_destination_parent")
    binding = {"mode": "workspace"}
    if project:
        doc, _ = project.refresh()
        binding = dict(root=str(project.store.root), project_id=doc["project_id"])
    folder = dest
    if marketplace:
        folder.mkdir(mode=0o700)
        dest = folder / NAME
    assets = BASE / "explorer"
    stage_runtime(dest, host_name="Codex", version=version,
                  bridge=(assets / "codex-host.js").read_text(encoding="utf-8"))
    shutil.copyfile(assets / "server.py", dest / "server.py")
    skill = dest / "skills" / ("traceribbon" if universal else "explore")
    skill.mkdir(parents=True)
    shutil.copyfile(assets / ("COMMANDS.md" if universal else "SKILL.md"), skill / "SKILL.md")
    interface = dict(displayName="TraceRibbon Explorer", capabilities=["Read", "Write"],
                     category="Productivity", shortDescription="Explore code, check a fix and share a walkthrough.")
    plugin = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": NAME, "version": version,
        "description": "Explore local projects, replay approved Python scripts and share reviewed walkthroughs.",
        "extensions": {"com.openai": dict(requires_local_executor=True, interface=interface)},
    }
    schema = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
    config = {"$schema": schema, "mcpServers": {NAME: {
        "type": "stdio", "command": "python", "cwd": "${PLUGIN_ROOT}",
        "args": ["-I", "-B", "-u", "${PLUGIN_ROOT}/server.py"]}}}
    if universal:
        plugin["description"] = "Map Python, Godot, web and .NET projects in the current Codex workspace."
    for filename, value in [("plugin.json", plugin), ("mcp.json", config), ("binding.json", binding)]:
        (dest / filename).write_text(json.dumps(value, indent=2), encoding="utf-8")
    if marketplace:
        # Publish the discovery file last, after all plugin assets are present.
        catalog = folder / ".agents" / "plugins"
        catalog.mkdir(parents=True)
        manifest = dict(name=marketplace, interface=dict(displayName="TraceRibbon · " + marketplace), plugins=[
            dict(name=NAME, source=dict(source="local", path="./" + NAME), category="Productivity",
                 policy=dict(installation="AVAILABLE", authentication="ON_INSTALL"))])
        (catalog / "marketplace.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return folder


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root")
    cli.add_argument("destination")
    cli.add_argument("--marketplace", metavar="NAME",
                     help="Create a new local marketplace folder containing the plugin")
    opts = cli.parse_args()
    try:
        print(build(opts.root, opts.destination, marketplace=opts.marketplace))
    except (OSError, MapError) as error:
        cli.error(str(error))
