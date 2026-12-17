"""Session-local change detection. File metadata is a hint, never a source version."""
from time import monotonic

from .project import _sources
from .store import MapError, digest, encode
from .web import snapshot, _godot_source, is_dotnet, supported

QUIET_SECONDS = 0.65
AUDIT_SECONDS = 45
LAYERS = {"godot": _godot_source, "web": supported, "dotnet": is_dotnet}


class ChangeProbe:
    def __init__(self):
        self.candidate = None
        self.checked = None
        self.since = self.audited = 0

    def poll(self, project, version, *, app=None, layer=None):
        """Wait for two matching samples, then check content and durable ownership."""
        inventory = None
        if layer == "areas":
            inventory = getattr(app, "area_inventory", None)
            if not inventory:
                raise MapError("invalid_scope")
            layer = None
        if layer is not None and (not isinstance(layer, str) or layer not in LAYERS
                                  or getattr(app, "_" + layer, None) is None):
            raise MapError("invalid_scope")
        store = project.store
        entries = []
        _sources(store, None, stamps=entries)
        try:
            saved = store.primary.lstat()
        except OSError as exc:
            raise MapError("missing_map") from exc
        graph = getattr(app, "_" + layer) if layer else None
        marker = digest(encode([entries, saved.st_mtime_ns, saved.st_size, saved.st_ino,
                                inventory, layer, graph.version if graph else None]))
        now = monotonic()
        if marker != self.candidate:
            self.candidate, self.since = marker, now
            return "pending"
        if now - self.since < QUIET_SECONDS:
            return "pending"
        if marker == self.checked and now - self.audited < AUDIT_SECONDS:
            return "current"

        doc = project.read()
        if not doc or doc["project_id"] != version["project_id"]:
            raise MapError("wrong_project")
        if doc["revision"] != version["revision"]:
            return "changed"
        resources = {} if inventory else None
        if _sources(store, None, resources)[0] != version["snapshot_id"]:
            return "changed"
        if inventory and digest(encode(resources)) != inventory:
            return "changed"
        if graph and snapshot(app, LAYERS[layer])[0] != graph.version:
            return "changed"
        self.checked, self.audited = marker, now
        return "current"


class TerminalSync:
    """Track only the last host-confirmed map while a terminal session lives."""
    def __init__(self, project, version):
        self.project = project
        self.version = version
        self.probe = ChangeProbe()

    def tick(self):
        state = self.probe.poll(self.project, self.version)
        if state == "changed":
            doc, _ = self.project.refresh(expected_project=self.version["project_id"])
            self.version = dict(project_id=doc["project_id"], revision=doc["revision"],
                                snapshot_id=doc["index"]["snapshot_id"])
        return state
