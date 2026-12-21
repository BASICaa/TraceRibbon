"""Static evidence for Python source. Never load a target module to resolve a name."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import PurePosixPath

from .store import digest, encode

ANALYZER = "python-ast-5"


def module_name(path):
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _path(expr):
    """Only keep names. In particular do not persist argument values or literals."""
    suffix = []
    while isinstance(expr, ast.Attribute):
        suffix.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name):
        return [expr.id, *reversed(suffix)]
    return []


class _Collector(ast.NodeVisitor):
    def __init__(self, path, tree):
        self.path = path
        self.module = module_name(path)
        self.symbols = []
        self.sites = []
        self.patches = []
        self.scopes = {}
        self.scope = self._symbol(tree, self.module, "module", None)
        self.parents = []
        self.conditional = 0
        self.dynamic = 0

    def _bind(self, name, **binding):
        self.scopes[self.scope["id"]].setdefault(name, []).append(binding)

    def _symbol(self, node, name, kind, parent):
        parent_id = parent["id"] if parent else None
        existing = self.scopes.get(parent_id, {}).get(name, [])
        ordinal = sum("id" in b for b in existing)
        key = digest(encode([self.path, parent_id, name, kind, ordinal]))
        qualified = ".".join(filter(None, [parent["name"] if parent else "", name]))
        symbol = dict(id=key, parent=parent_id, name=qualified, kind=kind,
                      line=getattr(node, "lineno", 1), end=getattr(node, "end_lineno", 1),
                      hash=digest(ast.dump(node, include_attributes=False).encode()))
        if parent:
            # Compare a moved definition independently of its declared name.
            # Never persist source, parameter defaults or the AST itself.
            import copy
            anonymous = copy.copy(node)
            anonymous.name = ""
            symbol["shape"] = digest(ast.dump(anonymous, include_attributes=False).encode())
        self.symbols.append(symbol)
        self.scopes[key] = {}
        return symbol

    def _definition(self, node, kind, outer, parameters=()):
        for value in outer:
            self.visit(value)
        parent = self.scope
        symbol = self._symbol(node, node.name, kind, parent)
        builtin_method = (kind == "method" and len(node.decorator_list) == 1
                          and _path(node.decorator_list[0]) in (["classmethod"], ["staticmethod"]))
        unsafe = bool((node.decorator_list and not builtin_method) or self.conditional)
        if kind == "class":
            symbol["bases"] = [_path(base) for base in node.bases]
            symbol["opaque"] = bool(unsafe or node.keywords or len(node.bases)>1)
            unsafe = symbol["opaque"]
        self._bind(node.name, id=symbol["id"], uncertain=unsafe,
                   available=[node.end_lineno, node.end_col_offset])
        self.parents.append(parent["id"])
        self.scope = symbol
        previous, self.conditional = self.conditional, 0
        for arg in parameters:
            positional = node.args.posonlyargs + node.args.args
            conventional = (not node.decorator_list or len(node.decorator_list)==1
                            and _path(node.decorator_list[0]) == ["classmethod"])
            if kind=="method" and positional and arg is positional[0] and conventional:
                self._bind(arg.arg, receiver=parent["id"])
            else:
                self._bind(arg.arg, unknown="parameter")
        for stmt in node.body:
            self.visit(stmt)
        self.parents.pop()
        self.scope, self.conditional = parent, previous

    def visit_ClassDef(self, node):
        self._definition(node, "class", [*node.decorator_list, *node.bases, *node.keywords])

    def visit_FunctionDef(self, node):
        args = node.args
        outer = [*node.decorator_list, *args.defaults, *filter(None, args.kw_defaults)]
        params = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
        outer.extend(arg.annotation for arg in params if arg and arg.annotation)
        if node.returns:
            outer.append(node.returns)
        kind = "method" if self.scope["kind"] == "class" else "function"
        self._definition(node, kind, outer, filter(None, params))

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node):
        for alias in node.names:
            name = alias.asname or alias.name.split(".")[0]
            self._bind(name, module=alias.name if alias.asname else name,
                       available=[node.end_lineno, node.end_col_offset],
                       uncertain=bool(self.conditional))

    def visit_ImportFrom(self, node):
        module = node.module or ""
        if node.level:
            package = self.module.split(".") if self.module else []
            if not self.path.endswith("/__init__.py"):
                package = package[:-1]
            if node.level > len(package):
                module = "<outside>"
            else:
                module = ".".join(filter(None, [*package[:len(package)+1-node.level], module]))
        for alias in node.names:
            self._bind(alias.asname or alias.name, module=module, member=alias.name,
                       available=[node.end_lineno, node.end_col_offset],
                       uncertain=bool(self.conditional))

    def visit_Assign(self, node):
        if (len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                and isinstance(node.value,ast.Call) and _path(node.value.func)):
            self.visit(node.value)
            self._bind(node.targets[0].id, instance=_path(node.value.func),
                       assignment=dict(source=self.scope["id"],line=node.lineno,column=node.col_offset),
                       uncertain=bool(self.conditional), available=[node.end_lineno,node.end_col_offset])
            return
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store,ast.Del)):
            self.patches.append((self.scope["id"], _path(node.value), node.attr))
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)) and not self.dynamic:
            self._bind(node.id, unknown="assigned or deleted")

    def visit_Global(self, node):
        for name in node.names:
            self._bind(name, unknown="global binding")
            module = self.scopes[self.symbols[0]["id"]]
            module.setdefault(name, []).append({"unknown": "global rebinding"})

    def visit_Nonlocal(self, node):
        for name in node.names:
            self._bind(name, unknown="nonlocal binding")
            for key in self.parents[1:]:
                self.scopes[key].setdefault(name, []).append({"unknown": "nonlocal rebinding"})

    def visit_ExceptHandler(self, node):
        if node.name:
            self._bind(node.name, unknown="exception variable")
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name:
            self._bind(node.name, unknown="pattern binding")
        self.generic_visit(node)

    def visit_MatchMapping(self, node):
        if node.rest:
            self._bind(node.rest, unknown="pattern binding")
        self.generic_visit(node)

    def visit_NamedExpr(self, node):
        self._bind(node.target.id, unknown="assignment expression")
        self.visit(node.value)

    visit_MatchStar = visit_MatchAs

    def visit_Call(self, node):
        func = _path(node.func)
        if func[-1:] == ["patch"] and node.args and isinstance(node.args[0],ast.Constant):
            value = node.args[0].value
            if isinstance(value,str) and all(p.isidentifier() for p in value.split(".")):
                parts = value.split(".")
                if len(parts)>=3:
                    self.patches.append((self.scope["id"], ["<qualified>",*parts[:-1]], parts[-1]))
        if func[-2:] == ["patch","object"] and len(node.args)>=2:
            name = node.args[1]
            attr = name.value if isinstance(name, ast.Constant) and isinstance(name.value,str) and name.value.isidentifier() else "*"
            self.patches.append((self.scope["id"], _path(node.args[0]), attr))
        if _path(node.func) in (["setattr"],["delattr"]) and len(node.args)>=2:
            name = node.args[1]
            self.patches.append((self.scope["id"], _path(node.args[0]), name.value if isinstance(name,ast.Constant) and isinstance(name.value,str) and name.value.isidentifier() else "*"))
        constructor = isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call)
        if constructor:
            parts = _path(node.func.value.func)
            if parts:
                parts.append(node.func.attr)
        else:
            parts = _path(node.func)
        expression = ".".join(parts) or "<dynamic>"
        if parts and constructor:
            expression = ".".join(parts[:-1]) + "()." + parts[-1]
        self.sites.append(dict(source=self.scope["id"], line=node.lineno, column=node.col_offset,
                               end=node.end_lineno, end_column=node.end_col_offset,
                               expression=expression, parts=parts if not self.dynamic else [],
                               constructor=constructor))
        self.generic_visit(node)

    def generic_visit(self, node):
        branch = isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try,
                                   ast.TryStar, ast.With, ast.AsyncWith, ast.Match))
        implicit = isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp,
                                      ast.DictComp, ast.GeneratorExp))
        self.conditional += branch
        self.dynamic += implicit
        super().generic_visit(node)
        self.dynamic -= implicit
        self.conditional -= branch


def parse_file(path: str, raw: bytes) -> dict:
    record = dict(hash=digest(raw), module=module_name(path), symbols=[], scopes={}, sites=[])
    try:
        tree = ast.parse(raw, filename=path)
        collector = _Collector(path, tree)
        collector.visit(tree)
    except (SyntaxError, ValueError, RecursionError, UnicodeError) as exc:
        record["diagnostic"] = dict(reason=type(exc).__name__, line=getattr(exc, "lineno", None))
        return record
    record.update(patches=[list(p) for p in collector.patches], symbols=collector.symbols, scopes=collector.scopes, sites=collector.sites)
    return record


def rebind(files, prior, changed):
    """Include unresolved imports too. Adding src/pkg/x.py can change import pkg."""
    dirty = set(changed)
    # Patches and inherited members can cross the one-hop import boundary.
    if any(f.get("patches") or any(s.get("bases") for s in f["symbols"]) for f in files.values()):
        dirty.update(p for p,r in files.items() if any(len(site["parts"])>1 for site in r["sites"]))
    modules = set()
    for path in changed:
        for name in (path, path[4:]) if path.startswith("src/") else (path,):
            parts = module_name(name).split(".")
            modules.update(".".join(parts[:i]) for i in range(1, len(parts)+1))
    # Resolution follows one imported module, never a transitive re-export.
    for path, record in files.items():
        if any(binding.get("module") in modules for scope in record["scopes"].values()
               for bindings in scope.values() for binding in bindings):
            dirty.add(path)

    updates = resolve(files, paths=dirty)
    rows = defaultdict(list)
    for row in prior:
        if row["path"] not in dirty:
            rows[row["path"]].append(row)
    for row in updates:
        rows[row["path"]].append(row)
    return [row for path in files for row in rows[path]], len(updates)


def resolve(files: dict, *, paths=None) -> list:
    """Resolve only a single supported lexical or explicit imported binding."""
    symbols = {}
    scopes = {}
    modules = defaultdict(list)
    for path, record in files.items():
        if not record["symbols"]:
            continue
        symbols.update((s["id"], s) for s in record["symbols"])
        scopes.update(record["scopes"])
        root = record["symbols"][0]["id"]
        modules[record["module"]].append(root)
        if path.startswith("src/"):
            modules[module_name(path[4:])].append(root)

    def lookup(site, name):
        key = site["source"]
        while key:
            scope = scopes[key]
            if name in scope or "*" in scope:
                bindings = scope.get(name, []) + scope.get("*", [])
                # A nested function can use a later outer definition. Calls in
                # this very scope cannot see the end of a later statement.
                if key == site["source"]:
                    point = [site["line"], site["column"]]
                    return [dict(b, uncertain=True) if b.get("available", [0, 0]) > point else b
                            for b in bindings]
                return bindings
            key = symbols[key]["parent"]
            while key and symbols[key]["kind"] == "class":
                key = symbols[key]["parent"]
        return []

    patched = set()
    def members(key, name, seen):
        if key in seen or len(seen)>=16:
            return [], False
        cls = symbols[key]
        safe = "__new__" not in scopes[key] and not cls.get("opaque") and not any((k,n) in patched for k in (key,None) for n in (name,"*"))
        methods = scopes[key].get(name, [])
        if methods:
            return methods, safe and len(methods)==1
        bases = cls.get("bases", [])
        if len(bases)!=1 or not bases[0]:
            return [], False
        base = bases[0]
        scope = dict(source=cls["parent"], line=cls["line"], column=0)
        ids, certain = targets(lookup(scope,base[0]),base[1:],False,False)
        if len(ids)!=1 or symbols[ids[0]]["kind"]!="class":
            return [], False
        inherited, ok = members(ids[0],name,seen|{key})
        return inherited, safe and certain and ok

    def targets(bindings, attrs, constructor, methods_allowed=True):
        certain = len(bindings) == 1
        found = []
        for binding in bindings:
            if "unknown" in binding:
                certain = False
                continue
            certain &= not binding.get("uncertain", False)
            rest = list(attrs)
            options = [binding]
            if "module" in binding:
                if "member" in binding:
                    rest.insert(0, binding["member"])
                # Split the requested module, exported symbol and optional method.
                suffix = 2 if constructor else 1
                if len(rest) < suffix:
                    continue
                module = ".".join([binding["module"], *rest[:-suffix]])
                roots = modules.get(module, [])
                certain &= len(roots) == 1
                if "member" in binding and len(rest) > suffix:
                    # A package can override its submodule with a same-name export.
                    if any(binding["member"] in scopes[key] for key in modules[binding["module"]]):
                        certain = False
                options = []
                for root in roots:
                    certain &= "*" not in scopes[root]
                    options.extend(scopes[root].get(rest[-suffix], []))
                rest = rest[-1:] if constructor else []
            certain &= len(options) == 1
            for option in options:
                certain &= not option.get("uncertain", False)
                key = option.get("id")
                if not key:
                    certain = False
                    continue
                if not rest and not constructor:
                    found.append(key)
                elif methods_allowed and len(rest) == 1 and symbols[key]["kind"] == "class":
                    methods, safe = members(key, rest[0], set())
                    certain &= safe
                    for method in methods:
                        if method.get("id") and symbols[method["id"]]["kind"] == "method":
                            found.append(method["id"])
                        certain &= not method.get("uncertain", False)
        return sorted(set(found)), certain

    def receiver(site, binding):
        if binding.get("receiver"):
            return [binding["receiver"]], True
        parts = binding.get("instance")
        if not parts:
            return [], False
        ids, ok = targets(lookup(binding["assignment"],parts[0]),parts[1:],False,False)
        return [k for k in ids if symbols[k]["kind"]=="class"], ok and not binding.get("uncertain")

    for record in files.values():
        for source, parts, attr in record.get("patches", []):
            if parts[:1]==["<qualified>"]:
                name = ".".join(parts[1:])
                for key, cls in symbols.items():
                    if cls["kind"]=="class" and cls["name"] in (name,"src."+name):
                        patched.add((key,attr))
                continue
            site = dict(source=source,line=10**9,column=0)
            bindings = lookup(site,parts[0]) if parts else []
            ids, _ = targets(bindings,parts[1:],False,False)
            for binding in bindings if len(parts) == 1 else ():
                ids.extend(receiver(site,binding)[0])
            owners = [k for k in ids if symbols[k]["kind"]=="class"]
            if not owners and attr=="*":
                continue
            for key in owners or [None]:
                patched.add((key,"*" if attr=="__class__" else attr))

    subclasses = defaultdict(set)
    for key, cls in symbols.items():
        for base in cls.get("bases", []):
            if base:
                at = dict(source=cls["parent"], line=cls["line"], column=0)
                for parent in targets(lookup(at, base[0]), base[1:], False, False)[0]:
                    subclasses[parent].add(key)

    # A base can substitute the constructed object even when the subclass
    # supplies the requested method itself.
    pending = [k for k in subclasses if "__new__" in scopes[k]]
    seen = set()
    while pending:
        parent = pending.pop()
        if parent in seen:
            continue
        seen.add(parent)
        patched.add((parent,"*"))
        pending.extend(subclasses[parent])

    def dispatch(owner, name):
        pending, seen, options, safe = [owner], set(), set(), True
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            ids, certain = targets([{"id":key}], [name], False)
            options.update(ids)
            safe &= certain and bool(ids)
            pending.extend(subclasses[key])
        return sorted(options), safe

    calls = []
    for path, record in files.items():
        if paths is not None and path not in paths:
            continue
        for site in record["sites"]:
            parts = site["parts"]
            bindings = lookup(site, parts[0]) if parts else []
            via_receiver = len(parts)==2 and not site["constructor"] and len(bindings)==1 and (
                "receiver" in bindings[0] or "instance" in bindings[0])
            if via_receiver:
                ids, safe = receiver(site, bindings[0])
                if "receiver" in bindings[0]:
                    candidates, certain = dispatch(ids[0], parts[1])
                else:
                    candidates, certain = targets([{"id":k} for k in ids], parts[1:], False)
                certain &= safe and not bindings[0].get("uncertain")
            else:
                candidates, certain = targets(bindings, parts[1:], site["constructor"])
            if certain and len(candidates) == 1:
                reason = "class receiver" if via_receiver else "explicit import" if "module" in bindings[0] else "lexical definition"
                status, target = "resolved", candidates[0]
            elif len(candidates) > 1:
                status, target, reason = "ambiguous", None, "multiple definitions"
            else:
                status, target = "unknown", None
                reason = (bindings[0].get("unknown") if len(bindings) == 1 else None)
                reason = reason or ("uncertain binding" if bindings else "dynamic or missing name")
            calls.append(dict(path=path, source=site["source"], line=site["line"],
                              column=site["column"], end=site["end"], end_column=site["end_column"],
                              expression=site["expression"], status=status, target=target,
                              candidates=candidates, evidence=reason))
    return calls
