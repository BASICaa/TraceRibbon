"""Local command line for testing the map core independently of the Codex adapter."""
import argparse
import json
import sys
from collections import Counter

from .project import Project
from .store import MapError

HINTS = {
    "busy": "Another writer is active. Retry after it finishes.",
    "revision_conflict": "Reopen the saved map and retry with its current revision.",
    "invalid_root": "Choose an existing, direct project directory.",
    "wrong_project": "Use the original project root. Keep the copied data separate.",
    "unknown_directory": "Inspect the existing .flowpilot folder. No replacement was attempted.",
    "unsupported_schema": "Open this map with a compatible version.",
    "missing_map": "Inspect the existing folder and try recovery if a backup exists.",
    "damaged_map": "Preserve the damaged file. Use recovery to inspect the last readable copy.",
    "source_changed": "Wait for source edits to finish and scan again.",
    "incomplete_scan": "Check permissions, linked paths and file sizes. The saved map was retained.",
    "io_error": "Check local permissions and available space, then reopen the saved map.",
}


def main():
    parser = argparse.ArgumentParser(description="Inspect local Python source without executing it.")
    parser.add_argument("command", choices=["scan", "show", "recovery"],
                        help="scan writes .flowpilot. The other commands only read saved data.")
    parser.add_argument("root", help="Explicit local project directory")
    parser.add_argument("--details", action="store_true", help="Include static symbols and call sites")
    args = parser.parse_args()
    try:
        project = Project(args.root)
        if args.command == "scan":
            document, summary = project.refresh()
        else:
            backup = args.command == "recovery"
            document = project.read(recovery=backup)
            if document is None:
                raise MapError("not_indexed")
            summary = dict(state="recovery_copy" if backup else "saved_unverified")
        index = document["index"]
        files, calls = index["files"], index["calls"]
        diagnostics = {path: f["diagnostic"] for path, f in files.items() if "diagnostic" in f}
        summary.update(root=str(project.store.root), project_id=document["project_id"],
                       revision=document["revision"], snapshot_id=index["snapshot_id"],
                       analyzer=index["analyzer"], files=len(files), diagnostics=diagnostics,
                       skipped=index["skipped"], partial=bool(diagnostics or index["skipped"]),
                       calls=Counter(site["status"] for site in calls),
                       references=Counter(ref["status"] for ref in document["work"].values()),
                       warning=project.store.warning)
        if args.details:
            summary["definitions"] = {path: f["symbols"] for path, f in files.items()}
            summary["sites"] = calls
        print(json.dumps(summary, indent=2))
        return 0
    except (OSError, MapError) as exc:
        code = str(exc) if isinstance(exc, MapError) else "io_error"
        hint = HINTS.get(code, "Check the selected directory and preserve any existing working file.")
        print(json.dumps(dict(error=code, hint=hint)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
