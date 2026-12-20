<h1 align="center">TraceRibbon</h1>

<p align="center"><strong>Why did an $8 credit trigger a $6 delivery fee?</strong></p>

<p align="center">
  <a href="https://basicaa.github.io/TraceRibbon/"><strong>Try the checkout bug</strong></a> &nbsp;·&nbsp;
  <a href="https://basicaa.github.io/TraceRibbon/replay.html"><strong>Watch the Python replay (0:36)</strong></a>
</p>

<p align="center">
  <img alt="Status: source preview" src="https://img.shields.io/badge/status-source%20preview-b55c20">
  <img alt="Host: Codex Desktop" src="https://img.shields.io/badge/Codex-Desktop-22262b">
  <a href="#claude-code"><img alt="Host: Claude Code" src="https://img.shields.io/badge/Claude-Code-cc785c"></a>
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-306499">
  <img alt="Python 3.11 or newer" src="https://img.shields.io/badge/Python-3.11%2B-356b52">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#claude-code">Claude Code</a> ·
  <a href="https://github.com/BASICaa/TraceRibbon/releases">Releases</a> ·
  <a href="ROADMAP.md">Roadmap</a> ·
  <a href="CONTRIBUTING.md">Contribute</a> ·
  <a href="#try-the-shop-example">Try the example</a> ·
  <a href="#codex-commands">Commands</a> ·
  <a href="#language-support">Languages</a> ·
  <a href="#privacy-and-execution">Privacy</a>
</p>

TraceRibbon maps your code locally for Codex Desktop and Claude Code. Follow a call from the terminal or open the canvas to see the lines that connect two functions. Replay a trusted Python script on the canvas, then turn the path into an interactive HTML tour a teammate can open offline.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/tour-light.png">
  <img alt="TraceRibbon showing the checkout call, the delivery rule and the two stops of a guided tour" src="docs/tour.png" width="100%">
</picture>

