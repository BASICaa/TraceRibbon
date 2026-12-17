"""Read-only, bounded projections of the static index for the Explorer."""
from collections import Counter, defaultdict, deque
from heapq import heappop, heappush

from .project import RESOURCE_LIMIT
from .web import supported, is_dotnet, is_godot
from .store import MapError, digest, encode

WINDOW = 24


def _page(offset):
    if type(offset) is not int or offset < 0:
        raise MapError("invalid_offset")
    return slice(offset, offset + WINDOW)


class Areas:
    """One bounded view of a containment tree and the calls crossing its nodes."""

    def __init__(self, app, scope):
        resources = {}
        app.project._fresh(app.version["snapshot_id"], resources=resources)
        app.area_inventory = digest(encode(resources))
        self.limited = len(resources) > RESOURCE_LIMIT
        if self.limited:
            resources.popitem()
        self.has_web = any(supported(path) for path in resources)
        self.godot_count = sum(is_godot(path) for path in resources)
        self.has_dotnet = any(is_dotnet(path) for path in resources)
        self.nodes = {}
        self.children = defaultdict(list)

        def add(key, parent, **fields):
            self.nodes[key] = dict(id=key, parent=parent, **fields)
            self.children[parent].append(key)

        def attach(path, key, fields):
            parts = path.split("/")[:-1]
            parent = None
            # The empty path is a virtual group for files in the workspace root.
            for i, part in enumerate(parts or [""]):
                folder = "/".join(parts[:i+1])
                group = "area:" + digest(folder.encode())
                if group not in self.nodes:
                    add(group, parent, kind="folder", name=part or "Root files",
                        path=folder, size=0, formats=Counter())
                self.nodes[group]["size"] += 1
                self.nodes[group]["formats"][fields.get("resource", "Python")] += 1
                parent = group
            add(key, parent, **fields)

        for path, key in app.modules.items():
            card = app.card(key)
            del card["id"]
            attach(path, key, dict(card, size=len(app.by_file[path])-1))
        for path, kind in resources.items():
            attach(path, "resource:" + digest(path.encode()),
                   dict(kind="resource", resource=kind, path=path, name=path.split("/")[-1], web=supported(path),
                        dotnet=is_dotnet(path), godot=is_godot(path)))

        if scope is not None and (not isinstance(scope, str) or scope not in self.children):
            raise MapError("invalid_scope")
        self.scope = scope
        self.trail = []
        ancestors = {None}
        cursor = scope
        while cursor is not None:
            ancestors.add(cursor)
            node = self.nodes[cursor]
            self.trail.insert(0, dict(id=cursor, name=node["name"]))
            cursor = node["parent"]

        # Stop just below the nearest shared ancestor. Only a peer with a
        # resolved link into this area can appear outside the current folder.
        endpoints = {}
        for path, key in app.modules.items():
            while self.nodes[key]["parent"] not in ancestors:
                key = self.nodes[key]["parent"]
            endpoints[path] = key
        self.keys = set(self.children[scope])
        self.sites = defaultdict(list)
        counts, internal = Counter(), Counter()
        for site in app.calls:
            if site["status"] != "resolved":
                continue
            left = endpoints[app.symbols[site["source"]]["path"]]
            right = endpoints[app.symbols[site["target"]]["path"]]
            if self.nodes[left]["parent"] != scope and self.nodes[right]["parent"] != scope:
                continue
            if left == right:
                internal[left] += 1
                continue
            self.keys.update((left, right))
            self.sites[left, right].append(site)
            counts.update((left, right))
        for key in self.keys:
            node = self.nodes[key]
            node.update(boundary=node["parent"] != scope, connections=counts[key],
                        internal=internal[key])

    def _edge(self, a, b):
        return dict(source=a, target=b, kind="calls", count=len(self.sites[a, b]),
                    level="areas", scope=self.scope)

    def links(self, page):
        pairs = sorted(self.sites, key=lambda pair: (-len(self.sites[pair]), pair))
        edges = [dict(self._edge(a, b), caller=self.nodes[a]["path"] or "Root files",
                      callee=self.nodes[b]["path"] or "Root files") for a, b in pairs[page]]
        return dict(edges=edges, total=len(pairs))

    def page(self, page):
        def order(key):
            node = self.nodes[key]
            return -node["connections"], node["boundary"], node["path"].casefold(), key

        keys = sorted(self.keys, key=order)[page]
        visible = set(keys)
        edges = [self._edge(a, b) for a, b in self.sites if a in visible and b in visible]
        return dict(items=[self.nodes[k] for k in keys], total=len(self.keys), edges=edges,
                    trail=self.trail, web=self.has_web, godot=self.godot_count, dotnet=self.has_dotnet, limited=self.limited, bundles=len(self.sites))


