"""Opt-in local web syntax. Never execute workspace code or render raw markup."""
from collections import defaultdict
from functools import lru_cache
import json
import importlib
import os
from .capabilities import ADAPTERS, FONTS, SCRIPT, WEB, detects, report
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys

from . import http_edges, effects
from .project import _sources
from .resources import IMAGES, KINDS, declarations, library, local_image, preview
from .store import MapError, digest, encode, read_bytes

INDEX_VERSION = 11  # Bump when adapter facts or binding rules change.
MAX_FILES, MAX_BYTES, MAX_FILE = 1536, 16 << 20, 512 << 10
SCENE_BYTES = MAX_BYTES
MAX_NODES, MAX_REFS = 48000, 96000


def supported(path):
    return detects("web",path)


def is_godot(path):
    return detects("godot",path)


def _godot_source(path):
    return is_godot(path) or path.endswith(".gd.uid")


def is_dotnet(path):
    return detects("dotnet",path)


def snapshot_collector(accept, excluded=None):
    sources, hashes, omitted = {}, {}, []
    total = 0

    large_scenes = []

    def collect(name, path, info, *, deferred=False):
        nonlocal total
        config = name == "tsconfig.json" and accept is supported
        if not config and not accept(name):
            return
        limit = SCENE_BYTES if accept is _godot_source and name.endswith((".tscn", ".tres")) else MAX_FILE
        if len(hashes) >= MAX_FILES or info.st_size > limit or total + info.st_size > MAX_BYTES:
            omitted.append(name)
            return
        # A newly supported mesh-heavy scene must never evict smaller
        # scripts or manifests that used to fit in the shared byte budget.
        if not deferred and info.st_size > 8 << 20:
            large_scenes.append((name,path,info))
            return
        if path.resolve(strict=True) != path:
            raise MapError("source_changed")
        raw = read_bytes(path, limit)
        if len(raw) != info.st_size:
            raise MapError("source_changed")
        hashes[name] = digest(raw)
        total += len(raw)
        try:
            if not name.lower().endswith(IMAGES + FONTS):
                raw.decode("utf-8")
        except UnicodeDecodeError:
            omitted.append(name)
            return
        if config:
            # Only the explicit root alias is supported. Never evaluate config or follow extends.
            try:
                options = json.loads(raw).get("compilerOptions",{})
                if (options.get("baseUrl", ".") in (".", "./") and
                        options.get("paths",{}).get("@/*") in (["./src/*"], ["src/*"])):
                    sources[name] = b"src"
            except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
                sources[name] = b"invalid"
        else:
            sources[name] = raw

    def finish():
        try:
            for name,path,info in large_scenes:
                collect(name,path,info,deferred=True)
        except (OSError,RuntimeError) as exc:
            raise MapError("incomplete_scan") from exc
        large_scenes.clear()
        if excluded is not None:
            excluded.extend(omitted)
        return digest(encode([INDEX_VERSION, hashes, omitted])), sources, len(omitted)
    return collect,finish


def snapshot(app, accept=supported, excluded=None):
    collect,finish = snapshot_collector(accept,excluded)
    version, _ = _sources(app.project.store, None, web=collect)
    if version != app.version["snapshot_id"]:
        raise MapError("source_changed")
    return finish()


@lru_cache(maxsize=2)
def _parsers(dotnet=False):
    local = Path(__file__).resolve().parents[1] / ".venv/web"
    if local.is_dir():
        sys.path.insert(0, str(local))
    try:
        from tree_sitter import Parser, Language
        grammars = {".cs":("c_sharp","language")} if dotnet else {
            ".tsx":("typescript","language_tsx"), ".ts":("typescript","language_typescript"),
            ".js":("javascript","language"), ".jsx":("javascript","language"),
            ".html":("html","language"), ".css":("css","language")}
        loaded = {}
        for ext,(module,entry) in grammars.items():
            try:
                grammar = getattr(importlib.import_module("tree_sitter_"+module),entry)
                loaded[ext] = Parser(Language(grammar()))
            except (ImportError, OSError, ValueError, TypeError, AttributeError):
                continue
        return loaded
    except (ImportError, OSError, ValueError, TypeError):
        return {}
    finally:
        if local.is_dir():
            sys.path.remove(str(local))


def text(node):
    return node.text.decode() if node else ""


def field(node, name):
    return node.child_by_field_name(name)


def literal(node):
    if node and node.type in ("string", "string_value", "quoted_attribute_value"):
        value = text(node)[1:-1]
        if "\\" not in value:
            return value
    return ""


def walk(root):
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.named_children))


def local_fetch_calls(root, symbol="fetch"):
    """Collect lexical scopes first, including declarations below a use."""
    functions = {"function_declaration", "function_expression", "arrow_function",
                 "method_definition", "generator_function", "generator_function_declaration"}
    blocks = {"statement_block", "for_in_statement", "for_statement", "switch_body"}
    def binds(pattern):
        # Traverse binding positions only. Imported names, property keys,
        # type annotations and default expressions do not declare locals.
        parts = [pattern]
        while parts:
            part = parts.pop()
            if not part:
                continue
            kind = part.type
            if kind in ("identifier", "shorthand_property_identifier_pattern"):
                if text(part) == symbol:
                    return True
            elif kind == "import_specifier":
                if any(c.type == "type" for c in part.children):
                    continue
                parts.append(field(part, "alias") or field(part, "name"))
            elif kind in ("assignment_pattern", "object_assignment_pattern"):
                parts.append(field(part, "left"))
            elif kind in ("required_parameter", "optional_parameter"):
                parts.append(field(part, "pattern"))
            elif kind == "pair_pattern":
                parts.append(field(part, "value"))
            elif kind in ("formal_parameters", "object_pattern", "array_pattern", "rest_pattern",
                          "import_clause", "namespace_import", "named_imports"):
                parts.extend(part.named_children)
        return False

    shadowed, calls = set(), []
    pending = [(root, root, root)]
    while pending:
        node, block, function = pending.pop()
        kind = node.type
        if kind in functions:
            if kind.endswith("declaration") and binds(field(node, "name")):
                shadowed.add(block)
            block = function = node
            if (binds(field(node, "parameters") or field(node, "parameter"))
                    or kind == "function_expression" and binds(field(node, "name"))):
                shadowed.add(block)
        elif kind in blocks:
            block = node
            if kind == "for_in_statement" and binds(field(node, "left")):
                # A var binding escapes the loop. A bare loop target is a write.
                scope = block if text(field(node, "kind")) in ("let", "const") else function
                shadowed.add(scope)
        elif kind == "catch_clause":
            block = node
            if binds(field(node, "parameter")):
                shadowed.add(block)
        elif kind == "variable_declarator" and binds(field(node, "name")):
            shadowed.add(function if node.parent.type == "variable_declaration" else block)
        elif kind in ("class", "class_declaration") and text(field(node, "name")) == symbol:
            shadowed.add(node if kind == "class" else block)
        elif kind == "import_clause":
            if literal(field(node.parent,"source"))=="react":
                if symbol=="useState" and any(n.type=="import_specifier" and
                        text(field(n,"name"))=="useState" and text(field(n,"alias")) in ("","useState")
                        for n in walk(node)):
                    continue
                if symbol=="React" and any(n.type in ("identifier","namespace_import") and
                        text(n) in ("React","* as React") for n in node.named_children):
                    continue
            if not any(c.type == "type" for c in node.parent.children) and binds(node):
                shadowed.add(block)
        elif kind in ("assignment_expression", "augmented_assignment_expression"):
            left = field(node, "left")
            # No flow-sensitive proof that the original HTTP function survives.
            if binds(left) or text(left) in ("globalThis.fetch", "window.fetch", "self.fetch"):
                shadowed.add(function)
        elif symbol=="process" and kind in ("member_expression","subscript_expression") and text(field(node,"object"))=="process.env":
            calls.append(node)
        elif kind == "call_expression" and text(field(node, "function")) in (symbol,symbol+".useState"):
            calls.append(node)
        pending.extend((child, block, function) for child in node.named_children)
    local = set()
    for call in calls:
        ancestor = call
        while ancestor:
            if ancestor in shadowed:
                local.add(call)
                break
            ancestor = ancestor.parent
    return local


