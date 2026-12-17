"""Opt-in local web syntax. Never execute workspace code or render raw markup."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys

from .project import _sources
from .resources import IMAGES, KINDS, declarations, library, local_image, preview
from .store import MapError, digest, encode, read_bytes

SCRIPT = (".tsx", ".jsx", ".ts", ".js")
WEB = (*SCRIPT, ".html", ".css")
MAX_FILES, MAX_BYTES, MAX_FILE = 1536, 16 << 20, 512 << 10
MAX_NODES, MAX_REFS = 48000, 96000


def supported(path):
    return path.lower().endswith(WEB + IMAGES + (".vue",)) or PurePosixPath(path).name == "package.json"


def is_godot(path):
    return PurePosixPath(path).name == "project.godot" or path.lower().endswith((".gd", ".tscn", ".tres"))


def _godot_source(path):
    return is_godot(path) or path.endswith(".gd.uid")


def is_dotnet(path):
    return path.lower().endswith((".sln", ".csproj", ".cs"))


def snapshot(app, accept=supported):
    sources, hashes, omitted = {}, {}, []
    total = 0

    def collect(name, path, info):
        nonlocal total
        config = name == "tsconfig.json" and accept is supported
        if not config and not accept(name):
            return
        if len(hashes) >= MAX_FILES or info.st_size > MAX_FILE or total + info.st_size > MAX_BYTES:
            omitted.append(name)
            return
        if path.resolve(strict=True) != path:
            raise MapError("source_changed")
        raw = read_bytes(path, MAX_FILE)
        hashes[name] = digest(raw)
        total += len(raw)
        try:
            if not name.lower().endswith(IMAGES):
                raw.decode("utf-8")
        except UnicodeDecodeError:
            omitted.append(name)
            return
        if config:
            # Only the explicit root alias is supported. Never evaluate config or follow extends.
            try:
                options = json.loads(raw)["compilerOptions"]
                if (options.get("baseUrl", ".") in (".", "./") and
                        options["paths"]["@/*"] in (["./src/*"], ["src/*"])):
                    sources[name] = b"src"
            except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
                pass
        else:
            sources[name] = raw

    version, _ = _sources(app.project.store, None, web=collect)
    if version != app.version["snapshot_id"]:
        raise MapError("source_changed")
    return digest(encode([hashes, omitted])), sources, len(omitted)


@lru_cache(maxsize=2)
def _parsers(dotnet=False):
    local = Path(__file__).resolve().parents[1] / ".venv/web"
    if local.is_dir():
        sys.path.insert(0, str(local))
    try:
        from tree_sitter import Parser, Language
        if dotnet:
            import tree_sitter_c_sharp
            return {".cs": Parser(Language(tree_sitter_c_sharp.language()))}
        import tree_sitter_typescript as ts
        import tree_sitter_javascript as js
        import tree_sitter_html as html
        import tree_sitter_css as css
        grammars = [ts.language_tsx, js.language, ts.language_typescript, js.language,
                    html.language, css.language]
        return {ext: Parser(Language(grammar())) for ext, grammar in zip(WEB, grammars)}
    except (ImportError, ValueError, TypeError) as exc:
        raise MapError("missing_dotnet_parser" if dotnet else "missing_web_parser") from exc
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


class WebIndex:
    catalog_types = KINDS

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
        self.src_alias = sources.get("tsconfig.json") == b"src"
        self.clipped = False
        self.parsed, self.reused = {}, 0
        self.nodes, self.files, self.parent = {}, {}, {}
        self.bindings, self.exports, self.styles = defaultdict(list), defaultdict(list), defaultdict(list)
        self.refs, self.errors, self.links = [], [], []
        self.tokens, self.keys, self.manifests = defaultdict(list), {}, {}
        self.images, self.source = {}, {}
        for path, raw in sources.items():
            if path == "tsconfig.json":
                continue
            ext = PurePosixPath(path).suffix.lower()
            if ext == ".vue":
                from .vue import parse, index_component
                component = self.cached(previous, path, raw, parse)
                index_component(self, path, raw, component)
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
            root = self.cached(previous, path, raw, _parsers()[ext].parse).root_node
            if ext == ".css" and root.has_error:
                # The grammar rejects leading ../ in unquoted url(). Preserve spans for the original URL.
                masked = re.sub(rb"(?<=url\()(\.{1,2})(?=/)", lambda m: b"_"*len(m[0]), raw)
                root = _parsers()[ext].parse(masked).root_node
            # Keep entire lines out of evidence if they may carry fallback values or embedded assets.
            if ext in SCRIPT and not re.search(rb"\benv\b|<svg\b|data:image/|\.svg\b", raw, re.I):
                self.source[path] = raw.decode().split("\n")
            module = self.add(path, root, "file", PurePosixPath(path).name)
            self.files[path] = module
            if root.has_error:
                self.errors.append(path)
                continue
            if ext in SCRIPT:
                self.script(path, module, root)
            else:
                self.markup(path, module, root, ext, raw)

    def add(self, path, node, kind, name):
        if len(self.nodes) >= MAX_NODES:
            raise MapError("web_limit")
        key = digest(encode([path, node.start_byte if node else 0, kind, name]))
        self.nodes[key] = dict(id=key, path=path, line=node.start_point.row+1 if node else None,
                               name=name[:120], type=kind, kind="web")
        return key

    def ref(self, owner, node, kind, ref_type, value, detail=""):
        if len(self.refs) >= MAX_REFS:
            self.clipped = True
            return
        line = node if isinstance(node, int) else node.start_point.row+1 if node else None
        self.refs.append((owner, line, kind, ref_type, value, detail))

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
                            self.ref(owner, call, "shows", "image", value)
                elif node.type == "import_statement":
                    self.ref(module, node, "imports", "path", literal(node.named_children[0]))
            elif node.type in ("start_tag", "self_closing_tag"):
                tag = text(node.named_children[0]).lower()
                attrs = {text(a.named_children[0]).lower(): a.named_children[-1]
                         for a in node.named_children if a.type == "attribute" and len(a.named_children) > 1}
                if tag == "img" and "src" in attrs:
                    src = attrs["src"]
                    self.ref(module, src, "shows", "image", literal(src) or
                             (text(src) if src.type == "attribute_value" else ""))
                if tag == "script" and "src" in attrs:
                    self.ref(module, node, "loads", "path", literal(attrs["src"]))
                if tag == "link" and literal(attrs.get("rel")).lower() == "stylesheet":
                    self.ref(module, node, "imports", "path", literal(attrs.get("href")))
                for name in literal(attrs.get("class")).split():
                    self.ref(module, node, "styles", "style", name)

    def script(self, path, module, root):
        pending = [(root, module)]
        while pending:
            node, owner = pending.pop()
            kind = node.type
            if kind == "import_statement":
                spec = literal(field(node, "source"))
                self.ref(module, node, "imports", "path", spec)
                for clause in node.named_children:
                    if clause.type != "import_clause":
                        continue
                    for part in clause.named_children:
                        if part.type == "identifier":
                            self.bindings[module, text(part)].append((spec, "default"))
                        elif part.type == "named_imports":
                            for item in part.named_children:
                                if item.type == "import_specifier":
                                    name = text(field(item, "name"))
                                    alias = text(field(item, "alias")) or name
                                    self.bindings[module, alias].append((spec, name))
                continue
            if kind == "variable_declarator":
                name, value = field(node, "name"), field(node, "value")
                if (name.type == "array_pattern" and value and value.type == "call_expression"
                        and text(field(value, "function")) in ("useState", "React.useState")):
                    for part in name.named_children:
                        if part.type == "identifier":
                            key = self.add(path, part, "state binding", text(part))
                            self.bindings[owner, text(part)].append(key)
                            self.ref(owner, part, "binds", "node", key)
                elif name.type == "identifier" and not (value and value.type in ("arrow_function", "function_expression")):
                    self.bindings[owner, text(name)].append(None)
            if (kind in ("member_expression", "subscript_expression") and
                    text(field(node, "object")) in ("process.env", "import.meta.env")):
                name = text(field(node, "property")) or literal(field(node, "index"))
                if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,119}", name):
                    if name not in self.keys:
                        self.keys[name] = self.add(path, node, "environment key", name)
                    self.ref(owner, node, "references", "node", self.keys[name])
                else:
                    self.ref(owner, node, "references", "dynamic", "", "dynamic key")
            if kind in ("function_declaration", "arrow_function", "function_expression", "class_declaration", "class"):
                declaration = node
                if kind != "function_declaration" and node.parent.type == "variable_declarator":
                    declaration = node.parent
                name = text(field(declaration, "name"))
                wrapper = declaration.parent
                if wrapper.type in ("lexical_declaration", "variable_declaration"):
                    wrapper = wrapper.parent
                exporting = wrapper.type == "export_statement"
                default = exporting and any(c.type == "default" for c in wrapper.children)
                if name or default:
                    is_class = kind in ("class", "class_declaration")
                    category = "class" if is_class else "component" if name[:1].isupper() else "function"
                    key = self.add(path, node, category, name or "default")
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
                    if name:
                        self.bindings[owner, name].append(key)
                    if exporting:
                        self.exports[path, "default" if default else name].append(key)
                    self.ref(owner, node, "defines", "node", key)
                    owner = key
                params = field(node, "parameters") or field(node, "parameter")
                if params:
                    for part in walk(params):
                        if part.type in ("identifier", "shorthand_property_identifier_pattern"):
                            self.bindings[owner, text(part)].append(None)
            elif kind in ("jsx_opening_element", "jsx_self_closing_element"):
                name = text(field(node, "name"))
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
                        self.ref(owner, attr, "handles", "binding",
                                 text(handler) if handler and handler.type == "identifier" else "", prop)
                    elif value.type == "jsx_expression" and len(value.named_children) == 1:
                        arg = value.named_children[0]
                        if arg.type == "identifier":
                            self.ref(owner, attr, "passes", "binding", text(arg), prop)
            elif kind == "call_expression":
                func, args = field(node, "function"), field(node, "arguments")
                name = text(func)
                if name == "fetch":
                    arg = args.named_children[0] if args and args.named_children else None
                    route = literal(arg)
                    if route.startswith("/") and not route.startswith("//") and "?" not in route and "#" not in route:
                        key = self.add(path, node, "request", route)
                        self.ref(owner, node, "requests", "fetch", key)
                    else:
                        self.ref(owner, node, "requests", "dynamic", "")
                elif name not in ("React.useState", "useState"):
                    self.ref(owner, node, "calls", "binding", name if func.type == "identifier" else "")
                if args:
                    for arg in args.named_children:
                        if arg.type == "identifier":
                            self.ref(owner, arg, "reads", "state", text(arg))
            pending.extend((child, owner) for child in reversed(node.named_children))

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

    def binding(self, owner, name):
        while owner:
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
                    choices = self.exports.get((path, imported), [])
                    return choices[0] if len(choices) == 1 else None
                return value
            owner = self.parent.get(owner)
        return None

    def resolve(self):
        sheets = defaultdict(set)
        for path in self.files:
            if path.lower().endswith(".vue"):
                sheets[path].add(path)
        for owner, _, _, kind, value, _ in self.refs:
            if kind == "path":
                path = self.nodes[owner]["path"]
                sheet = self.module(path, value)
                if sheet and sheet.endswith(".css"):
                    sheets[path].add(sheet)
        self.links = []
        for owner, line, verb, kind, value, detail in self.refs:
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
            elif kind in ("binding", "state"):
                target = self.binding(owner, value)
                if verb == "shows" and target and self.nodes[target]["type"] != "image":
                    target = None
                if target and self.nodes[target]["type"] == "package":
                    detail = verb+" "+value
                    verb = "uses"
                if kind == "state" and (not target or self.nodes[target]["type"] != "state binding"):
                    continue
            elif kind == "style":
                found = [k for css in sheets[path] for k in self.styles.get((css, value), [])]
                if len(found) == 1:
                    target = found[0]
                elif found:
                    detail = "Ambiguous · ."+value[:100]
            elif kind == "fetch":
                scope = owner
                while scope and (scope, "fetch") not in self.bindings:
                    scope = self.parent.get(scope)
                if not scope:
                    target = value
            self.links.append(dict(source=owner, target=target, verb=verb, detail=detail,
                                   path=path, line=line))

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

    def view(self, key, revision, offset, omitted):
        if key is None:
            entries = ("src/app/page.tsx", "src/app/layout.tsx", "index.html", "src/main.tsx", "src/App.tsx")
            key = next((self.files[p] for p in entries if p in self.files), next(iter(self.files.values()), None))
        if key not in self.nodes:
            raise MapError("unknown_reference")
        focus = self.nodes[key]
        groups = defaultdict(list)
        for link in self.links:
            if key != link["source"] and (key != link["target"] or link.get("forward_only")):
                continue
            pair = (link["source"], link["target"])
            if not link["target"]:
                pair = (key, "unknown:"+str(len(groups)))
            groups[pair].append(link)
        items = {key: dict(focus, anchor=True)}
        edges = []
        for (src, dst), links in list(groups.items())[offset:offset+8]:
            other = src if dst == key else dst
            first = links[0]
            if other not in items:
                items[other] = self.nodes.get(other) or dict(
                    id=other, name=first["detail"] or first["verb"], kind="web", type="Unresolved",
                    path=first["path"], line=first["line"], unresolved=True)
            sites = []
            for link in links[:12]:
                lines = self.source.get(link["path"])
                peer = self.nodes.get(link["target"], {})
                if lines and peer.get("type") not in KINDS and link["verb"] not in ("imports", "shows"):
                    source = lines[link["line"]-1].strip()
                    if "://" in source or "data:" in source:
                        source = link["verb"]+" "+peer.get("name", "unresolved")
                else:
                    source = link["verb"]+" "+peer.get("name", link["detail"] or "unresolved")
                sites.append(dict(link, code=source[:320], clipped=len(source)>320))
            edges.append(dict(source=src, target=dst, kind="web" if first["target"] else "unresolved",
                              label=first["verb"] if len(links)==1 else str(len(links))+" links",
                              sites=sites, size=len(links)))
        for item in items.values():
            item["connections"] = sum(item["id"] in (e["source"], e["target"]) for e in edges)
        thumb = preview(focus["path"], self.images[focus["path"]]) if focus["type"] == "image" else None
        return dict(items=list(items.values()), edges=edges, total=len(groups), revision=revision, preview=thumb,
                    focus=focus, resourceCount=len(self.resources), omitted=omitted,
                    invalid=len(self.errors), broken=focus["path"] in self.errors,
                    files=[dict(id=v, path=k) for k, v in self.files.items()])


class Web:
    def web(self, key=None, revision=None, offset=0, catalog=None, layer="web"):
        if (type(offset) is not int or offset < 0 or (key is not None and not isinstance(key, str))):
            raise MapError("invalid_scope")
        adapters = {"web": supported, "dotnet": is_dotnet, "godot": _godot_source}
        if not isinstance(layer, str) or layer not in adapters:
            raise MapError("invalid_scope")
        version, sources, omitted = snapshot(self, adapters[layer])
        if revision is not None and revision != version:
            raise MapError(layer + "_changed")
        if not sources or sources.keys() == {"tsconfig.json"} or (layer == "godot" and not any(map(is_godot, sources))):
            raise MapError("no_" + layer + "_sources")
        slot = "_" + layer
        graph = getattr(self, slot, None)
        if not graph or graph.version != version:
            if layer == "godot":
                from .godot import GodotIndex
                graph = GodotIndex(sources, graph)
            elif layer == "dotnet":
                from .dotnet import DotNetIndex
                graph = DotNetIndex(sources, graph)
            else:
                # If declarations exhaust the budget, retry whole files, never a partial AST.
                active = sources
                while True:
                    try:
                        graph = WebIndex(active, graph)
                        break
                    except MapError as exc:
                        paths = [p for p in active if p != "tsconfig.json"]
                        if str(exc) != "web_limit" or len(paths) < 2:
                            raise
                        active = {p: active[p] for p in paths[:len(paths)//2]}
                        if "tsconfig.json" in sources:
                            active["tsconfig.json"] = sources["tsconfig.json"]
                graph.clipped |= len(active) != len(sources)
            graph.resolve()
            graph.version = version
            setattr(self, slot, graph)
        if catalog is not None:
            if not isinstance(catalog, str) or len(catalog) > 120:
                raise MapError("invalid_scope")
            rows = [item for item in graph.resources
                    if catalog.casefold() in " ".join((item["name"], item["type"], item["path"])).casefold()]
            return dict(resources=rows[offset:offset+32], total=len(rows), revision=version)
        if layer == "godot" and key and key.startswith("godot-file:"):
            # Never open a command argument as a filesystem path.
            key = graph.files.get(key.removeprefix("godot-file:"))
            if key is None:
                raise MapError("unknown_godot_file")
        if key and key.startswith("resource:"):
            key = next((v for k, v in graph.files.items() if key == "resource:"+digest(k.encode())), "")
        return graph.view(key, version, offset, omitted) | dict(
            layer=layer, reused=graph.reused, partial=getattr(graph, "clipped", False))
