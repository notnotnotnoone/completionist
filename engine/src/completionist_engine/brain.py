"""Local GGUF brain for constrained next-word completion and short phrase continuation.

Runs quantized completionist-brain models locally on CPU via llama-server.exe (from
%LOCALAPPDATA%\\Completionist\\runtime\\llama\\bin\\llama-server.exe) over loopback HTTP
with KV prefix caching, returning full trace telemetry for both live Completionist
suggestions and the /test model arena.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from completionist_engine.words import current_word

logger = logging.getLogger("completionist_engine.brain")

_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z']*$")
_WORD_PREFIX_RE = re.compile(r"^([A-Za-z][A-Za-z']*)")
_CONT_RE = re.compile(r"^([A-Za-z']+)")
_PUNCT_STOP = frozenset({".", "!", "?", "\n", "\r"})

DEFAULT_MODELS_SUBDIR = "models"
DEFAULT_RUNTIME_SUBDIR = Path("runtime") / "llama" / "bin" / "llama-server.exe"


@dataclass(frozen=True)
class ModelSpec:
    slug: str
    name: str
    path: Path
    tau: float = 0.48
    params_m: int = 0
    quant: str = "Q4_K_M"
    size_bytes: int = 0
    bench_top1_k2: float = 0.0
    bench_top3_k2: float = 0.0
    bench_gate65_saved: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "path": str(self.path),
            "tau": self.tau,
            "params_m": self.params_m,
            "quant": self.quant,
            "size_bytes": self.size_bytes,
            "bench_top1_k2": self.bench_top1_k2,
            "bench_top3_k2": self.bench_top3_k2,
            "bench_gate65_saved": self.bench_gate65_saved,
        }


@dataclass(frozen=True)
class WordCandidate:
    word: str
    completion: str
    prob: float
    savings: int
    score: float
    passed_gate: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "word": self.word,
            "completion": self.completion,
            "prob": round(self.prob, 4),
            "savings": self.savings,
            "score": round(self.score, 4),
            "passed_gate": self.passed_gate,
        }


@dataclass(frozen=True)
class PhraseToken:
    text: str
    prob: float

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "prob": round(self.prob, 4)}


@dataclass(frozen=True)
class PhraseSuggestion:
    text: str
    tokens: tuple[PhraseToken, ...] = ()
    mean_prob: float = 0.0
    stop_reason: str = "empty"

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "tokens": [t.to_dict() for t in self.tokens],
            "mean_prob": round(self.mean_prob, 4),
            "stop_reason": self.stop_reason,
        }


@dataclass(frozen=True)
class BrainTrace:
    model_slug: str
    model_name: str
    context_tail: str
    context_tokens: int
    prefix: str
    tau: float
    words: tuple[WordCandidate, ...] = ()
    gated_words: tuple[str, ...] = ()
    gate_passed: bool = False
    phrase: PhraseSuggestion = field(default_factory=lambda: PhraseSuggestion(""))
    prefill_ms: float = 0.0
    decode_ms: float = 0.0
    total_ms: float = 0.0
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_slug": self.model_slug,
            "model_name": self.model_name,
            "context_tail": self.context_tail,
            "context_tokens": self.context_tokens,
            "prefix": self.prefix,
            "tau": self.tau,
            "words": [w.to_dict() for w in self.words],
            "gated_words": list(self.gated_words),
            "gate_passed": self.gate_passed,
            "phrase": self.phrase.to_dict(),
            "prefill_ms": round(self.prefill_ms, 2),
            "decode_ms": round(self.decode_ms, 2),
            "total_ms": round(self.total_ms, 2),
            "error": self.error,
        }


class BrainBackend(Protocol):
    @property
    def spec(self) -> ModelSpec: ...

    def predict(
        self,
        context: str,
        prefix: str,
        *,
        tau: float | None = None,
        top_n: int = 5,
        max_phrase_words: int = 5,
    ) -> BrainTrace: ...

    def close(self) -> None: ...


def discover_models(data_dir: Path, models_dir: Path | None = None) -> list[ModelSpec]:
    """Discover packaged GGUF models from manifest.json (falling back to *.gguf scan)."""
    root = models_dir if models_dir is not None else data_dir / DEFAULT_MODELS_SUBDIR
    if not root.exists():
        return []

    specs: list[ModelSpec] = []
    seen: set[str] = set()
    manifest_path = root / "manifest.json"
    if manifest_path.exists():
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            for item in raw.get("models", []):
                path = Path(item.get("path") or (root / item.get("file", "")))
                if not path.is_absolute():
                    path = root / path
                if not path.exists():
                    continue
                slug = str(item.get("slug") or path.stem)
                seen.add(slug)
                specs.append(
                    ModelSpec(
                        slug=slug,
                        name=str(item.get("name") or slug),
                        path=path,
                        tau=float(item.get("tau", 0.48)),
                        params_m=int(item.get("params_m", 0)),
                        quant=str(item.get("quant", "Q4_K_M")),
                        size_bytes=int(item.get("size_bytes") or path.stat().st_size),
                        bench_top1_k2=float(item.get("bench_top1_k2", 0.0)),
                        bench_top3_k2=float(item.get("bench_top3_k2", 0.0)),
                        bench_gate65_saved=float(item.get("bench_gate65_saved", 0.0)),
                    )
                )
        except (OSError, ValueError, TypeError) as err:
            logger.warning("could not read model manifest %s: %s", manifest_path, err)

    for gguf in sorted(root.glob("*.gguf")):
        if gguf.name.endswith(".tmp.gguf"):
            continue
        slug = gguf.stem
        if slug in seen:
            continue
        seen.add(slug)
        specs.append(ModelSpec(slug=slug, name=slug, path=gguf, size_bytes=gguf.stat().st_size))

    return specs


def find_llama_server(data_dir: Path, models_dir: Path | None = None) -> Path | None:
    """Locate llama-server.exe from manifest.json or standard runtime path."""
    root = models_dir if models_dir is not None else data_dir / DEFAULT_MODELS_SUBDIR
    manifest_path = root / "manifest.json"
    if manifest_path.exists():
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            exe = Path(raw.get("llama_server", ""))
            if exe.is_file():
                return exe
        except (OSError, ValueError):
            pass
    default_exe = data_dir / DEFAULT_RUNTIME_SUBDIR
    return default_exe if default_exe.is_file() else None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _tail_context(text: str, max_chars: int = 320) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[-max_chars:]
    space = cut.find(" ")
    return cut[space + 1 :] if 0 < space < 40 else cut


def _extract_top_logprobs(data: dict[str, Any]) -> list[tuple[str, float]]:
    """Extract (token_str, prob) pairs from llama-server's completion_probabilities."""
    probs_list = data.get("completion_probabilities") or []
    if not probs_list:
        return []
    first = probs_list[0]
    top = first.get("top_logprobs") or first.get("probs") or []
    out: list[tuple[str, float]] = []
    for item in top:
        tok = item.get("token") if "token" in item else item.get("tok_str", "")
        if not isinstance(tok, str) or not tok:
            continue
        if "prob" in item and item["prob"] is not None:
            prob = float(item["prob"])
        elif "logprob" in item and item["logprob"] is not None:
            prob = math.exp(max(-30.0, float(item["logprob"])))
        else:
            continue
        out.append((tok, prob))
    return out


