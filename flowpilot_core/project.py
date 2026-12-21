"""Incremental, read-only source analysis and revision-bound authored references."""
from __future__ import annotations

import os
import stat
import uuid
from collections import Counter
from pathlib import Path

from . import analysis
from .store import MapError, Store, digest, encode, indexing_lock, linked, read_bytes

EXCLUDED = {".git", ".hg", ".svn", ".flowpilot", ".flowpilot_vault", ".flow",
            ".venv", "venv", ".tox", ".nox", "__pycache__", "node_modules",
            "build", "dist", "site-packages", ".mypy_cache", ".pytest_cache",
            ".cache", ".godot", ".import", ".next", ".nuxt", ".turbo", ".parcel-cache", ".vite", ".gradle",
            ".agents", ".codex", ".env", "vendor", "coverage", "playwright-report", "test-results"}
FILE_LIMIT = 2 * 1024 * 1024
TOTAL_LIMIT = 64 * 1024 * 1024


# Project only receives names. An explicit Web, Godot or .NET request can index supported files in memory.
RESOURCE_TYPES = {
    ".woff": "Font", ".woff2": "Font", ".ttf": "Font", ".otf": "Font",
    ".js": "JavaScript", ".jsx": "JSX", ".ts": "TypeScript", ".tsx": "TSX",
    ".html": "HTML", ".css": "CSS", ".vue": "Vue", ".svg": "SVG", ".png": "Image",
    ".jpg": "Image", ".jpeg": "Image", ".webp": "Image", ".cs": "C#",
    ".gd": "GDScript", ".tscn": "Godot scene", ".tres": "Godot resource",
    ".csproj": "Class library or project", ".sln": "Solution",
}
RESOURCE_LIMIT = 4096
COMPANION_SUFFIXES = (*RESOURCE_TYPES, ".gd.uid")
COMPANION_NAMES = {"project.godot", "package.json", "pyproject.toml", "tsconfig.json"}


def _resource_type(name, path):
    parts = name.casefold().split("/")
    if any(p.startswith((".", "secrets.", "credentials.")) or p in
           {"vendor", "obj", "bin", "coverage", "generated", "env", "out", "target", "bundles", "gen"}
           for p in parts):
        return None
    if ".generated." in parts[-1] or parts[-1].endswith((".min.css", ".min.js", ".d.ts", ".g.cs", ".g.i.cs", ".designer.cs")):
        return None
    if parts[-1] == "project.godot":
        return "Godot project"
    if parts[-1] in {"package.json", "pyproject.toml"}:
        return "Package manifest"
    return RESOURCE_TYPES.get(path.suffix.casefold())


def checked_scope(names):
    if (not isinstance(names, list) or len(names) > 512 or
            any(not isinstance(n, str) or not n or n in (".", "..") or len(n) > 255
                or any(c in n for c in "/\\:\0") or n.casefold() in EXCLUDED for n in names)
            or names != sorted(set(names))):
        raise MapError("invalid_scope")
    return tuple(names)


def _folder_names(root, excluded):
    # Resolve the current spelling through the filesystem. Case-sensitive
    # Windows directories can contain both Foo and foo.
    if os.name != "nt" or not excluded:
        return set(excluded)
    names = set()
    for name in excluded:
        path = root / name
        try:
            if not linked(path.lstat()):
                actual = path.resolve(strict=True)
                if actual.parent == root and actual.name.casefold() == name.casefold():
                    name = actual.name
        except FileNotFoundError:
            pass
        names.add(name)
    return names


