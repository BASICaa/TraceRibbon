"""Visual file groups and bounded, static service crossings. No target imports."""
import ast
from collections import defaultdict
import posixpath

from .http_edges import METHODS, relative, route_file, app_roots, nearest
from .project import RESOURCE_LIMIT, _sources
from .store import MapError, digest, encode
from .web import bounded_web, is_godot, is_dotnet, snapshot_collector, supported


def python_routes(raw):
    """Only direct, top-level FastAPI/Flask applications and literal decorators."""
    if b"@" not in raw or (b"fastapi" not in raw and b"flask" not in raw):
        return
    try:
        tree = ast.parse(raw)
    except (SyntaxError, ValueError, RecursionError, UnicodeError):
        return
    constructors, apps = {}, {}
    def invalidate(stmt):
        pending = [stmt]
        while pending:
            node = pending.pop()
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
                names = [node.name]
            elif isinstance(node,ast.Name) and isinstance(node.ctx,(ast.Store,ast.Del)):
                names = [node.id]
            elif isinstance(node,(ast.Import,ast.ImportFrom)):
                names = [a.asname or a.name.split(".")[0] for a in node.names]
                if "*" in names:
                    constructors.clear()
                    apps.clear()
            else:
                pending.extend(ast.iter_child_nodes(node))
                names = []
                if isinstance(node,(ast.MatchAs,ast.MatchStar,ast.ExceptHandler)):
                    names = [node.name]
                if isinstance(node,ast.MatchMapping):
                    names = [node.rest]
            for name in names:
                constructors.pop(name,None)
                apps.pop(name,None)

    for stmt in tree.body:
        invalidate(stmt)
        if isinstance(stmt, ast.ImportFrom) and not stmt.level:
            for alias in stmt.names:
                if (stmt.module,alias.name) in (("fastapi","FastAPI"),("flask","Flask")):
                    constructors[alias.asname or alias.name] = alias.name
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target,ast.Name):
                    if isinstance(stmt.value,ast.Call) and isinstance(stmt.value.func,ast.Name):
                        framework = constructors.get(stmt.value.func.id)
                        if framework:
                            apps[target.id] = framework
        elif isinstance(stmt,(ast.FunctionDef,ast.AsyncFunctionDef)):
            for decorator in stmt.decorator_list:
                if not isinstance(decorator,ast.Call) or not isinstance(decorator.func,ast.Attribute):
                    continue
                actor = decorator.func.value
                if not isinstance(actor,ast.Name) or actor.id not in apps:
                    continue
                if not decorator.args or not isinstance(decorator.args[0],ast.Constant):
                    continue
                route = decorator.args[0].value
                if not isinstance(route,str) or not relative(route) or "?" in route or "#" in route:
                    continue
                verb = decorator.func.attr
                if verb=="route" and apps[actor.id]=="Flask":
                    methods = next((kw.value for kw in decorator.keywords if kw.arg=="methods"),None)
                    if any(kw.arg is None for kw in decorator.keywords):
                        continue
                    if methods is None:
                        verbs = ["GET"]
                    elif isinstance(methods,(ast.List,ast.Tuple)):
                        verbs = [m.value for m in methods.elts if isinstance(m,ast.Constant) and isinstance(m.value,str)]
                    else:
                        continue
                else:
                    verbs = [verb.upper()] if verb.islower() else []
                for method in verbs:
                    if method in METHODS:
                        yield method,relative(route),stmt.name,decorator.lineno,stmt.lineno