def action_choices(graph, key, offset):
    if key not in graph.nodes:
        raise MapError("unknown_reference")
    allowed = {"starts","connects","signals","emits","handles","passes","calls","requests",
               "possible route","loads","changes scene","instances","attaches","writes","reads","renders"}
    outgoing = [e for e in graph.links if e["source"]==key]
    choices = [e for e in outgoing if e["verb"] in allowed]
    choices.sort(key=lambda e: ({"resolved":0,"candidate":1}.get(resolution(e),2),
                                e["path"],e["line"] or 0,e.get("column") or 0,e["verb"]))
    steps = []
    for edge in choices[offset:offset+16]:
        target = graph.nodes.get(edge["target"])
        steps.append(dict(verb=edge["verb"],status=resolution(edge),guard=edge.get("guard"),
                          path=edge["path"],line=edge["line"],column=edge.get("column"),
                          target=target and target["id"],name=target and target["name"],
                          destination=target and target["path"],detail=edge.get("detail","")))
    return dict(steps=steps,total=len(choices),skipped=len(outgoing)-len(choices),
                partial=bool(graph.errors or graph.clipped or getattr(graph,"excluded",[])))


def catalog_hits(entries, query):
    needle = re.sub(r"[\s_-]+", "", query.casefold())
    def match(item):
        name = re.sub(r"[\s_-]+", "", item["name"].casefold())
        control = item["type"].lower().endswith("button") or item["type"]=="control"
        return (name!=needle, not control, not name.startswith(needle), name, item["path"], item["line"] or 0, item["id"])
    if not needle:
        return entries
    return sorted((item for item in entries if needle in re.sub(r"[\s_-]+", "", " ".join(
        (item["name"],item["type"],item["path"])).casefold())), key=match)


def resolution(link):
    """Certainty about this target only, never about execution."""
    if link.get("detail", "").startswith("Ambiguous"):
        return "ambiguous"
    if link.get("detail", "").startswith("Unsupported"):
        return "unsupported"
    if link.get("candidate"):
        return "candidate"
    if not link["target"] or link["verb"] == "signals":
        return "unresolved"
    return "resolved"


def stabilize(graph):
    """Replace parser-local addresses after binding, before publishing the graph."""
    from collections import Counter

    nodes = graph.nodes
    owners = getattr(graph, "parent", {})
    bases = {}
    # Declarations are allocated after their owners. A position is never a
    # disambiguator across edits, even for duplicate names in nested scopes.
    for old, item in nodes.items():
        path = item["path"]
        scope = item.pop("_scope", None)
        bases[old] = digest(encode(["entity-1", path, bases.get(owners.get(old)),
                                    item["type"], item.pop("_name", item["name"]), scope]))
    counts = Counter(bases.values())
    keys = {}
    for old, item in nodes.items():
        base = bases[old]
        parent = owners.get(old)
        conflict = counts[base] > 1 or (parent and nodes[parent].get("conflict"))
        if conflict:
            # Distinguish these occurrences only for this exact version of the file.
            stamp = graph.parsed.get(item["path"], ("",))[0]
            base = digest(encode(["ambiguous", base, stamp, old]))
            item["conflict"] = True
        # Layout marks require the same declaration after a duplicate disappears.
        if parent and nodes[parent].get("witness"):
            item["witness"] = digest(encode([nodes[parent]["witness"], item.get("witness")]))
        item["legacy_id"] = old
        item["id"] = keys[old] = base

    def remap(table):
        return {k: keys.get(v, v) for k,v in table.items()}

    graph.nodes = {keys[k]:item for k,item in nodes.items()}
    graph.files = remap(graph.files)
    alternatives = getattr(graph, "alternatives", {})
    for i,edge in enumerate(graph.links):
        if i in alternatives:
            edge["candidates"] = [keys[k] for k in alternatives[i]]
        edge["source"] = keys[edge["source"]]
        edge["target"] = keys.get(edge["target"])
    if hasattr(graph, "profiles"):
        graph.entry = keys.get(graph.entry)
        graph.profiles = remap(graph.profiles)
        graph.symbols = remap(graph.symbols)
        return
    graph.parent = {keys[k]:keys[v] for k,v in owners.items()}
    graph.keys = remap(graph.keys)
    graph.manifests = {p:remap(m) for p,m in graph.manifests.items()}
    graph.bindings = defaultdict(list, { (keys.get(k,k), name):[keys.get(v, v) for v in values]
                                        for (k,name), values in graph.bindings.items() })
    for table in (graph.exports, graph.tokens, graph.styles):
        for k, values in table.items():
            table[k] = [keys.get(v,v) for v in values]
    graph.refs = [(keys[k], line, verb, kind, keys.get(v,v) if kind in ("node","fetch") else v, detail)
                  for k,line,verb,kind,v,detail in graph.refs]


def role_evidence(nodes, links):
    for occurrence, edge in enumerate(links):
        edge["occurrence"] = occurrence
        status = resolution(edge)
        edge.update(status=status, evidence="static")
        if status != "resolved":
            continue
        if edge["verb"] == "emits":
            item, role = nodes[edge["source"]], "emitter"
        elif edge["verb"] in ("connects", "handles"):
            item, role = nodes[edge["target"]], "listener"
        elif edge["verb"] == "requests":
            item = nodes[edge["target"]]
            role = "server request" if edge.get("server") or nodes[edge["source"]].get("handler") else "request"
        else:
            continue
        roles = item.setdefault("roles", {})
        roles.setdefault(role, dict(path=edge["path"], line=edge["line"], verb=edge["verb"]))


