"""Static Godot text references. Resolve only against the workspace snapshot."""
from pathlib import PurePosixPath
import json
import posixpath
import re

from .store import digest, encode
from .web import WebIndex, MAX_NODES, MAX_REFS, SCENE_BYTES, MAX_BYTES

ATTR = re.compile(r'\b(\w+)\s*=\s*(?:"([^"]*)"|(\d+))')
EXT = re.compile(r'\bExtResource\(\s*"?([\w.-]+)"?\s*\)')
DECL = re.compile(r'^(?:static\s+)?(func|signal|class_name)\s+(\w+)')
CALL = re.compile(r'(?<![\w.$%])(?:self\.)?(\w+)\s*\(')
SIGNAL = re.compile(r'(?<![\w.$%])(?:self\.)?(\w+)\.(connect|emit)\(\s*(?:self\.)?(\w*)')
LOAD = re.compile(r"""(?<![\w.])(?:preload|load)\(\s*["']([^"']+)["']\s*\)""")
TYPES = {".godot": "project", ".tscn": "scene", ".tres": "resource", ".gd": "script"}


def script_lines(lines, placeholders=False):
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
            mark = placeholders and raw[i] in "\"'"
            out[i:stop] = " "*(stop-i)
            if mark:
                out[i] = "…"
            i = stop
        code = "".join(out).rstrip()
        if code:
            yield line, code, raw


BUS = re.compile(r'(?<![\w.$%])(?:(\w+)\.)??(?:(\w+)\.(connect|emit)|((?:connect|emit_signal)))\s*\(')
QUALIFIED = re.compile(r'(?<![\w.$%])(\w+)\.(\w+)\s*\(')
SUB = re.compile(r'SubResource\(\s*"?([\w.-]+)"?\s*\)')
PACKED = re.compile(rb'^\s*(?:"(?:[^"\\]|\\.)*"\s*:|[\w./]+\s*=)\s*Packed(?:Byte|Int32|Int64|Float32|Float64|Vector[234]|Color)Array\((?:"[A-Za-z0-9+/=]*"|[-+0-9.eE, \t]*)\),?\s*$')


