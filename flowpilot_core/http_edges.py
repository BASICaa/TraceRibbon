"""One-hop, same-application fetch evidence. Never evaluate config or infer delivery."""
from collections import defaultdict
import posixpath
import re

METHODS = {"GET","POST","PUT","PATCH","HEAD","OPTIONS","DELETE"}
ROUTE = re.compile(r"^(?:(.*)/)?(?:src/)?app(/api(?:/[^/]+)*)/route\.[jt]s$")


def route_file(path):
    match = ROUTE.fullmatch(path)
    if not match:
        return None
    prefix = (match[1] or "").split("/")
    if prefix[-1]=="src":
        prefix.pop()
    return "/".join(prefix), match[2]


def app_roots(paths):
    """Use manifest and entry evidence before conventional monorepo folders."""
    roots = {}
    for path in sorted(paths):
        folder = posixpath.dirname(path)
        if path.endswith(("package.json","pyproject.toml","project.godot",".csproj")):
            roots[folder] = path
        match = re.fullmatch(r"(?:(.*)/)?app/(?:page|layout)\.[jt]sx?",path)
        route = route_file(path)
        if match or route:
            root = (match[1] or "") if match else route[0]
            if match and (root=="src" or root.endswith("/src")):
                root = posixpath.dirname(root)
            roots.setdefault(root,path)
        parts = path.split("/")
        if len(parts)>2 and parts[0] in ("apps","packages","services"):
            roots.setdefault("/".join(parts[:2]),None)
    return roots


def nearest(path,roots):
    folder = posixpath.dirname(path)
    while folder and folder not in roots:
        folder = posixpath.dirname(folder)
    return folder


def relative(value):
    path = value.split("?",1)[0].split("#",1)[0]
    if not re.fullmatch(r"/[\w./~-]{0,119}",path) or "//" in path or set(path.split("/")) & {".",".."}:
        return ""
    return path.rstrip("/") or "/"


def method(args):
    from .web import text, field, literal
    if len(args)==1:
        return "GET",None
    if len(args)!=2 or args[1].type!="object":
        return None,None
    chosen = []
    for option in args[1].named_children:
        if option.type=="comment":
            continue
        if option.type=="shorthand_property_identifier":
            if text(option)=="method":
                chosen.append(option)
        elif option.type=="pair" and field(option,"key").type in ("property_identifier","string"):
            if "\\" in text(field(option,"key")):
                return None,None
            if text(field(option,"key")).strip("\"'")=="method":
                chosen.append(field(option,"value"))
        else:
            return None,None
    if not chosen:
        return "GET",None
    if len(chosen)!=1:
        return None,None
    value = literal(chosen[0]).upper()
    return (value,None) if value in METHODS else (None,text(chosen[0]))


def wrapper(node, args):
    from .web import text,field,literal,walk
    parent = node.parent
    while parent and parent.type not in ("function_declaration","function_expression","arrow_function","method_definition"):
        parent = parent.parent
    if not parent or parent.type!="function_declaration" or not args or args[0].type!="identifier":
        return None
    params = field(parent,"parameters").named_children
    names, defaults = [], []
    for param in params:
        name = field(param,"pattern") or field(param,"left") or param
        names.append(text(name))
        defaults.append(literal(field(param,"value") or field(param,"right")).upper())
    fixed, variable = method(args)
    if text(args[0]) not in names or (not fixed and variable not in names):
        return None
    cursor = node.parent
    while cursor and cursor!=parent:
        if cursor.type in ("for_in_statement","catch_clause","with_statement"):
            return None
        cursor = cursor.parent
    for part in walk(field(parent,"body")):
        if part.type in ("assignment_expression","augmented_assignment_expression","update_expression"):
            return None
        if part.type in ("function_declaration","generator_function_declaration","class_declaration") and text(field(part,"name")) in names:
            return None
        if part.type=="variable_declarator" and any(text(n) in names for n in walk(field(part,"name"))):
            return None
    idx = names.index(variable) if variable else None
    return names.index(text(args[0])),fixed,idx,defaults[idx] if idx is not None else None


def resolve(g,positions):
    from .web import literal,field,MAX_REFS,MAX_NODES
    handlers = defaultdict(list)
    concrete = {pair for p in g.files if (pair:=route_file(p))}
    roots = app_roots(g.files)
    for key,item in g.nodes.items():
        if item.get("handler"):
            root, pattern = route_file(item["path"])
            handlers[root,item["name"]].append((pattern,key))
    # Follow known local call edges only. A shared helper is not server-only.
    server = {n["id"] for n in g.nodes.values() if n.get("handler")}
    clients = {key for key, node in g.nodes.items() if node["path"] in g.client_modules}
    outgoing = defaultdict(set)
    for link in g.links:
        if link["verb"]=="calls" and link["target"]:
            outgoing[link["source"]].add(link["target"])
        if link["verb"]=="handles" and link["target"]:
            clients.add(link["target"])
    for reached in (server,clients):
        pending = list(reached)
        while pending:
            key = pending.pop()
            for child in outgoing[key]-reached:
                pending.append(child)
                reached.add(child)

    for ref, node in g.http_calls.items():
        if ref not in positions:
            continue
        call = g.links[positions[ref]]
        summaries = g.wrappers.get(call["target"],())
        if len(summaries)!=1 or not summaries[0]:
            continue
        url,fixed,idx,default = summaries[0]
        args = field(node,"arguments").named_children
        if len(args)<=url or any(a.type in ("spread_element","comment") for a in args):
            continue
        path = relative(literal(args[url]))
        verb = fixed or (literal(args[idx]).upper() if idx<len(args) else default)
        if not path or verb not in METHODS:
            continue
        if len(g.nodes)>=MAX_NODES or len(g.links)>=MAX_REFS:
            g.clipped = True
            break
        key = g.add(call["path"],node,"request",path)
        g.parent[key] = call["source"]
        g.nodes[key].update(http_method=verb,_scope=verb,via=g.nodes[call["target"]]["name"])
        g.links.append(dict(call,verb="requests",target=key,detail=verb+" via "+g.nodes[call["target"]]["name"]))
    g.http_calls.clear()
    sites, endpoints = 0,set()
    wrapped, via = 0,set()
    server.difference_update(clients)
    for edge in tuple(g.links):
        if edge["verb"]!="requests" or not edge["target"]:
            continue
        request = g.nodes[edge["target"]]
        verb, path = request.get("http_method"),request["name"]
        edge["server"] = edge["source"] in server
        root = nearest(edge["path"],roots)
        matches = []
        exact = []
        for pattern,target in handlers[root,verb]:
            if pattern==path:
                exact.append(target)
            parts = pattern.split("/")
            actual = path.split("/")
            if len(parts)==len(actual) and all(a==b or re.fullmatch(r"\[\w+\]",a) for a,b in zip(parts,actual)):
                matches.append(target)
        matches = exact if (root,path) in concrete else matches
        if not matches:
            continue
        if len(g.links)>=MAX_REFS:
            g.clipped = True
            break
        sites += 1
        endpoints.update(matches)
        if request.get("via"):
            wrapped += 1
            via.update(matches)
        unique = len(matches)==1
        if not unique:
            g.alternatives[len(g.links)] = matches[:20]
        g.links.append(dict(source=request["id"], target=matches[0] if unique else None,
                            verb="possible route", candidate=True, path=edge["path"], line=edge["line"],
                            column=edge.get("column"),detail=(verb+" · same app · runtime routing unknown" if unique else "Ambiguous route")))
    g.http_summary = dict(sites=sites,endpoints=len(endpoints),wrapper_sites=wrapped,wrapper_endpoints=len(via))
