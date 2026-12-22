"""The viewer: a page, served to this machine only, that shows what Completionist has learned.

It lists the learned words (and lets you remove one), shows the usage stats, edits the settings and lists
recent phrase requests. Apart from those requests (the in-memory log, which holds the text sent, the
suggestion that came back and the screenshot and screen text the request was shown), only counts are ever served, never typed text. Because it can change things,
it is locked down:

- it listens on 127.0.0.1 only, on a port picked at start;
- every request needs the secret token the tray puts in the address it opens (kept in memory, never logged);
- the Host header must be this machine's own address, which stops DNS-rebinding tricks;
- a request that carries an Origin must come from the viewer's own page, and changes must be JSON POSTs,
  which another website can't send without a cross-origin check the server never approves.

It runs on the engine's event loop, so it never touches the personal store from a second thread.
"""

import asyncio
import hmac
import json
import logging
import math
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from completionist_engine.config import ConfigError
from completionist_engine.config import load_config
from completionist_engine.engine import Engine
from completionist_engine.metrics import Metrics
from completionist_engine.personal import PersonalStore
from completionist_engine.request_log import LoggedRequest, RequestLog
from completionist_engine.settings import apply_settings, read_settings

logger = logging.getLogger("completionist_engine.viewer")

PAGE = Path(__file__).with_name("viewer.html")
TEST_PAGE = Path(__file__).with_name("test.html")
TOKEN_HEADER = "x-completionist-token"
MAX_BODY = 64 * 1024
MAX_HEADER_BYTES = 16 * 1024
TIMEOUT = 5.0
TEST_TIMEOUT = 120.0
WORD_LIMIT_MAX = 1000

_STATUS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 500: "Internal Server Error", 405: "Method Not Allowed", 413: "Payload Too Large"}


