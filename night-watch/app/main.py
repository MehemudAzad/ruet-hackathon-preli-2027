"""HTTP layer: GET /health and POST /decide (Problem Statement §5).

Run with ONE process: all nights live in memory.  uvicorn app.main:app --host 0.0.0.0 --port $PORT
"""
from __future__ import annotations

import json
import logging
import os
import time

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .compiler.compile import RuleCompiler
from .session import Session
from .validation import validate_accounts, validate_event

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("nightwatch")

SESSIONS: dict[str, Session] = {}
COMPILER = RuleCompiler()
SESSION_TTL_S = float(os.environ.get("SESSION_TTL_S", str(6 * 3600)))
log.info("rule compiler: llm=%s, %d cached texts", COMPILER.use_llm, len(COMPILER.cache))


def _err(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


def _reject_constant(name):
    raise ValueError(f"invalid JSON constant {name}")


def _evict_idle():
    now = time.monotonic()
    for sid in [s for s, sess in SESSIONS.items() if now - sess.last_activity > SESSION_TTL_S]:
        SESSIONS.pop(sid, None)


async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def decide(request: Request) -> JSONResponse:
    arrival = time.monotonic()
    raw = await request.body()
    try:
        ev = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):  # RecursionError: absurdly deep nesting
        return _err(400, "MALFORMED_JSON")
    if not isinstance(ev, dict):
        return _err(400, "MALFORMED_JSON")

    code = validate_event(ev)
    if code:
        log.info("%s seq=%s type=%s -> 400 %s", ev.get("session_id"), ev.get("seq"), ev.get("type"), code)
        return _err(400, code)

    sid = ev["session_id"]
    sess = SESSIONS.get(sid)
    if sess is None:
        if ev["type"] != "SESSION_START":
            return _err(400, "UNKNOWN_SESSION")
        _evict_idle()
        sess = SESSIONS[sid] = Session(sid, ev, COMPILER)

    code = validate_accounts(ev, sess.accounts)
    if code:
        return _err(400, code)

    status, body = await sess.submit(ev, arrival)
    log.info("%s seq=%s type=%s -> %s %s %s %.0fms", sid, ev["seq"], ev["type"], status,
             body.get("decision", body.get("error")), body.get("matched_rules", ""),
             (time.monotonic() - arrival) * 1000)
    return JSONResponse(body, status_code=status)


_routes = Starlette(routes=[
    Route("/health", health, methods=["GET"]),
    Route("/decide", decide, methods=["POST"]),
])


async def app(scope, receive, send):
    """Tolerate a base URL submitted with a trailing slash: "//decide" and "/decide/" are "/decide"."""
    if scope["type"] == "http":
        path = scope["path"]
        norm = "/" + "/".join(p for p in path.split("/") if p)
        if norm != path:
            scope = dict(scope, path=norm, raw_path=norm.encode())
    await _routes(scope, receive, send)