**Prefer an offline copy?** [Download the two-stop tour](https://raw.githubusercontent.com/BASICaa/TraceRibbon/main/examples/delivery-tour.html) using **Save link as**, then open the HTML file in a browser. Use the arrow keys to move between stops. [Read the sample source](examples/Shop/).

## Quick start

For a versioned download, choose the installer ZIP from [Releases](https://github.com/BASICaa/TraceRibbon/releases). Compare `Get-FileHash .\TraceRibbon-*.zip` with its SHA256 file. Extract to a new folder, open PowerShell there and skip the clone and directory change below.

You'll need **Windows**, **Codex Desktop** with local plugin support, Git and Python 3.11+. The example uses a dedicated Conda environment. You can also use a base Python installation with pip. The Windows launcher needs access to its base interpreter, so avoid installing MCP only inside a standard `venv`.

In PowerShell with Conda available, run

```powershell
git clone https://github.com/BASICaa/TraceRibbon.git
cd TraceRibbon
conda create -n traceribbon python=3.11 pip -y
conda activate traceribbon
python -m pip install "mcp==1.28.1"
.\traceribbon.cmd install
.\traceribbon.cmd doctor
```

Look for **TraceRibbon 0.9.0 enabled** and **Local Python launcher OK**. Keep the environment installed. Restart Codex Desktop, open a project and type this in a fresh chat.

```text
traceribbon open
```

Check the proposed folder and select **Create map**. On later visits TraceRibbon refreshes the map and keeps your notes and tours. If Codex misses the command, select the **flowpilot-explorer:traceribbon** skill.

> **Upgrading from FlowPilot?** Run `.\traceribbon.cmd update` in place of `install`. The plugin still uses the `flowpilot-explorer` registration and `.flowpilot` data format. Leave existing project folders in place.

## Claude Code

The Windows plugin can also run in Claude Code in a terminal. Use the same Python environment and MCP dependency as above. Install the Claude Code CLI and make sure `claude --version` works, or set `$env:TRACERIBBON_CLAUDE` to the full executable path. The Claude-only installation does not require Codex.

```powershell
.\traceribbon.cmd install --host claude
.\traceribbon.cmd doctor --host claude
```

Restart Claude Code in a single project folder. Use **/traceribbon:open** and confirm the proposed folder on first use. If the host cannot ask for confirmation, create the map from the [browser canvas](#browser-canvas) or Codex first. An existing map opens directly. Both hosts use the same local `.flowpilot` directory. They keep separate sessions.

| Claude Code command | Terminal result |
| --- | --- |
| `/traceribbon:open` | Project counts. Add a qualified Python name or Godot file such as `Levels/Main.tscn` to inspect links. |
| `/traceribbon:refresh` | Updated counts and number of Python files reparsed |
| `/traceribbon:explain parcel.fee` | Static steps, related definitions and line numbers |
| `/traceribbon:trace orders.checkout parcel.fee` | A possible static call path |
| `/traceribbon:impact parcel.fee` | Potential callers up to two levels away |
| `/traceribbon:graph callers parcel.fee` | Versioned call sites with file and line citations |
| `/traceribbon:debug` | Eligible Python entry files for review |
| `/traceribbon:present` | Saved tour and stop counts |
| `/traceribbon:export` | Tour readiness and outstanding reviews |

Claude sees limited metadata such as relative paths, symbol names and line references. The terminal adapter excludes source bodies, private notes, runtime values and session tokens. Use the browser or Codex canvas for interactive graph navigation, approving a run, presenting stops or writing an export. Godot support is static.

Use `--host claude`, `--host codex` or `--host both` with `install`, `doctor`, `update` and `uninstall`. Omitting the flag keeps the Codex default. For both hosts, operations run in order. If the second fails, the first may already have succeeded. Check each with `doctor` and retry only the affected host.

## Arrange the canvas

In **Map**, use the layout selector beside the zoom controls. **Auto layout** adapts to the available space. Choose **Horizontal** or **Vertical** for a fixed direction, or **Radial** to put the open function or a highly connected node at the center.

Choose **Arrange** to edit the current view. Drag a card or focus it and use the arrow keys. Hold Shift for larger steps. Moving a node switches to **Freeform**. Leave space between cards or the move snaps back.

Select a line to change its color or width. Select a card to style that card, its connections or a single relationship from the dropdown. The slashed swatch clears a color. **Auto width** restores the original line weight.

Choose **Add note** on one card or connection. Give it a short label, a longer note or both. For example, label the line from `checkout` to `fee` “After credit” and note why the order fell below the delivery threshold. Choose **Apply**, then **Done** to resume browsing. **Notes** lists all annotations in the current view, including labels that couldn't fit beside a line. To change or remove a note, select its card or line in **Arrange** and choose **Edit note**.

Use the curved arrows to undo or redo edits. **Reset view** clears this view's layout edits, including notes, colors, line widths and path groups. Replay hides these edits so observed events stay visible.

### Preview an AI layout

Open **Map → Arrange → Suggest layout**. Choose a goal such as **Follow dependencies**, then **Review request**. The request covers the current map (2–48 cards, up to 256 connections). It includes a one-use ticket, the goal, card numbers, locks and links. Names can reveal file paths and are off by default. Source bodies, replay values and private notes stay out of the request.

- **Codex** — Choose **Send to Codex**. After the reply, choose **Check layout** in Arrange.
- **Claude Code** — In the standalone canvas choose **Continue to reply**. Copy the reviewed `/traceribbon:arrange` command into Claude Code. Paste its JSON reply back into the canvas and choose **Preview layout**.

Inspect the proposed positions or choose **Actual size** for a closer look. **Discard** leaves the map alone. **Apply layout** moves unlocked cards locally. Use **Undo** to restore the previous layout or **Save to project** to persist it. Requests expire after 15 minutes. If the source or layout changed, start a new request.

### Highlight a path

Open **Paths** beside the map legend. Name a group, search for connections and tick the ones you want. Choose **Apply** to highlight them together. For example, group the calls from `orders.checkout` and `orders.estimate` to `parcel.fee` to compare how they calculate delivery.

- **Only this group** fits the selected connections on screen and hides the rest. **Clear** restores the full map and its camera position. Opening a different map or replay clears the filter.
- To start from the canvas, select a line or cards in **Arrange** before opening **Paths**. A single card selects its connections. Multiple cards select the lines between them.
- Reopen **Paths** to switch groups, create another or **Edit** a group. You can rename it, change its connections or remove it. Groups use existing map relationships, including any unresolved links you select. A group does not prove execution order.

After a refresh, missing connections appear as **unavailable**. An individual Python call site may need to be reselected if its line moves or its caller changes. Unresolved web links are tied to the indexed revision. Applying an edit drops unavailable links.

Shift-click more cards, or turn on **Multi-select** and tap the cards you want. Drag a selected card to move the group. **Snap** uses a 20-pixel grid. **Align / gaps** aligns two or more cards or evens out the gaps between three or more. **Lock** keeps selected cards in place. Unlock them before moving the group.

**Arrange → Save to project** stores this view's layout, styles, notes, path groups, locks and grid setting in `.flowpilot/layouts.json`. Anyone with that file can read the notes and group names. Open the same view in another canvas session to restore it. If another session saved first, refresh to load its version. A refresh after a conflict replaces your unsaved changes for that view. Without an explicit save, edits stay in the current canvas and local browser storage when available. Shared tours and recorded evidence exclude these preferences.

### Save and share a map view

Open **Views** beside the legend. Enter a name and choose **Save view**. Save up to 12 arrangements of the current map. Each remembers its layout, colors, notes, path groups, active filter and camera. Try saving a full overview and a second view with **Only this group** turned on.

Choose a name to open its saved arrangement. Switching uses the graph already on screen. **Manage** lets you rename, replace or delete a view. Arrange's undo button can reverse a switch or edit. **Reset view** clears the working layout and keeps your named copies. If the graph changes, review the new map before replacing an incompatible view.

Views stay in browser storage when available. **Arrange → Save to project** includes all named copies for this map in the layout file, including their private notes. The project layout file has a 256 KiB limit.

To share a picture, open the desired view and choose **Views → Review export**. The static SVG covers the entire displayed graph, including cards outside the viewport. Use **Only this group** first to exclude other connections. Card names and short annotation labels are optional. Check the preview and **Review all exported text** before choosing **Download SVG**. File paths and private wording can appear in the text you enable. Source bodies, long notes, saved view names and recorded values stay out of the picture. The SVG opens offline.

## Keep a map current

Open the same folder in Codex and Claude Code. Both use the saved `.flowpilot` map. Save a Python file and leave the canvas visible. After a short pause, TraceRibbon groups nearby saves, reparses changed files and reopens the selected definition when it still exists. A changed definition can mark an explanation or tour stop for review. Your words stay saved.

- **Codex and browser** check about every three seconds while the canvas is idle. Close dialogs, the side panel or replay to let the view update. Project detects new companion filenames. An open Godot, web or .NET view also checks its own source files.
- **Claude Code** checks the Python map after a workspace command while its MCP server remains running. Graph queries stay read-only. When you switch folders, open the desired project again. Each new open checks for edits made while the plugin was closed.
- **Recovery** is available through **Retry refresh**, `traceribbon refresh` or `/traceribbon:refresh`. A periodic content check catches edits with unchanged file size and timestamp. If a save conflicts, keep a copy of your draft, refresh and review the current version before saving again.

Automatic checks never execute project code, send a chat message or export a file.

## Ask about the graph

Open the project map first. Both assistants can answer from the same saved graph. In the Shop example, asking who calls `parcel.fee` points to the calls in `orders.py` at lines 4 and 7.

| Question | Codex | Claude Code |
| --- | --- | --- |
| Who calls this function? | `traceribbon graph callers parcel.fee` | `/traceribbon:graph callers parcel.fee` |
| What does it call? | `traceribbon graph dependencies orders.checkout` | `/traceribbon:graph dependencies orders.checkout` |
| What could a change affect? | `traceribbon graph impact parcel.fee` | `/traceribbon:graph impact parcel.fee` |
| Where does this scene send signals? | `traceribbon graph signals Light.tscn` | `/traceribbon:graph signals Light.tscn` |

Use an exact Python name or replace `Light.tscn` with a scene or script path in your Godot project. Dependencies cover outgoing Python calls. Impact follows resolved callers up to two levels. A static link shows a possible path through the code. Only a recorded run can show what executed.

The read-only `graph_query` tool returns up to 12 links with relative paths, lines and a version for follow-up questions. Unknown or ambiguous targets are unconfirmed. A partial result can omit links. Refresh after changing Python files and ask again if the version changed. Queries omit source bodies, notes and captured values.

## Browser canvas

With Python 3.11+ available, run this from your TraceRibbon source folder in PowerShell. Choose a project outside the TraceRibbon checkout.

```powershell
.\traceribbon.cmd canvas "D:\Projects\My Game"
```

The launcher opens your default browser. Alternatively, add `--no-browser` to print a private link. Open it once on this computer within two minutes. Keep it out of chats and logs. To use the current project folder, invoke the launcher by full path and omit the folder argument.

Confirm **Create map** on first use. For a Godot project choose **Project → Explore Godot**. For Python, select a function to see its source or choose **Debug** to review a script. Approve only trusted code. AI requests are preview-only in the browser.

Reload the same tab to reopen the saved map, pins and tours. Reloading stops active runs and discards private session values. Use **End session** or press **Ctrl+C** in the terminal to stop the server. Closing the tab alone leaves it running until 30 minutes of inactivity.

## Try the Shop example

Open **[examples/Shop](examples/Shop/)** as the workspace in Codex Desktop. That folder should be the project root so the function names below match. Start with `traceribbon open`.

1. **Explore** · Search for [`parcel.fee`](examples/Shop/parcel.py) and select **Explore**. Both `estimate` and `checkout` call this rule. Follow [`orders.checkout`](examples/Shop/orders.py) to see which amount it passes.
2. **Debug** · Read [the sample script](examples/Shop/test_delivery.py), then choose **Debug → test_delivery.py → Approve and run**. Open **Call list** and filter for `parcel.fee`. Two visits appear, one for each checkout.
3. **Tour** · Select `orders.checkout`, then **Tour → Record tour**. Highlight line 7, add a caption and follow `parcel.fee` to highlight line 2. Choose **Review tour → Save tour**. Take a detour and use **Return to stop** to pick up where you left off.
4. **Share** · Choose **Edit & export → Export**. Pick the stops, review the file and download **Offline HTML**. You can also save an editable snapshot or an SVG diagram.

<details>
<summary>See which tests might reach a function</summary>

![The impact panel separates possible callers in test files from other callers, with the selected source in the center](docs/impact.png)

A path in source tells you where to look. A recorded visit shows what actually ran in that particular execution. The sample also has an unrelated [parking fee](examples/Shop/parking.py) with the same function name.

</details>

## Codex commands

Type these in **Codex chat**. Omit a target to pick one on the canvas.

| Command | What opens |
| --- | --- |
| `traceribbon open` | The current workspace map, with source available inline |
| `traceribbon refresh` | A refresh report showing how much changed |
| `traceribbon explain parcel.fee` | A question and source preview for your review |
| `traceribbon trace orders.checkout parcel.fee` | A possible call path between two definitions |
| `traceribbon impact parcel.fee` | Callers grouped by distance from the function |
| `traceribbon debug test_delivery.py` | A script review before any execution |
| `traceribbon present` | Your walkthrough library |
| `traceribbon export` | A choice of tour, stops and file format |

Use **Function** to inspect inputs, branches and returns beside the source. In Debug, click **Continue** to advance once or hold the arrow to keep stepping. Release to stop. You can also hold the previous arrow and the comparison controls. Value capture is optional.

## Large projects and node descriptions

- **Project** groups files by folder. **Explore web** opens the web map. A Next.js project with an app router opens at its root page or layout. TraceRibbon recognizes the explicit `@/*` to `./src/*` mapping in a JSON root `tsconfig.json`. Cache folders, vendored dependencies and generated build output are skipped. Refresh an older map to apply the new filters.
- **Calls** lists the caller, target and number of source locations. Filter the current page and choose a connection to see the lines behind it.
- **Describe nodes** previews the names, paths, local hints and available Python excerpts for up to 24 nodes at a time. Choose **Send to Codex**, then **Check descriptions** after the reply. Codex suggestions are unverified and stay in the current canvas session. Refresh clears them. The initial hints come from the local graph.
- During longer operations a centered status dialog blocks conflicting inputs. You can still cancel a running script from the replay bar.

## Language support

| Source | Available features |
| --- | --- |
| Python | Persistent map, call paths, function view, replay, value comparison and tours |
| JavaScript, TypeScript, JSX, TSX, Vue, HTML and CSS | Optional web view for components, handlers, selectors and linked assets |
| Godot | Main scene, scene tree, attached scripts, instances, GDScript functions, signals and direct local calls |
| C# and .NET | Optional view for solutions, libraries, project references, types and inheritance |

### Explore Godot

Open the folder containing `project.godot` in Codex and type `traceribbon open`. Confirm **Create map** on first use. Choose **Project → Explore Godot**. The map starts at the configured main scene when its path or UID resolves. To go straight to a file, type `traceribbon open Levels/Main.tscn` with its project-relative path. Follow an instance or attached script, then select **Relationships** to inspect source lines. **Scene nodes & symbols** finds a node, signal or function by name. Use **Reload Godot** after edits.

TraceRibbon reads local `project.godot`, `.tscn`, `.tres`, `.gd` and script UID metadata. It skips engine caches. No Godot installation is required. Binary assets, built-in methods, dynamically chosen targets and cross-workspace links may remain unresolved. The reader recognizes common text patterns and does not check GDScript syntax or simulate signal delivery. Use the .NET view for C# declarations.

The Godot, web and .NET views are static and held in memory. Dynamic calls and ambiguous declarations can remain unresolved. Python replay follows one process.

<details>
<summary>Enable web, .NET and image previews</summary>

In the repository root with the same Python environment active, stage the parser wheels once. The second command adds optional image decoders.

```powershell
python -m pip install --only-binary=:all: --no-compile --target .venv/web -r plugin/web-requirements.txt -r plugin/dotnet-requirements.txt
python -m pip install --only-binary=:all: -r plugin/preview-requirements.txt
.\traceribbon.cmd update
```

Restart Codex Desktop. In **Project**, choose **Explore web** or **Explore .NET**. Reload that view after editing the files.

</details>

### Optional Godot recording fixture

From the repository root with Python and Godot 4 installed, run the disposable signal example with an explicit engine path.

```powershell
python -m flowpilot_core.godot_probe --engine "C:\path\to\godot.exe" --record --output signal.json
```

Open **Runs → Open fixture recording** and choose the new JSON. The headless example creates two listeners, disconnects one, emits a deferred signal, frees the scene and changes the active scene. Only a recorded delivery identifies a receiver. This prototype does not instrument your game. Without a recording the map stays static. Delete the JSON when finished.

### Optional HTTP fixture

With Node, Playwright and Edge available, run `python -m flowpilot_core.http_probe --record --output requests.json` from the repository root. Open it through **Runs → Open fixture recording**. Ctrl+C cancels the command. The disposable loopback example makes concurrent requests, retries a failure, follows a fixture redirect and times out. It records numeric track IDs and parent links, excluding bodies, URLs, credentials and headers. Uncorrelated requests stay separate. No recorder is required to browse static routes. Delete the JSON when finished.

### Playback controls

Use **Play** for paced replay or tap **Next event** once. Hold the button or Space to keep stepping and release to stop. Scrub or step backward without rerunning code. Playback pauses at a recording gap. Reduced motion uses discrete steps. Imported fixture events show explicit parent links only. They do not carry value samples. Python comparisons use the first supported difference between observed values.

## Privacy and execution

- **Mapping** reads source without executing it. The unencrypted `.flowpilot/` directory stores project data. Keep it out of version control and shared archives.
- **Claude Code commands** return static metadata to the current conversation. Review tool permissions for sensitive projects.
- **Ask Codex** and draft requests can send selected source to the current conversation. Review the preview first. The plugin uses your existing Codex session.
- **Debug** runs the selected script with your Windows account's permissions. Only approve trusted scripts and dependencies.
- **Export** includes the selected labels and can include captions and reviewed test results. Source bodies, local paths and private notes are omitted. Review the exact file before sharing. Send the HTML alone for offline reading.

## Update or remove

Run these commands from the cloned folder in PowerShell with the same environment active. Restart Codex Desktop after changes.

```powershell
git pull --ff-only
.\traceribbon.cmd update
.\traceribbon.cmd doctor
```

To remove the plugin and its local marketplace, run `.\traceribbon.cmd uninstall`. Saved project maps and local builds remain on disk.

If the wrong Python starts, set `$env:TRACERIBBON_PYTHON` to the full path of its `python.exe`. If Desktop discovery fails, set `$env:TRACERIBBON_CODEX` to the full path of the Codex CLI executable. Then retry the command.

## Development

The [map and recorder](flowpilot_core/) are written in Python. The [canvas](explorer/) uses HTML, CSS and JavaScript. The [packager](flowpilot_core/bundle.py) assembles the MCP server and local UI during installation.

Install the optional parsers and image dependencies above for the full Python suite. The browser check uses Node.js, Playwright and Microsoft Edge. It runs the packaged MCP server against the Shop example with a simulated Codex frame.

```powershell
python -B -m unittest discover -s tests
npm install --no-save --package-lock=false playwright
node checks/explorer-browser.mjs (Get-Command python.exe).Source --studio
```

With both CLIs available, run `python -I -B -u checks/claude.py` to exercise installation, command discovery and independent removal in disposable profiles. It uses synthetic workspaces and a loopback model simulator. The test verifies tool routing and returned evidence. It does not evaluate a live model's answers.

**Preview status** · Testing in a fresh Windows desktop profile and an independent offline reading trial on a second computer are still pending. [Report an issue](https://github.com/BASICaa/TraceRibbon/issues) with reproduction steps and a small, sanitized example.