def scope_catalog(project, doc):
    """Count names only. Never open an excluded file or resolve a user-supplied path."""
    root = project.store.root
    project.store.check_root()
    folders = {}
    excluded = checked_scope(doc["index"].get("excluded", [])) if doc else ()

    def visit(path, row):
        if linked(path.lstat()) or path.resolve(strict=True) != path:
            raise MapError("source_changed")
        with os.scandir(path) as entries:
            for entry in entries:
                if entry.name.casefold() in EXCLUDED or entry.is_symlink():
                    continue
                if os.name == "nt" and linked(entry.stat(follow_symlinks=False)):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    child = row
                    if row is None:
                        if len(folders) >= 512:
                            raise MapError("scope_limit")
                        child = folders[entry.name] = dict(files=0, python=0, resources=0, anchors=0)
                    try:
                        visit(Path(entry.path), child)
                    except PermissionError:
                        child["unreadable"] = True
                elif row is not None and entry.is_file(follow_symlinks=False):
                    row["files"] += 1
                    if entry.name.endswith(".py"):
                        row["python"] += 1
                    elif entry.name.casefold().endswith(COMPANION_SUFFIXES) or entry.name in COMPANION_NAMES:
                        file = Path(entry.path)
                        if _resource_type(file.relative_to(root).as_posix(), file):
                            row["resources"] += 1

    try:
        visit(root, None)
    except (OSError, RecursionError) as exc:
        raise MapError("incomplete_scan") from exc
    project.store.check_root()
    excluded = sorted(_folder_names(root, excluded))
    for name in excluded:
        folders.setdefault(name, dict(files=0, python=0, resources=0, anchors=0, missing=True))
    if doc:
        symbols = _symbols(doc["index"])
        for item in doc["work"].values():
            references = item["stops"] if item["type"] == "walkthrough" else (item,)
            for ref in references:
                for key in ref["anchors"]:
                    path = symbols.get(key, {}).get("path", "")
                    if "/" in path and path.split("/")[0] in folders:
                        folders[path.split("/")[0]]["anchors"] += 1
    return dict(folders=[dict(name=k, **folders[k]) for k in sorted(folders)], excluded=list(excluded))


