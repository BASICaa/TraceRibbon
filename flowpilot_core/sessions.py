"""Host-local workspace sessions. Only Project and Store own durable map data."""
from pathlib import Path
import secrets
from threading import Lock, Thread
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from .explorer import Explorer
from .project import Project, checked_scope, scope_catalog
from .store import MapError
from .sync import ChangeProbe

COMMANDS = ("open", "refresh", "explain", "trace", "debug", "impact", "present", "export")
TARGET_LIMIT = 160
SESSION_LIMIT = 16


def _start(project, progress=None, **options):
    project.store.check_root()
    doc, changes = project.refresh(progress=progress, **options)
    app = Explorer(project.store.root, doc["project_id"])
    app._bind(doc)
    return app, app.summary() | {"parsed": changes["parsed"]}


class Creation:
    """Only the worker touches the new explorer until publication."""

    def __init__(self, project, operation, version, args, options):
        self.project = project
        self.request = (operation, version.copy(), args.copy())
        self.options = options
        self.key = args.get("job") or secrets.token_hex(16)
        self.delivered = False
        self.verification = None
        self.lock = Lock()
        self.cancelled = False
        self.info = dict(job=self.key, phase="discovering", files=0, parsed=0, entries=0)
        self.result = None
        self.thread = Thread(target=self.run, name="TraceRibbon index")

    def discovery(self, entries):
        with self.lock:
            if self.cancelled:
                raise MapError("cancelled")
            self.info["entries"] = entries

    def __call__(self, phase, files, parsed):
        with self.lock:
            if self.cancelled:
                raise MapError("cancelled")
            self.info.update(phase=phase, files=files, parsed=parsed)

    def status(self, cancel=False):
        with self.lock:
            if cancel and self.info["phase"] not in ("saving", "ready", "failed", "cancelled"):
                self.cancelled = True
                self.info.update(phase="stopping")
            return self.info.copy()

    def verify(self):
        explorer, summary = self.result
        if explorer.version != summary["version"] or explorer.project.read() != explorer.doc:
            raise MapError("stale_snapshot")
        explorer.project._fresh(summary["version"]["snapshot_id"])
        if explorer.project.read() != explorer.doc:
            raise MapError("stale_snapshot")

    def run(self):
        try:
            self.result = _start(self.project, self, **self.options)
        except Exception as exc:
            code = str(exc) if isinstance(exc, MapError) else "index_failed"
            with self.lock:
                self.info.update(phase="cancelled" if code == "cancelled" else "failed", error=code)
        else:
            with self.lock:
                self.info.update(phase="ready")


