"""Static Godot text references. Resolve only against the workspace snapshot."""
from pathlib import PurePosixPath
import posixpath
import re

from .store import digest, encode
from .web import WebIndex, MAX_NODES, MAX_REFS

ATTR = re.compile(r'\b(\w+)\s*=\s*(?:"([^"]*)"|(\d+))')
EXT = re.compile(r'\bExtResource\(\s*"?([\w.-]+)"?\s*\)')
DECL = re.compile(r'^(?:static\s+)?(func|signal|class_name)\s+(\w+)')
CALL = re.compile(r'(?<![\w.$%])(?:self\.)?(\w+)\s*\(')
SIGNAL = re.compile(r'(?<![\w.$%])(?:self\.)?(\w+)\.(connect|emit)\(\s*(?:self\.)?(\w*)')
LOAD = re.compile(r"""(?<![\w.])(?:preload|load)\(\s*["']([^"']+)["']\s*\)""")
TYPES = {".godot": "project", ".tscn": "scene", ".tres": "resource", ".gd": "script"}


def script_lines(lines):
    """Mask quoted text and comments while keeping character positions for literal loads."""
    triple = None
    for line, raw in enumerate(lines, 1):
        out = list(raw)
        i = 0
        while i < len(raw):
            if triple:
                end = raw.find(triple, i)
                stop = len(raw) if end < 0 else end + 3
                if end >= 0:
                    triple = None
            elif raw[i] == "#":
                stop = len(raw)
            elif raw[i] in "\"'":
                if raw.startswith(raw[i]*3, i):
                    triple = raw[i]*3
                    stop = i+3
                else:
                    stop = i+1
                    while stop < len(raw) and raw[stop] != raw[i]:
                        stop += 2 if raw[stop] == "\\" else 1
                    stop = min(len(raw), stop+1)
            else:
                i += 1
                continue
            out[i:stop] = " "*(stop-i)
            i = stop
        code = "".join(out).rstrip()
        if code:
            yield line, code, raw


