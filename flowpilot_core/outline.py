"""Private, static function projection. Never return raw syntax trees or string values."""
import re
from .effects import guards
from .web import field, resolution, MapError


def syntax(node):
    # Mask sensitive syntax before taking any source slices, retaining row offsets.
    data = bytearray(node.text)
    queue = [node]
    while queue:
        part = queue.pop()
        if any(tag in part.type for tag in ("string","comment","regex","jsx_text","character_literal")):
            a,b = part.start_byte-node.start_byte,part.end_byte-node.start_byte
            data[a:b] = re.sub(rb"[^\r\n]+",lambda m:b"\x00"*len(m[0]),data[a:b])
        else:
            queue.extend(part.named_children)

    def show(part):
        if not part:
            return ""
        a,b = part.start_byte-node.start_byte,part.end_byte-node.start_byte
        return re.sub(r"\x00+","…",data[a:b].decode("utf8","replace"))[:320]

    def at(part):
        return part.start_point.row+1
    rows = []
    params = field(node,"parameters")
    for p in (params.named_children if params else [field(node,"parameter")]):
        if not p or p.type=="comment":
            continue
        name = field(p,"name") or field(p,"pattern") or field(p,"left") or p
        kind = show(field(p,"type")).lstrip(": ") or "unknown"
        rows.append(("Input",at(p),show(name)+" · "+kind))
    result = show(field(node,"return_type") or field(node,"returns")).lstrip(": ") or "unknown"
    body = field(node,"body")
    todo = [body] if body else []
    while todo and len(rows)<97:
        part = todo.pop()
        if part.type in ("arrow_function","method_definition","function_declaration","function_expression","local_function_statement"):
            continue
        if part.type in ("ternary_expression","conditional_expression"):
            rows.append(("Condition",at(part),show(field(part,"condition"))))
            for label,side in (("True","consequence"),("False","alternative")):
                choice = field(part,side)
                if choice:
                    rows.append((label,at(choice),show(choice)))
            continue
        label = {"if_statement":"Condition","throw_statement":"Error","throw_expression":"Error",
                 "return_statement":"Return","assignment_expression":"Assignment","variable_declarator":"Binding",
                 "await_expression":"Await","yield_expression":"Yield","catch_clause":"Catch",
                 "for_statement":"Loop","while_statement":"Loop"}.get(part.type)
        if part==body and (part.type=="arrow_expression_clause" or
                           node.type=="arrow_function" and part.type!="statement_block"):
            label = "Result"
        if label:
            rows.append((label,at(part),show(field(part,"condition") or part),guards(part)))
        todo.extend(reversed(part.named_children))
    return show_all(data),rows,result


def show_all(data):
    return re.sub(r"\x00+","…",data.decode("utf8","replace")).splitlines()


def gdscript(lines,start):
    rows = []
    header = lines[0]
    end = 0
    while header.count("(")>header.count(")") and end+1<len(lines):
        end += 1
        header += "\n"+lines[end]
    closing = header.rfind(")")
    opening = header.find("(")
    # Stop at the signature, including when a one-line body contains calls.
    depth = 0
    for pos,c in enumerate(header):
        depth += (c=="(")-(c==")")
        if c==")" and not depth:
            closing=pos
            break
    if opening>=0 and closing>opening:
        begin=opening+1
        depth=0
        for pos in range(begin,closing+1):
            c=header[pos]
            depth += (c in "([{")-(c in ")]}")
            if pos!=closing and (c!="," or depth):
                continue
            param=header[begin:pos]
            line=start+header[:begin+len(param)-len(param.lstrip())].count("\n")
            name,_,typ=param.split("=")[0].partition(":")
            if name.strip():
                rows.append(("Input",line,name.strip()+" · "+(typ.strip() or "unknown")))
            begin=pos+1
    suffix=header[closing+1:]
    result = re.search(r"->\s*([\w.]+)",suffix)
    for i,line in enumerate(lines):
        if i<end:
            continue
        value = line.strip()
        if i>end and value and not line[0].isspace():
            lines=lines[:i]
            break
        if i==end:
            value = suffix.partition(":")[2].strip()
        if not value:
            continue
        kind = {"if":"Condition","elif":"Condition","else":"Alternative","return":"Return",
                "assert":"Error","await":"Await","for":"Loop","while":"Loop"}.get(value.split()[0].strip(":"))
        if kind or "=" in value:
            rows.append((kind or "Assignment",start+i,value))
        choice = re.fullmatch(r"return (.+) if (.+) else (.+)",value)
        if choice:
            rows.extend([("Condition",start+i,choice[2]),("True",start+i,choice[1]),("False",start+i,choice[3])])
    stop=len(lines)
    while stop>1 and not lines[stop-1].strip():
        stop-=1
    lines=lines[:stop]
    return lines,rows,result[1] if result else "unknown"


