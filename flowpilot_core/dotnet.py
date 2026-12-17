"""Static .NET declarations. No MSBuild evaluation, compiler, restore or source execution."""
from collections import defaultdict
import posixpath
import re
from xml.parsers import expat

from .web import WebIndex, _parsers, field, text

TYPES = {"class_declaration": "class", "interface_declaration": "interface",
         "record_declaration": "record", "struct_declaration": "struct", "enum_declaration": "enum"}
SOLUTION = re.compile(r'^\s*Project\("[^"]+"\)\s*=\s*"[^"]+",\s*"([^"]+\.csproj)"', re.I)


def project_xml(raw):
    parser = expat.ParserCreate()
    stack, refs, output = [], [], []
    sdk, implicit = "", False

    def reject(*args):
        raise ValueError()

    def start(name, attrs):
        nonlocal sdk, implicit
        if not stack:
            if name != "Project":
                raise ValueError()
            sdk = attrs.get("Sdk", "")
            implicit = bool(sdk)
        conditional = bool(attrs.get("Condition")) or bool(stack and stack[-1][1])
        stack.append((name, conditional))
        if name == "OutputType" and (conditional or len(stack) != 3):
            output.append("?")
        if name == "ProjectReference":
            direct = len(stack) == 3 and stack[-2][0] == "ItemGroup"
            spec = attrs.get("Include") if direct and not conditional else None
            refs.append((parser.CurrentLineNumber, spec))
        if name in ("Compile", "EnableDefaultItems", "EnableDefaultCompileItems"):
            implicit = False

    def content(data):
        if stack and stack[-1][0] == "OutputType" and not stack[-1][1]:
            output.append(data)

    parser.StartDoctypeDeclHandler = reject
    parser.StartElementHandler = start
    parser.CharacterDataHandler = content
    parser.EndElementHandler = lambda _: stack.pop()
    parser.Parse(raw, True)
    kind = "".join(output).strip().lower()
    library = kind == "library" or (sdk == "Microsoft.NET.Sdk" and not kind)
    return ("class library" if library else "project"), refs, implicit


def local_project(path, spec):
    if not spec:
        return None
    spec = spec.replace("\\", "/")
    if spec.startswith("/") or any(c in spec for c in ":$*?%;"):
        return None
    normalized = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
    if normalized.startswith("../") or not normalized.lower().endswith(".csproj"):
        return None
    return normalized


def declarations(root):
    """Yield types with lexical namespace and ordinary using directives."""
    pending = [(root, "", ())]
    while pending:
        block, namespace, imports = pending.pop()
        imports += tuple(text(n.named_children[0]) for n in block.named_children
                         if n.type == "using_directive" and len(n.named_children) == 1
                         and n.named_children[0].type in ("identifier", "qualified_name")
                         and not any(c.type == "static" for c in n.children))
        for node in block.named_children:
            if node.type in ("namespace_declaration", "file_scoped_namespace_declaration"):
                name = text(field(node, "name"))
                pending.append((field(node, "body") or node, ".".join(filter(None, (namespace, name))), imports))
            elif node.type in TYPES:
                yield node, namespace, imports


def arity(node, group):
    params = next((child for child in node.named_children if child.type == group), None)
    return sum(c.type != "comment" for c in params.named_children) if params else 0


def type_names(node):
    if not node:
        return
    if node.type in ("identifier", "qualified_name"):
        yield text(node), 0
    elif node.type == "generic_name":
        yield text(node.named_children[0]), arity(node, "type_argument_list")
        for arg in node.named_children[-1].named_children:
            yield from type_names(arg)
    elif node.type in ("array_type", "nullable_type"):
        yield from type_names(node.named_children[0])


def uses(decl):
    pending = list(reversed(decl.named_children))
    while pending:
        node = pending.pop()
        if node.type in TYPES:
            continue
        if node.type == "base_list":
            for base in node.named_children:
                if base.type != "comment":
                    names = type_names(base)
                    name, count = next(names, ("", 0))
                    yield base, "base", name, count
                    for arg, count in names:
                        yield base, "uses", arg, count
        verb = {"property_declaration": "has", "parameter": "accepts",
                "method_declaration": "returns", "variable_declaration": "uses",
                "object_creation_expression": "creates"}.get(node.type)
        if verb:
            for name, count in type_names(field(node, "returns" if verb == "returns" else "type")):
                if name != "var":
                    yield node, verb, name, count
        pending.extend(reversed(node.named_children))


