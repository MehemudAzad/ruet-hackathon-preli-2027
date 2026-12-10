"""A slow LLM never makes the night wait past RULE_WAIT_S: after that the money event is decided with the
rule-based parser's rules alone, and once the LLM answer arrives, later events use it."""
import asyncio
import time
import uuid

import app.session as session_mod
from app.compiler.compile import RuleCompiler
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

