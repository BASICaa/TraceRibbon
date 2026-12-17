# Changelog

## v0.9.0-preview.1

TraceRibbon 0.9.0 adds canvas editing for Windows.

- Switch between horizontal, vertical and radial layouts. Move, align and lock cards, snap to a grid and undo changes.
- Color cards and connections, add notes, and highlight or isolate a path.
- Save named views and review an SVG before exporting it. Project saves are optional.
- Preview a suggested layout in Codex or paste a reply from `/traceribbon:arrange` in Claude Code. Card names are optional. Only **Apply layout** moves cards.

Run `.\traceribbon.cmd update` for Codex or add `--host claude` for Claude Code. Restart the host after updating. Existing maps keep their original format.

Layout tests use controlled model replies. Fresh Windows profile and independent second-computer reading trials remain pending.

## v0.8.7-preview.1

First packaged preview for Windows. The plugin reports version 0.8.7.

- Explore Python call paths and Godot scenes, follow edits and inspect recorded Python values.
- Open the same saved map in Codex Desktop and Claude Code with separate sessions.
- Share an offline tour or [try the checkout bug](https://basicaa.github.io/TraceRibbon/).
- Verify installer downloads with SHA256. The ZIP contains source and launchers. It builds host-specific plugins locally.

Extract to a new directory. Follow [Quick start](https://github.com/BASICaa/TraceRibbon#quick-start) or [Claude Code setup](https://github.com/BASICaa/TraceRibbon#claude-code) from the extracted directory, skipping the clone step. Existing users should keep the prior folder for rollback.

Fresh Windows profile and independent second-computer reading trials remain pending. Automated host checks use simulated interactions.
