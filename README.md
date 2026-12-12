# Completionist

<p align="center">
  <img src="./assets/readme/hero.svg" width="100%" alt="Completionist: VS Code-style autocomplete in every Windows textbox, Tab to accept">
</p>

Completionist brings VS Code style autocomplete to every text field in Windows. A small suggestion list opens at the caret while you type. Press `Tab` to accept the highlighted word. Press `Enter` as usual to send a message, since `Enter` never accepts a suggestion.

The main feature is the word picker. Phrase continuation in grey text above the list is included as an optional second feature. If you are evaluating the project, start with the word picker. The full spec is in [issue #1 (PRD)](https://github.com/notnotnotnoone/completionist/issues/1).

## Contents

- [Screenshots and recordings](#screenshots-and-recordings)
- [How it works](#how-it-works)
- [System requirements](#system-requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Daily operation](#daily-operation)
- [How words are ranked](#how-words-are-ranked)
- [Privacy and security](#privacy-and-security)
- [Architecture](#architecture)
- [Files and data](#files-and-data)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)
- [Development](#development)
- [Roadmap and releases](#roadmap-and-releases)
- [Contributing](#contributing)
- [License and support](#license-and-support)

## Screenshots and recordings

The actual suggestion list, rendered by the shipping text layout and glass
code. Run headlessly over a synthetic backdrop, so only the wallpaper is
fake:

<p align="center">
  <img src="./assets/readme/proof/stills/popup-glass-light.png" width="49%" alt="Completionist suggestion list, light theme: know, knowledge, known with the phrase where the meeting is, rendered by the production glass pipeline">
  <img src="./assets/readme/proof/stills/popup-glass-dark.png" width="49%" alt="Completionist suggestion list, dark theme: know, knowledge, known with the phrase where the meeting is, rendered by the production glass pipeline">
</p>

No live recordings are committed yet. The placeholders below describe the four clips that will fill this section. Each clip runs about 20 seconds.

1. Notepad. Type `I'd like to kno`. The list opens with `know` on top. Press `Tab`. The word completes.
2. Browser. Type in a page text field and the list opens. Move to the address bar and to a password field. Nothing opens there. That silence is intended behavior.
3. Keyboard list. Press `Win+Space`. The Completionist keyboard appears among the installed keyboards.
4. Tray and viewer. Open the tray icon, then the viewer page. Word counts, saved keystrokes, learned words, and settings appear. A phrase key can be typed there. The page accepts the key without ever showing it back.

<p align="center">
  <img src="./assets/readme/workflow.svg" width="100%" alt="How Completionist works: applications provide caret and context to the thin C++ layer, JSON messages travel over a named pipe, and the Python engine ranks words and learns habits">
</p>

Recordings will land in `assets/readme/proof/` as `01-notepad-tab.gif` through `04-tray-viewer.gif`. The two diagrams above remain as the static reference. The TSF end to end test already writes stills to `tip\out\shots`. Copy those stills over for the first version and replace them with live captures later. Run `scripts\capture-proof.ps1` to collect whatever the harness has produced. It makes no system changes and never asks for elevation.

## How it works

Completionist is a Text Services Framework text service. That is the same mechanism input methods use. Windows supplies the caret rectangle, the text around it, key handling, and text insertion. The project uses that channel directly.

The C++ layer stays thin. It draws the list, routes keys, reads context, and forwards requests over a named pipe on a worker thread. The user interface thread of the host application never blocks on pipe traffic. If the engine is not running, nothing appears and the layer reconnects on its own.

The Python engine ranks words, tracks habits, serves phrases, keeps metrics, and hosts the tray icon. Configuration reloads within seconds. A change that fails to parse keeps the previous settings and records the reason in the log.

## System requirements

Completionist runs on Windows 10 and Windows 11, 64 bit. Trying the prebuilt binaries requires [uv](https://docs.astral.sh/uv/) for the engine dependencies. Building the C++ layer from source additionally requires Visual Studio 2022 Build Tools with the Desktop development with C++ workload and the Windows 11 SDK. Python itself is managed through uv, so a separate Python install is not required.

## Installation

Two paths are supported. Option A fits most evaluations. Option B fits C++ development.

### Option A: prebuilt binaries (recommended for evaluation)

Download the pair from [Prebuilt binaries, 12 Dec 2026](https://github.com/notnotnotnoone/completionist/releases/tag/prebuilt-2026-12-12): `CompletionistTip.dll` and `CompletionistRenderer.exe`. Place both files in `tip\out\` of a checkout at or near `main`. Then run:

```powershell
.\scripts\install.ps1 -SkipBuild
```

The script installs engine dependencies with uv, registers the DLL (Windows shows one UAC prompt for approval), adds the Completionist keyboard to your English language settings, creates the logon task that starts the engine, and starts the engine now. Switch to the Completionist keyboard with `Win+Space` and type in any text field. Applications that were already open need a restart before the text service loads in them.

File hashes for the published pair:

```text
CompletionistTip.dll       D3B2A1A6335E924E81F42EBF3DC3B98A9838535BDCAD30940A09DEA841C36086
CompletionistRenderer.exe  FBBCA930B31C8444623575127743953035072A2FA4DB7CE3AB1D4D6AFDA8D7FC
```

If the engine is already running when you reinstall, close it normally first so its renderer child exits cleanly. The installer keeps the previous DLL and renderer pair under `tip\out\rollback` before registering the new pair, and restores that pair if registration fails.

To remove:

```powershell
.\scripts\uninstall.ps1              # add -DeleteData to remove %LOCALAPPDATA%\Completionist too
```

### Option B: build from source

Run the full installer without flags:

```powershell
.\scripts\install.ps1
```

This performs the same steps as Option A, except it compiles the DLL and the renderer first. Flags: `-SkipBuild` reuses the existing pair in `tip\out\` and fails if either artifact is missing, `-NoKeyboard` leaves language settings untouched, `-NoStartup` skips the logon task. C++ build and test details live in `tip/README.md`.

## Configuration

Settings live in `%APPDATA%\Completionist\config.toml`. Every entry is optional. Edits apply within seconds without a restart. A failed edit keeps the old settings and logs the reason.

Phrase continuation needs an OpenRouter key. Open the tray icon, choose the settings file entry, and add:

```toml
[phrase]
api_key = "your key"
```

The key is stored as plain text in that file, so keep the file private and do not commit it. The key never appears in logs, error messages, or printed settings. Set a spending limit on the key itself in the OpenRouter dashboard. Completionist does not track your phrase spending for you.

Useful groups in the same file: `[phrase]` for models and budget behavior, `[apps] allow` for applications where phrases appear on their own after a short pause, `[apps] block` for applications with no suggestions at all, and `[data] dir` to relocate the data folder.

## Daily operation

| Key | Effect |
|---|---|
| `Tab` | Accept the highlighted row (the phrase if one is showing, otherwise the top word) |
| `Up` / `Down` | Move the highlight |
| `Ctrl+Right` | Accept the next word of the phrase |
| `Ctrl+Space` | Request a phrase immediately |
| `Esc` | Dismiss until the next word |
| `Ctrl+Alt+P` | Pause or resume Completionist everywhere |

In applications listed under `[apps] allow`, a phrase is requested 350 ms after you pause typing. In all other applications, phrases appear only when you press `Ctrl+Space`.

The tray icon pauses and resumes the product, opens the settings file and the logs, and reports saved keystrokes. The viewer page runs in your browser against this computer only. It lists learned words and three word phrases with removal controls, usage statistics, and settings editing. `completionist-stats` in `engine/` prints the same numbers in a terminal.

## How words are ranked

Ranking combines three signals in order.

First, base vocabulary. The `wordfreq` package supplies roughly 146k English words with Zipf style frequency scores.

Second, local context. When `ngrams.sqlite` is present, bigram and trigram counts re-rank candidates by the previous one or two words. That file was built from WikiText-103 (81M words of encyclopedic English), so formal writing benefits most. Typing `I'd like to` ranks `know` above `knowledge` because the pair occurs more often after that lead in.

Third, personal habit. `personal.sqlite` counts words and word pairs from your own typing and boosts familiar items. Words outside the dictionary, including names and slang, join your vocabulary after 3 uses. Only deliberate character by character typing counts. Pasted text, caret jumps, and backspacing do not teach the model.

## Privacy and security

Completionist stays silent in password, URL, email, and number fields. It also stays silent in code editors and terminals. In those places nothing is displayed, nothing is transmitted, and nothing is learned. Pasted text is never used for learning.

Metrics hold counts and timings only. The store records how often words occur, not the sentences they occurred in. Text leaves the computer only as phrase context to the provider you configured, and only from applications where phrases are enabled.

Two exceptions are worth knowing. The viewer keeps a Requests log of the last 200 phrase calls with the sent text and the returned suggestion. That log lives in memory only, clears on demand, and disappears when the engine stops. The phrase key sits in plain text in the config file, so anyone with access to that file can read it.

## Architecture

Three parts cooperate.

The DLL in `tip/` (C++, `CompletionistTip.dll`) loads inside each application with text input. It owns the suggestion window, the key router, the context reader, and the pipe client. It shows suggestions only when TSF reports valid caret geometry on a monitor. Pipe traffic runs on a worker thread. No exception crosses a COM boundary.

The pipe is `\\.\pipe\completionist-engine`. Messages are length prefixed JSON: a 4 byte little endian length followed by UTF-8, capped at 1 MB. The DLL verifies that the engine runs as the same user before exchanging data.

The engine in `engine/` (Python, standalone uv project) owns ranking, phrases, learning, metrics, the tray icon, the pause hotkey, and configuration reload. A separate renderer process (`CompletionistRenderer.exe`) draws an optional overlay; the default path keeps the in host popup until live capture, focus, DPI, and failure checks pass for the renderer.

## Files and data

| Path | Contents |
|---|---|
| `engine/` | Python engine: pipe server, ranking, phrases, learning, metrics, tray |
| `tip/` | C++ text service. `tip/spike/` holds the M0 spike. Build and test notes: `tip/README.md` |
| `docs/phrase-lab.md` | Synthetic phrase experiments and live run review rules (live runs are billable) |
| `docs/roadmap/` | Highway map and task board. Open the HTML files from disk |
| `scripts/` | `install.ps1`, `uninstall.ps1`, `capture-proof.ps1`, roadmap checker |

Runtime data lives in `%LOCALAPPDATA%\Completionist\`:

| File | Contents |
|---|---|
| `ngrams.sqlite` | Word pair and triple counts from the reference corpus (optional) |
| `personal.sqlite` | Your word and word pair counts, saved every 10 seconds and on exit |
| `metrics.sqlite` | Usage counts and timings |
| `spend.json` | Phrase spending for the current day |
| `engine.log` | Engine log, rotated |
| `tip.log` | DLL log. Create an empty file named `verbose` next to it for debug lines |

## Troubleshooting

The engine will not start. Run `uv sync` inside `engine/` and read the tail of `%LOCALAPPDATA%\Completionist\engine.log`. A common cause is a config edit that failed to parse; the log names the line and the previous settings remain active.

The keyboard is missing. Open Windows language settings and confirm the Completionist keyboard is added to your English languages. Rerun the installer without `-NoKeyboard`, or add it by hand. Press `Win+Space` to switch. Restart applications that were open before installation.

No list appears while typing. Confirm the engine process is running and the tray icon is present. Check that `Ctrl+Alt+P` has not paused the product. Confirm the field is not a silent type (password, URL, email, number, code editor, terminal). Confirm the application was restarted after installation, since running processes keep the previously loaded DLL set.

A phrase never arrives. Phrases require the `[phrase] api_key` value and apply only in `[apps] allow` applications or on `Ctrl+Space`. Three provider failures in a row pause phrases for 30 seconds. The daily cap is $0.50 of provider spend, after which phrases stop until the next day.

Typing feels different after an update. Chrome and other browsers keep the old DLL loaded while any window or background process survives. Use `chrome://restart` for Chrome. Close other affected applications fully and reopen them.

## Limitations

Google Docs and the Google search box are out of scope. Docs renders text on canvas and the search box carries its own suggestion dropdown, so the caret channel Completionist depends on is not available there.

The n-gram reference corpus covers encyclopedic English. Casual chat style and domain slang rank mostly on base frequency plus your own habits until a chat style corpus is added.

Phrases are completions, not fill in the middle. The provider sees text before the caret only, and phrases hold back while other text follows the caret on the same line. Context is cut at paragraph and sentence boundaries so provider prefix caching stays effective.

## Development

Engine work needs no C++ toolchain:

```bash
cd engine
uv sync
uv run pytest
```

Phrase scenario runs are documented in `docs/phrase-lab.md`. Treat those runs as billable and review the output format described there before submitting results.

C++ work is documented in `tip/README.md`. `tip\build.cmd` produces `out\CompletionistTip.dll` (x64, static CRT). `tip\test.cmd` runs native key router and protocol codec tests. `tip\tests\e2e.ps1` drives the client against the real engine across kill and restart cases. `tip\tests\load_test.ps1` loads the unregistered DLL and activates it 40 times on a real TSF thread manager. `tip\tests\tsf_e2e.ps1` runs the real DLL through real TSF against a simulated field with the real engine and a fake phrase provider. That last script needs the foreground and sends real key input, so run it while away from the computer. A busy desktop makes it fail.

## Roadmap and releases

Versions mark destinations. Tasks mark roadwork. The release version lives in `docs/roadmap/roadmap.js`, not in package files. Finishing a task, committing, or merging does not ship software. Shipping is a separate step after validation and integration.

Open `docs/roadmap/index.html` for the highway map or `docs/roadmap/tasks.html` for the task board, both from disk. Every change updates the source log through `python scripts/check_roadmap.py`. Read and edit the data with `python scripts/roadmap.py`. Command reference and shipping rules live in `CLAUDE.md`.

Status words have fixed meanings: `doing` means work is underway, `unverified` means the code is complete but required checks in real applications are still pending (this state still blocks shipping), and `done` means the required checks passed or none were required.

The full behavioral spec is [issue #1 (PRD)](https://github.com/notnotnotnoone/completionist/issues/1). The prebuilt binaries for evaluation are published under [Releases](https://github.com/notnotnotnoone/completionist/releases).

## Contributing

Completionist keeps a narrow scope on purpose: it is a typing tool. Proposals that simplify the typing path get attention first. New highways, new providers, and new corpora are discussed against the roadmap before code is written.

Branch per unit of work and keep C++ changes small enough to review without running the full harness. Agents keep `docs/roadmap/roadmap.js` current through `scripts/roadmap.py` and run `scripts/check_roadmap.py` with every change. Hands on application testing stays with the owner: include a short checklist with each change and read the logs after the run. Do not change Windows system settings from scripts; print the command for the owner instead.

## License and support

Completionist is MIT licensed; see `LICENSE`. The repository history and the issue tracker are the support channels. When reporting a problem, include the engine log tail, the install flags used, the application and field type where the problem occurred, and whether the prebuilt pair or a local build was registered.
