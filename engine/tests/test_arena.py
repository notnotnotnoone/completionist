"""Tests for ArenaStore, ArenaService (blind A/B/C/D, human + AI-agent ranking, finalist promotion), and /api/test/*."""

import asyncio
import json
from pathlib import Path

import httpx

from completionist_engine.arena import ArenaService, ArenaStore
from completionist_engine.brain import (
    BrainTrace,
    LocalBrain,
    ModelSpec,
    PhraseToken,
    build_word_candidates,
    trim_phrase_tokens,
)
from completionist_engine.config import load_config
from completionist_engine.viewer import TOKEN_HEADER, ViewerServer


class MockModelBackend:
    def __init__(self, spec: ModelSpec, top_word: str, prob: float, phrase_text: str, total_ms: float) -> None:
        self._spec = spec
        self._top_word = top_word
        self._prob = prob
        self._phrase_text = phrase_text
        self._total_ms = total_ms

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def predict(self, context: str, prefix: str, *, tau: float | None = None, top_n: int = 5, max_phrase_words: int = 5) -> BrainTrace:
        use_tau = self._spec.tau if tau is None else tau
        cands, gated = build_word_candidates([(self._top_word, self._prob), ("testing", 1.0 - self._prob)], prefix, tau=use_tau, top_n=top_n)
        phrase = trim_phrase_tokens([PhraseToken(self._phrase_text, self._prob)], prefix=prefix, max_words=max_phrase_words)
        return BrainTrace(
            model_slug=self._spec.slug,
            model_name=self._spec.name,
            context_tail=context,
            context_tokens=10,
            prefix=prefix,
            tau=use_tau,
            words=cands,
            gated_words=gated,
            gate_passed=bool(gated),
            phrase=phrase,
            prefill_ms=self._total_ms * 0.4,
            decode_ms=self._total_ms * 0.6,
            total_ms=self._total_ms,
        )

    def close(self) -> None:
        pass


def _make_arena(tmp_path: Path) -> tuple[ArenaService, Path]:
    specs = [
        ModelSpec(slug="smollm2-360m", name="SmolLM2-360M (FT)", path=tmp_path / "a.gguf", tau=0.48, params_m=362, bench_top1_k2=68.4),
        ModelSpec(slug="qwen2.5-0.5b", name="Qwen2.5-0.5B (FT)", path=tmp_path / "b.gguf", tau=0.51, params_m=494, bench_top1_k2=68.1),
        ModelSpec(slug="qwen3-0.6b-base", name="Qwen3-0.6B-Base (FT)", path=tmp_path / "c.gguf", tau=0.51, params_m=596, bench_top1_k2=67.1),
        ModelSpec(slug="lfm2.5-230m", name="LFM2.5-230M (FT)", path=tmp_path / "d.gguf", tau=0.56, params_m=230, bench_top1_k2=58.6),
    ]
    backends = {
        "smollm2-360m": MockModelBackend(specs[0], "tomorrow", 0.76, "orrow morning", 38.0),
        "qwen2.5-0.5b": MockModelBackend(specs[1], "tomorrow", 0.72, "orrow afternoon", 52.0),
        "qwen3-0.6b-base": MockModelBackend(specs[2], "tonight", 0.65, "ight at seven", 68.0),
        "lfm2.5-230m": MockModelBackend(specs[3], "today", 0.60, "ay if possible", 26.0),
    }
    brain = LocalBrain(tmp_path, active_model="smollm2-360m", backends=backends)
    store = ArenaStore(tmp_path / "arena.sqlite")
    cfg_path = tmp_path / "config.toml"
    return ArenaService(brain, store, config_path=cfg_path), cfg_path


def test_blind_round_ranking_agreement_and_promotion(tmp_path: Path):
    arena, cfg_path = _make_arena(tmp_path)
    try:
        blind = arena.run_prompt("See you tom", source="benchmark", target_word="tomorrow", reveal=False)
        assert blind["revealed"] is False
        assert len(blind["slots"]) == 4
        assert all("model_slug" not in s for s in blind["slots"])
        assert all("model_slug" not in s["trace"] for s in blind["slots"])

        # Inspect true mapping via revealed view for deterministic ranking test
        full = arena.format_round(blind["id"], reveal=True)
        slot_for = {slug: slot for slot, slug in full["slot_map"].items()}
        ranks = {
            slot_for["smollm2-360m"]: 1,
            slot_for["qwen2.5-0.5b"]: 2,
            slot_for["qwen3-0.6b-base"]: 3,
            slot_for["lfm2.5-230m"]: 4,
        }

        # Submit AI-agent ranking (stays blind until human ranks if reveal=False)
        after_agent = arena.submit_ranking(
            round_id=blind["id"],
            slot_ranks=ranks,
            judge_type="agent",
            judge_id="agent:test",
            note="SmolLM2 nailed tomorrow with low latency",
            reveal=False,
        )
        assert after_agent["revealed"] is False

        # Submit human ranking with a tie for 2nd -> auto-reveals!
        human_ranks = dict(ranks)
        human_ranks[slot_for["qwen3-0.6b-base"]] = 2
        after_human = arena.submit_ranking(
            round_id=blind["id"],
            slot_ranks=human_ranks,
            judge_type="human",
            judge_id="human",
            note="Prefer slot 1",
            reveal=True,
        )
        assert after_human["revealed"] is True
        assert after_human["slot_map"][slot_for["smollm2-360m"]] == "smollm2-360m"

        lb = arena.leaderboard()
        assert lb["total_rounds"] == 1
        assert lb["human_ranked_rounds"] == 1
        assert lb["agent_ranked_rounds"] == 1
        assert lb["human_agent_agreement_pct"] == 100.0
        assert lb["recommended_finalist"] == "smollm2-360m"

        promoted = arena.promote("qwen2.5-0.5b", actor="human", reason="Testing promotion")
        assert promoted["promoted"] == "qwen2.5-0.5b"
        assert load_config(cfg_path).brain.model == "qwen2.5-0.5b"
        assert load_config(cfg_path).brain.tau == 0.51
    finally:
        arena.brain.close()
        arena.store.close()


def test_viewer_test_api_endpoints(tmp_path: Path):
    arena, cfg_path = _make_arena(tmp_path)

    async def _run():
        server = ViewerServer(None, None, cfg_path, token="test-tok", arena=arena)
        await server.start()
        try:
            headers = {TOKEN_HEADER: "test-tok", "Content-Type": "application/json"}
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{server.port}") as client:
                r_status = await client.get("/api/test/status", headers={TOKEN_HEADER: "test-tok"})
                assert r_status.status_code == 200
                assert len(r_status.json()["models"]) == 4

                r_run = await client.post("/api/test/run", headers=headers, json={"prompt": "See you tom"})
                assert r_run.status_code == 200
                rd = r_run.json()
                assert rd["revealed"] is False
                assert len(rd["slots"]) == 4

                slot_ranks = {s["slot"]: idx + 1 for idx, s in enumerate(rd["slots"])}
                r_rank = await client.post(
                    "/api/test/rank",
                    headers=headers,
                    json={"round_id": rd["id"], "slot_ranks": slot_ranks, "judge_type": "agent", "judge_id": "agent:http"},
                )
                assert r_rank.status_code == 200
                assert r_rank.json()["leaderboard"]["agent_ranked_rounds"] == 1
        finally:
            server.close()

    try:
        asyncio.run(_run())
    finally:
        arena.brain.close()
        arena.store.close()