def connection_fields(record):
    """Read only top-level, quoted registration fields, never bind arguments."""
    fields = {}
    depth = 0
    start = len("[connection")
    quoted = escaped = False
    for i in range(start,len(record)):
        char = record[i]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[({":
            depth += 1
        elif char in "])}":
            if depth:
                depth -= 1
            elif char == "]":
                return fields
            else:
                return {}
        elif not depth and char.isspace():
            start = i+1
        elif not depth and i==start:
            match = ATTR.match(record,i)
            if match and match[1] in ("from","to","method","signal") and match[2]:
                fields[match[1]] = match[2]
    return {}


def structural(raw, cancelled):
    """Mask whole payload records only. Offsets refer to original bytes, including BOM."""
    lines, skipped, start = [], [], 0
    quoted = False
    blocks, capture = [], None
    if len(raw) > SCENE_BYTES or raw.count(b"\n") + raw.count(b"\r") - raw.count(b"\r\n") >= 150000:
        return (), (), True, ()
    for number, record in enumerate(raw.splitlines(keepends=True), 1):
        if cancelled and cancelled():
            from .store import MapError
            raise MapError("cancelled")
        data = record.rstrip(b"\r\n")
        if not quoted and len(data) > 32768 and PACKED.fullmatch(data):
            skipped.append((number, start, start+len(data)))
            lines.append("")
        elif len(data) > 32768:
            return (), tuple(skipped), True, ()
        else:
            line = data.decode("utf-8-sig" if number == 1 else "utf-8")
            continuation = quoted
            escaped = False
            for i, char in enumerate(line):
                if not quoted and char in ";#":
                    line = line[:i]
                    break
                if escaped:
                    escaped = False
                elif quoted and char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = not quoted
            if not continuation and re.match(r'^\s*script/source\s*=\s*"', line):
                capture = [line.partition("=")[2].strip()]
            elif capture is not None:
                capture.append(line)
            if capture is not None and not quoted:
                try:
                    value = json.loads("\n".join(capture), strict=False)
                    if isinstance(value, str) and len(value) <= 524288:
                        first = number-len(capture)+1
                        mapping = []
                        for at, piece in enumerate("\n".join(capture).strip()[1:-1].split("\n"), first):
                            decoded = json.loads('"'+piece+'"', strict=False)
                            mapping.extend([at]*(1+decoded.count("\n")))
                        blocks.append((first, (value, tuple(mapping))))
                except (ValueError, RecursionError):
                    pass
                capture = None
            lines.append("" if continuation or quoted else line)
        start += len(record)
    return tuple(lines), tuple(skipped), quoted, tuple(blocks)


class GodotIndex(WebIndex):
    def __init__(self, sources, previous=None, cancelled=None):
        self.skipped_ranges = {}
        self.embedded, self.globals, self.instances, self.attached = {}, {}, {}, {}
        self.shadowed = {}
        self.pending_signals, self.pending_connections = [], []
        self.nodes, self.files, self.source, self.images = {}, {}, {}, {}
        self.errors, self.links, self.resources = set(), [], []
        self.parsed, self.reused, self.clipped = {}, 0, False
        self.symbols, self.uids = {}, {}
        self.roots = {posixpath.dirname(p) for p in sources if posixpath.basename(p) == "project.godot"}
        self.entry = None
        self.profiles = {}
        for path, raw in sources.items():
            if path.endswith(".uid"):
                continue
            kind = TYPES[PurePosixPath(path).suffix.lower()]
            self.files[path] = self.node(path, 1, kind, posixpath.basename(path))
            if kind in ("scene", "resource"):
                lines, ranges, broken, blocks = self.cached(previous, path, raw, lambda b: structural(b, cancelled))
                if blocks:
                    self.embedded[path] = dict(blocks)
                if ranges:
                    self.skipped_ranges[path] = ranges
                if broken:
                    self.errors.add(path)
            else:
                lines = self.cached(previous, path, raw, lambda b: tuple(b.decode("utf-8-sig").splitlines()))
            self.source[path] = lines
            if not lines or any(len(s) > 32768 for s in lines):
                self.errors.add(path)
                continue
            if kind == "project":
                first = next((s.strip() for s in lines if s.strip() and not s.lstrip().startswith((";","#"))), "")
                if not re.fullmatch(r"\[[^\]]+\]|[\w./-]+\s*=.+", first):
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

    def node(self, path, line, kind, name, embedded=None):
        if len(self.nodes) >= MAX_NODES:
            self.clipped = True
            return None
        key = digest(encode([path, line, kind, name] + ([embedded] if embedded else [])))
        self.nodes[key] = dict(id=key, path=path, line=line, name=name[:120], _name=name, type=kind, kind="web")
        return key

    def link(self, owner, target, verb, line, detail="", *, column=None, witness=None, connection=None):
        if not owner:
            return
        if len(self.links) >= MAX_REFS:
            self.clipped = True
            return
        self.links.append(dict(source=owner, target=target, verb=verb, line=line, column=column,
                               path=witness or self.nodes[owner]["path"], detail=detail[:160]))
        if connection:
            self.links[-1]["connection"] = connection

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
        for args in self.pending_signals:
            self.event(*args)
        for args in self.pending_connections:
            self.connection(*args)
        self.branch_lines = {}
        for path, lines in self.source.items():
            if not path.lower().endswith(".gd"):
                continue
            stack = []
            for line,code,_ in script_lines(lines, placeholders=True):
                indent = len(code)-len(code.lstrip())
                while stack and stack[-1][0]>=indent:
                    stack.pop()
                match = re.match(r"\s*(if|elif|else)\b.*?:\s*(.*)",code)
                if match:
                    stack.append((indent,("then" if match[1]=="if" else match[1])+f" L{line}"))
                if stack and (not match or match[2]):
                    self.branch_lines[path,line] = ", ".join(label for _,label in stack)
        for link in self.links:
            guard = self.branch_lines.get((link["path"],link["line"]))
            if guard:
                link["guard"] = guard
        # A scene and its instance both reference the same target. Keep the
        # node's outgoing navigation without doubling the target's incoming links.
        for link in self.links:
            if link["verb"] in ("instances", "attaches", "uses", "connects", "signals") and (
                    self.files[link["path"]] != link["source"] and self.nodes[link["source"]]["type"] not in ("function","signal") and link["path"].endswith((".tscn", ".tres"))):
                link["forward_only"] = True
        # Raw script and scene text is only needed during indexing.
        for path,lines in self.source.items():
            safe = [""]*len(lines)
            for number,code,_ in script_lines(lines, placeholders=True):
                safe[number-1] = code
            self.source[path] = safe
        from .web import role_evidence, stabilize
        stabilize(self)
        role_evidence(self.nodes, self.links)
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
            profile = section == "[application]" and setting.strip().startswith("run/main_scene.")
            if not main and not profile and section != "[autoload]":
                continue
            match = re.match(r'\s*"\*?([^"]+)"', value)
            if match:
                target = self.files.get(self.local(path, match[1]))
                if section == "[autoload]":
                    self.globals[self.root(path), setting.strip()] = self.local(path, match[1])
                if main or profile:
                    self.profiles[(path, setting.strip())] = target
                if profile:
                    continue
                self.link(key, target, "starts" if main else "autoloads", line, setting.strip())
                if main and (path == "project.godot" or not self.entry):
                    self.entry = target or key

    def script(self, path, scope=None, file=None, lines=None, offset=0, mapping=None):
        scope = scope or path
        file = file or self.files[path]
        lines = self.source[path] if lines is None else lines
        declarations = {}
        continuation = set()
        depth = 0
        def physical(number):
            return mapping[number-offset-1] if mapping else number
        blocked = set()
        local = blocked
        for line, code, _ in script_lines(lines):
            line += offset
            if depth:
                continuation.add(line)
                local.update(re.findall(r"(?:^|,)\s*(\w+)",code))
                depth = max(0,depth+code.count("(")-code.count(")"))
                continue
            match = DECL.match(code)
            if not code[0].isspace():
                local = blocked
            for name in re.findall(r'\b(?:var|const)\s+(\w+)', code):
                local.add(name)
            if not match:
                continue
            kind, name = match.groups()
            label = {"func": "function", "class_name": "class", "signal": "signal"}[kind]
            key = self.node(path, line, label, name, scope if mapping else None)
            self.link(file, key, "defines", physical(line))
            if key:
                self.nodes[key]["line"] = physical(line)
            if kind == "func":
                local = set(re.findall(r"[(,]\s*(\w+)", code))
                depth = max(0,code.count("(")-code.count(")"))
                self.shadowed[key] = local
            declarations[line] = key
            if scope != path and key:
                self.nodes[key]["_scope"] = scope
            pair = scope, kind, name
            self.symbols[pair] = key if pair not in self.symbols else None
        masked = [""]*len(lines)
        for number, code, _ in script_lines(lines, placeholders=True):
            masked[number-1] = code
        boundaries = [*declarations, len(lines)+offset+1]
        for start, stop in zip(boundaries, boundaries[1:]):
            if declarations[start]:
                vars(self).setdefault("logic_nodes",{})[declarations[start]] = (masked[start-offset-1:stop-offset-1], bool(mapping))
                body = [s.strip() for s in lines[start-offset-1:stop-offset-1] if s.strip()]
                self.nodes[declarations[start]]["witness"] = digest(encode(body))
        owner = file
        for line, code, raw in script_lines(lines):
            line += offset
            if line in continuation:
                continue
            if not code[0].isspace():
                owner = declarations.get(line) or file
            declaration = line in declarations
            line = physical(line)
            for load in LOAD.finditer(raw):
                if code.startswith(("load(", "preload("), load.start()):
                    self.link(owner, self.files.get(self.local(path, load[1])), "loads", line)
            if declaration and DECL.match(code)[1] == "func":
                header = re.match(r"^(?:static\s+)?func\s+\w+\s*\(.*?\)\s*(?:->[^:]+)?\s*:", code)
                if header and code[header.end():].strip():
                    code = " "*header.end()+code[header.end():]
                    declaration = False
            if declaration or owner == file:
                if owner == file and "(" in code:
                    self.pending_signals.append((path, scope, owner, line, code, raw, blocked))
                continue
            for match in CALL.finditer(code):
                target = self.symbols.get((scope, "func", match[1]))
                if target:
                    column = match.start() if raw.isascii() else len(raw[:match.start()].encode())
                    self.link(owner, target, "calls", line, column=column)
            if "(" in code:
                self.pending_signals.append((path, scope, owner, line, code, raw, blocked))

    def event(self, path, scope, owner, line, code, raw, blocked):
        hidden = self.shadowed.get(owner, ())
        for m in QUALIFIED.finditer(code):
            name, method = m.groups()
            if name in hidden or name in blocked:
                continue
            actor = self.globals.get((self.root(path), name))
            if actor and method not in ("connect", "emit_signal"):
                self.link(owner, self.symbols.get((actor, "func", method)), "calls", line, method)
            if method in ("change_scene_to_file", "change_scene_to_packed"):
                self.link(owner, None, "changes scene", line, "Computed destination")
        for match in BUS.finditer(code):
            actor, name, action, named = match.groups()
            if not actor and action == "connect" and (name=="self" or (self.root(path), name) in self.globals):
                actor, named = name, action
            if actor in hidden or actor in blocked:
                continue
            src = scope if actor in (None, "self") else self.globals.get((self.root(path), actor))
            if not src:
                continue
            rest = raw[match.end():].lstrip()
            if named:
                literal = re.match(r'&?["\'](\w+)["\']\s*([,)])', rest)
                if not literal:
                    continue
                name = literal[1]
                rest = rest[literal.end():].lstrip()
                action = "emit" if named == "emit_signal" else "connect"
            if not actor and not named and name in hidden:
                self.link(owner, None, "signals", line, "Shadowed signal")
                continue
            signal = self.symbols.get((src, "signal", name))
            if not signal:
                if actor and actor != "self":
                    self.link(owner, None, "signals", line, name)
                continue
            if action == "emit":
                self.link(owner, signal, "emits", line, name)
            else:
                callback = re.match(r'(?:self\.)?(\w+)\s*\)', rest)
                binding = (scope, "func", callback[1] if callback else "")
                target = self.symbols.get(binding)
                if callback and callback[1] in hidden and not rest.startswith("self."):
                    target = None
                detail = "Ambiguous callback" if binding in self.symbols and not target else name
                self.link(signal, target, "connects", line, detail, witness=path)

    def scene(self, path, file):
        external, tree, scripts = {}, {}, {}
        connections = []
        sub = None
        current, location = file, None
        for line, raw in enumerate(self.source[path], 1):
            if sub and line in self.embedded.get(path, {}):
                scope = (path, sub)
                block = self.node(path, line, "embedded script", sub)
                if block:
                    self.link(file, block, "defines", line)
                    value, mapping = self.embedded[path][line]
                    self.script(path, scope, block, value.split("\n"), line-1, mapping)
            s = raw.strip()
            if not s or s.startswith((";", "#")):
                continue
            if s.startswith("["):
                tag = s[1:].split(" ", 1)[0].rstrip("]")
                fields = connection_fields(s) if tag=="connection" else {k: v or n for k, v, n in ATTR.findall(s)}
                current, location = file, None
                sub = fields.get("id") if tag == "sub_resource" and fields.get("type") == "GDScript" else None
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
                    if current:
                        self.nodes[current]["_scope"] = location
                    tree[location] = current
                    self.link(tree.get(parent, file), current, "contains", line)
            if location and re.fullmatch(r"script\s*=\s*null", s):
                scripts[location] = None
            embedded = SUB.search(s)
            if location and re.match(r"script\s*=\s*SubResource", s) and embedded:
                scripts[location] = (path, embedded[1])
            # Keep the original argument text, but only accept calls outside strings.
            code = next(script_lines([s]), (0, "", ""))[1]
            for ref in EXT.finditer(s):
                if not code.startswith("ExtResource", ref.start()):
                    continue
                ext = ref[1]
                target, asset = external.get(ext, (None, ""))
                if location and re.match(r"script\s*=", s):
                    scripts[location] = target
                    verb = "attaches"
                elif location and s.startswith("[node"):
                    self.instances[path, location] = target
                    verb = "instances"
                else:
                    verb = "uses"
                self.link(file, self.files.get(target), verb, line, (location or "") if target else asset or location or "")
                if current != file:
                    self.link(current, self.files.get(target), verb, line)
        self.attached[path] = scripts
        for line, attrs in connections:
            self.pending_connections.append((path, file, tree, line, attrs))

    def receiver(self, path, location):
        visited = set()
        while path and path not in visited and location:
            visited.add(path)
            scripts = self.attached.get(path, {})
            if location in scripts:
                return scripts[location]
            parts = [] if location == "." else location.split("/")
            for size in range(len(parts), -1, -1):
                key = (path, "/".join(parts[:size]) or ".")
                if key in self.instances:
                    path = self.instances[key]
                    location = "/".join(parts[size:]) or "."
                    break
            else:
                break

    def connection(self, path, file, tree, line, attrs):
        receiver = self.receiver(path, attrs.get("to"))
        method = attrs.get("method", "")
        signal = attrs.get("signal", "")
        target = self.symbols.get((receiver, "func", method))
        # A receiver node is known even if the method belongs to the engine.
        verb = "connects"
        if not target and attrs.get("to") in tree:
            target = tree[attrs["to"]]
            verb = "signals"
        # Only expose indexed node paths and identifiers. Bind arguments, quoted
        # properties and trailing attributes must never appear in the preview.
        def endpoint(field):
            location = attrs.get(field)
            node = self.nodes.get(tree.get(location))
            if node:
                return node["name"] if location=="." else location[:240]
            return None

        signal = signal if signal.isidentifier() and len(signal)<=120 else ""
        method = method if method.isidentifier() and len(method)<=120 else ""
        registration = dict(sender=endpoint("from"), receiver=endpoint("to"),
                            signal=signal, method=method)
        detail = (signal or "Unknown signal")+" → "+(method or "Unknown method")
        self.link(file, target, verb, line, detail, connection=registration)
        sender = tree.get(attrs.get("from"))
        if sender:
            self.link(sender, target, verb, line, detail, connection=registration)

    def view(self, key, revision, offset, omitted):
        if key is None:
            key = self.entry or self.files.get("project.godot") or next(iter(self.files.values()))
        page = super().view(key, revision, offset, omitted)
        if page["focus"]["type"]=="signal":
            page["ports"] = {verb:sum(e["verb"]==verb and page["focus"]["id"] in (e["source"],e["target"])
                                      for e in self.links) for verb in ("emits","connects")}
        ranges = self.skipped_ranges.get(page["focus"]["path"], ())
        page["diagnostics"].update(skipped_ranges=ranges, scene_bytes=SCENE_BYTES, total_bytes=MAX_BYTES)
        return page
