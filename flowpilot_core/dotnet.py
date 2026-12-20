"""Static .NET declarations. No MSBuild evaluation, compiler, restore or source execution."""
from collections import defaultdict
import posixpath
import re
from xml.parsers import expat

from .web import WebIndex, _parsers, field, text, walk

TYPES = {"class_declaration": "class", "interface_declaration": "interface",
         "record_declaration": "record", "struct_declaration": "struct", "enum_declaration": "enum"}
SOLUTION = re.compile(r'^\s*Project\("[^"]+"\)\s*=\s*"[^"]+",\s*"([^"]+\.csproj)"', re.I)


def project_xml(raw, *, runnable=False):
    parser = expat.ParserCreate()
    stack, refs, output = [], [], []
    frameworks = []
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
        if name in ("TargetFramework", "TargetFrameworks"):
            frameworks.append(";")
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
        if stack and stack[-1][0] in ("TargetFramework", "TargetFrameworks") and not stack[-1][1] and len(stack)==3:
            frameworks.append(data)

    parser.StartDoctypeDeclHandler = reject
    parser.StartElementHandler = start
    parser.CharacterDataHandler = content
    parser.EndElementHandler = lambda _: stack.pop()
    parser.Parse(raw, True)
    kind = "".join(output).strip().lower()
    startup = kind in ("exe", "winexe") or (not kind and sdk == "Microsoft.NET.Sdk.Web")
    if runnable:
        return startup
    library = kind == "library" or (sdk == "Microsoft.NET.Sdk" and not kind)
    return ("class library" if library else "project"), tuple(refs), implicit, startup, tuple(
        f.strip() for f in "".join(frameworks).split(";") if re.fullmatch(r"net[\w.-]{1,60}", f.strip()))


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
    catalog_types = set(TYPES.values()) | {"method"}

    def __init__(self, sources, previous=None):
        super().__init__({})
        projects, refs, allowed = defaultdict(list), {}, defaultdict(set)
        roots, owners = {}, {}
        self.owners = owners
        self.alternatives = {}
        self.semantic = dict(mode="syntax", reason="Roslyn unavailable · syntax only")
        self.conditional = {p for p,raw in sources.items() if p.lower().endswith(".cs") and
                            re.search(rb"(?m)^[ \t]*#\s*(if|elif|else)\b",raw.removeprefix(b"\xef\xbb\xbf"))}
        # Prefer solution and project entry points, including in repositories without Python.
        for path in sorted(sources, key=lambda p: (0 if p.lower().endswith(".sln") else
                                                  1 if p.lower().endswith(".csproj") else 2, p)):
            raw = sources[path]
            startup, frameworks = False, ()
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
                    kind, refs[path], implicit, startup, frameworks = self.cached(previous, path, raw, project_xml)
                except (LookupError, ValueError, expat.ExpatError):
                    self.errors.append(path)
                projects[posixpath.dirname(path)].append((path, implicit))
                allowed[path].add(path)
            else:
                if ".cs" not in _parsers(True):
                    self.unavailable(path,".cs")
                    continue
                root = self.cached(previous, path, raw, _parsers(True)[".cs"].parse).root_node
                if root.has_error:
                    self.errors.append(path)
                else:
                    roots[path] = root
            self.files[path] = self.add(path, None, kind, posixpath.basename(path))

            if lower.endswith(".csproj"):
                self.nodes[self.files[path]].update(startup=startup, frameworks=frameworks)
            if path in self.conditional:
                self.nodes[self.files[path]]["conditional"] = True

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
                self.nodes[key]["_scope"] = [ns, arity(decl, "type_parameter_list")]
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
                    parent = ns
                    while "." in parent:
                        parent = parent.rsplit(".",1)[0]
                        enclosing = matches(parent)
                        if enclosing:
                            found.update(enclosing)
                            break
                if not found:
                    found = matches("")
                conditional = path in self.conditional or any(self.nodes[k]["path"] in self.conditional for k in found)
                target = next(iter(found)) if len(found) == 1 and not conditional else None
                if verb == "base":
                    verb = "inherits"
                    if target and self.nodes[target]["type"] == "interface" and self.nodes[key]["type"] != "interface":
                        verb = "implements"
                    if not target:
                        verb = "base type"
                detail = "" if target else ("Ambiguous · " if found else "Unresolved · ")+name[:100]
                if conditional:
                    detail = "Unsupported · conditional compilation"
                if found and not target:
                    self.alternatives[len(self.refs)] = sorted(found)[:20]
                self.ref(key, node, verb, "node", target, detail)
        self.index_methods(pending)

    def index_methods(self, pending):
        groups, members, work = defaultdict(list), defaultdict(list), []
        for key, path, ns, _, decl in pending:
            owner = self.owners[path]
            group = (owner or path, ns, text(field(decl,"name")), arity(decl,"type_parameter_list"))
            groups[group].append(any(c.type=="modifier" and text(c)=="partial" for c in decl.named_children))
            body = field(decl,"body")
            if not body:
                continue
            for method in body.named_children:
                if method.type != "method_declaration":
                    continue
                name = text(field(method,"name"))
                count = arity(method,"type_parameter_list")
                params = field(method,"parameters")
                types = tuple(text(field(p,"type")) for p in params.named_children if p.type=="parameter")
                mid = self.add(path, method, "method", name)
                self.parent[mid] = key
                self.nodes[mid].update(namespace=ns, signature=name+"("+", ".join(types)+")",
                                       column=method.start_point.column, _scope=[count,types])
                self.ref(key,method,"declares","node",mid)
                simple = not re.search(rb"\b(ref|out|in|params)\b|=", params.text)
                if any(c.type=="explicit_interface_specifier" for c in method.named_children):
                    continue
                members[group,name].append((mid,count,types,simple))
                work.append((mid,group,path,method))

        for mid,group,path,method in work:
            nodes = list(walk(method))
            shadow = {text(field(n,"name")) for n in nodes if n.type in (
                "local_function_statement","variable_declarator","parameter")}
            shadow.update(text(n) for n in nodes if n.type=="implicit_parameter")
            for call in nodes:
                if call.type!="invocation_expression":
                    continue
                fn = field(call,"function")
                explicit = fn.type=="member_access_expression" and fn.text.startswith(b"this.")
                if explicit:
                    fn = field(fn,"name")
                name = text(fn.named_children[0]) if fn.type=="generic_name" else text(fn)
                options = members.get((group,name), ())
                args = [n for n in field(call,"arguments").named_children if n.type=="argument"]
                literals = []
                for arg in args:
                    literal = arg.named_children[0] if arg.named_child_count==1 else None
                    kind = {"string_literal":"string","boolean_literal":"bool"}.get(literal.type) if literal else None
                    if literal and literal.type=="integer_literal" and re.fullmatch(rb"[0-9]{1,9}",arg.text):
                        kind = "int"
                    literals.append(kind)
                count = arity(fn,"type_argument_list")
                matches = [k for k,a,t,simple in options if simple and count==a and
                           t==tuple(literals)]
                conditional = path in self.conditional or any(self.nodes[k]["path"] in self.conditional for k,*_ in options)
                valid = (len(groups[group])==1 or all(groups[group])) and (explicit or name not in shadow)
                target = matches[0] if valid and not conditional and len(matches)==1 else None
                detail = ""
                if not target:
                    detail = ("Unsupported · conditional compilation" if conditional else
                              "Ambiguous overload" if options else "Unresolved invocation")
                    if options:
                        self.alternatives[len(self.refs)] = [o[0] for o in options[:20]]
                from .effects import guards
                self.effects.guards[len(self.refs)] = guards(call)
                self.ref(mid,call,"calls","node",target,detail)
