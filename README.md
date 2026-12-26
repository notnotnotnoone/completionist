<div align="center">

<img src="./assets/readme/hero.svg" width="100%" alt="Completionist: VS Code-style autocomplete in every Windows textbox, Tab to accept" />

<br />

[![Platform: Windows 10/11 x64](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6?logo=windows&logoColor=white)](#installation)
[![Stack: C++ TSF + Python](https://img.shields.io/badge/stack-C%2B%2B%20TSF%20%2B%20Python-3776AB)](tip/README.md)
[![Prebuilt Release](https://img.shields.io/github/v/release/notnotnotnoone/completionist?label=prebuilt&color=2ea043)](https://github.com/notnotnotnoone/completionist/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**VS Code-style English autocomplete in every Windows text field.**<br />
`Tab` accepts the suggestion. `Enter` *always* stays `Enter`.

[Screenshots](#in-action) · [Installation](#installation) · [Shortcuts](#daily-shortcuts) · [How It Works](#how-it-works) · [Privacy](#privacy--safety) · [Reference](#reference)

</div>

---

**Completionist** is a native Windows Text Services Framework (TSF) text service paired with a local Python ranking engine. As you type in any standard Windows text field, a lightweight glass suggestion list opens at your caret — ranked first by a small fine-tuned Llama model that runs on your PC (optional download), then by English frequency, local n-gram context, and your own typing habits. Short phrases appear in grey text above the list, from the local model or, optionally, a cloud provider.

> [!NOTE]
> The core experience is the local **word picker** (zero API keys, offline), now with an optional local Llama model on top. Cloud phrase continuation is a separate, optional feature. See [issue #1 (PRD)](https://github.com/notnotnotnoone/completionist/issues/1) for the full behavioral spec.

---

## In Action

Rendered by the shipping DirectWrite & glass pipeline in dark mode:

<p align="center">
  <img src="./assets/readme/proof/stills/popup-glass-dark.png" width="460" alt="Completionist suggestion list in dark mode showing know, knowledge, and known with grey phrase continuation" />
</p>

---

## Installation

**Requirements:** Windows 10/11 (64-bit) and [uv](https://docs.astral.sh/uv/) (manages Python and engine dependencies automatically).

### Option A: Prebuilt binaries *(recommended)*

1. Download `CompletionistTip.dll` and `CompletionistRenderer.exe` from the [latest prebuilt release](https://github.com/notnotnotnoone/completionist/releases/tag/prebuilt-2026-12-26) and drop them into `tip\out\` inside your clone.
2. Run the installer:

```powershell
.\scripts\install.ps1 -SkipBuild
```

The script installs Python dependencies with `uv`, registers the TSF DLL (one UAC prompt), adds the Completionist keyboard to your English language list, sets up the logon task, and starts the engine.

3. Press **`Win + Space`** to switch to the Completionist keyboard and start typing. *(Restart any already-open apps so they load the newly registered DLL.)*
4. *(Optional, recommended)* Add the local Llama model, see [Local Llama model](#local-llama-model) below. It is one more command: `.\scripts\install-brain.ps1`.

<details>
<summary><strong>SHA-256 checksums</strong> (<code>prebuilt-2026-12-26</code>) & uninstall command</summary>

```text
CompletionistTip.dll       D3B2A1A6335E924E81F42EBF3DC3B98A9838535BDCAD30940A09DEA841C36086
CompletionistRenderer.exe  395EE360E5E8C85967D69A6D3CA602F442132D37AD5BC0898EFAE85B77733020
```

If reinstalling while the engine is running, close it from the tray icon first. The installer snapshots the previous DLL/renderer to `tip\out\rollback` and restores them automatically if registration fails.

**Uninstall:**
```powershell
.\scripts\uninstall.ps1              # add -DeleteData to also wipe %LOCALAPPDATA%\Completionist
```

</details>

### Option B: Build from source

Requires **Visual Studio 2022 Build Tools** (*Desktop development with C++* + Windows 11 SDK):

```powershell
.\scripts\install.ps1
```

Optional flags: `-SkipBuild`, `-NoKeyboard`, `-NoStartup`, `-WithBrain` (also installs the local Llama model). See [`tip/README.md`](tip/README.md) for C++ build details.

---

## Local Llama model

Completionist can use a small language model that runs entirely on your PC. It is a fine-tuned [SmolLM2-360M](https://huggingface.co/notnotnotnoone/completionist-brain) (4-bit, run with [llama.cpp](https://github.com/ggml-org/llama.cpp) on the CPU). No API key, no account, and your text never leaves the machine.

**What it does**
- **Words:** it is the first ranking layer. When it is confident about the word you are typing, its words lead the list. The vocabulary, n-gram context and your personal habits fill the remaining rows (and take over completely when the model is unsure).
- **Local phrases:** it also suggests the next few words in grey, with no cloud provider involved. A cloud phrase (OpenRouter key) is still available if you set one up.

**Install it** (after the steps above, in the same checkout):

```powershell
.\scripts\install-brain.ps1          # or: .\scripts\install.ps1 -SkipBuild -WithBrain
```

Then restart the engine (tray icon, **Quit Completionist**, then start it again, or sign out and back in). The script downloads two files, each from a pinned version and checked against a SHA-256 hash before it is used. Nothing is installed if a check fails.

| File | Size | Source | Where it goes (`%LOCALAPPDATA%\Completionist`) |
|---|---|---|---|
| `llama-server.exe` and its libraries (llama.cpp `b13595`, CPU build) | about 28 MB download, 70 MB on disk | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13595) | `runtime\llamain\` |
| `smollm2-360m.gguf` (Q4_K_M) | 271 MB | [Hugging Face](https://huggingface.co/notnotnotnoone/completionist-brain) | `models\` |

In total, plan for about 340 MB of disk (the download is cleaned up afterwards). The model loads on the first suggestion, which took about two seconds on the test PC; later ones were well under a second.

If a file is missing or the model cannot start, Completionist quietly keeps working with the dictionary. To turn the model off, add `enabled = false` under `[brain]` in `config.toml`. If you moved the data folder with `[data] dir`, run the script with `-DataDir "yourolder"`.

---

## Daily Shortcuts

| Shortcut | Action |
|---|---|
| `Tab` | Accept the highlighted suggestion (phrase if shown, otherwise top word) |
| `↑` / `↓` | Move selection |
| `Ctrl + →` | Accept the next word of a grey phrase suggestion |
| `Ctrl + Space` | Request a phrase completion immediately |
| `Esc` | Dismiss suggestions until the next word |
| `Ctrl + Alt + P` | Pause or resume Completionist globally |
| `Win + Space` | Switch between Completionist and your normal Windows keyboard |

The **system tray icon** lets you pause/resume, open config & logs, check saved keystrokes, and launch the local browser viewer (learned words, stats, settings). You can also run `completionist-stats` in `engine/`.

---

## How It Works

<p align="center">
  <img src="./assets/readme/workflow.svg" width="100%" alt="Architecture: Windows TSF C++ DLL communicates over a named pipe with the Python ranking engine" />
</p>

1. **Thin C++ TSF Layer (`tip/CompletionistTip.dll`)** — Hooks into Windows' native Input Method channel for caret geometry, surrounding text, and key routing. Pipe I/O runs on a worker thread so host apps never block; if the engine stops, the DLL stays silent and reconnects automatically.
2. **Named Pipe (`\\.\pipe\completionist-engine`)** — Length-prefixed UTF-8 JSON (4-byte LE header, 1 MB cap) with same-user verification.
3. **Python Engine (`engine/`)** — Ranks words using layered signals:
   - **Local Llama model:** *(optional)* when it is confident, its words come first and it can add a short grey phrase.
   - **Base vocabulary:** ~146k English words from `wordfreq` with Zipf frequency scores.
   - **Local context:** optional `ngrams.sqlite` (WikiText-103 bigrams/trigrams) so `I'd like to` ranks `know` above `knowledge`.
   - **Personal habits:** `personal.sqlite` boosts words and pairs you actually type. Custom words (names, slang) join after 3 deliberate typings — never from pasted text.

---

## Privacy & Safety

- **Silent where it should be:** automatically disabled in password, URL, email, and number fields, as well as code editors and terminals — nothing is shown, sent, or learned.
- **Counts, not sentences:** local stores track word/pair frequencies and timings, never full sentences or clipboard pastes.
- **Offline by default:** text only leaves your PC if you explicitly configure an OpenRouter key for optional phrase continuation (and only in allowlisted apps or on `Ctrl + Space`). The local Llama model talks to a `llama-server.exe` on `127.0.0.1` only, started and stopped by the engine.

---

## Reference

<details>
<summary><strong>Configuration</strong> (<code>%APPDATA%\Completionist\config.toml</code> & optional phrase continuation)</summary>

Every setting is optional and hot-reloads within seconds (invalid edits keep the previous config and log the parse error).

To enable optional phrase continuation, open the config from the tray icon and add your OpenRouter key (set a spending limit in OpenRouter; Completionist also enforces a $0.50/day cap):

```toml
[phrase]
api_key = "your-openrouter-key"
```

Other useful sections:
- `[apps] allow` — apps where phrases trigger automatically 350 ms after pausing (elsewhere, press `Ctrl + Space`).
- `[apps] block` — apps with zero suggestions.
- `[data] dir` — relocate the runtime data directory.
- `[brain]` — the local Llama model: `enabled` (default `true`; it only does anything once the model is installed), `model`, `tau` (confidence needed before its words lead, default `0.48`), `max_phrase_words`, `threads`.

*Note: The local viewer keeps the last 200 phrase requests in memory only (cleared on exit). The API key is stored in plain text in `config.toml` and never appears in logs.*

</details>

<details>
<summary><strong>Repository & Runtime Data Layout</strong></summary>

| Path | Purpose |
|---|---|
| `engine/` | Python engine: pipe server, ranking, phrases, learning, metrics, tray & local viewer |
| `tip/` | C++ TSF text service & renderer (`tip/README.md` for build/test docs) |
| `scripts/` | `install.ps1`, `install-brain.ps1`, `uninstall.ps1`, `capture-proof.ps1`, roadmap scripts |
| `docs/roadmap/` | Offline HTML Highway Map (`index.html`) and Task Board (`tasks.html`) |
| `docs/phrase-lab.md` | Synthetic phrase experiments and review rules |

Runtime files in `%LOCALAPPDATA%\Completionist\`:
- `ngrams.sqlite` — optional reference bigram/trigram database
- `runtime\llama\` and `models\` — the local Llama model, from `install-brain.ps1`
- `personal.sqlite` — your learned word/pair counts (flushed every 10s and on exit)
- `metrics.sqlite` & `spend.json` — usage timings and daily phrase spend
- `engine.log` & `tip.log` — rotated logs (drop an empty `verbose` file next to `tip.log` for debug output)

</details>

<details>
<summary><strong>Troubleshooting & Limitations</strong></summary>

| Symptom | What to check |
|---|---|
| **Engine won't start** | Run `uv sync` in `engine/` and check the tail of `%LOCALAPPDATA%\Completionist\engine.log` (usually a TOML typo). |
| **Keyboard missing in `Win+Space`** | Confirm Completionist is listed under Windows English language settings, or re-run `install.ps1` without `-NoKeyboard`. |
| **No popup appears** | Check the tray icon is running and not paused (`Ctrl+Alt+P`), you aren't in a silent field/IDE/terminal, and the app was restarted after install. |
| **Old behavior after update** | Browsers keep the old DLL loaded across background processes — use `chrome://restart` or fully close and reopen the app. |
| **Llama model not used** | Check that `runtime\llamain\llama-server.exe` and `models\smollm2-360m.gguf` exist (re-run `install-brain.ps1`), that `[brain] enabled` is not `false`, and that you restarted the engine. `engine.log` says `local brain on` or `local brain standby`. |
| **Phrases don't arrive** | Verify `[phrase] api_key`, check `[apps] allow` (or press `Ctrl+Space`), and note that 3 consecutive provider errors pause phrases for 30s. |

**Known limitations:**
- **Google Docs & Google Search:** out of scope (canvas rendering / custom dropdown hides TSF caret geometry).
- **Prefix-only phrases:** phrase completions look before the caret and hold back when text follows on the same line.
- **Encyclopedic n-grams:** WikiText-103 favors formal prose; casual phrasing leans on `wordfreq` + your personal habits.

</details>

<details>
<summary><strong>Development, Testing & Roadmap</strong></summary>

**Python engine** (no C++ toolchain needed):
```powershell
cd engine
uv sync
uv run pytest
```

**C++ TSF layer** (see `tip/README.md`):
- `tip\build.cmd` — builds x64 `out\CompletionistTip.dll`
- `tip\test.cmd` — native key router & codec unit tests
- `tip\tests\e2e.ps1` — engine kill/restart resilience tests
- `tip\tests\load_test.ps1` — 40× unregistered TSF activation stress test
- `tip\tests\tsf_e2e.ps1` — full foreground TSF key-input test *(run hands-off)*

**Roadmap:** Open `docs/roadmap/index.html` or `docs/roadmap/tasks.html` directly from disk. Update tasks via `python scripts/roadmap.py` and validate with `python scripts/check_roadmap.py`.

</details>

---

## Contributing & License

Completionist intentionally stays focused on fast, reliable typing. Keep PRs small and scoped per unit of work.

Licensed under the [MIT License](LICENSE). When filing an issue, please include the tail of `engine.log`, your install flags, the target app/field type, and whether you used prebuilt binaries or a local build.
