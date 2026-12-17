"""Host-local workspace sessions. Only Project and Store own durable map data."""
from pathlib import Path
import secrets

from .explorer import Explorer
from .project import Project
from .store import MapError
from .sync import ChangeProbe

COMMANDS = ("open", "refresh", "explain", "trace", "debug", "impact", "present", "export")
TARGET_LIMIT = 160
SESSION_LIMIT = 16


def _start(project):
    project.store.check_root()
    doc, changes = project.refresh()
    app = Explorer(project.store.root, doc["project_id"])
    app._bind(doc)
    return app, app.summary() | {"parsed": changes["parsed"]}


class WorkspaceSessions:
    """One registry per trusted host. Adapters keep handles out of model context."""

    def __init__(self, package_root, *, fixed=None):
        self.package_root = Path(package_root).resolve()
        self.fixed = dict(fixed) if fixed is not None else None
        self._sessions = {}
        self._probes = {}

    def _workspace(self, root):
        if not isinstance(root, str) or not root or root.startswith(("\\\\", "//")):
            raise MapError("invalid_root")
        path = Path(root)
        if (not path.is_absolute() or ".." in path.parts or path == path.parent
                or path == Path.home() or path.is_relative_to(self.package_root)
                or any(p.casefold() == ".flowpilot" for p in path.parts)):
            raise MapError("invalid_root")
        return Project(path)

    def open(self, arguments):
        if not isinstance(arguments, dict):
            raise MapError("invalid_request")
        if self.fixed is not None:
            if arguments:
                raise MapError("invalid_request")
            if not self._sessions:
                self._sessions[secrets.token_hex(32)] = Explorer(**self.fixed)
            token = next(iter(self._sessions))
            return dict(token=token, map=self._sessions[token].refresh())

        if set(arguments) - {"workspace", "command", "target", "destination"}:
            raise MapError("invalid_request")
        command = arguments.get("command", "open")
        target = arguments.get("target", "")
        destination = arguments.get("destination", "")
        if (command not in COMMANDS or any(not isinstance(v, str) or len(v) > TARGET_LIMIT
                                           for v in (target, destination))
                or (destination and (command != "trace" or not target.strip()))
                or (target and command in ("refresh", "export"))):
            raise MapError("invalid_command")
        project = self._workspace(arguments.get("workspace"))
        token = secrets.token_hex(32)
        result = dict(token=token, command=command, target=target.strip(), destination=destination.strip())
        if project.read() is None:
            session = project
            result["confirm"] = str(project.store.root)
        else:
            session, result["map"] = _start(project)
        if len(self._sessions) >= SESSION_LIMIT:
            self.close(next(iter(self._sessions)))
        self._sessions[token] = session
        return result

    def graph_query(self, arguments, *, host_root=None):
        """Only an opened canvas or a host-supplied MCP root can select a map."""
        from .evidence import query

        if host_root is not None:
            project = self._workspace(host_root)
            doc = project.read()
            if not doc:
                raise MapError("open_map_first")
            app = Explorer(project.store.root, doc["project_id"])
            app._bind(doc)
        else:
            app = next(reversed(self._sessions.values()), None)
            if not isinstance(app, Explorer):
                raise MapError("open_map_first")
            if any(isinstance(other, Explorer) and other.expected != app.expected
                   for other in self._sessions.values()):
                raise MapError("select_one_workspace")
        return query(app, arguments)

    def action(self, token, operation, version, args):
        if (not isinstance(token, str) or not isinstance(operation, str)
                or not isinstance(version, dict) or not isinstance(args, dict)):
            raise MapError("invalid_request")
        app = self._sessions.get(token)
        if app is None:
            raise MapError("invalid_request")
        if isinstance(app, Project):
            if operation != "initialize" or args or version or app.read() is not None:
                raise MapError("reopen_workspace")
            self._sessions[token], summary = _start(app)
            return summary
        if operation == "refresh" and not args:
            if version.get("project_id") != app.expected:
                raise MapError("wrong_project")
            result = app.refresh()
            self._probes.pop(token, None)
            return result
        if operation == "sync":
            if version != app.version or set(args) - {"layer"}:
                raise MapError("invalid_request")
            probe = self._probes.setdefault(token, ChangeProbe())
            return dict(state=probe.poll(app.project, version, app=app, **args))
        return app.action(operation, version, args)

    def propose(self, kind, ticket, **payload):
        """Route only to a matching local ticket. Explorer validates consent and freshness."""
        for app in self._sessions.values():
            if not isinstance(app, Explorer):
                continue
            routes = {
                "arrangement": (app.arrangement_ticket, app.propose_arrangement),
                "node_descriptions": (app.node_ticket, app.propose_node_descriptions),
                "function_summary": (app.function_ticket, app.propose_function_summary),
                "walkthrough": (app.pending, app.propose),
            }
            pending, accept = routes.get(kind, (None, None))
            if pending and pending["ticket"] == ticket:
                return accept(ticket=ticket, **payload)
        raise MapError("expired_request")

    def close(self, token):
        self._probes.pop(token, None)
        app = self._sessions.pop(token, None)
        if isinstance(app, Explorer):
            app.runs.close()

    def shutdown(self):
        for token in list(self._sessions):
            self.close(token)
