# Local AI Brain and `/test` Model Arena

## Goal

Integrate the fine-tuned `completionist-brain` local language models into Completionist's Python engine as a **brain-first replacement** for n-gram word ranking and cloud OpenRouter short phrases, and build an interactive `/test` arena where both a human and an AI agent can visualize internals, blindly rank all four fine-tuned finalists, and promote the winning model directly into live Completionist.

## Finalist models

Four fine-tuned checkpoints live in `../completionist-brain/results/finetuned/models/`:

1. `smollm2-360m` (`HuggingFaceTB/SmolLM2-360M`, 362M params, gate65 `tau = 0.48`)
2. `qwen2.5-0.5b` (`Qwen/Qwen2.5-0.5B`, 494M params, gate65 `tau = 0.51`)
3. `qwen3-0.6b-base` (`Qwen/Qwen3-0.6B-Base`, 596M params, gate65 `tau = 0.51`)
4. `lfm2.5-230m` (`LiquidAI/LFM2.5-230M-Base`, 230M params, gate65 `tau = 0.56`)

All four are converted to quantized GGUF (`Q4_K_M` / `Q8_0`) by a packaging script in `completionist-brain/package/convert_gguf.py` and placed in `%LOCALAPPDATA%\Completionist\models\` (keeping both Git repositories free of large model weights).

## Architecture

### 1. Local GGUF Brain (`engine/src/completionist_engine/brain.py`)

- Runs locally on CPU (targeted at Intel i7-1255U, 16 GB RAM) via `llama.cpp` (`llama-cpp-python` or a persistent `llama.cpp` runtime backend) with a pluggable backend protocol so unit tests run fast without loading real weights.
- **Constrained prefix next-word search:** Given preceding text (`context`) and typed `prefix`, computes next-token / short beam probabilities constrained to valid word completions matching `prefix`, scores by `probability * net_keystrokes_saved`, and applies a calibrated confidence gate (`tau`).
- **Short phrase continuation:** Generates concise 2–5 word local continuations with token-level probabilities and stop-token detection (sentence boundary, newline, low-confidence drop-off).
- **Rich trace telemetry:** Every inference returns a `BrainTrace` containing:
  - context window snippet & token count
  - top word candidates with probabilities, net savings, and pass/suppress gate status
  - short phrase continuation with per-token probabilities and stop reason
  - latency breakdown (`prefill_ms`, `decode_ms`, `total_ms`)

### 2. Brain-First Engine Integration (`engine.py`, `words.py`, `phrases.py`, `config.py`, `settings.py`, `assemble.py`)

- New `[brain]` section in `config.toml`:
  - `enabled` (bool, default `true` when an active model file exists)
  - `model` (active model slug or GGUF path, e.g. `smollm2-360m`)
  - `models_dir` (defaults to `%LOCALAPPDATA%\Completionist\models`)
  - `tau` (confidence gate threshold, default `0.48`)
  - `max_phrase_words` (default `5`)
  - `threads` (CPU thread count, default `0` = auto)
- **Word completion (brain-first):** Replaces n-gram ranking with local brain next-word predictions. Keeps personal-store words and fuzzy typo correction as fallback for typos, OOV personal terms, or gated-out low-confidence states.
- **Short phrase completion (brain-first):** Replaces OpenRouter with local short phrases from the active brain model (zero API spend, works offline). Better long-form / context-rich local phrases are tracked as a separate `2.4.0` roadmap destination.
- Hot-reloads cleanly when `config.toml` changes (including when `/test` promotes a finalist).

### 3. `/test` Model Arena (`arena.py`, `test_cli.py`, `viewer.py`, `test.html`)

- **Served in two ways:**
  1. As `/test` on the running `ViewerServer` (`http://127.0.0.1:<port>/test?t=<token>`).
  2. Via a standalone CLI launcher `completionist-test` (`serve`, `eval`, `rank`, `leaderboard`, `promote`, `list-cases`) that runs with or without the tray/TSF DLL.
- **Storage:** `%LOCALAPPDATA%\Completionist\arena.sqlite` stores prompts, blind rounds (slot A/B/C/D mapping), model traces, human rankings, AI-agent rankings, and promotion events.
- **Four visualizations (Evergreen tokens & typography, self-contained HTML/CSS/JS):**
  1. **Live internals view:** context window, constrained word candidates with probability bars, confidence gate `tau` threshold line (pass vs suppressed), and latency breakdown bars (`prefill_ms` / `decode_ms` / `total_ms`).
  2. **4-model leaderboard & telemetry:** head-to-head Borda/Elo scores, win rates, latency-vs-quality scatter/bar chart, and human vs AI-agent rank agreement.
  3. **Word + Short Phrase split:** separate visual lanes per candidate card showing next-word beam candidates alongside short-phrase continuation tokens and stop probability.
  4. **Live typing playground + benchmark stepper:** switch seamlessly between typing freely in a sandbox box and stepping through curated/benchmark cases from `completionist-brain/targets.json`.
- **Blind Human Ranking:**
  - Responses are shuffled and anonymized as **Model A / B / C / D** until submitted.
  - Supports full 1st–4th ranking with ties allowed (critical when two models predict the same top word) plus an optional note.
  - Reveals true model identities immediately after submitting.
- **AI-Agent Ranking & Judge:**
  - **Blind JSON API (`/api/test/*`) + CLI (`completionist-test`)**: any coding agent can fetch or run a prompt, receive anonymized A/B/C/D responses with metrics, submit structured rankings (`ranks`, `reasoning`, `judge_id`), and inspect the leaderboard without needing extra API keys.
  - **Optional UI "Auto-rank with AI" button**: if an OpenRouter key is configured in `config.toml`, calls an LLM judge over the blind A/B/C/D bundle and stores its ranking alongside human rankings.
- **Weighted Finalist Score & Promotion:**
  - Combines Human Borda/Elo, AI-agent Borda/Elo, and a latency budget indicator (against the 50 ms/keystroke i7-1255U target) to highlight the recommended finalist.
  - One-click **"Promote to Active Model"** button (and `completionist-test promote <model>`) writes the chosen model and its calibrated `tau` to `config.toml` and hot-reloads the running engine.

## Roadmap placement

- **`2.3.0` (Local AI brain & `/test` model arena):** GGUF conversion, local brain engine, brain-first integration, `/test` arena UI + blind human/AI-agent ranking + finalist promotion.
- **`2.4.0` (Better local phrases):** Future destination for higher-quality multi-word local phrase generation, phrase calibration, and context-aware stopping.

## Validation

- Unit tests in `engine/tests/` (via `cd engine && uv run pytest`) covering `brain.py` (with a deterministic fake GGUF backend), brain-first `Engine` integration, `config.py` `[brain]` parsing, `arena.py` SQLite + blind mapping + Borda/finalist scoring, and `/test` HTTP endpoints.
- Roadmap validation via `python scripts/check_roadmap.py`.
- Live verification of GGUF inference on all 4 fine-tuned models on this i7-1255U laptop, live browser inspection of `/test`, and a real AI-agent blind evaluation pass over the 4 models.