class DotNetIndex(WebIndex):
    catalog_types = set(TYPES.values())

    def __init__(self, sources, previous=None):
        super().__init__({})
        projects, refs, allowed = defaultdict(list), {}, defaultdict(set)
        roots, owners = {}, {}
        # Prefer solution and project entry points, including in repositories without Python.
        for path in sorted(sources, key=lambda p: (0 if p.lower().endswith(".sln") else
                                                  1 if p.lower().endswith(".csproj") else 2, p)):
            raw = sources[path]
            kind = "file"
            lower = path.lower()
            if lower.endswith(".sln"):
                kind = "solution"
                refs[path] = [(i, m[1]) for i, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1)
                              if (m := SOLUTION.match(line))]
            elif lower.endswith(".csproj"):
                kind = "project"
                implicit = False
                try:
                    kind, refs[path], implicit = self.cached(previous, path, raw, project_xml)
                except (ValueError, expat.ExpatError):
                    self.errors.append(path)
                projects[posixpath.dirname(path)].append((path, implicit))
                allowed[path].add(path)
            else:
                root = self.cached(previous, path, raw, _parsers(True)[".cs"].parse).root_node
                if root.has_error:
                    self.errors.append(path)
                else:
                    roots[path] = root
            self.files[path] = self.add(path, None, kind, posixpath.basename(path))

        for path, links in refs.items():
            for line, spec in links:
                project = local_project(path, spec)
                target = self.files.get(project)
                if target and path in allowed:
                    allowed[path].add(project)
                self.ref(self.files[path], line, "references" if path in allowed else "includes",
                         "node", target, "" if target else "Unresolved project")

        for path in self.files:
            if not path.lower().endswith(".cs"):
                continue
            folder = posixpath.dirname(path)
            while folder and folder not in projects:
                folder = posixpath.dirname(folder)
            candidates = projects.get(folder, [])
            if len(candidates) == 1 and candidates[0][1]:
                owner = candidates[0][0]
                self.ref(self.files[owner], None, "contains", "node", self.files[path], "SDK folder convention")
                owners[path] = owner
            elif candidates:
                self.ref(self.files[path], None, "belongs to", "node", None,
                         "Ambiguous project" if len(candidates) > 1 else "Custom project membership")
                owners[path] = path
                allowed[path].add(path)
            else:
                owners[path] = None
                allowed[None].add(None)

        symbols, pending = defaultdict(list), []
        for path, root in roots.items():
            for decl, ns, imports in declarations(root):
                name = text(field(decl, "name"))
                kind = TYPES[decl.type]
                key = self.add(path, decl, kind, name)
                self.nodes[key]["namespace"] = ns
                full = ".".join(filter(None, (ns, name)))
                symbols[full, arity(decl, "type_parameter_list")].append((owners[path], key))
                self.ref(self.files[path], decl, "declares", "node", key)
                pending.append((key, path, ns, imports, decl))

        for key, path, ns, imports, decl in pending:
            visible = allowed[owners[path]]
            for node, verb, name, count in uses(decl):
                if not re.fullmatch(r"[\w.]+", name):
                    self.ref(key, node, "uses", "node", None, "Unsupported type")
                    continue
                def matches(prefix):
                    full = ".".join(filter(None, (prefix, name)))
                    return {k for project, k in symbols.get((full, count), ()) if project in visible}
                found = matches(ns)
                if not found:
                    found = {item for prefix in imports for item in matches(prefix)}
                if not found:
                    found = matches("")
                target = next(iter(found)) if len(found) == 1 else None
                if verb == "base":
                    verb = "inherits"
                    if target and self.nodes[target]["type"] == "interface" and self.nodes[key]["type"] != "interface":
                        verb = "implements"
                    if not target:
                        verb = "base type"
                detail = "" if target else ("Ambiguous · " if found else "Unresolved · ")+name[:100]
                self.ref(key, node, verb, "node", target, detail)
