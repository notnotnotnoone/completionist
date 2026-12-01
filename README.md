# Completionist

System-wide, VS Code–style English autocomplete for Windows. A word dropdown at the caret in every app, plus a phrase continuation you accept with Tab.

It's built as a **Text Services Framework (TSF) text service**, the same mechanism IMEs use. That way the caret position, surrounding text, key handling and text insertion all come from Windows itself instead of keyboard hooks and screen guessing.

The full spec is in [issue #1 (PRD)](https://github.com/notnotnotnoone/completionist/issues/1).

**Roadmap:** open [docs/roadmap/index.html](docs/roadmap/index.html) (the highway map) or [docs/roadmap/tasks.html](docs/roadmap/tasks.html) (the task board) in a browser. Both read [docs/roadmap/roadmap.js](docs/roadmap/roadmap.js), which agents keep current (see [CLAUDE.md](CLAUDE.md)). Project context and the color scheme are in [CONTEXT.md](CONTEXT.md).

## Install

Needs [uv](https://docs.astral.sh/uv/) and Visual Studio 2022 Build Tools with the **Desktop development with C++** workload and the Windows 11 SDK. In PowerShell:

```powershell
.\scripts\install.ps1
```

It installs the engine's dependencies, builds and registers the DLL (one UAC prompt), adds the Completionist keyboard to your English language(s), creates a logon task and starts the engine. Then switch to the Completionist keyboard with Win+Space and type. Apps that were already open need a restart.

```powershell
.\scripts\uninstall.ps1              # add -DeleteData to remove %LOCALAPPDATA%\Completionist too
```

Phrases (the greyed continuation) run through OpenRouter and need its key. Choose "Open settings file" in the tray menu and add it under `[phrase]`:

```toml
[phrase]
api_key = "your key"
```

The file is `%APPDATA%\Completionist\config.toml` and the key sits in it as plain text, so don't share or commit the file. Changes apply within a couple of seconds, with no restart. Completionist doesn't count what phrases cost: set a spending limit on the key itself in OpenRouter.

## Using it

| Key | What |
|---|---|
| Tab | Accept the highlighted row (the phrase, if one is showing, else the top word) |
| Up / Down | Move the highlight |
| Ctrl+Right | Accept the next word of the phrase |
| Ctrl+Space | Ask for a phrase now (in apps where phrases aren't automatic) |
| Esc | Dismiss until the next word |
| Ctrl+Alt+P | Pause / resume Completionist everywhere |

Enter is never touched. Nothing is shown or sent from password fields.

The tray icon pauses and resumes, shows what Completionist has saved you, and opens the settings file and logs. "Open viewer" opens a page in your browser, served to this computer only, where you can see the words and three-word phrases Completionist has learned and remove any, see your stats, and change settings (you can type the phrase key there too; the page can save it but never shows it back). `completionist-stats` (in `engine/`) prints the same numbers in the terminal.

## Layout

| Path | What |
|---|---|
| `engine/` | Python engine (uv project): pipe server, word completion, phrase provider, learning, metrics, tray |
| `tip/` | C++ TSF text service DLL (adapted from Microsoft's SampleIME). The M0 spike is in `tip/spike/` |
| `docs/roadmap/` | Roadmap data, highway map and task board (open the HTML files from disk) |
| `scripts/` | Roadmap checker, `install.ps1`, `uninstall.ps1` |

## Development

```bash
cd engine
uv sync
uv run pytest
```

C++ builds and tests are in [`tip/README.md`](tip/README.md).
