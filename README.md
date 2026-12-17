<h1 align="center">TraceRibbon</h1>

<p align="center"><strong>Follow a call. Replay a bug. Turn the path into a code tour.</strong></p>

<p align="center">
  <img alt="Status: source preview" src="https://img.shields.io/badge/status-source%20preview-b55c20">
  <img alt="Host: Codex Desktop" src="https://img.shields.io/badge/Codex-Desktop-22262b">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-306499">
  <img alt="Python 3.11 or newer" src="https://img.shields.io/badge/Python-3.11%2B-356b52">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#try-the-shop-example">Try the example</a> ·
  <a href="#codex-commands">Commands</a> ·
  <a href="#language-support">Languages</a> ·
  <a href="#privacy-and-execution">Privacy</a>
</p>

TraceRibbon is a local code map for Codex Desktop. Open a function on the canvas to see its callers, the lines that connect them and the code it calls next. Replay a Python script you trust, then turn the route you found into an interactive HTML file a teammate can open offline.

**Why did an $8 credit add a $6 delivery charge?** The shop below checks delivery *after* applying credit. The highlighted subtraction takes the basket from $55 to $47, below the $50 threshold.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/tour-light.png">
  <img alt="TraceRibbon showing the checkout call, the delivery rule and the two stops of a guided tour" src="docs/tour.png" width="100%">
</picture>

**Try it without installing anything.** [Download the two-stop tour](https://raw.githubusercontent.com/BASICaa/TraceRibbon/main/examples/delivery-tour.html) using **Save link as**, then open the HTML file in a browser. Use the arrow keys to move between stops. [Read the sample source](examples/Shop/).

## Quick start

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

Look for **TraceRibbon 0.8.2 enabled** and **Local Python launcher OK**. Keep the environment installed. Restart Codex Desktop, open a Python project and type this in a fresh chat.

```text
traceribbon open
```

Check the proposed folder and select **Create map**. On later visits TraceRibbon refreshes the map and keeps your notes and tours. If Codex misses the command, select the **flowpilot-explorer:traceribbon** skill.

> **Upgrading from FlowPilot?** Run `.\traceribbon.cmd update` in place of `install`. The plugin still uses the `flowpilot-explorer` registration and `.flowpilot` data format. Leave existing project folders in place.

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

Use **Function** to inspect inputs, branches and returns beside the source. When debugging, step through events or play them slowly. Value capture is optional. Compare two recorded visits to find the first observed difference.

## Language support

| Source | Available features |
| --- | --- |
| Python | Persistent map, call paths, function view, replay, value comparison and tours |
| JavaScript, TypeScript, JSX, TSX, Vue, HTML and CSS | Optional web view for components, handlers, selectors and linked assets |
| C# and .NET | Optional view for solutions, libraries, project references, types and inheritance |

The web and .NET views are static and held in memory. Dynamic calls and ambiguous declarations can remain unresolved. Python replay follows one process.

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

## Privacy and execution

- **Mapping** reads source without executing it. The unencrypted `.flowpilot/` directory stores project data. Keep it out of version control and shared archives.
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

**Preview status** · Testing in a fresh Windows desktop profile and an independent offline reading trial on a second computer are still pending. [Report an issue](https://github.com/BASICaa/TraceRibbon/issues) with reproduction steps and a small, sanitized example.
