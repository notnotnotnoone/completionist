"""Tests for brain-first word and short-phrase integration with Engine, Config, and settings."""

from pathlib import Path

from completionist_engine.brain import (
    BrainTrace,
    LocalBrain,
    ModelSpec,
    PhraseToken,
    build_word_candidates,
    trim_phrase_tokens,
)
from completionist_engine.config import BrainConfig, Config, load_config
from completionist_engine.engine import Engine
from completionist_engine.protocol import Request
from completionist_engine.settings import apply_settings, read_settings
from completionist_engine.words import WordCompleter


class StubBackend:
    def __init__(self, spec: ModelSpec, words: list[tuple[str, float]], phrase: list[PhraseToken]) -> None:
        self._spec = spec
        self._words = words
        self._phrase = phrase

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def predict(self, context: str, prefix: str, *, tau: float | None = None, top_n: int = 5, max_phrase_words: int = 5) -> BrainTrace:
        use_tau = self._spec.tau if tau is None else tau
        cands, gated = build_word_candidates(self._words, prefix, tau=use_tau, top_n=top_n)
        phrase = trim_phrase_tokens(self._phrase, prefix=prefix, max_words=max_phrase_words)
        return BrainTrace(
            model_slug=self._spec.slug,
            model_name=self._spec.name,
            context_tail=context,
            context_tokens=8,
            prefix=prefix,
            tau=use_tau,
            words=cands,
            gated_words=gated,
            gate_passed=bool(gated),
            phrase=phrase,
            prefill_ms=6.0,
            decode_ms=9.0,
            total_ms=15.0,
        )

    def close(self) -> None:
        pass


def test_engine_brain_first_words_and_short_phrases(tmp_path: Path):
    spec = ModelSpec(slug="smollm2-360m", name="SmolLM2", path=tmp_path / "m.gguf", tau=0.45)
    brain = LocalBrain(
        tmp_path,
        active_model="smollm2-360m",
        backends={
            "smollm2-360m": StubBackend(
                spec,
                words=[("tomorrow", 0.72), ("together", 0.28)],
                phrase=[PhraseToken("orrow", 0.72), PhraseToken(" morning", 0.65)],
            )
        },
    )
    vocab = [("today", 100.0), ("together", 90.0), ("tomorrow", 80.0), ("tomato", 50.0)]
    completer = WordCompleter(vocab)
    cfg = Config(brain=BrainConfig(enabled=True, model="smollm2-360m", tau=0.45))
    engine = Engine(completer, cfg, brain=brain)

    reply = engine.handle(Request(id=1, event="keystroke", app="notepad.exe", before="Let us meet tom"))
    assert reply is not None
    assert reply.words[0] == "tomorrow"
    assert reply.origins[0] == "brain"
    assert reply.replace == 3
    assert reply.phrase == "orrow morning"
    assert reply.phrase_mode == "local"
    assert reply.phrase_done is True


def test_engine_falls_back_to_dictionary_when_brain_gated_out(tmp_path: Path):
    spec = ModelSpec(slug="smollm2-360m", name="SmolLM2", path=tmp_path / "m.gguf", tau=0.95)
    brain = LocalBrain(
        tmp_path,
        active_model="smollm2-360m",
        backends={"smollm2-360m": StubBackend(spec, words=[("tomorrow", 0.5), ("tomato", 0.5)], phrase=[])},
    )
    vocab = [("today", 100.0), ("tomorrow", 80.0)]
    engine = Engine(WordCompleter(vocab), Config(brain=BrainConfig(enabled=True, model="smollm2-360m", tau=0.95)), brain=brain)

    reply = engine.handle(Request(id=2, event="keystroke", app="notepad.exe", before="See you tom"))
    assert reply is not None
    assert "tomorrow" in reply.words
    assert reply.origins[0] != "brain"


def test_brain_config_roundtrip_and_apply_settings(tmp_path: Path):
    cfg_path = tmp_path / "config.toml"
    apply_settings(cfg_path, {"brain": {"enabled": True, "model": "qwen2.5-0.5b", "tau": 0.51, "max_phrase_words": 4}})
    loaded = load_config(cfg_path)
    assert loaded.brain.enabled is True
    assert loaded.brain.model == "qwen2.5-0.5b"
    assert loaded.brain.tau == 0.51
    assert loaded.brain.max_phrase_words == 4

    shown = read_settings(cfg_path)
    assert shown["brain"]["model"] == "qwen2.5-0.5b"
    assert shown["brain"]["tau"] == 0.51