def describe(graph,key):
    item = graph.nodes.get(key)
    if not item:
        raise MapError("unknown_reference")
    raw = getattr(graph,"logic_nodes",{}).get(item.get("legacy_id"))
    if raw is None:
        raise MapError("invalid_scope")
    start = item["line"]
    members = item["type"] in ("class","interface","record","struct")
    if isinstance(raw,tuple):
        lines,embedded = raw
        if embedded:
            lines,rows,result = ["Embedded source unavailable · inspect scene evidence"],[],"unknown"
        else:
            lines,rows,result = gdscript(lines,start)
    elif item["path"].lower().endswith(".vue") and item["type"]=="component" and raw.type=="document":
        lines,rows,result = ["Vue markup hidden · inspect script members"],[],"unknown"
    else:
        lines,rows,result = syntax(raw)
    if members:
        rows = []
    inbound,outbound = [],[]
    owner = ""
    for e in graph.links:
        if e["target"]==key and e["verb"] in ("declares","defines"):
            parent = graph.nodes[e["source"]]
            if parent["type"] in ("class","record","struct","interface"):
                owner = parent["name"]+"."
        if e["target"]==key and e["verb"] in ("calls","handles","connects","emits","passes"):
            if e.get("forward_only"):
                continue
            group,peer=inbound,e["source"]
        elif e["source"]==key:
            group,peer=outbound,e["target"]
            if e["path"]==item["path"] and e.get("line") and start<=e["line"]<start+len(lines) and e["verb"] in ("calls","writes","requests","emits","loads","connects"):
                rows.append((e["verb"].capitalize(),e["line"],graph.nodes.get(peer,{}).get("name","unknown"),e.get("guard")))
        else:
            continue
        target=graph.nodes.get(peer,{})
        group.append(dict(id=peer,name=target.get("name","unknown"),path=e["path"],line=e["line"],
                          verb=e["verb"],status=resolution(e),type=target.get("type")))
        if e.get("connection"):
            group[-1]["connection"]=e["connection"]
    if members and isinstance(raw,tuple):
        for other in graph.nodes.values():
            if other["path"]==item["path"] and other["type"] in ("function","signal"):
                outbound.append(dict(id=other["id"],name=other["name"],path=item["path"],line=other["line"],
                                     verb="member",status="resolved",type=other["type"]))
    declared = []
    if members:
        declared = [link for link in outbound if link["verb"] in ("defines","declares","member")]
        outbound = [link for link in outbound if link["verb"] not in ("defines","declares","member")]
    steps = []
    for kind,line,value,*guard in sorted(rows,key=lambda x:(x[0]!="Input",x[1]))[:96]:
        step=dict(kind=kind,text=value[:320],line=line,end=line,branch=[])
        condition = guard[0] if guard else getattr(graph,"branch_lines",{}).get((item["path"],line))
        if condition:
            step["role"] = kind+" · "+condition
            step["guard"] = condition
        if kind in ("True","False"):
            step.update(branch=[kind],kind="Outcome")
        if not 0<=line-start<min(160,len(lines)) or len(lines[line-start])>320:
            step["snippet"]=value[:320]
        steps.append(step)
    source="\n".join(line[:320] for line in lines[:160])
    return dict(item=dict(id=key,name=owner+item["name"],path=item["path"],line=start,end=start+len(lines)-1,
                          kind=item["type"],source=source,truncated=len(lines)>160 or any(len(l)>320 for l in lines)),
                steps=steps,annotation=result,callers=[],callerCount=len(inbound),limited=len(rows)>96,
                inbound=inbound[:96],outbound=outbound[:96],more=len(declared)>96 or len(outbound)>96 or len(inbound)>96,
                members=members,declared=declared[:96],foreign=True)
