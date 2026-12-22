"""Model Arena backend for /test: blind 4-model comparison, human + AI-agent ranking, and finalist promotion.

Stores all rounds, traces, rankings, and promotions in %LOCALAPPDATA%\\Completionist\\arena.sqlite.
"""

from __future__ import annotations

import json
import logging
import random
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from completionist_engine.brain import BrainTrace, LocalBrain, ModelSpec
from completionist_engine.config import ConfigError, default_config_path, load_config
from completionist_engine.settings import apply_settings
from completionist_engine.words import current_word

logger = logging.getLogger("completionist_engine.arena")

ARENA_FILE = "arena.sqlite"
SLOTS = ("A", "B", "C", "D")

CURATED_CASES: list[dict[str, str]] = [
    {"id": "curated-1", "set": "email", "ctx": "Hi Sarah, thanks for sending over the draft. I will review it and get back to you", "prefix": "tom", "target_word": "tomorrow"},
    {"id": "curated-2", "set": "casual", "ctx": "Hey are you free later tonight? I was thinking we could grab dinner at that", "prefix": "ne", "target_word": "new"},
    {"id": "curated-3", "set": "tech", "ctx": "The memory leak only happens when the background worker restarts without closing the", "prefix": "con", "target_word": "connection"},
    {"id": "curated-4", "set": "formal", "ctx": "Recent studies suggest that regular sleep schedules significantly improve cognitive", "prefix": "per", "target_word": "performance"},
    {"id": "curated-5", "set": "email", "ctx": "Please let me know if you have any questions or if you would like to", "prefix": "sch", "target_word": "schedule"},
    {"id": "curated-6", "set": "casual", "ctx": "Honestly I have no idea what happened, it was working fine five minutes", "prefix": "ag", "target_word": "ago"},
    {"id": "curated-7", "set": "tech", "ctx": "Before merging the pull request, make sure all unit tests pass and update the", "prefix": "doc", "target_word": "documentation"},
    {"id": "curated-8", "set": "formal", "ctx": "Despite initial skepticism from investors, the company managed to double its annual", "prefix": "rev", "target_word": "revenue"},
    {"id": "curated-9", "set": "email", "ctx": "Sorry for the late reply! I have been swamped with deadlines all week, so I really", "prefix": "app", "target_word": "appreciate"},
    {"id": "curated-10", "set": "casual", "ctx": "That movie was way better than I expected, especially the ending where they", "prefix": "fin", "target_word": "finally"},
    {"id": "curated-11", "set": "tech", "ctx": "We should cache the tokenized prompt so repeated keystrokes do not trigger a full", "prefix": "pre", "target_word": "prefill"},
    {"id": "curated-12", "set": "formal", "ctx": "In conclusion, the proposed architecture reduces latency while maintaining strong", "prefix": "acc", "target_word": "accuracy"},
]


