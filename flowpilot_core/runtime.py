"""One private, consent-bound trace. Local integer IDs never carry transport payloads."""
LIMIT = 500
KINDS = {
    "python": {"call","line","return","exception","unwind","resume"},
    "godot": {"connect","disconnect","emit","delivery","enter","exit","transition"},
    "browser": {"request","response","retry","redirect","failure","timeout"},
    "server": {"receive","respond","failure"},
}
GAPS = {"sequence","revision","span","identity","unsupported","limit","incomplete","unobserved","timeout"}


def identifier(value):
    return type(value) is int and 0 < value < 2**53


class Recording:
    def __init__(self,run,snapshot,paths,*,consent=False):
        self.run,self.snapshot = run,snapshot
        self.paths = dict(paths)
        self.active = consent is True and bool(run and snapshot)
        self.events = []
        self.consumed = set()

    def gap(self,reason):
        if not self.active:
            return
        if len(self.events)>=LIMIT:
            self.events.pop()
            reason="limit"
        self.events.append(dict(kind="gap",reason=reason if reason in GAPS else "incomplete",
                                sequence=len(self.events)+1,redacted=True))
        self.active=False

    def append(self,run,snapshot,sequence,adapter,kind,path,line,*,process=1,thread=1,
               parent=None,correlation=None,visit=None,instance=None):
        if not self.active:
            return
        if len(self.events)>=LIMIT:
            return self.gap("limit")
        if run!=self.run or snapshot!=self.snapshot:
            return self.gap("revision")
        if not identifier(sequence) or sequence!=len(self.events)+1:
            return self.gap("sequence")
        if not isinstance(path,str) or path not in self.paths or not identifier(line) or line>self.paths[path]:
            return self.gap("span")
        if not isinstance(adapter,str) or not isinstance(kind,str) or kind not in KINDS.get(adapter,()):
            return self.gap("unsupported")
        if not identifier(process) or not identifier(thread) or any(
                n is not None and not identifier(n) for n in (parent,correlation,visit,instance)):
            return self.gap("identity")
        if parent:
            if parent>=sequence:
                return self.gap("identity")
            prior=self.events[parent-1]
            if prior["correlation"]!=correlation or (prior["adapter"]!=adapter and correlation is None):
                return self.gap("identity")
        if adapter in ("server","browser"):
            allowed={
                ("browser","request"):{None,"browser.retry","browser.redirect"},
                ("browser","retry"):{"browser.failure","browser.timeout"},
                ("browser","redirect"):{"browser.request","server.respond"},
                ("browser","timeout"):{"browser.request"},
                ("browser","failure"):{"browser.request","server.failure"},
                ("browser","response"):{"browser.request","server.respond"},
                ("server","receive"):{"browser.request"} if correlation else {None},
                ("server","respond"):{"server.receive"},
                ("server","failure"):{"server.receive"},
            }
            if (prior["adapter"]+"."+prior["kind"] if parent else None) not in allowed[adapter,kind]:
                return self.gap("identity")
            if parent:
                # A server reply and a browser timeout can coexist. Each side
                # can finish its own attempt only once, including via a reply.
                origin=parent
                if adapter=="browser" and prior["adapter"]=="server":
                    origin=self.events[prior["parent"]-1]["parent"]
                key=(adapter,origin)
                if key in self.consumed:
                    return self.gap("identity")
                self.consumed.add(key)
        self.events.append(dict(sequence=sequence,adapter=adapter,kind=kind,path=path,line=line,
                                process=process,thread=thread,parent=parent,correlation=correlation,
                                visit=visit,instance=instance,redacted=True))

    def stop(self):
        self.active=False

    def forget(self):
        self.stop()
        self.events.clear()

    def export(self):
        return dict(schema=1,run=self.run,snapshot=self.snapshot,events=[dict(e) for e in self.events])


def python_trace(run,files):
    bounds={p:f.get("line_count",max((s.get("end",1) for s in f["symbols"]),default=0)) for p,f in files.items()}
    trace=Recording(run["id"],run["snapshot"],bounds,consent=True)
    for i,event in enumerate(run["events"],1):
        if not trace.active:
            break
        if not identifier(event["line"]) or event["line"]>bounds.get(event["path"],0):
            trace.gap("span")
            break
        if event.get("gap"):
            trace.events.append(dict(kind="gap",reason="unobserved",sequence=i,redacted=True))
            continue
        parent=event.get("edge")
        if parent is not None and 0<=parent<len(trace.events) and trace.events[parent]["kind"]=="gap":
            event.pop("edge")
            parent=None
        trace.append(trace.run,trace.snapshot,i,"python",event["kind"],event["path"],event["line"],
                     visit=event["invocation"],parent=None if parent is None else parent+1)
    if run["incomplete"]:
        trace.gap("timeout" if run["state"]=="timeout" else "incomplete")
    trace.stop()
    return trace.export()