def _sources(store, consume, resources=None, *, web=None, stamps=None, scope=None, discovery=None):
    """Do not convert failed directory reads into a list of removed files."""
    store.check_root()
    hashes, skipped = {}, {}
    total = 0
    companions = web is not None or resources is not None or stamps is not None
    excluded = store.scope if scope is None else scope
    omitted = _folder_names(store.root, excluded)
    examined = 0

    def candidate(entry):
        nonlocal examined
        if discovery:
            examined += 1
            if examined % 1024 == 0:
                discovery(examined)
        key = entry.name.casefold()
        if key in EXCLUDED:
            return False
        if entry.name.endswith(".py") or (companions and (
                key in COMPANION_NAMES or key.endswith(COMPANION_SUFFIXES))):
            return True
        # Keep directories and link diagnostics even under data-heavy trees.
        # Windows caches reparse attributes on DirEntry, but not hard-link counts.
        if entry.is_dir(follow_symlinks=False) or entry.is_symlink():
            return True
        return os.name == "nt" and linked(entry.stat(follow_symlinks=False))

    def visit(directory):
        nonlocal total
        if linked(directory.lstat()) or directory.resolve(strict=True) != directory:
            raise MapError("source_changed")
        with os.scandir(directory) as entries:
            for entry in sorted(filter(candidate, entries), key=lambda e: e.name):
                if directory == store.root and entry.name in omitted and entry.is_dir(follow_symlinks=False):
                    continue
                path = Path(entry.path)
                name = path.relative_to(store.root).as_posix()
                # DirEntry.stat reports zero links on Windows. Use lstat for file identity.
                info = path.lstat()
                if linked(info):
                    skipped[name] = "link"
                elif stat.S_ISDIR(info.st_mode):
                    visit(path)
                elif stamps is not None:
                    if path.suffix == ".py" or _resource_type(name, path) or name.endswith(".gd.uid"):
                        stamps.append((name, info.st_size, info.st_mtime_ns, info.st_ino, info.st_nlink))
                elif path.suffix == ".py":
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        skipped[name] = "not a private regular file"
                        continue
                    if info.st_size > FILE_LIMIT:
                        skipped[name] = "file too large"
                        continue
                    if path.resolve(strict=True) != path:
                        raise MapError("source_changed")
                    raw = read_bytes(path, FILE_LIMIT)
                    total += len(raw)
                    if total > TOTAL_LIMIT:
                        raise MapError("source_limit")
                    hashes[name] = digest(raw)
                    if consume:
                        consume(name, raw, hashes[name])
                elif ((web is not None or resources is not None and len(resources) <= RESOURCE_LIMIT)
                      and stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                    kind = _resource_type(name, path)
                    if kind and resources is not None:
                        resources[name] = kind
                    if web is not None:
                        uid = name.endswith(".gd.uid") and _resource_type(name[:-4], path.with_suffix(""))
                        if kind or uid or name == "tsconfig.json":
                            web(name, path, info)

    try:
        visit(store.root)
    except (OSError, RuntimeError) as exc:
        raise MapError("incomplete_scan") from exc
    store.check_root()
    if discovery:
        discovery(examined)
    identity = [analysis.ANALYZER, hashes, skipped]
    if excluded:
        identity.append(excluded)
    return digest(encode(identity)), skipped


def _symbols(index):
    return {s["id"]: dict(s, path=path) for path, file in index["files"].items()
            for s in file["symbols"]}


def _evidence(index, symbols, anchors):
    # A moved source line is not a changed claim. Track the definitions and
    # actual target set separately from physical line and column numbers.
    support = {k: symbols[k]["hash"] for k in anchors}
    calls = []
    for site in index["calls"]:
        if site["source"] in support:
            candidates = [(k, symbols[k]["hash"]) for k in site["candidates"]]
            calls.append([site["source"], site["expression"], site["status"], candidates])
    return digest(encode([support, calls]))


def _reconcile(index, work, displaced=()):
    symbols = _symbols(index)
    names = Counter((s["path"], s["name"]) for s in symbols.values())
    result = {}
    for key, saved in work.items():
        if saved["type"] == "walkthrough":
            nested = _reconcile(index, {stop["id"]: stop for stop in saved["stops"]}, displaced)
            result[key] = dict(saved, stops=list(nested.values()))
            continue
        anchors = saved["anchors"]
        current = dict(saved)
        current.pop("suggestions", None)
        if any(k not in symbols for k in anchors):
            current["status"] = "missing"
            if anchors[0] not in symbols:
                current["suggestions"] = [
                    s["id"] for s in symbols.values() if s["kind"] == saved["kind_at_save"]
                    and (s["hash"] == saved["hash_at_save"] or
                         s["name"].split(".")[-1] == saved["name"].split(".")[-1])
                ]
        elif any(names[symbols[k]["path"], symbols[k]["name"]] > 1 for k in anchors):
            current["status"] = "ambiguous"
        elif saved["status"] != "current" or any(k in displaced for k in anchors) or (
                saved["type"] in ("stop", "explanation")
                and _evidence(index, symbols, anchors) != saved["evidence"]):
            current["status"] = "needs_review"
        result[key] = current
    return result


class Project:
    def __init__(self, root):
        self.store = Store(root)

    def read(self, *, recovery=False):
        """Read a saved snapshot, without claiming it still matches source."""
        doc = self.store.read(recovery=recovery)
        if doc and not recovery:
            self.store.scope = checked_scope(doc["index"].get("excluded", []))
        return doc

    def _fresh(self, expected, *, resources=None):
        if _sources(self.store, None, resources)[0] != expected:
            raise MapError("source_changed")

    def refresh(self, **options):
        with indexing_lock(self.store):
            return self._refresh(**options)

    def _refresh(self, *, expected_project=None, progress=None, scope=None, expected_revision=None,
                create_only=False):
        previous = self.read()
        if create_only and previous is not None:
            raise MapError("reopen_workspace")
        if expected_revision is not None and (not previous or previous["revision"] != expected_revision):
            raise MapError("stale_snapshot")
        excluded = self.store.scope if scope is None else checked_scope(scope)
        if expected_project is not None and (not previous or previous["project_id"] != expected_project):
            raise MapError("wrong_project")
        prior = previous["index"] if previous else {}
        cache = prior.get("files", {})
        same_version = prior.get("analyzer") == analysis.ANALYZER
        files, parsed = {}, []

        def collect(path, raw, fingerprint):
            if progress:
                progress("indexing", len(files), len(parsed))
            if same_version and cache.get(path, {}).get("hash") == fingerprint:
                files[path] = cache[path]
            else:
                files[path] = analysis.parse_file(path, raw)
                parsed.append(path)

        snapshot, skipped = _sources(self.store, collect, scope=excluded,
                                     discovery=progress.discovery if progress else None)
        if progress:
            progress("resolving", len(files), len(parsed))
        removed = sorted(cache.keys() - files.keys())
        if any(path == name or path.startswith(name + "/")
               for path in removed for name in skipped):
            raise MapError("incomplete_scan")
        if snapshot == prior.get("snapshot_id"):
            self._fresh(snapshot)
            if self.read() != previous:
                raise MapError("revision_conflict")
            return previous, dict(state="unchanged", parsed=0, reused=len(files),
                                  changed=[], removed=[], revisited=0)

        if same_version and not any(cache.get(p, {}).get("patches") or
                                    any(s.get("bases") for s in cache.get(p, {}).get("symbols", []))
                                    for p in parsed + removed):
            calls, revisited = analysis.rebind(files, prior["calls"], parsed + removed)
        else:
            calls = analysis.resolve(files)
            revisited = len(calls)
        index = dict(snapshot_id=snapshot, analyzer=analysis.ANALYZER, files=files,
                     calls=calls, skipped=skipped)
        if excluded:
            index["excluded"] = list(excluded)
        # Remember the last unique owner across duplicate -> split edits.
        guards = dict(prior.get("layout_guards", {}))
        # A rename and a replacement can arrive in one editor save. Compare
        # only new or changed declarations, so an unchanged twin is harmless.
        moved = set()
        introduced = set()
        displaced = set()
        for path in parsed:
            old = {s["id"]: s for s in cache.get(path, {}).get("symbols", [])}
            for s in files[path]["symbols"]:
                if s["id"] not in old:
                    introduced.add((path, s["kind"]))
                if s.get("shape") and old.get(s["id"], {}).get("hash") != s["hash"]:
                    moved.add((s["kind"], s["shape"]))
        for path in parsed:
            before = cache.get(path, {}).get("symbols", [])
            after = files[path]["symbols"]
            counts = Counter(s["name"] for s in after)
            old_counts = Counter(s["name"] for s in before)
            original = {s["id"]: s["hash"] for s in before if old_counts[s["name"]] == 1}
            previous_symbols = {s["id"]: s for s in before}
            for symbol in after:
                key = symbol["id"]
                old = previous_symbols.get(key)
                if counts[symbol["name"]] > 1:
                    guards.setdefault(key, original.get(key))
                elif old and old["hash"] != symbol["hash"] and symbol["parent"]:
                    # Pre-v3 maps have no shape. Err on the side of review when
                    # a similarly typed declaration appeared in the same file.
                    if ((old["kind"], old.get("shape")) in moved
                            or ("shape" not in old and (path, old["kind"]) in introduced)
                            or symbol["parent"] in displaced):
                        displaced.add(key)
                        guards.setdefault(key, old["hash"])
        if guards:
            index["layout_guards"] = guards
        work = _reconcile(index, previous["work"], displaced) if previous else {}
        def validate():
            if progress:
                progress("checking", len(files), len(parsed))
            if _sources(self.store, None, scope=excluded)[0] != snapshot:
                raise MapError("source_changed")

        options = {}
        if progress:
            options["before_publish"] = lambda: progress("saving", len(files), len(parsed))
        saved = self.store.commit(previous, index=index, work=work, validate=validate, **options)
        self.store.scope = excluded
        return saved, dict(state="updated" if previous else "created", parsed=len(parsed),
                           reused=len(files) - len(parsed), changed=parsed, removed=removed,
                           revisited=revisited)

    def save_reference(self, previous, kind, symbol_id, text=None, *, supports=None, key=None):
        """Save or explicitly review an author-controlled note, pin, stop or explanation."""
        if kind not in {"pin", "note", "stop", "explanation", "feature"}:
            raise MapError("invalid_reference")
        if self.read() != previous or previous is None:
            raise MapError("revision_conflict")
        prior = previous["work"].get(key, {})
        if key is not None and prior.get("type") != kind:
            raise MapError("unknown_reference")
        # A relink alone must not replace the author's words or drop evidence.
        if text is None:
            text = prior.get("text", "")
        if not isinstance(text, str):
            raise MapError("invalid_reference")
        if supports is None:
            supports = prior.get("anchors", [])[1:]
        index = previous["index"]
        symbols = _symbols(index)
        anchors = list(dict.fromkeys([symbol_id, *supports]))
        if any(k not in symbols for k in anchors):
            raise MapError("unknown_symbol")
        primary = symbols[symbol_id]
        record = dict(type=kind, anchors=anchors, name=primary["name"], text=text,
                      kind_at_save=primary["kind"], hash_at_save=primary["hash"],
                      snapshot_id=index["snapshot_id"], status="current",
                      evidence=_evidence(index, symbols, anchors))
        work = dict(previous["work"])
        key = key if key is not None else uuid.uuid4().hex
        if kind in {"explanation", "feature"}:
            record["origin"] = "author"
        if kind == "pin":
            record["order"] = prior.get("order", previous["revision"])
        work[key] = record
        if _reconcile(index, {key: record})[key]["status"] != "current":
            raise MapError("ambiguous_symbol")
        return self.store.commit(previous, work=work,
                                 validate=lambda: self._fresh(index["snapshot_id"])), key

    def unpin(self, previous, key):
        if self.read() != previous or previous is None:
            raise MapError("revision_conflict")
        work = dict(previous["work"])
        if work.get(key, {}).get("type") != "pin":
            raise MapError("unknown_reference")
        del work[key]
        return self.store.commit(previous, work=work,
                                 validate=lambda: self._fresh(previous["index"]["snapshot_id"]))
