# Local AI Brain and `/test` Model Arena Implementation Plan

> **For agentic workers:** Execute task-by-task on branch `feat/local-brain-test-arena`. Keep `docs/roadmap/roadmap.js` updated and passing `python scripts/check_roadmap.py`.

**Goal:** Convert all four fine-tuned `completionist-brain` models to quantized GGUF, integrate brain-first word + short phrase completion into `completionist-engine`, and build the `/test` visualization & blind ranking arena for both human and AI-agent finalist selection.

**Architecture:** `completionist-brain/package/convert_gguf.py` converts `.safetensors` checkpoints into `%LOCALAPPDATA%\Completionist\models\*.gguf`. `completionist_engine.brain` loads quantized GGUF models via `llama.cpp` and emits constrained next-word beams, short phrases, and `BrainTrace` telemetry. `Engine` uses the brain first for words (keeping personal store + fuzzy fallback) and short phrases. `completionist_engine.arena` + `test.html` + `test_cli.py` serve `/test` (on `ViewerServer` and standalone via `completionist-test`) with Evergreen styling, all 4 visualizations, blind A/B/C/D human & AI-agent ranking, and one-click finalist promotion into `config.toml`.

**Tech Stack:** Python 3.12 (`uv`), `llama-cpp-python` (CPU wheels), SQLite, vanilla HTML/CSS/JS with Evergreen tokens, pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-local-brain-and-test-arena-design.md`

## 1. Roadmap and Branch Setup

Files: `docs/roadmap/roadmap.js`.

- [ ] Add `2.3.0` ("Local AI brain & /test model arena", scope `large`) and `2.4.0` ("Better local phrases", scope `medium`) to `docs/roadmap/roadmap.js` with tasks on `engine` and `tooling` areas.
- [ ] Run `python scripts/check_roadmap.py` and confirm `roadmap ok`.

## 2. GGUF Packaging Pipeline

Files: `../completionist-brain/package/convert_gguf.py`, `%LOCALAPPDATA%\Completionist\models\`.

- [ ] Install/verify GGUF conversion + quantization toolchain (`gguf` + `llama.cpp` converter + `llama-quantize` or `llama-cpp-python`).
- [ ] Write `completionist-brain/package/convert_gguf.py` to convert all 4 fine-tuned models (`smollm2-360m`, `qwen2.5-0.5b`, `qwen3-0.6b-base`, `lfm2.5-230m`) to quantized GGUF (`Q4_K_M` / `Q8_0`) into `%LOCALAPPDATA%\Completionist\models\` alongside a `manifest.json` containing metadata and calibrated `tau` values.
- [ ] Convert all 4 models and verify each loads and generates tokens cleanly on the local i7-1255U CPU.

## 3. Local GGUF Brain Module (`brain.py`)

Files: `engine/pyproject.toml`, `engine/src/completionist_engine/brain.py`, `engine/tests/test_brain.py`.

- [ ] Add `llama-cpp-python` (optional/runtime dependency) and implement `BrainBackend` protocol + `LlamaCppBackend` + `LocalBrain`.
- [ ] Implement constrained prefix word prediction (prefix-constrained candidate ranking with probability, net keystrokes saved, and `tau` confidence gate) and short phrase continuation (2–5 words, per-token probs, stop reason).
- [ ] Return rich `BrainTrace` (context snippet/tokens, word candidates, gate status, phrase tokens, `prefill_ms`, `decode_ms`, `total_ms`).
- [ ] Write unit tests in `engine/tests/test_brain.py` using a deterministic fake backend.

## 4. Brain-First Engine & Config Integration

Files: `engine/src/completionist_engine/config.py`, `engine/src/completionist_engine/settings.py`, `engine/src/completionist_engine/engine.py`, `engine/src/completionist_engine/assemble.py`, `engine/src/completionist_engine/phrases.py`, `engine/tests/test_brain_engine.py`.

- [ ] Add `[brain]` config section (`enabled`, `model`, `models_dir`, `tau`, `max_phrase_words`, `threads`) to `config.py` and `settings.py` (with hot-reload + promote helper).
- [ ] Wire brain-first word completion into `Engine` (brain replaces n-grams; personal store and fuzzy typo correction stay active as fallback).
- [ ] Wire brain-first short phrase completion into `Engine`/`PhraseService` (local brain replaces OpenRouter when brain is enabled).
- [ ] Write pytest coverage in `engine/tests/test_brain_engine.py` and confirm existing pytest suite stays green.

## 5. `/test` Arena Backend, CLI, and AI-Agent Judge

Files: `engine/src/completionist_engine/arena.py`, `engine/src/completionist_engine/test_cli.py`, `engine/src/completionist_engine/viewer.py`, `engine/pyproject.toml`, `engine/tests/test_arena.py`.

- [ ] Implement `ArenaStore` (`%LOCALAPPDATA%\Completionist\arena.sqlite`) for rounds, blind slot shuffles (`A`/`B`/`C`/`D`), traces, human & AI-agent rankings (1st–4th with ties + notes/reasoning), and promotion log.
- [ ] Implement `ArenaRunner` to run all 4 GGUF models on a prompt (live or from `targets.json`), compute weighted finalist scores (Human Borda + AI Borda + 50ms latency budget factor), and promote a finalist to `config.toml`.
- [ ] Implement `/api/test/*` routes and `/test` HTML route on `ViewerServer` (including optional OpenRouter AI-judge endpoint when an API key is configured).
- [ ] Implement standalone `completionist-test` CLI (`serve`, `eval`, `rank`, `leaderboard`, `promote`, `cases`) so both the user and any AI agent can drive the arena directly.
- [ ] Write pytest coverage in `engine/tests/test_arena.py`.

## 6. `/test` Web UI (Evergreen Theme & All 4 Visualizations)

Files: `engine/src/completionist_engine/test.html`.

- [ ] Build self-contained Evergreen-themed `/test` page matching `viewer.html` tokens (light & dark mode, zero external dependencies).
- [ ] Include all 4 requested visualizations:
  1. Live internals view (context tokens, candidate probability bars, confidence gate `tau` line, prefill/decode/total latency breakdown)
  2. 4-model leaderboard & telemetry (Borda/win rates, latency vs quality chart, human vs AI-agent agreement, weighted finalist badge)
  3. Word + Short Phrase split lanes per card (constrained next-word candidates + short phrase tokens & stop prob)
  4. Live typing playground + `targets.json` benchmark stepper
- [ ] Include blind A/B/C/D 1st–4th ranking controls (ties allowed + note + instant model reveal on submit), optional "Auto-rank with AI" button, and one-click "Promote to Active Model" button.

## 7. Verification and Real AI-Agent Evaluation Pass

- [ ] Run full `cd engine && uv run pytest` and `python scripts/check_roadmap.py`.
- [ ] Start `completionist-test serve`, inspect `/test` live in the browser, verify all 4 models respond and all 4 visualizations render cleanly.
- [ ] Run a real blind AI-agent evaluation pass across curated prompts from `targets.json` via `completionist-test` CLI so the leaderboard already has real AI-agent rankings & a finalist recommendation ready for the user to compare with their own rankings.