class WorkspaceSessions:
    """One registry per trusted host. Adapters keep handles out of model context."""

    def __init__(self, package_root, *, fixed=None):
        self.package_root = Path(package_root).resolve()
        self.fixed = dict(fixed) if fixed is not None else None
        self._sessions = {}
        self._created = {}
        self._jobs = {}
        self._cancelled = {}
        self._checks = ThreadPoolExecutor(max_workers=2, thread_name_prefix="TraceRibbon verify")
        self._scopes = {}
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

    def _selection(self, token, version, names):
        selected = checked_scope(names)
        seen, allowed = self._scopes.get(token, (None, set()))
        if seen != version or not set(selected).issubset(allowed):
            raise MapError("invalid_scope")
        return list(selected)

    def _scope(self, token, app, operation, version, args):
        pending = isinstance(app, Project)
        project = app if pending else app.project
        if self.fixed is not None or version != ({} if pending else app.version):
            raise MapError("stale_snapshot")
        doc = project.read()
        if doc != (None if pending else app.doc):
            raise MapError("stale_snapshot")
        if operation == "scope_preview" and not args:
            catalog = scope_catalog(project, doc)
            self._scopes[token] = (version.copy(), {row["name"] for row in catalog["folders"]})
            return catalog
        if operation != "scope_apply" or pending or set(args) != {"excluded"}:
            raise MapError("invalid_scope")
        selected = self._selection(token, version, args["excluded"])
        if app.runs.process is not None or app.runs.pending is not None:
            raise MapError("busy")
        if selected == doc["index"].get("excluded", []):
            return app.summary() | {"parsed": 0}
        replacement, summary = _start(project, scope=selected, expected_project=app.expected,
                                      expected_revision=version["revision"])
        app.runs.close()
        self._sessions[token] = replacement
        self._probes.pop(token, None)
        self._scopes.pop(token, None)
        self._created.pop(token, None)
        self._jobs.pop(token, None)
        return summary

    def _index_job(self, token, app, operation, version, args):
        job = self._jobs.get(token)
        key = args.get("job")
        if "job" in args and (not isinstance(key, str) or len(key) != 32
                              or any(c not in "0123456789abcdef" for c in key)):
            raise MapError("invalid_request")
        # A cancellation may reach the host before the start request.
        if key and key in self._cancelled.get(token, ()):
            return dict(job=key, phase="cancelled", error="cancelled")
        if operation in ("creation_status", "cancel_creation"):
            if not job or key != job.key:
                if operation == "cancel_creation" and args.get("early") is True and key:
                    cancelled = self._cancelled.setdefault(token, set())
                    if len(cancelled) >= 128:
                        raise MapError("reopen_workspace")
                    cancelled.add(key)
                    return dict(job=key, phase="cancelled", error="cancelled")
                raise MapError("invalid_request")
            if version != job.request[1]:
                raise MapError("invalid_request")
            state = job.status(operation == "cancel_creation")
            if state["phase"] == "ready":
                explorer, summary = job.result
                if args.get("poll") is True:
                    # Check even redelivered results, without holding the host
                    # request open for a complete source scan.
                    if job.verification is None:
                        job.verification = self._checks.submit(job.verify)
                    try:
                        job.verification.result(timeout=0.05)
                    except FutureTimeout:
                        return state | {"phase": "verifying"}
                    job.verification = None
                else:
                    job.verify()
                if not job.delivered:
                    if job.request[0] == "refresh":
                        app._bind(explorer.doc)
                        app.launch = explorer.launch
                        # The active session owns the failing-run baseline.
                        # The worker only owns the refreshed source index.
                        summary = app.summary() | {"parsed": summary["parsed"]}
                        job.result = app, summary
                    else:
                        if isinstance(app, Explorer):
                            app.runs.close()
                        self._sessions[token] = explorer
                    self._scopes.pop(token, None)
                    self._probes.pop(token, None)
                    if job.request[0] == "initialize":
                        self._created[token] = (summary["version"].copy(), summary["parsed"])
                    else:
                        self._created.pop(token, None)
                    job.delivered = True
                state["map"] = summary
            return state

        if job and (key == job.key or (not key and job.status()["phase"] not in ("failed", "cancelled"))):
            if job.request != (operation, version, args):
                raise MapError("invalid_request")
            return dict(job=job.key)
        if args.get("background") is not True or set(args) - {"background", "job", "excluded"}:
            raise MapError("invalid_request")
        if isinstance(app, Project):
            if operation != "initialize" or version:
                raise MapError("invalid_request")
            project = app
            options = dict(create_only=True)
        else:
            if not key or operation not in ("scope_apply", "refresh") or version != app.version:
                raise MapError("stale_snapshot")
            project = Project(app.project.store.root)
            options = dict(expected_project=app.expected)
            if operation == "scope_apply":
                if self.fixed is not None or "excluded" not in args:
                    raise MapError("invalid_scope")
                if app.runs.process is not None or app.runs.pending is not None:
                    raise MapError("busy")
                options["expected_revision"] = version["revision"]
        if "excluded" in args:
            if operation == "refresh":
                raise MapError("invalid_scope")
            options["scope"] = self._selection(token, version, args["excluded"])
        if any(j.project.store.root == project.store.root and j.thread.is_alive()
               for j in self._jobs.values()):
            raise MapError("busy")
        job = self._jobs[token] = Creation(project, operation, version, args, options)
        job.thread.start()
        return dict(job=job.key)

    def action(self, token, operation, version, args):
        if (not isinstance(token, str) or not isinstance(operation, str)
                or not isinstance(version, dict) or not isinstance(args, dict)):
            raise MapError("invalid_request")
        app = self._sessions.get(token)
        if app is None:
            raise MapError("invalid_request")
        if (operation in ("creation_status", "cancel_creation") or
                operation in ("initialize", "scope_apply", "refresh") and "background" in args):
            return self._index_job(token, app, operation, version, args)
        if operation in ("scope_preview", "scope_apply"):
            return self._scope(token, app, operation, version, args)
        if isinstance(app, Project):
            if any(j.project.store.root == app.store.root and j.thread.is_alive()
                   for j in self._jobs.values()):
                raise MapError("busy")
            if operation != "initialize" or args or version or app.read() is not None:
                raise MapError("reopen_workspace")
            self._sessions[token], summary = _start(app, create_only=True)
            self._created[token] = (summary["version"].copy(), summary["parsed"])
            return summary
        if operation == "initialize" and not args and not version and token in self._created:
            # The host can lose a reply after creation has already committed.
            # Only replay the original revision for the token that created it.
            created, parsed = self._created[token]
            if app.version != created or app.project.read() != app.doc:
                raise MapError("stale_snapshot")
            app.project._fresh(created["snapshot_id"])
            return app.summary() | {"parsed": parsed}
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
        self._cancelled.pop(token, None)
        self._scopes.pop(token, None)
        job = self._jobs.pop(token, None)
        if job:
            job.status(cancel=True)
            job.thread.join()
            if job.result and job.result[0] is not self._sessions.get(token):
                job.result[0].runs.close()
        self._created.pop(token, None)
        self._probes.pop(token, None)
        app = self._sessions.pop(token, None)
        if isinstance(app, Explorer):
            app.runs.close()

    def shutdown(self):
        for token in list(self._sessions):
            self.close(token)
        self._checks.shutdown(wait=True, cancel_futures=True)