def _extract_generated_tokens(data: dict[str, Any]) -> list[PhraseToken]:
    """Extract per-token (text, prob) for a generated continuation."""
    probs_list = data.get("completion_probabilities") or []
    tokens: list[PhraseToken] = []
    for step in probs_list:
        tok = step.get("token") if "token" in step else step.get("content", "")
        if not isinstance(tok, str):
            continue
        if "prob" in step and step["prob"] is not None:
            prob = float(step["prob"])
        elif "logprob" in step and step["logprob"] is not None:
            prob = math.exp(max(-30.0, float(step["logprob"])))
        else:
            prob = 0.0
        tokens.append(PhraseToken(text=tok, prob=prob))
    return tokens


def build_word_candidates(
    raw_candidates: list[tuple[str, float]],
    prefix: str,
    *,
    tau: float,
    top_n: int = 5,
) -> tuple[tuple[WordCandidate, ...], tuple[str, ...]]:
    """Normalize, filter, score (prob * savings), and gate word candidates."""
    prefix_low = prefix.lower()
    merged: dict[str, tuple[str, float]] = {}
    for word, prob in raw_candidates:
        cleaned = word.strip()
        if not _WORD_RE.match(cleaned):
            continue
        low = cleaned.lower()
        if prefix_low and not low.startswith(prefix_low):
            continue
        if len(cleaned) <= len(prefix):
            continue
        prev = merged.get(low)
        if prev is None:
            merged[low] = (cleaned, prob)
        else:
            merged[low] = (prev[0] if prev[1] >= prob else cleaned, prev[1] + prob)

    if not merged:
        return (), ()

    total_p = sum(p for _, p in merged.values())
    norm = total_p if total_p > 1e-12 else 1.0

    scored: list[WordCandidate] = []
    for word, raw_p in merged.values():
        prob = min(1.0, raw_p / norm)
        # Preserve user's typed casing on the prefix when completing mid-word.
        display = prefix + word[len(prefix) :] if prefix else word
        completion = display[len(prefix) :]
        savings = max(0, len(display) - len(prefix) - 1)
        score = prob * max(1, savings)
        scored.append(
            WordCandidate(
                word=display,
                completion=completion,
                prob=prob,
                savings=savings,
                score=score,
                passed_gate=prob >= tau,
            )
        )

    scored.sort(key=lambda c: (c.score, c.prob), reverse=True)
    top = tuple(scored[:top_n])
    gated = tuple(c.word for c in top if c.passed_gate)
    return top, gated