class ViewerServer:
    def __init__(
        self,
        personal: PersonalStore | None,
        metrics: Metrics | None,
        config_path: Path,
        token: str | None = None,
        request_log: RequestLog | None = None,
        engine: Engine | None = None,
        arena: Any = None,
    ) -> None:
        self._request_log = request_log
        self._engine = engine
        self._arena = arena
        self._personal = personal
        self._metrics = metrics
        self._config_path = config_path
        self._token = token or secrets.token_urlsafe(32)
        self._server: asyncio.Server | None = None
        self.port = 0

    async def start(self, port: int = 0) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", port)
        self.port = self._server.sockets[0].getsockname()[1]
        logger.info("viewer listening on 127.0.0.1:%d", self.port)

    def close(self) -> None:
        if self._server is not None:
            self._server.close()

    @property
    def url(self) -> str:
        """The address the tray opens; the only place the token appears."""
        return f"http://127.0.0.1:{self.port}/?t={self._token}"

    @property
    def test_url(self) -> str:
        """The local /test model arena URL."""
        return f"http://127.0.0.1:{self.port}/test?t={self._token}"

    # -- HTTP ------------------------------------------------------------------------------------

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            status, body, kind = await asyncio.wait_for(self._respond(reader), TEST_TIMEOUT)
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, ValueError):
            status, body, kind = 400, b'{"error": "bad request"}', "application/json"
        except Exception as err:  # the message can carry a path or text, so only the type is logged
            logger.warning("viewer request failed: %s", type(err).__name__)
            status, body, kind = 500, b'{"error": "something went wrong"}', "application/json"
        try:
            head = (
                f"HTTP/1.1 {status} {_STATUS.get(status, 'Error')}\r\n"
                f"Content-Type: {kind if kind.startswith('image/') else kind + '; charset=utf-8'}\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Cache-Control: no-store\r\n"
                "X-Content-Type-Options: nosniff\r\n"
                "Referrer-Policy: no-referrer\r\n"
                "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "img-src blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n"
                "Connection: close\r\n\r\n"
            )
            writer.write(head.encode("ascii") + body)
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def _respond(self, reader: asyncio.StreamReader) -> tuple[int, bytes, str]:
        request_line = (await reader.readline()).decode("latin-1").strip()
        parts = request_line.split(" ")
        if len(parts) != 3:
            raise ValueError("not an HTTP request")
        method, target, _version = parts
        headers: dict[str, str] = {}
        size = 0
        while True:
            line = (await reader.readline()).decode("latin-1")
            size += len(line)
            if size > MAX_HEADER_BYTES:
                raise ValueError("headers too long")
            if line in ("\r\n", "\n", ""):
                break
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()

        if not self._host_ok(headers.get("host", "")):
            return _json(403, {"error": "forbidden"})
        if method not in ("GET", "POST"):
            return _json(405, {"error": "method not allowed"})
        origin = headers.get("origin")
        if origin is not None and origin.lower() not in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
            return _json(403, {"error": "forbidden"})

        url = urlsplit(target)
        if url.path == "/":
            given = parse_qs(url.query).get("t", [""])[0]
            if method != "GET" or not self._token_ok(given):
                return _json(403, {"error": "forbidden"})
            return 200, PAGE.read_bytes(), "text/html"
        if url.path == "/test":
            given = parse_qs(url.query).get("t", [""])[0]
            if method != "GET" or not self._token_ok(given):
                return _json(403, {"error": "forbidden"})
            if not TEST_PAGE.exists():
                return _json(404, {"error": "test arena page not found"})
            return 200, TEST_PAGE.read_bytes(), "text/html"
        if not url.path.startswith("/api/"):
            return _json(404, {"error": "not found"})
        if not self._token_ok(headers.get(TOKEN_HEADER, "")):
            return _json(403, {"error": "forbidden"})

        body: Any = None
        if method == "POST":
            if origin is not None and origin.lower() not in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
                return _json(403, {"error": "forbidden"})
            if not url.path.startswith("/api/test/") and origin is None:
                return _json(403, {"error": "forbidden"})
            if not headers.get("content-type", "").startswith("application/json"):
                return _json(403, {"error": "forbidden"})
            length = int(headers.get("content-length", "0") or 0)
            if length > MAX_BODY:
                return _json(413, {"error": "too large"})
            try:
                body = json.loads(await reader.readexactly(length)) if length else {}
            except json.JSONDecodeError:
                return _json(400, {"error": "that isn't JSON"})
        if url.path.startswith("/api/test/"):
            return await asyncio.to_thread(self._route_test, method, url.path, parse_qs(url.query), body)
        return self._route(method, url.path, parse_qs(url.query), body)

    def _host_ok(self, host: str) -> bool:
        return host.lower() in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def _token_ok(self, given: str) -> bool:
        return hmac.compare_digest(given.encode(), self._token.encode())

    # -- the JSON interface ----------------------------------------------------------------------

    def _route(self, method: str, path: str, query: dict[str, list[str]], body: Any) -> tuple[int, bytes, str]:
        if (method, path) == ("GET", "/api/runtime"):
            return _json(200, self._runtime())
        if (method, path) == ("POST", "/api/runtime"):
            return self._change_runtime(body)
        if (method, path) == ("GET", "/api/context"):
            service = self._engine._phrases if self._engine else None
            return _json(200, {"available": bool(service and service.available),
                               "preview": service.context_preview() if service else None})
        if (method, path) == ("POST", "/api/context"):
            service = self._engine._phrases if self._engine else None
            if not isinstance(body, dict) or isinstance(body.get("id"), bool) or not isinstance(body.get("id"), int):
                return _json(400, {"error": "Choose a current context preview."})
            if service and body.get("action") == "send" and service.send_preview(body["id"]):
                return _json(200, {"sent": True})
            if service and body.get("action") == "cancel" and service.cancel_preview(preview_id=body["id"]):
                return _json(200, {"cancelled": True})
            return _json(400, {"error": "That context preview expired. Request a new one."})
        if (method, path) == ("GET", "/api/words"):
            return _json(200, self._words(query))
        if (method, path) == ("POST", "/api/forget"):
            return self._forget(body)
        if (method, path) == ("GET", "/api/trigrams"):
            return _json(200, self._trigrams(query))
        if (method, path) == ("POST", "/api/forget-trigram"):
            return self._forget_trigram(body)
        if (method, path) == ("GET", "/api/stats"):
            return _json(200, self._stats(query))
        if (method, path) == ("GET", "/api/requests"):
            return _json(200, self._requests(query))
        if (method, path) == ("POST", "/api/requests/clear"):
            if self._request_log is not None:
                self._request_log.clear()
            return _json(200, {"cleared": True})
        if method == "GET" and path.startswith("/api/requests/") and path.endswith("/screenshot"):
            return self._request_screenshot(path.removeprefix("/api/requests/").removesuffix("/screenshot"))
        if method == "GET" and path.startswith("/api/requests/"):
            return self._request_detail(path.removeprefix("/api/requests/"))
        if (method, path) == ("GET", "/api/settings"):
            return self._settings()
        if (method, path) == ("POST", "/api/settings"):
            return self._change_settings(body)
        return _json(404, {"error": "not found"})

    def _route_test(self, method: str, path: str, query: dict[str, list[str]], body: Any) -> tuple[int, bytes, str]:
        arena = self._arena
        if arena is None:
            return _json(503, {"error": "test arena is not initialized"})
        try:
            if (method, path) == ("GET", "/api/test/status"):
                try:
                    cfg = load_config(self._config_path)
                    openrouter_ok = bool(cfg.phrase.provider.api_key)
                except ConfigError:
                    openrouter_ok = False
                return _json(
                    200,
                    {
                        "models": arena.models_info(),
                        "openrouter_judge_available": openrouter_ok,
                        "leaderboard": arena.leaderboard(),
                    },
                )
            if (method, path) == ("GET", "/api/test/cases"):
                case_set = query.get("set", [""])[0]
                limit = max(1, min(_number(query.get("limit", ["60"])[0], 60), 200))
                return _json(200, {"cases": arena.cases(case_set=case_set, limit=limit)})
            if (method, path) == ("GET", "/api/test/rounds"):
                limit = max(1, min(_number(query.get("limit", ["30"])[0], 30), 200))
                return _json(200, {"rounds": arena.store.list_rounds(limit=limit)})
            if method == "GET" and path.startswith("/api/test/rounds/"):
                raw_id = path.removeprefix("/api/test/rounds/")
                if not raw_id.isdigit():
                    return _json(400, {"error": "invalid round id"})
                reveal = query.get("reveal", ["0"])[0] in ("1", "true", "yes")
                return _json(200, arena.format_round(int(raw_id), reveal=reveal))
            if (method, path) == ("GET", "/api/test/leaderboard"):
                return _json(200, arena.leaderboard())
            if (method, path) == ("POST", "/api/test/run"):
                if not isinstance(body, dict) or not isinstance(body.get("prompt"), str) or not body["prompt"].strip():
                    return _json(400, {"error": "prompt is required"})
                tau_override = body.get("tau")
                if tau_override is not None:
                    tau_override = float(tau_override)
                res = arena.run_prompt(
                    body["prompt"],
                    source=str(body.get("source") or "playground"),
                    case_id=str(body.get("case_id") or ""),
                    case_set=str(body.get("case_set") or ""),
                    target_word=str(body.get("target_word") or ""),
                    tau_override=tau_override,
                    max_phrase_words=int(body.get("max_phrase_words") or 5),
                    reveal=bool(body.get("reveal", False)),
                )
                return _json(200, res)
            if (method, path) == ("POST", "/api/test/rank"):
                if not isinstance(body, dict) or not isinstance(body.get("round_id"), int) or not isinstance(body.get("slot_ranks"), dict):
                    return _json(400, {"error": "round_id and slot_ranks are required"})
                res = arena.submit_ranking(
                    round_id=body["round_id"],
                    slot_ranks=body["slot_ranks"],
                    judge_type=str(body.get("judge_type") or "human"),
                    judge_id=str(body.get("judge_id") or "human"),
                    note=str(body.get("note") or ""),
                    reveal=bool(body.get("reveal", True)),
                )
                return _json(200, {"round": res, "leaderboard": arena.leaderboard()})
            if (method, path) == ("POST", "/api/test/judge"):
                if not isinstance(body, dict) or not isinstance(body.get("round_id"), int):
                    return _json(400, {"error": "round_id is required"})
                res = arena.judge_with_openrouter(body["round_id"])
                return _json(200, {"round": res, "leaderboard": arena.leaderboard()})
            if (method, path) == ("POST", "/api/test/promote"):
                if not isinstance(body, dict) or not isinstance(body.get("model"), str) or not body["model"]:
                    return _json(400, {"error": "model is required"})
                tau_val = float(body["tau"]) if body.get("tau") is not None else None
                res = arena.promote(
                    body["model"],
                    tau=tau_val,
                    actor=str(body.get("actor") or "human"),
                    reason=str(body.get("reason") or ""),
                )
                return _json(200, res)
            return _json(404, {"error": "not found"})
        except KeyError as err:
            return _json(404, {"error": str(err)})
        except (ValueError, ConfigError, RuntimeError) as err:
            return _json(400, {"error": str(err)})

    def _runtime(self) -> dict:
        engine = self._engine
        return {"available": engine is not None, "paused": engine.paused if engine else False,
                "private_mode": engine.private_mode if engine else False,
                "preview": bool(engine and engine._phrases and engine._phrases.context_preview())}

    def _change_runtime(self, body: Any) -> tuple[int, bytes, str]:
        if self._engine is None:
            return _json(400, {"error": "Runtime controls are unavailable."})
        if not isinstance(body, dict):
            return _json(400, {"error": "Choose a runtime action."})
        action = body.get("action")
        if action == "pause":
            minutes = body.get("minutes", self._engine.config.pause_minutes)
            if isinstance(minutes, bool) or not isinstance(minutes, int | float) or not math.isfinite(minutes) or not 0 <= minutes <= 1440:
                return _json(400, {"error": "Pause duration must be 0 to 1440 minutes."})
            self._engine.set_paused(True, minutes=minutes)
        elif action == "resume":
            self._engine.set_paused(False)
        elif action in ("private_on", "private_off"):
            enabled = action == "private_on"
            try:
                apply_settings(self._config_path, {"privacy": {"private_mode": enabled}})
                self._engine.set_config(load_config(self._config_path))
            except ConfigError as err:
                return _json(400, {"error": str(err)})
        else:
            return _json(400, {"error": "Unknown runtime action."})
        return _json(200, self._runtime())

    def _words(self, query: dict[str, list[str]]) -> dict[str, Any]:
        search = query.get("q", [""])[0]
        limit = max(1, min(_number(query.get("limit", ["200"])[0], 200), WORD_LIMIT_MAX))
        found = self._personal.words(search) if self._personal is not None else []
        if query.get("sort", ["count"])[0] == "alpha":
            found = sorted(found)
        return {"learning": self._personal is not None, "total": len(found), "words": [{"word": w, "count": n} for w, n in found[:limit]]}

    def _forget(self, body: Any) -> tuple[int, bytes, str]:
        word = body.get("word") if isinstance(body, dict) else None
        if not isinstance(word, str) or not word:
            return _json(400, {"error": "say which word"})
        if self._personal is None:
            return _json(404, {"error": "learning is off"})
        return _json(200, {"forgotten": self._personal.forget(word)})

    def _trigrams(self, query: dict[str, list[str]]) -> dict[str, Any]:
        search = query.get("q", [""])[0]
        limit = max(1, min(_number(query.get("limit", ["200"])[0], 200), WORD_LIMIT_MAX))
        found = self._personal.trigrams(search) if self._personal is not None else []
        if query.get("sort", ["count"])[0] == "alpha":
            found = sorted(found)
        return {"learning": self._personal is not None, "total": len(found), "trigrams": [{"words": list(t), "count": n} for t, n in found[:limit]]}

    def _forget_trigram(self, body: Any) -> tuple[int, bytes, str]:
        words = body.get("words") if isinstance(body, dict) else None
        if not (isinstance(words, list) and len(words) == 3 and all(isinstance(w, str) and w for w in words)):
            return _json(400, {"error": "say which three words"})
        if self._personal is None:
            return _json(404, {"error": "learning is off"})
        return _json(200, {"forgotten": self._personal.forget_trigram(*words)})

    def _stats(self, query: dict[str, list[str]]) -> dict[str, Any]:
        days = max(1, min(_number(query.get("days", ["7"])[0], 7), 365))
        if self._metrics is None:
            return {"days": days, "available": False}
        self._metrics.flush()
        s = self._metrics.summary(days)
        return {
            "days": days,
            "available": True,
            "keystrokes_saved": s.keystrokes_saved,
            "words": {"shown": s.shown_words, "accepted": s.accepted_words, "rate": s.word_acceptance_rate},
            "phrases": {"shown": s.shown_phrases, "accepted": s.accepted_phrases, "rate": s.phrase_acceptance_rate, "partial": s.accepted_partial},
            "dismissed": s.dismissed,
            "apps": [
                {"app": app, "shown": a.shown, "accepted": a.accepted, "saved": a.saved}
                for app, a in sorted(s.per_app.items(), key=lambda item: -item[1].saved)
            ],
            "daily": [{"day": d, "shown": shown, "accepted": acc, "saved": saved} for d, shown, acc, saved in self._metrics.daily(days)],
            "providers": [
                {"name": name, "requests": p.requests, "errors": p.errors, "p50_ms": round(p.ttft_p50 * 1000), "p95_ms": round(p.ttft_p95 * 1000)}
                for name, p in s.providers.items()
            ],
        }  # fmt: skip

    def _requests(self, query: dict[str, list[str]]) -> dict[str, Any]:
        if self._request_log is None:
            return {"available": False, "total": 0, "requests": []}
        limit = max(1, min(_number(query.get("limit", ["50"])[0], 50), 200))
        found, total = self._request_log.recent(result=query.get("result", [""])[0], q=query.get("q", [""])[0], limit=limit)
        return {"available": True, "total": total, "requests": [_request_row(r) for r in found]}

    def _request_detail(self, raw_id: str) -> tuple[int, bytes, str]:
        found = self._request_log.get(int(raw_id)) if self._request_log is not None and raw_id.isdigit() else None
        if found is None:
            return _json(404, {"error": "that request is no longer in the log"})
        screen = found.screen
        shown = None if screen is None else {
            "app": screen.app, "title": screen.title, "text": screen.text, "sent": found.screen_sent, "has_image": bool(screen.jpeg),
        }  # fmt: skip
        return _json(200, {**_request_row(found), "prompt": found.prompt, "suffix": found.suffix,
                           "settings": found.settings, "events": found.events,
                           "attempts": [vars(a) for a in found.attempts], "screen": shown})

    def _request_screenshot(self, raw_id: str) -> tuple[int, bytes, str]:
        found = self._request_log.get(int(raw_id)) if self._request_log is not None and raw_id.isdigit() else None
        if found is None or found.screen is None or not found.screen.jpeg:
            return _json(404, {"error": "no screenshot for that request"})
        return 200, found.screen.jpeg, "image/jpeg"

    def _settings(self) -> tuple[int, bytes, str]:
        try:
            return _json(200, read_settings(self._config_path))
        except ConfigError as err:
            return _json(400, {"error": str(err)})

    def _change_settings(self, body: Any) -> tuple[int, bytes, str]:
        try:
            apply_settings(self._config_path, body)
            if self._engine is not None:
                self._engine.set_config(load_config(self._config_path))
            return _json(200, read_settings(self._config_path))
        except ConfigError as err:
            return _json(400, {"error": str(err)})


def _json(status: int, payload: dict[str, Any]) -> tuple[int, bytes, str]:
    return status, json.dumps(payload).encode("utf-8"), "application/json"


def _request_row(r: LoggedRequest) -> dict[str, Any]:
    return {
        "id": r.id, "at": r.at, "app": r.app, "outcome": r.outcome, "model": r.answered_by, "reply": r.reply,
        "ttft_ms": r.ttft_ms, "total_ms": r.total_ms, "tries": len(r.attempts), "has_screen": r.screen is not None,
    }  # fmt: skip


def _number(text: str, default: int) -> int:
    try:
        return int(text)
    except ValueError:
        return default
