# Completionist — VS Code-style autocomplete, everywhere on Windows

<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="Completionist: VS Code-style autocomplete in every Windows textbox, Tab to accept">
</p>

System-wide English word picker at the caret. Type anywhere, pick a word with **Tab**. Optional greyed phrase continuation on top. **Enter is never touched**, so chat messages still send.

> **Fork preview (not yet applied to README.md):** hero + workflow are new files under `assets/readme/`. Copy below is a restructure of the existing README — no features invented, no release links faked.

## Proof first — record these 4, 20 seconds each

No committed screenshots yet. The TSF harness already dumps to `tip\out\shots` — steal those for v1, replace with real captures while away from the PC (the harness steals focus).

1. **Notepad:** type `I'd like to kno` → popup → `Tab` accepts `know`
2. **Browser address bar vs text field:** stays silent in password / URL fields (a feature, show it)
3. **Win+Space keyboard list:** Completionist keyboard registered
4. **Tray → viewer:** words learned, stats, settings (key typed there, never shown back)

<p align="center">
  <img src="./assets/readme/workflow.svg" width="100%" alt="How Completionist works: apps feed caret and context to the thin C++ DLL, JSON over a named pipe, Python engine ranks words and learns habits">
</p>

## What it is

A **Text Services Framework (TSF) text service** — the same mechanism IMEs use. Caret position, surrounding text, key handling and insertion come from Windows itself, not keyboard hooks or screen guessing.

- **Main feature:** word-suggestion picker. Promotion after **3 uses**, including names and slang outside the dictionary.
- **Secondary:** AI phrase continuation (owner rarely uses it — evaluate words first).

## Why it's different

- **TSF, not hooks.** Pipe is `\\.\pipe\completionist-engine`, length-prefixed JSON, 1 MB cap. DLL checks the engine runs as the same user. Pipe I/O on a worker thread, never blocks the app UI.
- **Silent where it should be.** Password, URL, email and number fields, plus code editors and terminals: nothing shown, nothing sent, nothing learned. Pasted text never counts.
- **Cheap by design.** Phrases come from cheap completion models only (OpenRouter), **$0.50/day cap**, 3 failures in a row pauses phrases for 30 seconds. Anchored context: up to 8,000 chars before the caret, 2,000 after, cut at paragraph/sentence boundaries for prefix-cache hits.

## First successful action (5 minutes, prebuilt pair)

You need [uv](https://docs.astral.sh/uv/). The Nov 30 pair in `tip\out\` (`CompletionistTip.dll` + `CompletionistRenderer.exe`) means **no Visual Studio** for trying it:

```powershell
.\scripts\install.ps1 -SkipBuild
```

That installs engine deps, registers the DLL (one UAC prompt you approve), adds the Completionist keyboard, creates the logon task and starts the engine. Then **Win+Space → Completionist keyboard → type**. Apps already open need a restart. Close the running engine normally before reinstalling so its renderer child exits cleanly.

```powershell
.\scripts\uninstall.ps1              # add -DeleteData to remove %LOCALAPPDATA%\Completionist too
```

> Fork next step (not done yet): publish that Nov 30 pair to GitHub Releases with SHA, so a fresh clone can `install.ps1 -SkipBuild` without ever building. Don't claim the release exists until it does.

Phrases need an OpenRouter key. Tray → "Open settings file", add under `[phrase]` in `%APPDATA%\Completionist\config.toml`:

```toml
[phrase]
api_key = "your key"
```

Plain text, never shown in logs or printed settings. Changes apply in seconds, no restart. Set your own spend limit on the key in OpenRouter — Completionist doesn't count phrase cost for you.

## Keys

| Key | What |
|---|---|
| Tab | Accept the highlighted row (phrase if showing, else top word) |
| Up / Down | Move the highlight |
| Ctrl+Right | Accept the next word of the phrase |
| Ctrl+Space | Ask for a phrase now (outside auto-phrase apps) |
| Esc | Dismiss until the next word |
| Ctrl+Alt+P | Pause / resume everywhere |

In `[apps] allow` apps, a phrase is requested 350 ms after you pause. Everywhere else, only on Ctrl+Space.

## How words are ranked

1. **Base vocabulary** — `wordfreq`, ~146k words, Zipf-ranked.
2. **Context** — with `ngrams.sqlite` (built from WikiText-103, 81M words, encyclopedic English), bigrams/trigrams re-rank by the previous one or two words.
3. **Your habits** — `personal.sqlite` boosts words and pairs you actually type, one char at a time. Counts only, never text.

Data lives in `%LOCALAPPDATA%\Completionist\`: `ngrams.sqlite`, `personal.sqlite` (saved every 10s + on exit), `metrics.sqlite`, `spend.json`, `engine.log` + `tip.log` (empty file named `verbose` next to `tip.log` turns on debug lines). Viewer → Requests log holds the last 200 phrase requests in memory only, clearable, gone when the engine stops.

## Layout

| Path | What |
|---|---|
| `engine/` | Python engine (uv project): pipe server, ranking, phrases, learning, metrics, tray |
| `tip/` | C++ TSF DLL (from Microsoft SampleIME). `tip/spike/` is the M0 spike. Build/test: `tip/README.md` |
| `docs/phrase-lab.md` | Synthetic phrase experiments + live-run review rules (billable) |
| `docs/roadmap/` | Highway map + task board, open the HTML from disk |
| `scripts/` | `install.ps1`, `uninstall.ps1`, roadmap checker |

## Development

```bash
cd engine
uv sync
uv run pytest
```

C++: `tip\build.cmd` → `out\CompletionistTip.dll` (x64, static CRT), `tip\test.cmd` for native tests. `tip\tests\tsf_e2e.ps1` is the real DLL through real TSF — **run while away**, it needs foreground + taps real Ctrl. See `tip/README.md` for `e2e.ps1`, `load_test.ps1`, registration (`register.ps1`), and renderer opt-in (`completionist-engine --serve-renderer`).

Spec is [issue #1 (PRD)](https://github.com/notnotnotnoone/typer/issues/1). Roadmap: open `docs/roadmap/index.html` / `tasks.html` from disk. Statuses: `doing` = underway, `unverified` = code done but real-app checks pending (still blocks shipping), `done` = verified.
