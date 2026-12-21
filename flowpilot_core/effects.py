"""Bounded JS/TS data evidence. Only identifiers and source positions leave the parser."""
from collections import defaultdict

STORE = {"getItem":"reads", "setItem":"writes", "removeItem":"removes", "clear":"clears"}
BOUNDARIES = ("function_declaration","function_expression","arrow_function","method_definition")


def guards(node):
    from .web import field, text
    result = []
    while node.parent and node.parent.type not in BOUNDARIES and len(result)<4:
        parent = node.parent
        label = None
        if parent.type in ("if_statement","ternary_expression","conditional_expression"):
            if field(parent,"consequence")==node:
                label = "then"
            elif field(parent,"alternative")==node:
                label = "else"
        elif parent.type=="augmented_assignment_expression":
            op = text(field(parent,"operator"))
            if op in ("&&=","||=","??="):
                label = op
        elif parent.type in ("while_statement","for_statement","for_in_statement") and field(parent,"body")==node:
            label = "loop"
        elif parent.type=="statement_block":
            previous = node.prev_named_sibling
            if previous and previous.type=="if_statement" and not field(previous,"alternative"):
                branch = field(previous,"consequence")
                if branch.type=="statement_block" and branch.named_children:
                    branch = branch.named_children[-1]
                if branch.type in ("return_statement","throw_statement","continue_statement","break_statement"):
                    result.append(f"after guard L{previous.start_point.row+1}")
        elif parent.type=="binary_expression" and field(parent,"right")==node:
            op = text(field(parent,"operator"))
            if op in ("&&","||","??"):
                label = op
        elif parent.type in ("switch_case","switch_default","catch_clause"):
            label = parent.type
        if label:
            result.append(f"{label} L{parent.start_point.row+1}")
        node = parent
    return ", ".join(reversed(result))


class Effects:
    def __init__(self):
        self.stores = {}
        self.setters = {}
        self.locals = defaultdict(list)
        self.guards = {}

    def local(self, scope, name, node, owner):
        self.locals[scope,name].append((node,owner))

    def use(self,g,scope,owner,node,verb,detail=""):
        from .web import MAX_REFS,text
        if node and node.type=="identifier" and len(g.refs)<MAX_REFS:
            self.guards[len(g.refs)] = guards(node)
            g.ref(owner,node,verb,"value",text(node),detail)

    def call(self,g,scope,owner,node,name,args):
        parts = name.split(".")
        if len(parts)==2 and parts[0] in ("localStorage","sessionStorage") and parts[1] in STORE:
            g.ref(owner,node,STORE[parts[1]],"store",parts[0],parts[1])
            return True
        if len(parts)==2 and parts[-1] in ("query","execute","raw","execSQL"):
            g.ref(owner,node,"queries","dynamic","","Unknown database target")
            return True
        return False

    def target(self,g,scope,name,kind,path):
        from .web import MAX_NODES
        while scope:
            bindings = g.bindings.get((scope,name),())
            if bindings:
                if kind=="store":
                    return None
                if len(bindings)>1 and any(b is not None for b in bindings):
                    return None
                if isinstance(bindings[0],str) and bindings[0] in g.nodes:
                    key = bindings[0]
                    return key if g.nodes[key]["type"]=="state binding" else None
                values = self.locals.get((scope,name),())
                if len(values)!=1 or len(g.nodes)>=MAX_NODES:
                    return None
                node,owner = values[0]
                key = g.add(path,node,"local value",name)
                g.parent[key] = owner
                return key
            scope = g.scope_parent.get(scope,g.parent.get(scope))
        if kind=="store" and len(g.nodes)<MAX_NODES:
            if (path,name) not in self.stores:
                self.stores[path,name] = g.add(path,None,"browser storage",name)
            return self.stores[path,name]

    def annotate(self,g,positions):
        from .web import MAX_REFS
        for ref,index in positions.items():
            link = g.links[index]
            guard = self.guards.get(ref)
            if guard:
                link["guard"] = guard
            if link["verb"]=="calls" and link["target"] in self.setters:
                if len(g.links)>=MAX_REFS:
                    g.clipped = True
                    break
                g.links.append(dict(link,verb="writes",target=self.setters[link["target"]],detail="State setter"))
        self.locals.clear()
