"""Incremental, read-only source analysis and revision-bound authored references."""
from __future__ import annotations

import os
import stat
import uuid
from collections import Counter
from pathlib import Path

from . import analysis
from .store import MapError, Store, digest, encode, linked, read_bytes

EXCLUDED = {".git", ".hg", ".svn", ".flowpilot", ".flowpilot_vault", ".flow",
            ".venv", "venv", ".tox", ".nox", "__pycache__", "node_modules",
            "build", "dist", "site-packages", ".mypy_cache", ".pytest_cache",
            ".cache", ".godot", ".import", ".next", ".nuxt", ".turbo", ".parcel-cache", ".vite", ".gradle",
            ".agents", ".codex", ".env", "vendor", "coverage", "playwright-report", "test-results"}
FILE_LIMIT = 2 * 1024 * 1024
TOTAL_LIMIT = 64 * 1024 * 1024


# Project only receives names. An explicit Web, Godot or .NET request can index supported files in memory.
RESOURCE_TYPES = {
    ".js": "JavaScript", ".jsx": "JSX", ".ts": "TypeScript", ".tsx": "TSX",
    ".html": "HTML", ".css": "CSS", ".vue": "Vue", ".svg": "SVG", ".png": "Image",
    ".jpg": "Image", ".jpeg": "Image", ".webp": "Image", ".cs": "C#",
    ".gd": "GDScript", ".tscn": "Godot scene", ".tres": "Godot resource",
    ".csproj": "Class library or project", ".sln": "Solution",
}
RESOURCE_LIMIT = 4096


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


def _sources(store, consume, resources=None, *, web=None, stamps=None):
    """Do not convert failed directory reads into a list of removed files."""
    store.check_root()
    hashes, skipped = {}, {}
    total = 0

    def visit(directory):
        nonlocal total
        if linked(directory.lstat()) or directory.resolve(strict=True) != directory:
            raise MapError("source_changed")
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                if entry.name.casefold() in EXCLUDED:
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
    return digest(encode([analysis.ANALYZER, hashes, skipped])), skipped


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


def _reconcile(index, work):
    symbols = _symbols(index)
    names = Counter((s["path"], s["name"]) for s in symbols.values())
    result = {}
    for key, saved in work.items():
        if saved["type"] == "walkthrough":
            nested = _reconcile(index, {stop["id"]: stop for stop in saved["stops"]})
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
        elif saved["status"] != "current" or (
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
        return self.store.read(recovery=recovery)

    def _fresh(self, expected, *, resources=None):
        if _sources(self.store, None, resources)[0] != expected:
            raise MapError("source_changed")

    def refresh(self, *, expected_project=None):
        previous = self.read()
        if expected_project is not None and (not previous or previous["project_id"] != expected_project):
            raise MapError("wrong_project")
        prior = previous["index"] if previous else {}
        cache = prior.get("files", {})
        same_version = prior.get("analyzer") == analysis.ANALYZER
        files, parsed = {}, []

        def collect(path, raw, fingerprint):
            if same_version and cache.get(path, {}).get("hash") == fingerprint:
                files[path] = cache[path]
            else:
                files[path] = analysis.parse_file(path, raw)
                parsed.append(path)

        snapshot, skipped = _sources(self.store, collect)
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

        calls = analysis.resolve(files)
        index = dict(snapshot_id=snapshot, analyzer=analysis.ANALYZER, files=files,
                     calls=calls, skipped=skipped)
        work = _reconcile(index, previous["work"]) if previous else {}
        saved = self.store.commit(previous, index=index, work=work,
                                  validate=lambda: self._fresh(snapshot))
        return saved, dict(state="updated" if previous else "created", parsed=len(parsed),
                           reused=len(files) - len(parsed), changed=parsed, removed=removed,
                           revisited=len(calls))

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
