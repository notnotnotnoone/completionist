"""Tests for local GGUF brain word scoring, confidence gating, phrase trimming, and LocalBrain."""

from pathlib import Path

from completionist_engine.brain import (
    BrainTrace,
    LocalBrain,
    ModelSpec,
    PhraseSuggestion,
    PhraseToken,
    WordCandidate,
    build_word_candidates,
    discover_models,
    trim_phrase_tokens,
)


class FakeBackend:
    def __init__(self, spec: ModelSpec, words: list[tuple[str, float]], phrase_tokens: list[PhraseToken]) -> None:
        self._spec = spec
        self._words = words
        self._phrase_tokens = phrase_tokens
        self.closed = False
        self.last_call: tuple[str, str] | None = None

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def predict(
        self,
        context: str,
        prefix: str,
        *,
        tau: float | None = None,
        top_n: int = 5,
        max_phrase_words: int = 5,
    ) -> BrainTrace:
        self.last_call = (context, prefix)
        use_tau = self._spec.tau if tau is None else tau
        cands, gated = build_word_candidates(self._words, prefix, tau=use_tau, top_n=top_n)
        phrase = trim_phrase_tokens(self._phrase_tokens, prefix=prefix, max_words=max_phrase_words)
        return BrainTrace(
            model_slug=self._spec.slug,
            model_name=self._spec.name,
            context_tail=context,
            context_tokens=12,
            prefix=prefix,
            tau=use_tau,
            words=cands,
            gated_words=gated,
            gate_passed=bool(gated),
            phrase=phrase,
            prefill_ms=8.5,
            decode_ms=14.2,
            total_ms=22.7,
        )

    def close(self) -> None:
        self.closed = True


def test_build_word_candidates_ranks_by_prob_times_savings_and_gates():
    words, gated = build_word_candidates(
        [("through", 0.55), ("that", 0.25), ("the", 0.15), ("th", 0.05)],
        prefix="th",
        tau=0.45,
        top_n=3,
    )
    assert words[0].word == "through"
    assert words[0].completion == "rough"
    assert words[0].savings == 4  # 7 - 2 - 1
    assert words[0].passed_gate is True
    assert gated == ("through",)
    # Exact prefix match ("th") must be excluded
    assert all(w.word != "th" for w in words)


def test_build_word_candidates_preserves_prefix_casing():
    words, _ = build_word_candidates([("through", 0.8)], prefix="Th", tau=0.4)
    assert words[0].word == "Through"
    assert words[0].completion == "rough"


def test_trim_phrase_tokens_stops_at_max_words_and_punctuation():
    tokens = [
        PhraseToken(" to", 0.8),
        PhraseToken(" the", 0.7),
        PhraseToken(" meeting", 0.6),
        PhraseToken(" tomorrow.", 0.5),
        PhraseToken(" Thanks", 0.4),
    ]
    phrase = trim_phrase_tokens(tokens, prefix="", max_words=5)
    assert phrase.text == " to the meeting tomorrow"
    assert phrase.stop_reason == "punct"
    assert phrase.mean_prob > 0.5

    capped = trim_phrase_tokens(
        [PhraseToken(" one", 0.9), PhraseToken(" two", 0.8), PhraseToken(" three", 0.7)],
        prefix="",
        max_words=2,
    )
    assert capped.text == " one two"
    assert capped.stop_reason == "max_words"


def test_local_brain_splits_context_and_prefix(tmp_path: Path):
    spec = ModelSpec(slug="smollm2-360m", name="SmolLM2-360M (FT)", path=tmp_path / "m.gguf", tau=0.48)
    backend = FakeBackend(
        spec,
        words=[("recommend", 0.72), ("received", 0.28)],
        phrase_tokens=[PhraseToken("ommend", 0.75), PhraseToken(" trying", 0.6), PhraseToken(" it", 0.5)],
    )
    brain = LocalBrain(tmp_path, active_model="smollm2-360m", backends={"smollm2-360m": backend})
    assert brain.available is True

    trace = brain.predict("I would highly rec")
    assert backend.last_call == ("I would highly ", "rec")
    assert trace.gated_words == ("recommend",)
    assert trace.phrase.text == "ommend trying it"
    assert trace.to_dict()["model_slug"] == "smollm2-360m"

    brain.close()
    assert backend.closed is True


def test_discover_models_reads_manifest(tmp_path: Path):
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    gguf = models_dir / "smollm2-360m.gguf"
    gguf.write_bytes(b"GGUF" + b"\x00" * 16)
    (models_dir / "manifest.json").write_text(
        '{"models": [{"slug": "smollm2-360m", "name": "SmolLM2", "file": "smollm2-360m.gguf", "tau": 0.48}]}',
        encoding="utf-8",
    )
    found = discover_models(tmp_path)
    assert len(found) == 1
    assert found[0].slug == "smollm2-360m"
    assert found[0].tau == 0.48
