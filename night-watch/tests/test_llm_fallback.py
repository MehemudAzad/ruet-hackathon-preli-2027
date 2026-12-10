"""A slow or dead LLM never makes the night wait: the rule-based parser answers alone.

1. Slow LLM: a money event waits at most RULE_WAIT_S, then decides with the parser's rules only; once the LLM answer
   arrives, later events use it.
2. Failing LLM: after LLM_BREAKER_FAILS failures in a row the LLM is skipped (no call at all) for a while.
"""
import asyncio
import time
import uuid

import app.session as session_mod
from app.compiler import compile as compile_mod
from app.compiler.compile import CompileError, RuleCompiler
from helpers import Night, client, register, run, send
from app.main import COMPILER

T_BIG = "If the amount is 50000 Taka or more, decline it as mule activity and keep checking the rest."
register(T_BIG, {"when": {"fact": "event.amount", "op": "gte", "value": 50000}})


def _refused_text():
    # the parser refuses inline negation, so this text needs the LLM
    n = uuid.uuid4().int % 9000 + 1000
    return f"If the transfer was not sent by RTGS and the amount is more than {n} Taka, hold it for the analysts as " \
           f"mule activity and keep checking the rest.", n


def test_slow_llm_parser_answers_alone_then_llm_takes_over(monkeypatch):
    text, n = _refused_text()

    async def slow_llm(t, deadline):
        await asyncio.sleep(1.0)
        return RuleCompiler._finalize(t, {"when": {"all": [{"fact": "event.rail", "op": "neq", "value": "RTGS"},
                                                           {"fact": "event.amount", "op": "gt", "value": n}]}})

    monkeypatch.setattr(session_mod, "RULE_WAIT_S", 0.4)
    monkeypatch.setattr(COMPILER, "use_llm", True)
    monkeypatch.setattr(COMPILER, "_compile_llm", slow_llm)
    monkeypatch.setattr(COMPILER, "_persist", lambda *a: None)
    monkeypatch.setattr(COMPILER, "llm_paused_until", 0.0)

    async def go():
        night = Night(rules=[("R-BIG", 10, True, T_BIG), ("R-LLM", 20, True, text)])
        async with client() as c:
            await send(c, night.start())
            t0 = time.monotonic()
            st, b = await send(c, night.transfer(1, n + 10))  # NPSB, above n: the LLM rule would hold it
            waited = time.monotonic() - t0
            assert st == 200 and waited < 0.9, waited  # did not wait for the 1 s LLM
            assert b["decision"] == "APPROVE" and b["matched_rules"] == []  # parser rules only
            await asyncio.sleep(1.0)  # the LLM answer arrives
            st, b = await send(c, night.transfer(2, n + 10))
            assert b["decision"] == "HOLD" and b["matched_rules"] == ["R-LLM"], b
            st, b = await send(c, night.transfer(3, 60000))  # parser rule still works
            assert b["decision"] == "DECLINE" and b["matched_rules"] == ["R-BIG", "R-LLM"], b
    run(go())


def test_failing_llm_trips_the_breaker(monkeypatch):
    calls = []

    async def dead_llm(t, deadline):
        calls.append(t)
        await asyncio.sleep(0.01)
        raise RuntimeError("402 Payment Required")

    comp = RuleCompiler(use_llm=True)
    monkeypatch.setattr(comp, "_compile_llm", dead_llm)

    async def go():
        for _ in range(compile_mod.LLM_BREAKER_FAILS):
            try:
                await comp.compile_text(_refused_text()[0], time.monotonic() + 5)
            except Exception:
                pass
        assert len(calls) == compile_mod.LLM_BREAKER_FAILS
        t0 = time.monotonic()
        try:
            await comp.compile_text(_refused_text()[0], time.monotonic() + 5)
            raise AssertionError("should refuse")
        except CompileError as e:
            assert "paused" in str(e)
        assert len(calls) == compile_mod.LLM_BREAKER_FAILS  # no new call while paused
        assert time.monotonic() - t0 < 0.05
        # the parser still answers what it can while the LLM is paused
        r = await comp.compile_text("If the amount is 70000 Taka or more, decline it as mule activity and keep "
                                    "checking the rest.", time.monotonic() + 5)
        assert r["when"] == {"fact": "event.amount", "op": "gte", "value": 70000}
    run(go())