class WebIndex:
    catalog_types = KINDS

    def seal(self, namespace, version):
        # Entries are immutable tuples. Hold references, never serialize syntax trees.
        self._entries = self.parsed.copy()
        self._namespace = namespace
        self.version = version

    def reusable(self, namespace):
        entries = getattr(self, "_entries", None)
        return (getattr(self, "_namespace", None) == namespace
                and isinstance(getattr(self, "version", None), str)
                and isinstance(entries, dict) and isinstance(getattr(self, "parsed", None), dict)
                and self.parsed.keys() == entries.keys()
                and all(self.parsed[p] is entry and not (
                    hasattr(entry[1], "root_node") and entry[1].root_node.has_changes)
                        for p, entry in entries.items()))

    def cached(self, previous, path, raw, parse):
        stamp = digest(raw)
        record = previous.parsed.get(path) if previous else None
        if record and record[0] == stamp:
            self.reused += 1
        else:
            record = (stamp, parse(raw))
        self.parsed[path] = record
        return record[1]

    def __init__(self, sources, previous=None):
        self.missing = {}
        self.alternatives = {}
        self.effects = effects.Effects()
        self.inline = {}
        self.http_calls = {}
        self.wrappers = defaultdict(list)
        self.props = {}
        self.prop_params = {}
        self.forwarded = {}
        self.src_alias = sources.get("tsconfig.json") == b"src"
        self.clipped = False
        self.parsed, self.reused = {}, 0
        self.client_modules = set()
        self.nodes, self.files, self.parent = {}, {}, {}
        self.bindings, self.exports, self.styles = defaultdict(list), defaultdict(list), defaultdict(list)
        self.refs, self.errors, self.links = [], [], []
        self.columns = []
        self.scope_parent, self.ref_scope, self.current_scope = {}, {}, None
        self.methods = defaultdict(list)
        self.var_scopes = set()
        self.barrels = defaultdict(list)
        self.overloads = set()
        self.overload_names = set()
        self.semantic = {"mode":"syntax", "reason":"TypeScript helper not configured"}
        self.tokens, self.keys, self.manifests = defaultdict(list), {}, {}
        self.images, self.source = {}, {}
        for path, raw in sources.items():
            if path == "tsconfig.json":
                if raw == b"invalid":
                    self.errors.append(path)
                continue
            ext = PurePosixPath(path).suffix.lower()
            if ext == ".vue":
                from .vue import parse, index_component
                try:
                    component = self.cached(previous, path, raw, parse)
                except KeyError as exc:
                    self.unavailable(path, str(exc.args[0]))
                    continue
                index_component(self, path, raw, component)
                continue
            if ext in FONTS:
                self.files[path] = self.add(path,None,"font",PurePosixPath(path).name)
                continue
            if ext in IMAGES:
                self.files[path] = self.add(path, None, "image", PurePosixPath(path).name)
                self.images[path] = raw
                continue
            if PurePosixPath(path).name == "package.json":
                module = self.files[path] = self.add(path, None, "manifest", "package.json")
                self.manifests[path] = {}
                try:
                    for name, version, section in declarations(raw):
                        key = self.add(path, None, "package", name)
                        self.nodes[key].update(version=version, section=section)
                        self.manifests[path][name] = key
                        self.ref(module, None, "declares", "node", key, section)
                except (ValueError, RecursionError):
                    self.errors.append(path)
                continue
            if ext not in _parsers():
                self.unavailable(path, ext)
                continue
            root = self.cached(previous, path, raw, _parsers()[ext].parse).root_node
            if ext == ".css" and root.has_error:
                # The grammar rejects leading ../ in unquoted url(). Preserve spans for the original URL.
                masked = re.sub(rb"(?<=url\()(\.{1,2})(?=/)", lambda m: b"_"*len(m[0]), raw)
                root = _parsers()[ext].parse(masked).root_node
            # Keep values and query strings out of browser evidence.
            module = self.add(path, root, "file", PurePosixPath(path).name)
            self.files[path] = module
            if root.has_error:
                self.errors.append(path)
                continue
            if ext in SCRIPT:
                for stmt in root.named_children:
                    if stmt.type in ("comment", "hash_bang_line"):
                        continue
                    if stmt.type != "expression_statement":
                        break
                    expr = next((child for child in stmt.named_children if child.type != "comment"), None)
                    if expr is None or expr.type != "string":
                        break
                    if literal(expr) == "use client":
                        self.client_modules.add(path)
                        break
                self.script(path, module, root)
            else:
                self.markup(path, module, root, ext, raw)

    def unavailable(self, path, ext):
        self.errors.append(path)
        self.missing[path] = ext+" parser unavailable"
        self.files[path] = self.add(path, None, "file", PurePosixPath(path).name)

    def add(self, path, node, kind, name):
        if len(self.nodes) >= MAX_NODES:
            raise MapError("web_limit")
        key = digest(encode([path, node.start_byte if node else 0, kind, name]))
        self.nodes[key] = dict(id=key, path=path, line=node.start_point.row+1 if node else None,
                               name=name[:120], _name=name, type=kind, kind="web")
        if node and kind in ("function","component","method","class","record","struct","interface"):
            vars(self).setdefault("logic_nodes",{})[key] = node
        if node and kind in ("function", "class", "component", "interface", "record", "struct"):
            lines = [line.strip() for line in node.text.splitlines() if line.strip()]
            self.nodes[key]["witness"] = digest(b"\n".join(lines))
        return key

    def ref(self, owner, node, kind, ref_type, value, detail=""):
        if len(self.refs) >= MAX_REFS:
            self.clipped = True
            return
        line = node if isinstance(node, int) else node.start_point.row+1 if node else None
        self.ref_scope[len(self.refs)] = self.current_scope or owner
        if kind in ("styles","shows","references") and self.nodes[owner]["type"]=="method":
            owner = self.parent[owner]
        self.columns.append(node.start_point.column if node and not isinstance(node, int) else None)
        self.refs.append((owner, line, kind, ref_type, value, detail))

    def control(self, owner, tag, name):
        if name not in ("button","input","select","textarea","form","a"):
            return owner
        key = self.add(self.nodes[owner]["path"],tag,"control",name)
        self.parent[key] = owner
        self.ref(owner,tag,"renders","node",key)
        return key

    def markup(self, path, module, root, ext, raw):
        owners = {}
        for node in walk(root):
            if ext == ".css":
                if node.type == "class_selector":
                    name = next((text(c) for c in node.named_children if c.type == "class_name"), "")
                    if name:
                        key = self.add(path, node, "selector", "."+name)
                        self.styles[path, name].append(key)
                        if node.parent.type == "selectors" and len(node.parent.named_children) == 1:
                            owners[node.parent.parent] = key
                        self.ref(module, node, "defines", "node", key)
                elif node.type == "declaration":
                    prop = node.named_children[0]
                    name = text(prop)
                    rule = node.parent.parent
                    owner = owners.get(rule, module)
                    if name.startswith("--"):
                        key = self.add(path, prop, "design token", name)
                        self.tokens[path, name].append(key)
                        self.ref(owner, node, "defines", "node", key)
                        owner = key
                    for call in walk(node):
                        if call.type != "call_expression" or len(call.named_children) != 2:
                            continue
                        func, args = call.named_children
                        if text(func) == "var" and args.named_children:
                            self.ref(owner, call, "uses", "token", text(args.named_children[0]))
                        elif text(func) == "url":
                            value = raw[args.start_byte+1:args.end_byte-1].decode().strip()
                            if value[:1] in ('"', "'") and value[-1:] == value[:1]:
                                value = value[1:-1]
                            self.ref(owner, call, "shows", "path" if value.lower().endswith(FONTS) else "image", value)
                elif node.type == "import_statement":
                    self.ref(module, node, "imports", "path", literal(node.named_children[0]))
            elif node.type in ("start_tag", "self_closing_tag"):
                tag = text(node.named_children[0]).lower()
                attrs = {text(a.named_children[0]).lower(): a.named_children[-1]
                         for a in node.named_children if a.type == "attribute" and len(a.named_children) > 1}
                control = self.control(module,node,tag)
                for prop, value in attrs.items():
                    if prop.startswith("on"):
                        self.ref(control,value,"handles","html",literal(value),prop)
                if tag == "img" and "src" in attrs:
                    src = attrs["src"]
                    self.ref(module, src, "shows", "image", literal(src) or
                             (text(src) if src.type == "attribute_value" else ""))
                if tag == "script" and "src" in attrs:
                    self.ref(module, node, "loads", "path", literal(attrs["src"]),
                             "Nonclassic script" if "type" in attrs and literal(attrs["type"]) not in ("text/javascript","application/javascript") else "")
                if tag == "link" and literal(attrs.get("rel")).lower() == "stylesheet":
                    self.ref(module, node, "imports", "path", literal(attrs.get("href")))
                for name in literal(attrs.get("class")).split():
                    self.ref(module, node, "styles", "style", name)

    def script(self, path, module, root):
        writes = []
        local_fetch = local_fetch_calls(root)
        local_env = local_fetch_calls(root,"process") if b"process.env" in root.text else set()
        hooks = (local_fetch_calls(root,"useState") | local_fetch_calls(root,"React")) if b"useState" in root.text else set()
        pending = [(root, module, module)]
        while pending:
            node, owner, scope = pending.pop()
            kind = node.type
            if kind in ("statement_block", "for_statement", "for_in_statement", "catch_clause", "switch_body"):
                inner = (path, node.start_byte, kind)
                self.scope_parent[inner] = scope
                scope = inner
                if kind in ("catch_clause", "for_in_statement"):
                    pattern = field(node, "parameter" if kind=="catch_clause" else "left")
                    local = scope
                    if text(field(node, "kind")) == "var":
                        while local != module and local not in self.var_scopes:
                            local = self.scope_parent.get(local, module)
                    if pattern and (kind=="catch_clause" or field(node,"kind")):
                        for part in walk(pattern):
                            if part.type in ("identifier","shorthand_property_identifier_pattern"):
                                self.bindings[local, text(part)].append(None)
            self.current_scope = scope
            if kind in ("function_signature","method_signature"):
                self.overload_names.add(text(field(node,"name")))
                self.overloads.add((scope, text(field(node,"name"))))
            if kind == "export_statement":
                spec = literal(field(node, "source"))
                for clause in node.named_children:
                    if clause.type == "export_clause":
                        for entry in clause.named_children:
                            original = text(field(entry,"name"))
                            exported = text(field(entry,"alias")) or original
                            if original and not any(c.type=="type" for c in (*node.children,*entry.children)):
                                self.barrels[path,exported].append((spec, original))
                if spec:
                    self.ref(module,node,"imports","path",spec)
            if kind == "import_statement":
                spec = literal(field(node, "source"))
                self.ref(module, node, "imports", "path", spec)
                if any(c.type=="type" for c in node.children):
                    continue
                for clause in node.named_children:
                    if clause.type != "import_clause":
                        continue
                    for part in clause.named_children:
                        if part.type == "identifier":
                            self.bindings[module, text(part)].append((spec, "default"))
                        elif part.type == "namespace_import":
                            self.bindings[module, text(part.named_children[-1])].append(None)
                        elif part.type == "named_imports":
                            for item in part.named_children:
                                if item.type == "import_specifier" and not any(c.type=="type" for c in item.children):
                                    name = text(field(item, "name"))
                                    alias = text(field(item, "alias")) or name
                                    self.bindings[module, alias].append((spec, name))
                continue
            binding_scope = scope
            if kind == "variable_declarator" or node.parent and node.parent.type == "variable_declarator":
                declaration_node = node if kind == "variable_declarator" else node.parent
                if declaration_node.parent.type == "variable_declaration":
                    while binding_scope != module and binding_scope not in self.var_scopes:
                        binding_scope = self.scope_parent.get(binding_scope, module)
            if kind == "variable_declarator":
                name, value = field(node, "name"), field(node, "value")
                if (name.type == "array_pattern" and value and value not in hooks and value.type == "call_expression"
                        and text(field(value, "function")) in ("useState", "React.useState")):
                    state = None
                    for part in name.named_children:
                        if part.type == "identifier":
                            key = self.add(path, part, "state binding", text(part))
                            self.parent[key] = owner
                            self.bindings[binding_scope, text(part)].append(key)
                            if state is None:
                                state = key
                            else:
                                self.effects.setters[key] = state
                            self.ref(owner, part, "binds", "node", key)
                elif name.type == "identifier" and not (value and value.type in ("arrow_function", "function_expression")):
                    self.bindings[binding_scope, text(name)].append(None)
                    self.effects.local(binding_scope,text(name),name,owner)
                    if value and value.type in ("call_expression","await_expression","identifier"):
                        self.effects.use(self,binding_scope,owner,name,"assigns")
                elif name.type in ("object_pattern","array_pattern"):
                    for part in walk(name):
                        if part.type in ("identifier","shorthand_property_identifier_pattern"):
                            self.bindings[binding_scope,text(part)].append(None)
            if (node not in local_env and kind in ("member_expression", "subscript_expression") and
                    text(field(node, "object")) in ("process.env", "import.meta.env")):
                name = text(field(node, "property")) or literal(field(node, "index"))
                if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,119}", name):
                    if name not in self.keys:
                        self.keys[name] = self.add(path, node, "environment key", name)
                    self.ref(owner, node, "references", "node", self.keys[name])
                else:
                    self.ref(owner, node, "references", "dynamic", "", "dynamic key")
            if kind=="return_statement" and node.named_children:
                self.effects.use(self,scope,owner,node.named_children[0],"returns")
            if kind=="jsx_expression" and node.parent.type=="jsx_element" and node.named_children:
                self.effects.use(self,scope,owner,node.named_children[0],"displays")
            if kind in ("assignment_expression","augmented_assignment_expression","for_in_statement") and not field(node,"kind"):
                left = field(node,"left")
                if left and left.type=="identifier" and kind!="for_in_statement":
                    self.effects.use(self,scope,owner,left,"writes")
                if left and left.type in ("identifier","array_pattern","object_pattern"):
                    for part in walk(left):
                        if part.type in ("identifier","shorthand_property_identifier_pattern"):
                            writes.append((scope,text(part)))
            if kind in ("function_declaration", "generator_function_declaration", "generator_function", "arrow_function", "function_expression", "class_declaration", "class", "method_definition"):
                declaration = node
                if kind != "function_declaration" and node.parent.type == "variable_declarator":
                    declaration = node.parent
                label = field(declaration, "name")
                name = text(label) if label and label.type not in ("array_pattern","object_pattern") else ""
                if kind=="method_definition" and field(declaration,"name").type not in ("property_identifier","private_property_identifier"):
                    name = "Computed method"
                wrapper = declaration.parent
                if wrapper.type in ("lexical_declaration", "variable_declaration"):
                    wrapper = wrapper.parent
                exporting = wrapper.type == "export_statement"
                default = exporting and any(c.type == "default" for c in wrapper.children)
                if node in self.inline:
                    owner = scope = self.inline.pop(node)
                    self.scope_parent[scope] = self.current_scope
                elif name or default:
                    is_class = kind in ("class", "class_declaration")
                    category = "class" if is_class else "component" if name[:1].isupper() else "function"
                    if kind == "method_definition":
                        category = "method"
                    key = self.add(path, node, category, name or "default")
                    label = field(declaration, "name")
                    if label:
                        self.nodes[key]["name_span"] = [label.start_byte,label.end_byte]
                    self.scope_parent[key] = scope
                    # A unique named function keeps its identity when its arguments change.
                    if (exporting and not default and category == "component" and name in {"GET","PUT","POST","PATCH","DELETE","OPTIONS","HEAD"}
                            and http_edges.route_file(path)
                            and kind == "function_declaration"):
                        self.nodes[key].update(type="function", handler=True)
                    if is_class:
                        for heritage in node.named_children:
                            if heritage.type == "class_heritage" and heritage.named_children:
                                base = heritage.named_children[0]
                                if base.type == "extends_clause":
                                    base = field(base, "value")
                                if base and base.type != "implements_clause":
                                    self.ref(key, base, "extends", "binding",
                                             text(base) if base.type == "identifier" else "")
                    self.parent[key] = owner
                    if category=="method":
                        self.nodes[key]["static"] = any(c.type=="static" for c in node.children)
                        self.methods[owner,name].append(key)
                    elif name:
                        self.bindings[binding_scope, name].append(key)
                    if exporting:
                        self.exports[path, "default" if default else name].append(key)
                    self.ref(owner, node, "defines", "node", key)
                    owner = scope = key
                    if kind in ("function_expression","generator_function") and field(node,"name"):
                        self.bindings[scope,text(field(node,"name"))].append(key)
                else:
                    inner = (path,node.start_byte,kind)
                    self.scope_parent[inner] = scope
                    scope = inner
                if kind not in ("class","class_declaration"):
                    self.var_scopes.add(scope)
                params = field(node, "parameters") or field(node, "parameter")
                if params:
                    first = params.named_children[0] if params.type=="formal_parameters" and params.named_children else params
                    first = field(first,"pattern") or first
                    if scope==owner and first.type=="identifier":
                        self.prop_params[owner,text(first)] = "*"
                    elif scope==owner and first.type=="object_pattern":
                        for prop_node in first.named_children:
                            if prop_node.type=="shorthand_property_identifier_pattern":
                                self.prop_params[owner,text(prop_node)] = text(prop_node)
                            elif prop_node.type=="pair_pattern" and field(prop_node,"value").type=="identifier":
                                self.prop_params[owner,text(field(prop_node,"value"))] = text(field(prop_node,"key"))
                    for part in walk(params):
                        if part.type in ("identifier", "shorthand_property_identifier_pattern"):
                            self.bindings[scope, text(part)].append(None)
            elif kind in ("jsx_opening_element", "jsx_self_closing_element"):
                name = text(field(node, "name"))
                control = self.control(owner,node,name)
                render = len(self.refs)
                if name[:1].isupper():
                    self.ref(owner, node, "renders", "binding", name)
                for attr in node.named_children:
                    if attr.type != "jsx_attribute" or len(attr.named_children) < 2:
                        continue
                    prop, value = text(attr.named_children[0]), attr.named_children[-1]
                    if prop == "src" and name == "img":
                        arg = value.named_children[0] if value.type == "jsx_expression" and value.named_children else value
                        if arg.type == "identifier":
                            self.ref(owner, attr, "shows", "binding", text(arg))
                        else:
                            self.ref(owner, attr, "shows", "image", literal(arg))
                    elif prop in ("className", "class"):
                        for cls in literal(value).split() or [""]:
                            self.ref(owner, attr, "styles", "style", cls)
                    elif prop.startswith("on") and prop[2:3].isupper():
                        handler = value.named_children[0] if value.named_children else None
                        # A later spread or duplicate can replace this prop.
                        if any(a.start_byte>attr.start_byte and (a.type=="jsx_expression" or
                               a.type=="jsx_attribute" and text(a.named_children[0])==prop)
                               for a in node.named_children):
                            self.ref(control,attr,"handles","dynamic","","Possible override")
                            continue
                        if name[:1].isupper():
                            self.props[len(self.refs)] = render
                        if handler and handler.type in ("arrow_function","function_expression"):
                            key = self.add(path,handler,"function",prop)
                            self.inline[handler] = key
                            self.parent[key] = owner
                            self.ref(control,attr,"handles","node",key,prop)
                            continue
                        if handler and not name[:1].isupper():
                            base = text(field(handler,"object")) if handler.type=="member_expression" else text(handler)
                            param = self.prop_params.get((owner,base))
                            if param=="*" and handler.type=="member_expression":
                                self.forwarded[len(self.refs)] = (owner,text(field(handler,"property")),base)
                            elif param and param!="*" and handler.type=="identifier":
                                self.forwarded[len(self.refs)] = (owner,param,base)
                        self.ref(control, attr, "handles", "binding",
                                 text(handler) if handler and handler.type == "identifier" else "", prop)
                    elif value.type == "jsx_expression" and len(value.named_children) == 1:
                        arg = value.named_children[0]
                        if arg.type == "identifier":
                            self.ref(owner, attr, "passes", "binding", text(arg), prop)
            elif kind == "call_expression":
                func, args = field(node, "function"), field(node, "arguments")
                if func.type=="await_expression" and field(node,"type_arguments") and func.named_child_count==1:
                    func = func.named_children[0]
                name = text(func)
                call_index = len(self.refs)
                if self.effects.call(self,scope,owner,node,name,args):
                    pass
                elif name == "fetch" and node in local_fetch:
                    self.ref(owner, node, "calls", "dynamic", "", "Local fetch binding · HTTP unverified")
                elif name == "fetch":
                    arg = args.named_children[0] if args and args.named_children else None
                    absolute = literal(arg).lower().startswith(("https://","http://"))
                    route = "External service" if absolute else http_edges.relative(literal(arg))
                    self.wrappers[owner].append(http_edges.wrapper(node,args.named_children))
                    if route:
                        key = self.add(path, node, "request", route)
                        self.parent[key] = owner
                        # Same route, different operation. Keep option tokens private
                        # and omit trivia so a reformat does not move a saved note.
                        options = args.named_children[1:]
                        tokens = [(part.type, text(part)) for opt in options for part in walk(opt)
                                  if not part.named_child_count and part.type != "comment"]
                        self.nodes[key]["_scope"] = digest(encode(tokens)) if options else "GET"
                        self.nodes[key]["http_method"] = http_edges.method(args.named_children)[0]
                        self.ref(owner, node, "requests", "fetch", key)
                    else:
                        self.ref(owner, node, "requests", "dynamic", "")
                elif name not in ("React.useState", "useState"):
                    boundary = node.parent
                    while boundary and boundary.type not in ("method_definition","function_expression","function_declaration","generator_function","generator_function_declaration"):
                        boundary = boundary.parent
                    if (name.startswith("this.") and name.count(".")==1 and self.nodes[owner]["type"]=="method"
                            and boundary and boundary.type=="method_definition"):
                        self.ref(owner,node,"calls","method",name[5:])
                    else:
                        detail = "Computed property" if func.type == "subscript_expression" else ""
                        if func.type=="identifier" and len(self.refs)<MAX_REFS:
                            self.http_calls[len(self.refs)] = node
                        self.ref(owner, node, "calls", "binding", name if func.type == "identifier" else "", detail)
                if len(self.refs)>call_index:
                    self.effects.guards[call_index] = effects.guards(node)
                if args:
                    for position,arg in enumerate(args.named_children[:8],1):
                        self.effects.use(self,scope,owner,arg,"reads","Argument "+str(position))
            pending.extend((child, owner, scope) for child in reversed(node.named_children))
        # Reassignment invalidates both lexical references and direct exports.
        for at, name in writes:
            while at:
                options = self.bindings.get((at,name))
                if options:
                    options.append(None)
                    self.overloads.add((at,name))
                    break
                at = self.scope_parent.get(at,self.parent.get(at))
        self.current_scope = None

    def module(self, path, spec):
        if not spec or "\\" in spec or spec.startswith("//") or ":" in spec:
            return None
        if self.src_alias and spec.startswith("@/") and path.endswith(SCRIPT + (".vue",)):
            if ".." in spec.split("/"):
                return None
            path, spec = "src/index.ts", "./" + spec[2:]
        if not path.endswith((".html", ".css")) and not spec.startswith(("./", "../")):
            return None
        name = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
        if name.startswith("/") or name.startswith("../"):
            return None
        if name in self.files:
            return name
        if path.endswith((".html", ".css")):
            return None
        matches = [base+ext for base in (name, name+"/index") for ext in SCRIPT if base+ext in self.files]
        return matches[0] if len(matches) == 1 else None

    def binding(self, owner, name, depth=0):
        if depth > 16:
            return None
        while owner:
            if (owner,name) in self.overloads:
                return None
            options = self.bindings.get((owner, name))
            if options:
                if len(options) != 1:
                    return None
                value = options[0]
                if isinstance(value, tuple):
                    spec, imported = value
                    source = self.nodes[owner]["path"]
                    if not spec.startswith(("./", "../")) and not (self.src_alias and spec.startswith("@/")):
                        return library(source, spec, self.manifests)
                    path = self.module(source, spec)
                    if path in self.images and imported == "default":
                        return self.files[path]
                    for _ in range(16):
                        choices = self.exports.get((path, imported), [])
                        hops = self.barrels.get((path, imported), [])
                        if len(choices)+len(hops)!=1:
                            return None
                        if choices:
                            return None if (self.files[path],imported) in self.overloads else choices[0]
                        spec, imported = hops[0]
                        if not spec:
                            return self.binding(self.files[path], imported, depth+1)
                        path = self.module(path,spec)
                    return None
                return value
            owner = self.scope_parent.get(owner, self.parent.get(owner))
        return None

    def resolve(self):
        scripts = defaultdict(set)
        sheets = defaultdict(set)
        for path in self.files:
            if path.lower().endswith(".vue"):
                sheets[path].add(path)
        for owner, _, _, kind, value, hint in self.refs:
            if kind == "path":
                path = self.nodes[owner]["path"]
                sheet = self.module(path, value)
                if sheet and sheet.endswith(".js") and not hint:
                    scripts[path].add(sheet)
                if sheet and sheet.endswith(".css"):
                    sheets[path].add(sheet)
        roots = http_edges.app_roots(self.files)
        global_css = defaultdict(set)
        for path, direct in sheets.items():
            if re.fullmatch(r"(?:.*/)?app/layout\.[jt]sx?",path):
                global_css[http_edges.nearest(path,roots)].update(direct)

        def expand(start):
            seen, stack = set(), list(start)
            while stack:
                path = stack.pop()
                if path not in seen:
                    seen.add(path)
                    stack.extend(sheets.get(path,()))
            return seen

        global_css = {root:expand(css) for root,css in global_css.items()}
        sheets = defaultdict(set,{p:expand(v) for p,v in sheets.items()})
        self.links = []
        positions = {}
        for i, (owner, line, verb, kind, value, detail) in enumerate(self.refs):
            inferred = False
            column = self.columns[i]
            path = self.nodes[owner]["path"]
            target = None
            if kind == "node":
                target = value
            elif kind == "path":
                target = self.files.get(self.module(path, value))
                if not target and path.endswith(SCRIPT + (".vue",)):
                    target = library(path, value, self.manifests)
                if not target and local_image(path, value):
                    detail = "Image not found"
            elif kind == "html":
                match = re.fullmatch(r"\s*([\w$]+)\(\s*\)\s*;?\s*", value)
                if match:
                    found = [self.binding(self.files[p],match[1]) for p in scripts[path]]
                    found = [k for k in found if k]
                    if len(found)==1:
                        target = found[0]
                    elif found:
                        self.alternatives[len(self.links)] = sorted(found)
                        detail = "Ambiguous handler"
            elif kind == "image":
                name = local_image(path, value)
                if name:
                    target = self.files.get(name)
                    if not target:
                        detail = "Image not found"
            elif kind == "token":
                found = [k for css in sheets[path] | {path} for k in self.tokens.get((css, value), [])]
                if len(found) == 1:
                    target = found[0]
            elif kind == "method":
                options = self.methods.get((self.parent[owner],value), [])
                if (self.parent[owner],value) in self.overloads:
                    detail = "Ambiguous overload"
                elif len(options)==1 and self.nodes[options[0]]["static"]==self.nodes[owner]["static"]:
                    target = options[0]
            elif kind in ("store","value"):
                target = self.effects.target(self,self.ref_scope[i],value,kind,path)
                if kind=="value" and not target:
                    continue
            elif kind in ("binding", "state"):
                target = self.binding(self.ref_scope[i], value)
                if not target and value and value in self.overload_names:
                    detail = "Ambiguous overload"
                if verb == "shows" and target and self.nodes[target]["type"] != "image":
                    target = None
                if target and self.nodes[target]["type"] == "package":
                    detail = verb+" "+value
                    verb = "uses"
                if kind == "state" and (not target or self.nodes[target]["type"] != "state binding"):
                    continue
            elif kind == "style":
                global_set = global_css.get(http_edges.nearest(path,roots),set())
                found = [k for css in sorted(sheets[path] | global_set) for k in self.styles.get((css, value), [])]
                if len(found)==1 and self.nodes[found[0]]["path"] not in sheets[path]:
                    inferred = True
                    detail = "Possible global selector via application layout"
                if len(found) == 1:
                    target = found[0]
                elif found:
                    self.alternatives[len(self.links)] = sorted(found)[:20]
                    detail = "Ambiguous · ."+value[:100]
            elif kind == "fetch":
                target = value
            positions[i] = len(self.links)
            self.links.append(dict(source=owner, target=target, verb=verb, detail=detail,
                                   path=path, line=line, column=column))

            if inferred:
                self.links[-1]["candidate"] = True

        supplied = defaultdict(set)
        for ref, render in self.props.items():
            if ref in positions and render in positions:
                callback, component = self.links[positions[ref]],self.links[positions[render]]["target"]
                if callback["target"] and component:
                    supplied[component,callback["detail"]].add(callback["target"])
        for ref, (component,prop,base) in self.forwarded.items():
            if ref not in positions:
                continue
            scope = self.ref_scope[ref]
            while scope and scope!=component and not self.bindings.get((scope,base)):
                scope = self.scope_parent.get(scope)
            if scope!=component or self.bindings.get((component,base))!=[None]:
                continue
            ref = positions[ref]
            edge = self.links[ref]
            choices = supplied[component,prop]
            if len(choices)==1:
                edge.update(target=next(iter(choices)),candidate=True,detail="Possible prop · "+prop)
            elif choices:
                self.alternatives[ref] = sorted(choices)[:20]
                edge.update(detail="Ambiguous callback")
        self.effects.annotate(self,positions)
        http_edges.resolve(self,positions)
        stabilize(self)
        role_evidence(self.nodes, self.links)
        consumers = defaultdict(set)
        for link in self.links:
            if link["target"] and link["verb"] not in ("defines", "declares", "contains"):
                consumers[link["target"]].add(link["source"])
        self.resources = []
        for item in self.nodes.values():
            if item["type"] in self.catalog_types:
                item["uses"] = len(consumers[item["id"]])
                self.resources.append(item)
        self.resources.sort(key=lambda i: (i["type"], i["name"], i["path"]))

    def view(self, key, revision, offset, omitted, port=None, lens=None, witness=None, site_offset=0):
        if key is None:
            entries = ("src/app/page.tsx", "src/app/layout.tsx", "index.html", "src/main.tsx", "src/App.tsx")
            key = next((self.files[p] for p in entries if p in self.files), next(iter(self.files.values()), None))
        if key not in self.nodes:
            raise MapError("unknown_reference")
        focus = self.nodes[key]
        groups = defaultdict(list)
        design = set()
        for link in self.links:
            if key != link["source"] and (key != link["target"] or link.get("forward_only")):
                continue
            if port and link["verb"]!=port:
                continue
            pair = (link["source"], link["target"], link["verb"], resolution(link))
            if port and link["target"]:
                pair = (*pair, len(groups))
            elif not link["target"]:
                pair = (key, "unknown:"+str(revision)+":"+str(len(groups)), link["verb"], resolution(link))
            groups[pair].append(link)
            peer = self.nodes.get(link["target"] if link["source"]==key else link["source"],{})
            if link["verb"] in ("styles","shows") or peer.get("type") in ("font","selector","image","design token") or peer.get("path","").endswith(".css"):
                design.add(pair)
        mixed = bool(design and len(design)<len(groups) and focus["type"] in ("component","function","control","method","file") and not focus["path"].endswith(".css"))
        all_groups = len(groups)
        all_sites = sum(map(len,groups.values()))
        if mixed and lens:
            groups = {pair:v for pair,v in groups.items() if (pair in design)==(lens=="design")}
        counts = dict(groups=all_groups,sites=all_sites,filtered_groups=all_groups-len(groups),
                      filtered_sites=all_sites-sum(map(len,groups.values())),
                      unsupported_sites=sum(len(g) for k,g in groups.items() if k[3]=="unsupported"))
        if witness is not None:
            groups = {pair:g for pair,g in groups.items() if g[0]["occurrence"]==witness}
            if not groups or site_offset>=len(next(iter(groups.values()))):
                raise MapError("invalid_scope")
            offset = 0
        items = {key: dict(focus, anchor=True)}
        edges = []
        def priority(pair):
            src, dst, verb, status = pair[:4]
            peer = self.nodes.get(src if dst == key else dst, {})
            first = groups[pair][0]
            role = next(iter(peer.get("roles", {})), peer.get("type",""))
            # A scene's own scripts and instances are the application.
            # Incoming test loaders remain available on subsequent pages.
            if focus["type"]=="scene" and src==key and verb in ("attaches","instances","contains") and status=="resolved":
                tier = 0
            elif focus["type"]=="scene" and dst==key and verb=="loads":
                tier = 2 if status=="resolved" else 3
            elif verb in ("starts","connects","emits","handles","loads") and status=="resolved":
                tier = 0
            elif peer.get("name")=="Program" and role=="class":
                tier = 0
            elif verb in ("requests","calls","possible route","starts","connects","emits","handles","loads","signals"):
                tier = 1 if status=="resolved" else 2
            elif pair in design or verb in ("shows","uses","styles"):
                tier = 4
            else:
                tier = 3
            return tier, role, peer.get("path",""), peer.get("line") or 0, first["path"], first["line"] or 0, first.get("column") or 0, verb, first.get("detail",""), src, dst

        # Interleave roles within a tier before slicing so page boundaries never lose peers.
        role_counts = defaultdict(int)
        ranked = []
        for pair in sorted(groups,key=priority):
            tier,role,*rest = priority(pair)
            ranked.append(((tier,role_counts[tier,role],*rest,role),pair))
            role_counts[tier,role] += 1
        for _,pair in sorted(ranked,key=lambda row:row[0])[offset:offset+8]:
            src, dst, verb, status = pair[:4]
            links = groups[pair]
            other = src if dst == key else dst
            first = links[0]
            if other not in items:
                items[other] = self.nodes.get(other) or dict(
                    id=other, name=first["detail"] or first["verb"], kind="web", type="Unresolved",
                    path=first["path"], line=first["line"], unresolved=True)
            sites = []
            for link in links[site_offset:site_offset+12]:
                lines = self.source.get(link["path"])
                peer = self.nodes.get(link["target"], {})
                if link.get("connection"):
                    source = link["detail"]
                elif link["path"].endswith((".tscn",".tres","project.godot")) and link["verb"] in (
                        "starts","attaches","instances","contains","uses","autoloads"):
                    source = link["verb"]+" "+peer.get("name",link["detail"] or "unresolved")
                elif link["verb"]=="requests" and peer.get("name","").startswith("/") and not peer.get("via"):
                    source = 'fetch("'+peer["name"]+'") · path only'
                elif lines and link["line"] and peer.get("type") not in KINDS and link["verb"] not in ("imports", "shows"):
                    source = lines[link["line"]-1].strip()
                    if "://" in source or "data:" in source:
                        source = link["verb"]+" "+peer.get("name", "unresolved")
                else:
                    source = link["verb"]+" "+peer.get("name", link["detail"] or "unresolved")
                sites.append(dict(link, code=source[:320], clipped=len(source)>320))
                if link.get("candidates"):
                    sites[-1]["alternatives"] = [
                        dict(id=k, name=self.nodes[k].get("signature",self.nodes[k]["name"])[:160],
                             path=self.nodes[k]["path"], line=self.nodes[k]["line"])
                        for k in link["candidates"]]
            edges.append(dict(source=src, target=dst, kind="web" if status == "resolved" else "unresolved",
                              status=status, verb=verb,
                              label=first["verb"] if len(links)==1 else str(len(links))+" links",
                              sites=sites, size=len(links), guarded=sum(bool(link.get("guard")) for link in links)))
        for item in items.values():
            item["connections"] = sum(item["id"] in (e["source"], e["target"]) for e in edges)
        thumb = preview(focus["path"], self.images[focus["path"]]) if focus["type"] == "image" else None
        return dict(items=list(items.values()), edges=edges, counts=counts, mixed=mixed, total=len(groups), revision=revision, preview=thumb,
                    evidence="static", schema=1, diagnostics=dict(omitted=omitted, invalid=len(self.errors),
                    clipped=self.clipped, hidden_groups=max(0,len(groups)-len(edges)),
                    truncated_sites=sum(e["size"]-len(e["sites"]) for e in edges)),
                    focus=focus, resourceCount=len(self.resources), omitted=omitted,
                    invalid=len(self.errors), broken=focus["path"] in self.errors,
                    files=[dict(id=v, path=k) for k, v in self.files.items()])