def architecture(app, revision=None, offset=0):
    if type(offset) is not int or offset<0:
        raise MapError("invalid_scope")
    resources, routes = {}, []
    def collect(path, raw, fingerprint):
        for method,pattern,name,line,definition in python_routes(raw):
            routes.append((path,method,pattern,name,line,definition))
    from .web import _godot_source
    from .godot import GodotIndex
    from .dotnet import DotNetIndex
    layers = [(_godot_source,GodotIndex),(is_dotnet,DotNetIndex)]

    def scan(consume,inventory):
        collectors = [snapshot_collector(accept) for accept in (supported,_godot_source,is_dotnet)]
        def visit(*entry):
            for receive,_ in collectors:
                receive(*entry)
        current,_ = _sources(app.project.store,consume,resources=inventory,web=visit)
        if current!=app.version["snapshot_id"]:
            raise MapError("stale_snapshot")
        results = [finish() for _,finish in collectors]
        return digest(encode([current,inventory,[r[0] for r in results]])),results

    stamp,(web, *extra) = scan(collect,resources)
    _,sources,omitted = web
    if revision is not None and revision!=stamp:
        raise MapError("stale_snapshot")
    paths = sorted(set(resources)|set(app.index["files"])|set(sources)-{"tsconfig.json"})
    paths = sorted(set(paths).union(*(set(files) for _,files,_ in extra)))
    boundaries = app_roots(paths)

    def root(path):
        folder = nearest(path,boundaries)
        if not folder and "" not in boundaries and "/" in path:
            return path.split("/")[0]
        return folder

    modules = {item["path"]:key for key,item in getattr(app,"symbols",{}).items() if item["kind"]=="module"}

    def group(path):
        folder = root(path)
        runtime = ("Python" if path.endswith(".py") or path.endswith("pyproject.toml") else
                   "Godot" if is_godot(path) else ".NET" if is_dotnet(path) else
                   "Server" if route_file(path) or "/server/" in "/"+path else "Web")
        reason = boundaries.get(folder)
        if reason:
            proof = "Declared by "+reason
        elif folder in boundaries:
            proof = "Suggested from workspace directory"
        else:
            folder = path.split("/")[0] if "/" in path else ""
            proof = "Suggested from folder and file type"
        return dict(path=path,group=(folder or "Root")+" · "+runtime,reason=proof,module=modules.get(path))

    targets = defaultdict(list)
    for path,method,pattern,name,line,definition in routes:
        targets[root(path),method,pattern].append(dict(path=path,name=name,line=line,definition=definition,pattern=pattern))
    rows = []
    partial = any("diagnostic" in f for f in app.index["files"].values())
    partial |= len(resources)>RESOURCE_LIMIT or len(paths)>RESOURCE_LIMIT or bool(omitted or app.index["skipped"])
    connections = set()
    def collect_edges(nodes,links):
        for edge in links:
            if edge.get("status")!="resolved" or not edge.get("target"):
                continue
            a,b = nodes[edge["source"]]["path"],nodes[edge["target"]]["path"]
            if a!=b:
                connections.add((a,b))
    collect_edges(app.symbols,app.calls)
    for (_,factory),(_,files,missing) in zip(layers,extra):
        partial |= bool(missing)
        if files:
            try:
                layer = factory(files)
                layer.resolve()
                collect_edges(layer.nodes,layer.links)
                partial |= bool(layer.clipped or layer.errors)
            except MapError as exc:
                if str(exc)!="web_limit":
                    raise
                partial = True
    if sources and sources.keys()!={"tsconfig.json"}:
        graph,_ = bounded_web(sources)
        graph.resolve()
        collect_edges(graph.nodes,graph.links)
        partial |= bool(graph.errors or graph.clipped)
        for link in graph.links:
            target = graph.nodes.get(link["target"])
            if not target:
                continue
            if link["verb"]=="possible route":
                if root(link["path"])!=root(target["path"]):
                    continue
                candidates = [dict(path=target["path"],name=target["name"],line=target["line"],
                                   pattern=route_file(target["path"])[1],definition=target["line"])]
                request = graph.nodes[link["source"]]
            elif link["verb"]=="requests":
                request = target
                candidates = targets.get((root(link["path"]),request.get("http_method"),request["name"]),())
            else:
                continue
            for candidate in candidates:
                rows.append(dict(path=link["path"],line=link["line"],column=link.get("column"),
                                 method=request["http_method"],destination=candidate))
                if len(rows)>=4096:
                    partial = True
                    break
            if len(rows)>=4096:
                break
    if scan(None,{})[0]!=stamp:
        raise MapError("stale_snapshot")
    return dict(revision=stamp, connections=sorted(connections)[:8192], files=[group(path) for path in paths[:RESOURCE_LIMIT]],
                crossings=sorted({(r["path"],r["destination"]["path"]) for r in rows}),
                sites=rows[offset:offset+32], total=len(rows), partial=partial or len(connections)>8192,offset=offset)
