"""Shared static adapter contracts and bounded, source-free coverage reports."""
from pathlib import PurePosixPath
from .analysis import ANALYZER
from .resources import IMAGES

FONTS = (".woff",".woff2",".ttf",".otf")
SCRIPT = (".tsx", ".jsx", ".ts", ".js")
WEB = (*SCRIPT, ".html", ".css")


def adapter(version, suffixes, names, supports, context, cost, invalidate, fallback):
    return dict(version=version, suffixes=suffixes, names=names, supports=supports,
                context=context, cost=cost, invalidate=invalidate, fallback=fallback)


ADAPTERS = {
    "python": adapter(ANALYZER, (".py",), (), "Definitions, imports and static calls",
                      "Python AST", "Incremental file parsing", "Source, imports, bases or patches",
                      "Dynamic dispatch can hide callers."),
    "web": adapter("web-6", WEB + IMAGES + FONTS + (".vue",), ("package.json",),
                   "JS, TS, Vue, markup, styles and route leads", "Per-language grammar and local manifests",
                   "Layer scan, optional TypeScript comparison", "Files, aliases, packages or helper",
                   "Computed targets and external typings can be unavailable."),
    "dotnet": adapter("dotnet-2", (".sln",".csproj",".cs"), (), "Projects, types and local methods",
                      "SDK folder convention and C# grammar", "Layer scan, optional Roslyn comparison",
                      "Solution, project, sources or helper", "Build conditions and custom membership can hide targets."),
    "godot": adapter("godot-3", (".gd",".tscn",".tres"), ("project.godot",),
                     "Scenes, scripts, signals and registrations", "Project root and local resources",
                     "Layer scan with bounded scene recovery", "Scenes, scripts, UIDs or project settings",
                     "Static registrations cannot establish delivery."),
}


def detects(layer, path):
    spec = ADAPTERS[layer]
    return path.lower().endswith(spec["suffixes"]) or PurePosixPath(path).name in spec["names"]


def report(layer, sites, errors, skipped=(), missing=None, semantic=None, clipped=False, offset=0, ranges=None):
    missing = missing or {}
    rows, total = [], 0

    def add(path, reason, line=None, column=None):
        nonlocal total
        if offset <= total < offset+24:
            rows.append(dict(path=path, reason=reason, line=line, column=column))
        total += 1

    for path in sorted(errors):
        reason = "Invalid manifest" if path.endswith(("package.json",".csproj","tsconfig.json","project.godot")) else "Parse failed"
        add(path, missing.get(path, reason))
    for path in skipped:
        add(path, "Outside scan budget or unsupported input")
    for path, spans in (ranges or {}).items():
        for line,start,end in spans:
            add(path, f"Skipped scene data · bytes [{start}, {end})", line)
    for site in sites:
        if site.get("status") != "resolved":
            add(site["path"], site.get("verb","call")+" · "+site.get("status","unknown"),
                site.get("line"), site.get("column"))
    return dict(layer=layer, contract=ADAPTERS[layer], helper=semantic, clipped=clipped,
                sites=len(sites), uncertain_sites=sum(s.get("status")!="resolved" for s in sites),
                unsupported_sites=sum(s.get("status")=="unsupported" for s in sites),
                issues=rows, offset=offset, total=total)


def python_report(app, offset=0):
    invalid = [p for p,f in app.index["files"].items() if "diagnostic" in f]
    return report("python",app.calls,invalid,app.index["skipped"],offset=offset)