def launch_options(store, python_files):
    """Read bounded launch declarations, never evaluate project code."""
    import re
    from xml.parsers.expat import ExpatError
    from .dotnet import project_xml
    choices, web = [], {}
    remaining = 4 << 20
    limited = False

    def offer(layer, path, reason, profile=""):
        if len(choices) >= 128:
            return
        choices.append(dict(layer=layer, path=path, reason=reason, profile=profile,
                            key="launch:"+digest(encode([layer, path, profile]))))

    def inspect(name, path, info):
        nonlocal remaining, limited
        if name.endswith((".csproj", "project.godot")):
            if info.st_size > min(remaining, MAX_FILE) or path.resolve(strict=True) != path:
                limited = True
                return
            remaining -= info.st_size
            try:
                raw = read_bytes(path, MAX_FILE)
                if name.endswith(".csproj"):
                    if project_xml(raw, runnable=True):
                        offer("dotnet", name, "Executable project")
                    return
                section = ""
                for line in raw.decode("utf-8-sig").splitlines():
                    line = line.strip()
                    if line.startswith("["):
                        section = line
                    if section != "[application]":
                        continue
                    match = re.match(r'(run/main_scene(?:\.[\w.-]+)?)\s*=\s*"(?:res|uid)://[^"]+"', line)
                    if match:
                        offer("godot", name, "Godot main scene", match[1])
            except (LookupError, UnicodeError, ValueError, ExpatError, MapError):
                limited = True
            return
        for rank, suffix in enumerate(("src/app/page.tsx","app/page.tsx","src/main.tsx","src/main.jsx","src/main.ts","src/main.js","index.html")):
            if name == suffix or name.endswith("/"+suffix):
                folder = name[:-len(suffix)]
                if rank < web.get(folder, (100,))[0]:
                    web[folder] = (rank, name)
                return

    _sources(store, None, web=inspect)
    for _, path in sorted(web.values()):
        offer("web", path, "Web entry file")
    choices.sort(key=lambda x: (x["path"], x["profile"]))
    tools = {"tools",".tools","scripts","tests","test","build","demo"}
    helpers = all(p.split("/")[0].lower() in tools or
                  PurePosixPath(p).stem.lower().startswith(("build", "setup", "test_", "conftest"))
                  for p in python_files)
    primaries = [x for x in choices if not x["profile"] or x["profile"] == "run/main_scene"]
    # Retain exported builds in the picker, but prefer their source application.
    source_apps = [x for x in primaries if not
                   ({"exports", "export", "publish"} & set(x["path"].lower().split("/")[:-1]))]
    primaries = source_apps or primaries
    preferred = primaries[0] if len(primaries)==1 and helpers and not limited and len(choices)<128 else None
    return dict(options=choices, preferred=preferred, limited=limited or len(choices)>=128)