def trim_phrase_tokens(
    tokens: list[PhraseToken],
    *,
    prefix: str,
    max_words: int = 5,
    min_token_prob: float = 0.06,
) -> PhraseSuggestion:
    """Trim generated tokens to a clean short phrase (2-5 words) with stop reason."""
    if not tokens:
        return PhraseSuggestion("", (), 0.0, "empty")

    kept: list[PhraseToken] = []
    text_parts: list[str] = []
    stop_reason = "eos"

    for tok in tokens:
        if any(ch in _PUNCT_STOP for ch in tok.text):
            # Keep text before the first sentence boundary if any.
            before_punct = re.split(r"[.!?\r\n]", tok.text, maxsplit=1)[0]
            if before_punct:
                kept.append(PhraseToken(before_punct, tok.prob))
                text_parts.append(before_punct)
            stop_reason = "newline" if ("\n" in tok.text or "\r" in tok.text) else "punct"
            break

        candidate_text = "".join(text_parts) + tok.text
        words = re.findall(r"[A-Za-z0-9']+", candidate_text)
        if len(words) > max_words:
            stop_reason = "max_words"
            break
        if len(kept) >= 2 and tok.prob > 0 and tok.prob < min_token_prob:
            stop_reason = "low_conf"
            break

        kept.append(tok)
        text_parts.append(tok.text)

    raw_text = "".join(text_parts).rstrip()
    # If mid-word and the first piece completes the word, keep it; strip trailing dangling punctuation/spaces.
    raw_text = re.sub(r"[,;:\-]+$", "", raw_text).rstrip()
    if not raw_text:
        return PhraseSuggestion("", (), 0.0, "empty")

    probs = [t.prob for t in kept if t.prob > 0]
    mean_prob = sum(probs) / len(probs) if probs else 0.0
    return PhraseSuggestion(
        text=raw_text,
        tokens=tuple(kept),
        mean_prob=mean_prob,
        stop_reason=stop_reason,
    )


