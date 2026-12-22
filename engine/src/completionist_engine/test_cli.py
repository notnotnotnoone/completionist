"""Standalone CLI for the Completionist /test model arena (for both humans and AI agents).

Examples:
    completionist-test serve --port 8765 --open
    completionist-test cases --limit 10 --json
    completionist-test run "I will send the report tom" --json
    completionist-test rank 1 --ranks A=1,B=2,C=2,D=4 --judge-id agent:antigravity --note "A nailed tomorrow"
    completionist-test leaderboard --json
    completionist-test promote smollm2-360m --actor agent --reason "Highest Borda + <50ms"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import webbrowser
from pathlib import Path

from completionist_engine.arena import ARENA_FILE, ArenaService, ArenaStore
from completionist_engine.brain import LocalBrain
from completionist_engine.config import Config, ConfigError, default_config_path, load_config
from completionist_engine.viewer import ViewerServer


def _build_arena(config_path: Path) -> tuple[ArenaService, LocalBrain, ArenaStore, Config]:
    try:
        config = load_config(config_path)
    except ConfigError:
        config = Config()
    brain = LocalBrain(
        config.data_dir,
        models_dir=config.brain.models_dir,
        active_model=config.brain.model,
        tau=config.brain.tau,
        max_phrase_words=config.brain.max_phrase_words,
        threads=config.brain.threads,
    )
    store = ArenaStore(config.data_dir / ARENA_FILE)
    arena = ArenaService(brain, store, config_path=config_path)
    return arena, brain, store, config


def _parse_ranks(raw: str) -> dict[str, int]:
    ranks: dict[str, int] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        ranks[k.strip().upper()] = int(v.strip())
    if not ranks:
        raise ValueError("Provide ranks like A=1,B=2,C=3,D=4")
    return ranks


async def _serve_standalone(arena: ArenaService, config_path: Path, port: int, open_browser: bool, token: str | None) -> None:
    server = ViewerServer(None, None, config_path, token=token, arena=arena)
    await server.start(port=port)
    url = server.test_url
    print(f"Completionist /test Arena listening on: {url}", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        await asyncio.Event().wait()
    finally:
        server.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="completionist-test", description="Completionist 4-model /test arena CLI.")
    parser.add_argument("--config", type=Path, default=default_config_path())
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Start the local /test arena web server.")
    p_serve.add_argument("--port", type=int, default=0, help="Port to bind on 127.0.0.1 (default: random free port).")
    p_serve.add_argument("--token", default=None, help="Optional fixed access token for local automation.")
    p_serve.add_argument("--open", action="store_true", help="Open /test in your default browser.")

    p_cases = sub.add_parser("cases", help="List curated and benchmark test cases.")
    p_cases.add_argument("--set", dest="case_set", default="", help="Filter by set (email, casual, tech, formal, human).")
    p_cases.add_argument("--limit", type=int, default=20)
    p_cases.add_argument("--json", action="store_true", dest="as_json")

    p_run = sub.add_parser("run", help="Run all 4 models on a prompt (blind A/B/C/D by default).")
    p_run.add_argument("prompt", nargs="?", default="", help="Text before caret.")
    p_run.add_argument("--case-id", default="", help="Run a specific case id from `cases`.")
    p_run.add_argument("--reveal", action="store_true", help="Reveal model names immediately (off by default for blind judging).")
    p_run.add_argument("--json", action="store_true", dest="as_json")

    p_rank = sub.add_parser("rank", help="Submit a 1st-4th ranking (ties allowed) for a blind round.")
    p_rank.add_argument("round_id", type=int)
    p_rank.add_argument("--ranks", required=True, help="Comma-separated slot ranks, e.g. A=1,B=2,C=2,D=4")
    p_rank.add_argument("--judge-type", choices=["human", "agent"], default="agent")
    p_rank.add_argument("--judge-id", default="agent:cli")
    p_rank.add_argument("--note", default="")
    p_rank.add_argument("--reveal", action="store_true")
    p_rank.add_argument("--json", action="store_true", dest="as_json")

    p_lb = sub.add_parser("leaderboard", help="Show the 4-model leaderboard and recommended finalist.")
    p_lb.add_argument("--json", action="store_true", dest="as_json")

    p_prom = sub.add_parser("promote", help="Promote a finalist model into config.toml.")
    p_prom.add_argument("model", help="Model slug (e.g. smollm2-360m).")
    p_prom.add_argument("--tau", type=float, default=None)
    p_prom.add_argument("--actor", choices=["human", "agent"], default="human")
    p_prom.add_argument("--reason", default="")
    p_prom.add_argument("--json", action="store_true", dest="as_json")

    args = parser.parse_args(argv)
    arena, brain, store, _ = _build_arena(args.config)
    try:
        if args.cmd == "serve":
            try:
                asyncio.run(_serve_standalone(arena, args.config, args.port, args.open, args.token))
            except KeyboardInterrupt:
                pass
            return 0

        if args.cmd == "cases":
            items = arena.cases(case_set=args.case_set, limit=args.limit)
            if args.as_json:
                print(json.dumps(items, indent=2))
            else:
                for c in items:
                    print(f"{c['id']:12s} [{c['set']:6s}] target={c['target_word']:14s} ...{c['ctx'][-50:]} [{c['prefix']}]")
            return 0

        if args.cmd == "run":
            prompt = args.prompt
            case_id, case_set, target_word, source = "", "", "", "playground"
            if args.case_id:
                match = next((c for c in arena.cases(limit=500) if c["id"] == args.case_id), None)
                if match is None:
                    print(f"Case {args.case_id!r} not found", file=sys.stderr)
                    return 2
                prompt = f"{match['ctx'].rstrip()} {match['prefix']}"
                case_id, case_set, target_word, source = match["id"], match["set"], match["target_word"], "benchmark"
            if not prompt:
                print("Provide a prompt or --case-id", file=sys.stderr)
                return 2
            result = arena.run_prompt(
                prompt,
                source=source,
                case_id=case_id,
                case_set=case_set,
                target_word=target_word,
                reveal=args.reveal,
            )
            if args.as_json:
                print(json.dumps(result, indent=2))
            else:
                print(f"Round #{result['id']} | prefix={result['prefix']!r} | target={result['target_word'] or '-'}")
                for s in result["slots"]:
                    tr = s["trace"]
                    words = [f"{w['word']}({w['prob']:.0%})" for w in tr.get("words", [])[:3]]
                    phrase = (tr.get("phrase") or {}).get("text", "")
                    label = s.get("model_slug", f"Slot {s['slot']}")
                    print(f"  [{s['slot']}] {label:18s} {tr.get('total_ms', 0):5.1f}ms | words={words} | phrase={phrase!r}")
            return 0

        if args.cmd == "rank":
            ranks = _parse_ranks(args.ranks)
            result = arena.submit_ranking(
                round_id=args.round_id,
                slot_ranks=ranks,
                judge_type=args.judge_type,
                judge_id=args.judge_id,
                note=args.note,
                reveal=args.reveal,
            )
            if args.as_json:
                print(json.dumps(result, indent=2))
            else:
                print(f"Saved ranking for round #{args.round_id} ({args.judge_id})")
            return 0

        if args.cmd == "leaderboard":
            lb = arena.leaderboard()
            if args.as_json:
                print(json.dumps(lb, indent=2))
            else:
                print(f"Rounds: {lb['total_rounds']} | Human ranked: {lb['human_ranked_rounds']} | AI ranked: {lb['agent_ranked_rounds']} | Agreement: {lb['human_agent_agreement_pct']}%")
                print(f"Recommended finalist: {lb['recommended_finalist']} | Active: {lb['active_model']}")
                for m in lb["models"]:
                    star = "*" if m["is_recommended_finalist"] else " "
                    act = "[ACTIVE]" if m["is_active"] else ""
                    print(
                        f" {star} {m['slug']:18s} score={m['finalist_score']:5.1f}  "
                        f"human={str(m['human_borda']):>5s}  ai={str(m['agent_borda']):>5s}  "
                        f"ms={m['mean_total_ms']:5.1f} ({m['latency_band']}) {act}"
                    )
            return 0

        if args.cmd == "promote":
            res = arena.promote(args.model, tau=args.tau, actor=args.actor, reason=args.reason)
            if args.as_json:
                print(json.dumps(res, indent=2))
            else:
                print(f"Promoted {res['promoted']} (tau={res['tau']}) into {args.config}")
            return 0
    finally:
        brain.close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