def bounded_web(sources, previous=None):
    """Retry after overflow using actual file costs. Keep small siblings first."""
    try:
        initial = WebIndex(sources, previous)
        if not initial.clipped or len(sources)==1:
            return initial, sources
    except MapError as exc:
        if str(exc)!="web_limit":
            raise
    costs = []
    for path,raw in sources.items():
        try:
            probe = WebIndex({path:raw}, previous)
            cost = len(probe.nodes)
        except MapError as exc:
            if str(exc)!="web_limit":
                raise
            continue
        costs.append((max(cost/MAX_NODES,len(probe.refs)/max(MAX_REFS,1)),cost,path))
    remaining, active = MAX_NODES, {}
    for _,cost,path in sorted(costs):
        if cost <= remaining:
            active[path] = sources[path]
            remaining -= cost
    if not active or active.keys()=={"tsconfig.json"}:
        raise MapError("web_limit")
    graph = WebIndex(active, previous)
    graph.clipped = True
    return graph, active


class Web:
    def web(self, key=None, revision=None, offset=0, catalog=None, layer="web", coverage_offset=0, http_offset=None, lens=None, port=None, action=False, logic=False, witness=None, site_offset=0, retain=False):
        if (type(offset) is not int or offset < 0 or (key is not None and not isinstance(key, str))):
            raise MapError("invalid_scope")
        adapters = {"web": supported, "dotnet": is_dotnet, "godot": _godot_source}
        if not isinstance(layer, str) or layer not in adapters:
            raise MapError("invalid_scope")
        if type(coverage_offset) is not int or coverage_offset < 0:
            raise MapError("invalid_scope")
        excluded = []
        version, sources, omitted = snapshot(self, adapters[layer], excluded)
        if revision is not None and revision != version:
            raise MapError(layer + "_changed")
        if not sources or sources.keys() == {"tsconfig.json"} or (layer == "godot" and not any(map(is_godot, sources))):
            raise MapError("no_" + layer + "_sources")
        slot = "_" + layer
        graph = getattr(self, slot, None)
        # Launch profiles select a view of one graph. Rebind the entire layer on
        # any manifest or content change, including previously missing targets.
        helpers = ("NODE","TYPESCRIPT") if layer=="web" else ("ROSLYN_PWSH",) if layer=="dotnet" else ()
        parsers = tuple(sorted(_parsers(layer=="dotnet"))) if helpers else ()
        namespace = (self.project.store.binding, layer, INDEX_VERSION, ADAPTERS[layer]["version"],
                     parsers, tuple(os.environ.get("TRACERIBBON_"+k) for k in helpers))
        if not isinstance(graph, WebIndex) or not graph.reusable(namespace):
            graph = None
        if not graph or graph.version != version:
            if layer == "godot":
                from .godot import GodotIndex
                graph = GodotIndex(sources, graph)
            elif layer == "dotnet":
                from .dotnet import DotNetIndex
                graph = DotNetIndex(sources, graph)
            else:
                graph, active = bounded_web(sources, graph)
            graph.resolve()
            if layer == "web":
                from .semantic import typescript
                typescript(graph, active, self.project.store.root)
            if layer == "dotnet":
                from .semantic import roslyn
                roslyn(graph, sources, self.project.store.root)
            if snapshot(self, adapters[layer])[0] != version:
                raise MapError(layer + "_changed")
            graph.excluded = sorted(set(sources)-set(active)) if layer=="web" else []
            graph.seal(namespace, version)
            setattr(self, slot, graph)
        if logic:
            from .outline import describe
            return describe(graph,key)
        if action:
            return action_choices(graph,key,offset) | dict(partial_scope=bool(omitted))
        if http_offset is not None:
            if layer!="web" or type(http_offset) is not int or http_offset<0:
                raise MapError("invalid_scope")
            rows = []
            for link in graph.links:
                if link["verb"]!="possible route":
                    continue
                request = graph.nodes[link["source"]]
                rows.append(dict(id=request["id"],method=request["http_method"],path=request["path"],
                                 line=request["line"],via=request.get("via"),name=request["name"],
                                 status=link["status"]))
            return dict(rows=rows[http_offset:http_offset+24],**graph.http_summary)
        if catalog is not None:
            if not isinstance(catalog, str) or len(catalog) > 120:
                raise MapError("invalid_scope")
            rows = catalog_hits(graph.resources, catalog)
            return dict(resources=rows[offset:offset+32], total=len(rows), revision=version)
        if key and key.startswith("launch:"):
            if self.launch is None:
                self.launch = launch_options(self.project.store, self.index["files"])
            choice = next((c for c in self.launch["options"] if c["key"] == key and c["layer"] == layer), None)
            if not choice:
                raise MapError("unknown_reference")
            path = choice["path"]
            key = (graph.profiles.get((path, choice["profile"])) if layer == "godot"
                   else graph.files.get(path))
            if not key:
                raise MapError("unknown_reference")
        if key and key.startswith("inventory:"):
            key = graph.files.get(key.removeprefix("inventory:"))
            if not key:
                raise MapError("unknown_reference")
        if layer == "godot" and key and key.startswith("godot-file:"):
            # Never open a command argument as a filesystem path.
            key = graph.files.get(key.removeprefix("godot-file:"))
            if key is None:
                raise MapError("unknown_godot_file")
        if key and key.startswith("resource:"):
            key = next((v for k, v in graph.files.items() if key == "resource:"+digest(k.encode())), "")
        if witness is not None:
            if not revision or type(witness) is not int or type(site_offset) is not int or site_offset<0:
                raise MapError("invalid_scope")
            return WebIndex.view(graph,key,version,0,omitted,witness=witness,site_offset=site_offset)
        if port is not None:
            if layer!="godot" or port not in ("emits","connects") or graph.nodes.get(key,{}).get("type")!="signal":
                raise MapError("invalid_scope")
            return WebIndex.view(graph,key,version,offset,omitted,port)
        semantic = getattr(graph,"semantic",None)
        coverage = report(layer,graph.links,graph.errors,excluded+graph.excluded,
                          getattr(graph,"missing",None),semantic,graph.clipped,coverage_offset,
                          getattr(graph,"skipped_ranges",{}))
        if coverage_offset:
            return dict(coverage=coverage)
        if lens not in (None,"behavior","design"):
            raise MapError("invalid_scope")
        retired = bool(retain and key and key not in graph.nodes)
        if retired:
            key,offset = None,0
        page = graph.view(key,version,offset,omitted,lens=lens) if layer=="web" else graph.view(key,version,offset,omitted)
        reset_page = bool(retain and offset and offset>=page["total"])
        if reset_page:
            page = graph.view(key,version,0,omitted,lens=lens) if layer=="web" else graph.view(key,version,0,omitted)
        return page | dict(resetPage=reset_page,retired=retired,excluded_files=len(graph.excluded),http=getattr(graph,"http_summary",None),semantic=semantic,coverage=coverage,
            layer=layer, reused=graph.reused, partial=getattr(graph, "clipped", False))