class GodotIndex(WebIndex):
    def __init__(self, sources, previous=None):
        self.nodes, self.files, self.source, self.images = {}, {}, {}, {}
        self.errors, self.links, self.resources = set(), [], []
        self.parsed, self.reused, self.clipped = {}, 0, False
        self.symbols, self.uids = {}, {}
        self.roots = {posixpath.dirname(p) for p in sources if posixpath.basename(p) == "project.godot"}
        self.entry = None
        for path, raw in sources.items():
            if path.endswith(".uid"):
                continue
            kind = TYPES[PurePosixPath(path).suffix.lower()]
            self.files[path] = self.node(path, 1, kind, posixpath.basename(path))
            lines = self.cached(previous, path, raw, lambda b: b.decode("utf-8-sig").splitlines())
            self.source[path] = lines
            if not lines or any(len(s) > 32768 for s in lines):
                self.errors.add(path)
                continue
            uid = sources.get(path+".uid", b"").decode().strip()
            if kind in ("scene", "resource"):
                header = next((s.strip() for s in lines if s.strip() and not s.lstrip().startswith(";")), "")
                if not header.startswith("[gd_"+kind) or not header.endswith("]"):
                    self.errors.add(path)
                    continue
                uid = dict((k, v or n) for k, v, n in ATTR.findall(header)).get("uid")
            if uid and uid.startswith("uid://"):
                pair = self.root(path), uid
                self.uids[pair] = path if pair not in self.uids else None

    def root(self, path):
        folder = posixpath.dirname(path)
        while folder and folder not in self.roots:
            folder = posixpath.dirname(folder)
        return folder

    def local(self, path, value):
        root = self.root(path)
        if value.startswith("uid://"):
            return self.uids.get((root, value))
        if not value or "\\" in value or value.startswith("/"):
            return None
        if value.startswith("res://"):
            candidate = posixpath.normpath(posixpath.join(root, value[6:]))
        else:
            candidate = posixpath.normpath(posixpath.join(posixpath.dirname(path), value))
        if candidate in self.files and self.root(candidate) == root:
            return candidate

    def node(self, path, line, kind, name):
        if len(self.nodes) >= MAX_NODES:
            self.clipped = True
            return None
        key = digest(encode([path, line, kind, name]))
        self.nodes[key] = dict(id=key, path=path, line=line, name=name[:120], type=kind, kind="web")
        return key

    def link(self, owner, target, verb, line, detail=""):
        if not owner:
            return
        if len(self.links) >= MAX_REFS:
            self.clipped = True
            return
        self.links.append(dict(source=owner, target=target, verb=verb, line=line,
                               path=self.nodes[owner]["path"], detail=detail[:160]))

    def resolve(self):
        for path in self.files:
            if path.lower().endswith(".gd") and path not in self.errors:
                self.script(path)
        for path, key in self.files.items():
            if path in self.errors or path.lower().endswith(".gd"):
                continue
            if posixpath.basename(path) == "project.godot":
                self.project(path, key)
            else:
                self.scene(path, key)
        # A scene and its instance both reference the same target. Keep the
        # node's outgoing navigation without doubling the target's incoming links.
        for link in self.links:
            if link["verb"] in ("instances", "attaches", "uses", "connects", "signals") and (
                    self.files[link["path"]] != link["source"] and link["path"].endswith((".tscn", ".tres"))):
                link["forward_only"] = True
        self.resources = [n for n in self.nodes.values() if n["type"] not in TYPES.values()]
        self.resources.sort(key=lambda n: (n["name"].casefold(), n["path"], n["line"]))

    def project(self, path, key):
        section = ""
        for line, raw in enumerate(self.source[path], 1):
            s = raw.strip()
            if s.startswith("["):
                section = s
                continue
            setting, _, value = s.partition("=")
            main = section == "[application]" and setting.strip() == "run/main_scene"
            if not main and section != "[autoload]":
                continue
            match = re.match(r'\s*"\*?([^"]+)"', value)
            if match:
                target = self.files.get(self.local(path, match[1]))
                self.link(key, target, "starts" if main else "autoloads", line, setting.strip())
                if main and (path == "project.godot" or not self.entry):
                    self.entry = target or key

    def script(self, path):
        file = self.files[path]
        declarations = {}
        for line, code, _ in script_lines(self.source[path]):
            match = DECL.match(code)
            if not match:
                continue
            kind, name = match.groups()
            label = {"func": "function", "class_name": "class", "signal": "signal"}[kind]
            key = self.node(path, line, label, name)
            self.link(file, key, "defines", line)
            declarations[line] = key
            pair = path, kind, name
            self.symbols[pair] = key if pair not in self.symbols else None
        owner = file
        for line, code, raw in script_lines(self.source[path]):
            if not code[0].isspace():
                owner = declarations.get(line) or file
            for load in LOAD.finditer(raw):
                if code.startswith(("load(", "preload("), load.start()):
                    self.link(owner, self.files.get(self.local(path, load[1])), "loads", line)
            if line in declarations or owner == file:
                continue
            for match in CALL.finditer(code):
                target = self.symbols.get((path, "func", match[1]))
                if target:
                    self.link(owner, target, "calls", line)
            for match in SIGNAL.finditer(code):
                name, action, callback = match.groups()
                signal = self.symbols.get((path, "signal", name))
                if signal and action == "emit":
                    self.link(owner, signal, "emits", line)
                elif signal and action == "connect":
                    # Only a direct method name is statically bound here.
                    if callback and code[match.end():].lstrip().startswith(")"):
                        self.link(signal, self.symbols.get((path, "func", callback)), "connects", line)

    def scene(self, path, file):
        external, tree, scripts = {}, {}, {}
        connections = []
        current, location = file, None
        for line, raw in enumerate(self.source[path], 1):
            s = raw.strip()
            if not s or s.startswith((";", "#")):
                continue
            if s.startswith("["):
                tag = s[1:].split(" ", 1)[0].rstrip("]")
                fields = {k: v or n for k, v, n in ATTR.findall(s)}
                current, location = file, None
                if tag == "ext_resource":
                    target = self.local(path, fields.get("uid", "")) or self.local(path, fields.get("path", ""))
                    external[fields.get("id")] = target, posixpath.basename(fields.get("path", ""))
                    continue
                if tag == "connection":
                    connections.append((line, fields))
                    continue
                if tag == "node" and fields.get("name"):
                    parent, name = fields.get("parent"), fields["name"]
                    location = "." if parent is None else posixpath.normpath(posixpath.join(parent, name))
                    current = self.node(path, line, fields.get("type") or "node", name)
                    tree[location] = current
                    self.link(tree.get(parent, file), current, "contains", line)
            for ext in EXT.findall(s):
                target, asset = external.get(ext, (None, ""))
                if location and re.match(r"script\s*=", s):
                    scripts[location] = target
                    verb = "attaches"
                elif location and s.startswith("[node"):
                    verb = "instances"
                else:
                    verb = "uses"
                self.link(file, self.files.get(target), verb, line, (location or "") if target else asset or location or "")
                if current != file:
                    self.link(current, self.files.get(target), verb, line)
        for line, attrs in connections:
            receiver = scripts.get(attrs.get("to"))
            method = attrs.get("method", "")
            signal = attrs.get("signal", "")
            target = self.symbols.get((receiver, "func", method))
            # A receiver node is known even if the method belongs to the engine.
            verb = "connects"
            if not target and attrs.get("to") in tree:
                target = tree[attrs["to"]]
                verb = "signals"
            self.link(file, target, verb, line, signal+" → "+method)
            sender = tree.get(attrs.get("from"))
            if sender:
                self.link(sender, target, verb, line, signal+" → "+method)

    def view(self, key, revision, offset, omitted):
        if key is None:
            key = self.entry or self.files.get("project.godot") or next(iter(self.files.values()))
        return super().view(key, revision, offset, omitted)
