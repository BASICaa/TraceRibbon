"""Create a Windows installer source ZIP from committed public files only."""
from hashlib import sha256
from pathlib import Path
import io
import json
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main(tag=None):
    paths = ["flowpilot_core", "explorer", "plugin", "study", "examples", "docs",
             "README.md", "traceribbon.cmd", "flowpilot.cmd", "CHANGELOG.md", "SECURITY.md",
             "ROADMAP.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md"]
    archive = subprocess.check_output(["git", "archive", "--format=zip", "HEAD", "--", *paths], cwd=ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            for name in ("examples/delivery-tour.html", "examples/Shop/test_delivery.py"):
                if not source.read(name):
                    raise ValueError(f"Missing review example {name}")
            for name in source.namelist():
                path = Path(name)
                if any(p.startswith(".") or p == "__pycache__" for p in path.parts) or path.name == "binding.json":
                    raise ValueError(f"Unexpected private file {name}")
            source.extractall(base / "src")
        sys.path.insert(0, str(base / "src"))
        from flowpilot_core import bundle, claude_plugin
        version = bundle.COMMAND_VERSION
        if tag and not re.fullmatch(r"v" + re.escape(version) + r"-preview\.[1-9][0-9]*", tag):
            raise ValueError("Expected v" + version + "-preview.N")
        if not (base / "src/traceribbon.cmd").is_file() or bundle.BASE != base / "src":
            raise ValueError("Incomplete source archive")
        codex = bundle.build(None, base / "codex", universal=True)
        claude = claude_plugin.build(base / "claude") / claude_plugin.NAME
        for manifest in (codex / "plugin.json", claude / ".claude-plugin/plugin.json"):
            if json.loads(manifest.read_text(encoding="utf-8"))["version"] != version:
                raise ValueError("Manifest version mismatch")
        claude_plugin.check_runtime(claude)
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    file = out / ("TraceRibbon-" + (tag or version) + ".zip")
    file.write_bytes(archive)
    digest = sha256(archive).hexdigest()
    file.with_suffix(".zip.sha256").write_text(f"{digest}  {file.name}\n", encoding="ascii")
    print(file.name, digest)


if __name__ == "__main__":
    main(*sys.argv[1:])