def load_benchmark_cases(targets_path: Path | None = None, limit: int = 80) -> list[dict[str, str]]:
    """Return curated cases plus sampled targets.json cases (with k=2 prefixes)."""
    cases: list[dict[str, str]] = [dict(c) for c in CURATED_CASES]
    candidates = [
        targets_path,
        Path(__file__).resolve().parents[4] / "completionist-brain" / "targets.json",
        Path("c:/projects/Experiments/completionist-brain/targets.json"),
    ]
    found: Path | None = None
    for cand in candidates:
        if cand is not None and cand.is_file():
            found = cand
            break
    if found is None:
        return cases

    try:
        raw = json.loads(found.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return cases

    # Sample evenly across sets (formal, casual, email, human) for balanced testing.
    by_set: dict[str, list[dict[str, Any]]] = {}
    for idx, item in enumerate(raw):
        word = str(item.get("word") or "")
        if len(word) < 5 or not word.isalpha():
            continue
        s = str(item.get("set") or "other")
        by_set.setdefault(s, []).append({"idx": idx, **item})

    per_set = max(1, limit // max(1, len(by_set)))
    for s, items in by_set.items():
        step = max(1, len(items) // per_set)
        for item in items[::step][:per_set]:
            word = str(item["word"])
            cases.append(
                {
                    "id": f"bench-{item['idx']}",
                    "set": s,
                    "ctx": str(item["ctx"]),
                    "prefix": word[:2],
                    "target_word": word,
                }
            )
    return cases


class ArenaStore:
    """SQLite persistence for blind rounds, human/AI rankings, and finalist promotions."""

    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rounds (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                source TEXT NOT NULL,
                case_id TEXT NOT NULL DEFAULT '',
                case_set TEXT NOT NULL DEFAULT '',
                target_word TEXT NOT NULL DEFAULT '',
                prompt TEXT NOT NULL,
                prefix TEXT NOT NULL,
                slot_map_json TEXT NOT NULL,
                traces_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rankings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                round_id INTEGER NOT NULL REFERENCES rounds(id),
                created_at REAL NOT NULL,
                judge_type TEXT NOT NULL,
                judge_id TEXT NOT NULL,
                ranks_json TEXT NOT NULL,
                slot_ranks_json TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS promotions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                model_slug TEXT NOT NULL,
                tau REAL NOT NULL,
                actor TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT ''
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save_round(
        self,
        *,
        prompt: str,
        prefix: str,
        slot_map: dict[str, str],
        traces: dict[str, dict[str, Any]],
        source: str = "playground",
        case_id: str = "",
        case_set: str = "",
        target_word: str = "",
    ) -> int:
        cur = self._conn.execute(
            """
            INSERT INTO rounds (created_at, source, case_id, case_set, target_word, prompt, prefix, slot_map_json, traces_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                source,
                case_id,
                case_set,
                target_word,
                prompt,
                prefix,
                json.dumps(slot_map),
                json.dumps(traces),
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_round(self, round_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM rounds WHERE id = ?", (round_id,)).fetchone()
        if row is None:
            return None
        rankings = [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "judge_type": r["judge_type"],
                "judge_id": r["judge_id"],
                "ranks": json.loads(r["ranks_json"]),
                "slot_ranks": json.loads(r["slot_ranks_json"]),
                "note": r["note"],
            }
            for r in self._conn.execute(
                "SELECT * FROM rankings WHERE round_id = ? ORDER BY id ASC", (round_id,)
            ).fetchall()
        ]
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "source": row["source"],
            "case_id": row["case_id"],
            "case_set": row["case_set"],
            "target_word": row["target_word"],
            "prompt": row["prompt"],
            "prefix": row["prefix"],
            "slot_map": json.loads(row["slot_map_json"]),
            "traces": json.loads(row["traces_json"]),
            "rankings": rankings,
        }

    def list_rounds(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT id, created_at, source, case_id, case_set, target_word, prompt, prefix FROM rounds ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            counts = self._conn.execute(
                "SELECT judge_type, COUNT(*) as n FROM rankings WHERE round_id = ? GROUP BY judge_type",
                (r["id"],),
            ).fetchall()
            c_map = {c["judge_type"]: c["n"] for c in counts}
            out.append(
                {
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "source": r["source"],
                    "case_id": r["case_id"],
                    "case_set": r["case_set"],
                    "target_word": r["target_word"],
                    "prompt": r["prompt"],
                    "prefix": r["prefix"],
                    "human_ranked": c_map.get("human", 0) > 0,
                    "agent_ranked": c_map.get("agent", 0) > 0,
                }
            )
        return out

    def save_ranking(
        self,
        *,
        round_id: int,
        judge_type: str,
        judge_id: str,
        slot_ranks: dict[str, int],
        note: str = "",
    ) -> dict[str, Any]:
        rd = self.get_round(round_id)
        if rd is None:
            raise KeyError(f"Round {round_id} not found")
        slot_map: dict[str, str] = rd["slot_map"]
        ranks_by_slug: dict[str, int] = {}
        clean_slot_ranks: dict[str, int] = {}
        for slot, slug in slot_map.items():
            if slot not in slot_ranks:
                raise ValueError(f"Missing rank for slot {slot}")
            val = int(slot_ranks[slot])
            if not 1 <= val <= len(slot_map):
                raise ValueError(f"Rank for slot {slot} must be between 1 and {len(slot_map)}")
            clean_slot_ranks[slot] = val
            ranks_by_slug[slug] = val

        # Replace prior ranking from the exact same judge_id on this round so re-ranking is clean.
        self._conn.execute(
            "DELETE FROM rankings WHERE round_id = ? AND judge_id = ?",
            (round_id, judge_id),
        )
        self._conn.execute(
            """
            INSERT INTO rankings (round_id, created_at, judge_type, judge_id, ranks_json, slot_ranks_json, note)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                round_id,
                time.time(),
                judge_type,
                judge_id,
                json.dumps(ranks_by_slug),
                json.dumps(clean_slot_ranks),
                note.strip(),
            ),
        )
        self._conn.commit()
        return self.get_round(round_id) or rd

    def record_promotion(self, *, model_slug: str, tau: float, actor: str, reason: str = "") -> None:
        self._conn.execute(
            "INSERT INTO promotions (created_at, model_slug, tau, actor, reason) VALUES (?, ?, ?, ?, ?)",
            (time.time(), model_slug, tau, actor, reason.strip()),
        )
        self._conn.commit()

    def recent_promotions(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM promotions ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def all_rounds_and_rankings(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        rounds = [
            {
                "id": r["id"],
                "target_word": r["target_word"],
                "slot_map": json.loads(r["slot_map_json"]),
                "traces": json.loads(r["traces_json"]),
            }
            for r in self._conn.execute("SELECT id, target_word, slot_map_json, traces_json FROM rounds").fetchall()
        ]
        rankings = [
            {
                "round_id": r["round_id"],
                "judge_type": r["judge_type"],
                "judge_id": r["judge_id"],
                "ranks": json.loads(r["ranks_json"]),
            }
            for r in self._conn.execute("SELECT round_id, judge_type, judge_id, ranks_json FROM rankings").fetchall()
        ]
        return rounds, rankings


class ArenaService:
    """Coordinates running all 4 models, blind presentation, AI judging, leaderboard, and promotion."""

    def __init__(
        self,
        brain: LocalBrain,
        store: ArenaStore,
        *,
        config_path: Path | None = None,
        engine: Any = None,
        targets_path: Path | None = None,
    ) -> None:
        self.brain = brain
        self.store = store
        self.config_path = config_path or default_config_path()
        self.engine = engine
        self._cases = load_benchmark_cases(targets_path)

    def models_info(self) -> list[dict[str, Any]]:
        active = self._active_model_slug()
        return [{**m.to_dict(), "is_active": m.slug == active} for m in self.brain.models]

    def _active_model_slug(self) -> str:
        try:
            cfg = load_config(self.config_path)
            if cfg.brain.model:
                return cfg.brain.model
        except ConfigError:
            pass
        return self.brain.active_slug

    def cases(self, *, case_set: str = "", limit: int = 60) -> list[dict[str, str]]:
        items = self._cases
        if case_set:
            items = [c for c in items if c.get("set") == case_set]
        return items[:limit]

    def run_prompt(
        self,
        prompt: str,
        *,
        source: str = "playground",
        case_id: str = "",
        case_set: str = "",
        target_word: str = "",
        tau_override: float | None = None,
        max_phrase_words: int = 5,
        reveal: bool = False,
    ) -> dict[str, Any]:
        specs = self.brain.models
        if not specs:
            raise RuntimeError("No packaged GGUF models found. Run completionist-brain/package/convert_gguf.py first.")

        prefix = current_word(prompt)
        traces: dict[str, dict[str, Any]] = {}

        def _run_one(spec: ModelSpec) -> tuple[str, dict[str, Any]]:
            tr = self.brain.predict(
                prompt,
                slug=spec.slug,
                tau=tau_override,
                top_n=5,
                max_phrase_words=max_phrase_words,
            )
            return spec.slug, tr.to_dict()

        # Run across models sequentially or with small pool (sequential avoids CPU thread contention on laptop).
        for spec in specs:
            slug, td = _run_one(spec)
            traces[slug] = td

        slugs = [s.slug for s in specs]
        shuffled = list(slugs)
        random.shuffle(shuffled)
        slot_labels = SLOTS[: len(shuffled)] if len(shuffled) <= len(SLOTS) else tuple(chr(65 + i) for i in range(len(shuffled)))
        slot_map = dict(zip(slot_labels, shuffled))

        round_id = self.store.save_round(
            prompt=prompt,
            prefix=prefix,
            slot_map=slot_map,
            traces=traces,
            source=source,
            case_id=case_id,
            case_set=case_set,
            target_word=target_word,
        )
        return self.format_round(round_id, reveal=reveal)

    def format_round(self, round_id: int, *, reveal: bool = False) -> dict[str, Any]:
        rd = self.store.get_round(round_id)
        if rd is None:
            raise KeyError(f"Round {round_id} not found")
        slot_map: dict[str, str] = rd["slot_map"]
        traces: dict[str, dict[str, Any]] = rd["traces"]
        rankings: list[dict[str, Any]] = rd["rankings"]
        # Auto-reveal once a human ranking exists (unless explicitly requested blind for an agent).
        has_human = any(r["judge_type"] == "human" for r in rankings)
        show_identity = reveal or has_human

        slots: list[dict[str, Any]] = []
        for slot, slug in slot_map.items():
            tr = dict(traces.get(slug, {}))
            if not show_identity:
                tr.pop("model_slug", None)
                tr.pop("model_name", None)
            entry = {
                "slot": slot,
                "trace": tr,
            }
            if show_identity:
                entry["model_slug"] = slug
                entry["model_name"] = tr.get("model_name", slug)
            slots.append(entry)

        shown_rankings = []
        for r in rankings:
            item = {
                "id": r["id"],
                "created_at": r["created_at"],
                "judge_type": r["judge_type"],
                "judge_id": r["judge_id"],
                "slot_ranks": r["slot_ranks"],
                "note": r["note"],
            }
            if show_identity:
                item["ranks"] = r["ranks"]
            shown_rankings.append(item)

        return {
            "id": rd["id"],
            "created_at": rd["created_at"],
            "source": rd["source"],
            "case_id": rd["case_id"],
            "case_set": rd["case_set"],
            "target_word": rd["target_word"],
            "prompt": rd["prompt"],
            "prefix": rd["prefix"],
            "revealed": show_identity,
            "slots": slots,
            "rankings": shown_rankings,
            **({"slot_map": slot_map} if show_identity else {}),
        }

    def submit_ranking(
        self,
        *,
        round_id: int,
        slot_ranks: dict[str, int],
        judge_type: str = "human",
        judge_id: str = "human",
        note: str = "",
        reveal: bool = True,
    ) -> dict[str, Any]:
        if judge_type not in ("human", "agent"):
            raise ValueError("judge_type must be 'human' or 'agent'")
        self.store.save_ranking(
            round_id=round_id,
            judge_type=judge_type,
            judge_id=judge_id,
            slot_ranks=slot_ranks,
            note=note,
        )
        return self.format_round(round_id, reveal=reveal)

    def judge_with_openrouter(self, round_id: int) -> dict[str, Any]:
        """Use the user's configured OpenRouter key to blindly rank slots A/B/C/D."""
        cfg = load_config(self.config_path)
        api_key = cfg.phrase.provider.api_key
        if not api_key:
            raise RuntimeError("No OpenRouter api_key configured under [phrase] in config.toml.")

        blind = self.format_round(round_id, reveal=False)
        slot_summaries = []
        for s in blind["slots"]:
            tr = s["trace"]
            top_words = [f"{w['word']} ({w['prob']:.0%}{'' if w['passed_gate'] else ' gated'})" for w in tr.get("words", [])[:3]]
            phrase = (tr.get("phrase") or {}).get("text", "")
            slot_summaries.append(
                f"Slot {s['slot']}: top_words={top_words or ['(none)']}, short_phrase={phrase!r}, total_ms={tr.get('total_ms', 0):.1f}"
            )

        target_hint = f"\nGround-truth next word (for benchmark scoring): {blind['target_word']}" if blind.get("target_word") else ""
        user_msg = (
            "You are judging 4 blind local autocomplete models (Slots A, B, C, D) on word completion, "
            "short phrase continuation quality, confidence calibration, and CPU speed (target <=50ms).\n\n"
            f"Text before caret: {blind['prompt']!r}\n"
            f"Typed prefix: {blind['prefix']!r}{target_hint}\n\n"
            + "\n".join(slot_summaries)
            + "\n\nRank each slot from 1 (best) to 4 (worst); ties are allowed if outputs are identical. "
            'Respond ONLY with strict JSON: {"ranks": {"A": 1, "B": 2, "C": 3, "D": 4}, "reasoning": "one concise sentence"}'
        )

        model = cfg.phrase.provider.models[0] if cfg.phrase.provider.models else "meta-llama/llama-3.3-70b-instruct"
        url = cfg.phrase.provider.base_url.rstrip("/") + "/chat/completions"
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.1,
                    "max_tokens": 220,
                    "messages": [
                        {"role": "system", "content": "Return strict JSON only."},
                        {"role": "user", "content": user_msg},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()

        raw_text = data["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not match:
            raise ValueError("AI judge did not return JSON")
        parsed = json.loads(match.group(0))
        slot_ranks = {k.upper(): int(v) for k, v in parsed["ranks"].items()}
        reasoning = str(parsed.get("reasoning") or "")
        return self.submit_ranking(
            round_id=round_id,
            slot_ranks=slot_ranks,
            judge_type="agent",
            judge_id=f"agent:openrouter:{model}",
            note=reasoning,
            reveal=False,
        )

    def leaderboard(self) -> dict[str, Any]:
        rounds, rankings = self.store.all_rounds_and_rankings()
        specs = {m.slug: m for m in self.brain.models}
        active_slug = self._active_model_slug()

        # Collect slugs from both discovered models and historical rounds.
        all_slugs = list(specs.keys())
        for rd in rounds:
            for slug in rd["traces"].keys():
                if slug not in all_slugs:
                    all_slugs.append(slug)

        stats: dict[str, dict[str, Any]] = {}
        for slug in all_slugs:
            spec = specs.get(slug)
            stats[slug] = {
                "slug": slug,
                "name": spec.name if spec else slug,
                "params_m": spec.params_m if spec else 0,
                "tau": spec.tau if spec else 0.48,
                "bench_top1_k2": spec.bench_top1_k2 if spec else 0.0,
                "bench_gate65_saved": spec.bench_gate65_saved if spec else 0.0,
                "rounds_seen": 0,
                "total_ms_sum": 0.0,
                "prefill_ms_sum": 0.0,
                "decode_ms_sum": 0.0,
                "gate_passes": 0,
                "target_hits": 0,
                "target_total": 0,
                "human_borda_sum": 0.0,
                "human_votes": 0,
                "human_wins": 0,
                "agent_borda_sum": 0.0,
                "agent_votes": 0,
                "agent_wins": 0,
            }

        for rd in rounds:
            target = (rd.get("target_word") or "").lower()
            for slug, tr in rd["traces"].items():
                st = stats[slug]
                st["rounds_seen"] += 1
                st["total_ms_sum"] += float(tr.get("total_ms", 0.0))
                st["prefill_ms_sum"] += float(tr.get("prefill_ms", 0.0))
                st["decode_ms_sum"] += float(tr.get("decode_ms", 0.0))
                if tr.get("gate_passed"):
                    st["gate_passes"] += 1
                if target:
                    st["target_total"] += 1
                    words = tr.get("words") or []
                    if words and str(words[0].get("word", "")).lower() == target:
                        st["target_hits"] += 1

        # Group rankings by round to compute human vs AI-agent agreement.
        by_round: dict[int, dict[str, dict[str, int]]] = {}
        for r in rankings:
            ranks: dict[str, int] = r["ranks"]
            n_models = max(2, len(ranks))
            jtype = r["judge_type"]
            by_round.setdefault(r["round_id"], {})[jtype] = ranks
            for slug, rank in ranks.items():
                if slug not in stats:
                    continue
                borda = ((n_models - rank) / (n_models - 1)) * 100.0
                if jtype == "human":
                    stats[slug]["human_borda_sum"] += borda
                    stats[slug]["human_votes"] += 1
                    if rank == 1:
                        stats[slug]["human_wins"] += 1
                else:
                    stats[slug]["agent_borda_sum"] += borda
                    stats[slug]["agent_votes"] += 1
                    if rank == 1:
                        stats[slug]["agent_wins"] += 1

        # Compute human vs AI agreement on rounds ranked by both.
        both_rounds = [m for m in by_round.values() if "human" in m and "agent" in m]
        top1_agree = 0
        for m in both_rounds:
            h_top = {s for s, rk in m["human"].items() if rk == 1}
            a_top = {s for s, rk in m["agent"].items() if rk == 1}
            if h_top & a_top:
                top1_agree += 1
        agreement_pct = round((top1_agree / len(both_rounds)) * 100.0, 1) if both_rounds else None

        rows: list[dict[str, Any]] = []
        for slug, st in stats.items():
            n = st["rounds_seen"]
            mean_total = st["total_ms_sum"] / n if n else 0.0
            mean_prefill = st["prefill_ms_sum"] / n if n else 0.0
            mean_decode = st["decode_ms_sum"] / n if n else 0.0
            gate_rate = (st["gate_passes"] / n) * 100.0 if n else 0.0
            target_acc = (st["target_hits"] / st["target_total"]) * 100.0 if st["target_total"] else None

            h_borda = st["human_borda_sum"] / st["human_votes"] if st["human_votes"] else None
            a_borda = st["agent_borda_sum"] / st["agent_votes"] if st["agent_votes"] else None

            if h_borda is not None and a_borda is not None:
                quality = 0.55 * h_borda + 0.45 * a_borda
            elif h_borda is not None:
                quality = h_borda
            elif a_borda is not None:
                quality = a_borda
            else:
                quality = st["bench_top1_k2"]

            if n == 0:
                speed_score = 70.0
                latency_band = "unmeasured"
            elif mean_total <= 50.0:
                speed_score = 100.0
                latency_band = "fast"
            elif mean_total <= 120.0:
                speed_score = 100.0 - ((mean_total - 50.0) / 70.0) * 30.0
                latency_band = "ok"
            else:
                speed_score = max(35.0, 70.0 - ((mean_total - 120.0) / 200.0) * 35.0)
                latency_band = "slow"

            finalist_score = round(0.80 * quality + 0.20 * speed_score, 1)
            rows.append(
                {
                    "slug": slug,
                    "name": st["name"],
                    "params_m": st["params_m"],
                    "tau": st["tau"],
                    "is_active": slug == active_slug,
                    "is_recommended_finalist": False,
                    "rounds_seen": n,
                    "human_votes": st["human_votes"],
                    "human_borda": round(h_borda, 1) if h_borda is not None else None,
                    "human_win_rate": round((st["human_wins"] / st["human_votes"]) * 100.0, 1) if st["human_votes"] else None,
                    "agent_votes": st["agent_votes"],
                    "agent_borda": round(a_borda, 1) if a_borda is not None else None,
                    "agent_win_rate": round((st["agent_wins"] / st["agent_votes"]) * 100.0, 1) if st["agent_votes"] else None,
                    "mean_total_ms": round(mean_total, 1),
                    "mean_prefill_ms": round(mean_prefill, 1),
                    "mean_decode_ms": round(mean_decode, 1),
                    "latency_band": latency_band,
                    "gate_rate": round(gate_rate, 1),
                    "target_acc": round(target_acc, 1) if target_acc is not None else None,
                    "bench_top1_k2": st["bench_top1_k2"],
                    "finalist_score": finalist_score,
                }
            )

        rows.sort(key=lambda r: (r["finalist_score"], r["human_borda"] or 0.0, r["agent_borda"] or 0.0), reverse=True)
        if rows:
            rows[0]["is_recommended_finalist"] = True

        return {
            "total_rounds": len(rounds),
            "human_ranked_rounds": sum(1 for m in by_round.values() if "human" in m),
            "agent_ranked_rounds": sum(1 for m in by_round.values() if "agent" in m),
            "both_ranked_rounds": len(both_rounds),
            "human_agent_agreement_pct": agreement_pct,
            "active_model": active_slug,
            "recommended_finalist": rows[0]["slug"] if rows else "",
            "models": rows,
            "promotions": self.store.recent_promotions(5),
        }

    def promote(self, model_slug: str, *, tau: float | None = None, actor: str = "human", reason: str = "") -> dict[str, Any]:
        specs = {m.slug: m for m in self.brain.models}
        if model_slug not in specs:
            raise KeyError(f"Unknown model {model_slug!r}")
        use_tau = specs[model_slug].tau if tau is None else float(tau)
        apply_settings(self.config_path, {"brain": {"enabled": True, "model": model_slug, "tau": use_tau}})
        self.brain.set_active_model(model_slug, tau=use_tau)
        if self.engine is not None:
            self.engine.set_config(load_config(self.config_path))
        self.store.record_promotion(model_slug=model_slug, tau=use_tau, actor=actor, reason=reason)
        return {
            "promoted": model_slug,
            "tau": use_tau,
            "active_model": self._active_model_slug(),
            "leaderboard": self.leaderboard(),
        }