class LlamaServerBackend:
    """Runs one GGUF model inside a persistent local llama-server.exe process."""

    def __init__(
        self,
        spec: ModelSpec,
        server_exe: Path,
        *,
        threads: int = 0,
        ctx_size: int = 512,
        timeout: float = 15.0,
    ) -> None:
        self._spec = spec
        self._server_exe = server_exe
        self._threads = threads if threads > 0 else max(2, min(6, (os.cpu_count() or 4) // 2))
        self._ctx_size = ctx_size
        self._timeout = timeout
        self._port = 0
        self._proc: subprocess.Popen[bytes] | None = None
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()

    @property
    def spec(self) -> ModelSpec:
        return self._spec

    def _ensure_started(self) -> httpx.Client:
        if self._client is not None and self._proc is not None and self._proc.poll() is None:
            return self._client

        self.close()
        self._port = _pick_free_port()
        cmd = [
            str(self._server_exe),
            "--model",
            str(self._spec.path),
            "--host",
            "127.0.0.1",
            "--port",
            str(self._port),
            "--ctx-size",
            str(self._ctx_size),
            "--threads",
            str(self._threads),
            "--batch-size",
            "256",
            "--no-webui",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        client = httpx.Client(base_url=f"http://127.0.0.1:{self._port}", timeout=self._timeout)

        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                client.close()
                raise RuntimeError(f"llama-server exited early (code {self._proc.returncode}) for {self._spec.slug}")
            try:
                resp = client.get("/health", timeout=1.0)
                if resp.status_code == 200:
                    self._client = client
                    logger.info("llama-server ready for %s on 127.0.0.1:%d", self._spec.slug, self._port)
                    return client
            except httpx.HTTPError:
                pass
            time.sleep(0.1)

        client.close()
        self.close()
        raise TimeoutError(f"llama-server did not become ready for {self._spec.slug}")

    def _complete(self, client: httpx.Client, payload: dict[str, Any]) -> dict[str, Any]:
        resp = client.post("/completion", json=payload)
        resp.raise_for_status()
        return resp.json()

    def predict(
        self,
        context: str,
        prefix: str,
        *,
        tau: float | None = None,
        top_n: int = 5,
        max_phrase_words: int = 5,
    ) -> BrainTrace:
        gate_tau = self._spec.tau if tau is None else tau
        ctx_tail = _tail_context(context)

        with self._lock:
            try:
                client = self._ensure_started()
                # Start latency timer AFTER process is warm so total_ms measures inference, not cold boot.
                t0 = time.perf_counter()
                prefill_ms = 0.0
                decode_ms = 0.0
                context_tokens = 0
                raw_words: list[tuple[str, float]] = []

                # 1) Word-boundary next-token distribution (matches fastlab.py: avoids BPE mid-word split distortion).
                boundary_prompt = ctx_tail.rstrip(" ") if ctx_tail.endswith(" ") else ctx_tail
                need_leading_space = ctx_tail.endswith(" ") and bool(boundary_prompt)
                prefix_low = prefix.lower()

                if boundary_prompt:
                    ctx_data = self._complete(
                        client,
                        {
                            "prompt": boundary_prompt,
                            "n_predict": 1,
                            "temperature": 0.0,
                            "n_probs": 128,
                            "cache_prompt": True,
                        },
                    )
                    t1 = ctx_data.get("timings") or {}
                    prefill_ms += float(t1.get("prompt_ms", 0.0))
                    decode_ms += float(t1.get("predicted_ms", 0.0))
                    context_tokens = int(t1.get("prompt_n", 0) or ctx_data.get("tokens_evaluated", 0))

                    for tok, prob in _extract_top_logprobs(ctx_data):
                        if need_leading_space and not tok.startswith(" "):
                            continue
                        cand = tok.lstrip(" ")
                        if not _WORD_RE.match(cand):
                            continue
                        if prefix_low and not cand.lower().startswith(prefix_low):
                            continue
                        if len(cand) <= len(prefix):
                            continue
                        raw_words.append((cand, prob))

                # Fallback for rare/multi-token words not in top-128 whole-word tokens.
                if not raw_words:
                    fb_data = self._complete(
                        client,
                        {
                            "prompt": ctx_tail + prefix,
                            "n_predict": 4,
                            "temperature": 0.0,
                            "n_probs": 16,
                            "cache_prompt": True,
                            "stop": [" ", "\n", "\r", ".", ",", "!", "?"],
                        },
                    )
                    tfb = fb_data.get("timings") or {}
                    prefill_ms += float(tfb.get("prompt_ms", 0.0))
                    decode_ms += float(tfb.get("predicted_ms", 0.0))
                    if not context_tokens:
                        context_tokens = int(tfb.get("prompt_n", 0) or fb_data.get("tokens_evaluated", 0))
                    cont = str(fb_data.get("content") or "")
                    m_cont = _CONT_RE.match(cont)
                    if m_cont:
                        fb_tokens = _extract_generated_tokens(fb_data)
                        p0 = fb_tokens[0].prob if fb_tokens else 0.5
                        raw_words.append((prefix + m_cont.group(1), max(p0, 0.05)))

                words, gated = build_word_candidates(raw_words, prefix, tau=gate_tau, top_n=top_n)

                # 2) Short phrase continuation anchored on the natural full word (avoids broken BPE fragments).
                best_word = words[0].word if words else ""
                phrase_prompt = (ctx_tail + best_word) if best_word else (ctx_tail + prefix)
                phrase_data = self._complete(
                    client,
                    {
                        "prompt": phrase_prompt,
                        "n_predict": max(8, max_phrase_words * 3),
                        "temperature": 0.0,
                        "n_probs": 4,
                        "cache_prompt": True,
                        "stop": ["\n", "\r"],
                    },
                )
                t2 = phrase_data.get("timings") or {}
                prefill_ms += float(t2.get("prompt_ms", 0.0))
                decode_ms += float(t2.get("predicted_ms", 0.0))
                gen_tokens = _extract_generated_tokens(phrase_data)
                if best_word and prefix:
                    lead_completion = best_word[len(prefix) :]
                    if lead_completion:
                        gen_tokens = [PhraseToken(lead_completion, words[0].prob), *gen_tokens]
                elif best_word and not prefix:
                    gen_tokens = [PhraseToken(best_word, words[0].prob), *gen_tokens]
                phrase = trim_phrase_tokens(gen_tokens, prefix=prefix, max_words=max_phrase_words)

                total_ms = (time.perf_counter() - t0) * 1000.0
                return BrainTrace(
                    model_slug=self._spec.slug,
                    model_name=self._spec.name,
                    context_tail=ctx_tail,
                    context_tokens=context_tokens,
                    prefix=prefix,
                    tau=gate_tau,
                    words=words,
                    gated_words=gated,
                    gate_passed=bool(gated),
                    phrase=phrase,
                    prefill_ms=prefill_ms,
                    decode_ms=decode_ms,
                    total_ms=total_ms,
                )
            except Exception as err:
                logger.warning("brain prediction failed (%s): %s", self._spec.slug, err)
                return BrainTrace(
                    model_slug=self._spec.slug,
                    model_name=self._spec.name,
                    context_tail=ctx_tail,
                    context_tokens=0,
                    prefix=prefix,
                    tau=gate_tau,
                    total_ms=0.0,
                    error=f"{type(err).__name__}: {err}",
                )

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None


class LocalBrain:
    """High-level manager for the active local GGUF model (or multiple models in /test)."""

    def __init__(
        self,
        data_dir: Path,
        *,
        models_dir: Path | None = None,
        active_model: str = "",
        tau: float | None = None,
        max_phrase_words: int = 5,
        threads: int = 0,
        backends: dict[str, BrainBackend] | None = None,
    ) -> None:
        self._data_dir = data_dir
        self._models_dir = models_dir if models_dir is not None else data_dir / DEFAULT_MODELS_SUBDIR
        self._active_model = active_model
        self._tau = tau
        self._max_phrase_words = max_phrase_words
        self._threads = threads
        self._backends: dict[str, BrainBackend] = dict(backends or {})
        self._specs: dict[str, ModelSpec] = {
            s.slug: s for s in discover_models(data_dir, self._models_dir)
        }
        for slug, backend in self._backends.items():
            self._specs.setdefault(slug, backend.spec)

    @property
    def models(self) -> list[ModelSpec]:
        return list(self._specs.values())

    @property
    def active_slug(self) -> str:
        if self._active_model and self._active_model in self._specs:
            return self._active_model
        if self._specs:
            return next(iter(self._specs))
        return ""

    @property
    def available(self) -> bool:
        return bool(self.active_slug) and (
            self.active_slug in self._backends or find_llama_server(self._data_dir, self._models_dir) is not None
        )

    def set_active_model(self, slug: str, *, tau: float | None = None) -> None:
        self._active_model = slug
        if tau is not None:
            self._tau = tau

    def get_backend(self, slug: str) -> BrainBackend:
        if slug in self._backends:
            return self._backends[slug]
        spec = self._specs.get(slug)
        if spec is None:
            raise KeyError(f"Unknown brain model: {slug}")
        exe = find_llama_server(self._data_dir, self._models_dir)
        if exe is None:
            raise FileNotFoundError(
                f"llama-server.exe not found under {self._data_dir}; run completionist-brain/package/convert_gguf.py"
            )
        backend = LlamaServerBackend(spec, exe, threads=self._threads)
        self._backends[slug] = backend
        return backend

    def predict(
        self,
        before: str,
        *,
        slug: str | None = None,
        tau: float | None = None,
        top_n: int = 5,
        max_phrase_words: int | None = None,
    ) -> BrainTrace:
        target = slug or self.active_slug
        if not target:
            raise RuntimeError("No local brain model is available")
        prefix = current_word(before)
        context = before[: len(before) - len(prefix)]
        backend = self.get_backend(target)
        use_tau = tau if tau is not None else (self._tau if slug is None else None)
        use_words = self._max_phrase_words if max_phrase_words is None else max_phrase_words
        return backend.predict(context, prefix, tau=use_tau, top_n=top_n, max_phrase_words=use_words)

    def close(self) -> None:
        for backend in self._backends.values():
            backend.close()
        self._backends.clear()