class Navigation:
    def _navigation_index(self):
        self.by_file = defaultdict(list)
        self.modules = {}
        self.groups_by_id = {}
        for key, symbol in self.symbols.items():
            path = symbol["path"]
            if symbol["kind"] == "module":
                self.modules[path] = key
            self.by_file[path].append(key)
        # A folder ID is only an index key. No request path is opened.
        for path, module in self.modules.items():
            folder = path.split("/", 1)[0] if "/" in path else ""
            self.groups_by_id[module] = "folder:" + folder
        self.outgoing = defaultdict(list)
        for site in self.calls:
            self.outgoing[site["source"]].append(site)

    def _group(self, key, level):
        if level == "symbols":
            return key
        module = self.modules[self.symbols[key]["path"]]
        return module if level == "files" else self.groups_by_id[module]

    def _site(self, site):
        return dict(caller=self.card(site["source"]), target=self.card(site["target"]),
                    path=site["path"], line=site["line"], column=site["column"],
                    evidence=site["evidence"])

    def browse(self, level, scope=None, offset=0):
        page = _page(offset)
        if level == "areas":
            return Areas(self, scope).page(page)
        if level == "area_links":
            return Areas(self, scope).links(page)
        if level not in ("project", "files", "symbols"):
            raise MapError("invalid_level")
        folders = Counter(self.groups_by_id.values())
        if scope is not None:
            if level == "files" and scope in folders:
                pass
            elif level == "symbols" and self.symbol(scope)["kind"] == "module":
                pass
            else:
                raise MapError("invalid_scope")
        if level == "symbols":
            keys = self.by_file[self.symbol(scope)["path"]] if scope else list(self.symbols)
            keys = [k for k in keys if self.symbols[k]["kind"] != "module"]
        elif level == "files":
            keys = [k for k, folder in self.groups_by_id.items() if not scope or scope == folder]
        else:
            keys = list(folders)
        allowed = set(keys)
        pairs = Counter()
        for site in self.calls:
            if site["status"] != "resolved":
                continue
            left = self._group(site["source"], level)
            right = self._group(site["target"], level)
            if left in allowed and right in allowed:
                pairs[left, right] += 1
        counts = Counter()
        for (left, right), number in pairs.items():
            counts[left] += number
            if left != right:
                counts[right] += number
        keys.sort(key=lambda k: (-counts[k], k if level == "project" else self.symbols[k]["name"]))
        visible = set(keys[page])
        items = []
        for key in keys[page]:
            if level == "project":
                item = dict(kind="folder", id=key, name=key[7:] or "Root files",
                            connections=counts[key], size=folders[key])
            else:
                item = self.card(key)
                if level == "files":
                    item["size"] = len(self.by_file[item["path"]])-1
            items.append(item)
        edges = [dict(source=a, target=b, kind="calls", count=n, level=level)
                 for (a, b), n in pairs.items() if a in visible and b in visible]
        return dict(items=items, edges=edges, total=len(keys))

    def bundle(self, level, source, target, offset=0, scope=None):
        page = _page(offset)
        if level == "areas":
            if not isinstance(source, str) or not isinstance(target, str):
                raise MapError("unknown_reference")
            sites = Areas(self, scope).sites.get((source, target))
            if not sites:
                raise MapError("unknown_reference")
            return dict(total=len(sites), sites=[self._site(s) for s in sites[page]])
        if level not in ("project", "files", "symbols"):
            raise MapError("invalid_level")
        self.project._fresh(self.version["snapshot_id"])
        matches = self.outgoing.get(source, []) if level == "symbols" else self.calls
        sites = [s for s in matches if s["status"] == "resolved"
                 and self._group(s["source"], level) == source
                 and self._group(s["target"], level) == target]
        if not sites:
            raise MapError("unknown_reference")
        return dict(total=len(sites), sites=[self._site(s) for s in sites[page]])

    def _subgraph(self, keys, pairs, anchor=None):
        items = []
        for k in keys:
            others = [s for s in self.outgoing[k] if (k, s["target"]) not in pairs]
            items.append(dict(self.card(k), anchor=k == anchor, branches=len(others),
                              unknown=sum(s["status"] != "resolved" for s in others)))
        edges = [dict(source=a, target=b, count=n, kind="calls", level="symbols")
                 for (a, b), n in pairs.items()]
        return dict(total=len(items), items=items, edges=edges)

    def focus(self, symbol_id, depth=1, direction="both"):
        self.symbol(symbol_id)
        if type(depth) is not int or not 1 <= depth <= 3 or direction not in ("both", "in", "out"):
            raise MapError("invalid_depth")
        self.project._fresh(self.version["snapshot_id"])
        keys = {symbol_id: None}
        limited = False
        # Expand incoming and outgoing paths independently, avoiding unrelated
        # callers of a shared dependency when following a function downstream.
        queue = deque((symbol_id, 0, d) for d in ("in", "out") if direction in ("both", d))
        visited = set()
        while queue:
            k, distance, d = queue.popleft()
            if (k, d) in visited or distance == depth:
                continue
            visited.add((k, d))
            sites = self.incoming[k] if d == "in" else self.outgoing[k]
            for site in sites:
                if site["status"] != "resolved":
                    continue
                other = site["source" if d == "in" else "target"]
                if other not in keys and len(keys) >= WINDOW:
                    limited = True
                    continue
                keys[other] = None
                if (other, d) not in visited:
                    queue.append((other, distance+1, d))
        pairs = Counter((k, s["target"]) for k in keys for s in self.outgoing[k]
                        if s["status"] == "resolved" and s["target"] in keys)
        return dict(self._subgraph(keys, pairs, symbol_id), limited=limited)

    def branches(self, symbol_id, shown, offset=0):
        self.symbol(symbol_id)
        if not isinstance(shown, list) or len(shown) > WINDOW:
            raise MapError("invalid_scope")
        for key in shown:
            self.symbol(key)
        self.project._fresh(self.version["snapshot_id"])
        sites = [s for s in self.outgoing[symbol_id] if s["target"] not in shown]
        records = [dict(status=s["status"], path=s["path"], line=s["line"], column=s["column"],
                        evidence=s["evidence"], expression=s["expression"],
                        peer=self.card(s["target"]) if s["status"] == "resolved" else None,
                        candidates=[self.card(c) for c in s["candidates"][:5]])
                   for s in sites[_page(offset)]]
        return dict(sites=records, total=len(sites))

    def route(self, source, target, choice=0):
        self.symbol(source)
        self.symbol(target)
        if type(choice) is not int or choice < 0 or source == target:
            raise MapError("invalid_route")
        self.project._fresh(self.version["snapshot_id"])
        # Exact reverse distances prove disconnection and prioritize short paths.
        distances = {target: 0}
        queue = deque([target])
        while queue:
            k = queue.popleft()
            for site in self.incoming[k]:
                parent = site["source"]
                if parent not in distances:
                    distances[parent] = distances[k]+1
                    queue.append(parent)
        if source not in distances or distances[source] >= WINDOW:
            reason = "unconnected" if source not in distances else "too_long"
            return dict(self._subgraph([source, target], {}), reason=reason, alternatives=0)
        pending = [(distances[source], 0, (source,))]
        paths = []
        budget = 4096
        clipped = False
        while pending and len(paths) < 4:
            _, _, path = heappop(pending)
            node = path[-1]
            if node == target:
                paths.append(path)
                continue
            candidates = {s["target"] for s in self.outgoing[node]
                          if s["status"] == "resolved" and s["target"] in distances}
            for nxt in sorted(candidates, key=lambda x: (distances[x], self.symbols[x]["name"], x)):
                if nxt in path:
                    continue
                if len(path)+distances[nxt] >= WINDOW or budget <= 0:
                    clipped = True
                    continue
                budget -= 1
                heappush(pending, (len(path)+distances[nxt], -len(path), (*path, nxt)))
        if not paths:
            # Even a very dense search has a shortest path from the reverse BFS.
            path = [source]
            while path[-1] != target:
                path.append(next(s["target"] for s in self.outgoing[path[-1]]
                                 if s["status"] == "resolved"
                                 and distances.get(s["target"]) == distances[path[-1]]-1))
            paths.append(path)
        if choice >= min(len(paths), 3):
            raise MapError("invalid_route")
        keys = paths[choice]
        pairs = {(a, b): sum(s["status"] == "resolved" and s["target"] == b for s in self.outgoing[a])
                 for a, b in zip(keys, keys[1:])}
        return dict(self._subgraph(keys, pairs), alternatives=min(len(paths), 3),
                    limited=clipped or len(paths)>3)
