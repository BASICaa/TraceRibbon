"""M58. Run from repository root with python -B checks/performance.py."""
import json
import math
import os
from pathlib import Path
import platform
import sys
import tempfile
from time import perf_counter
from importlib.metadata import distributions

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from flowpilot_core import analysis, portable
from flowpilot_core.explorer import Explorer
from flowpilot_core.project import Project, FILE_LIMIT


def measure(n, repeats=30):
    samples = {}
    def timed(key, fn, *args):
        start = perf_counter()
        result = fn(*args)
        if trial >= 0:
            samples.setdefault(key, []).append((perf_counter()-start)*1000)
        return result

    for trial in range(-2,repeats):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            body = "def f(): return 1\n" + "f()\n"*10
            for i in range(n):
                (root/f"m{i}.py").write_text(body)
            (root/"caller.py").write_text("import m1\nm1.f()\n")
            project = Project(root)
            doc,_ = timed("cold",project.refresh)
            _,stats = timed("unchanged",project.refresh)
            assert stats["parsed"] == 0
            (root/"m1.py").write_text(body.replace("return 1","return 2"))
            doc,stats = timed("edit",project.refresh)
            assert stats["parsed"] == 1
            index = doc["index"]
            files = {p.name:analysis.parse_file(p.name,p.read_bytes()) for p in root.glob("*.py")}
            assert files == index["files"] and analysis.resolve(dict(sorted(files.items()))) == index["calls"]
            app = Explorer(root,doc["project_id"])
            app._bind(doc)
            hits = timed("search",app.search,"m1.f")
            key = next(x["id"] for x in hits["items"] if x["name"]=="m1.f")
            assert timed("path",app.impact,key,3)["paths"]
            stop = dict(title="Function",claim="Returns two",why="Updated literal",
                        references=[dict(name="f",line=1)])
            tour = dict(format=portable.FORMAT,question="Which function changed?",audience="Developers",stops=[stop]*24)
            assert "Updated literal" in timed("html",portable.render,tour,"html")
            if trial == 0:
                (root/"huge.py").write_bytes(b" "* (FILE_LIMIT+1))
                assert project.refresh()[0]["index"]["skipped"]["huge.py"] == "file too large"
    return {k:dict(n=len(v),p50=round(sorted(v)[math.ceil(len(v)*.5)-1],3),
                   p95=round(sorted(v)[math.ceil(len(v)*.95)-1],3)) for k,v in samples.items()}


if __name__=="__main__":
    print(json.dumps(dict(system=platform.platform(),cpu=platform.processor(),cores=os.cpu_count(),
          python=platform.python_version(),packages={p.name:p.version for p in distributions()
          if p.name and p.name.lower().startswith("tree-sitter")})), flush=True)
    for size in (50,200):
        result=measure(size)
        print(json.dumps({size+1:result}),flush=True)
        if size==50 and (result["edit"]["p95"]>2000 or result["search"]["p95"]>250):
            raise SystemExit("Medium interaction budget exceeded")
