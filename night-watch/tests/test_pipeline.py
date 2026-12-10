"""End-to-end behaviour through the HTTP API: validation, sequencing, ledger, pipeline."""
import asyncio
import json

from helpers import CUST, Night, client, register, run, send

T_BIG = ("If the amount is 50000 Taka or more, decline it as mule activity, freeze the account, "
         "and don't check any further rules.")
T_HOLD = "If the amount is 20000 Taka or more, hold it for the analysts as an account takeover, and keep checking the rest."
T_FRAUD_PAYEE = ("If the bank's analysts have confirmed the payee as a fraudster, decline it as mule activity "
                 "and keep checking the rest.")
T_SMALL_DECLINE = "If the amount is 100 Taka or less, decline it as card testing and keep checking the rest."
T_UNDEF = "If the customer's risk score is 1 or more, decline it as account takeover and don't check any further rules."

register(T_BIG, {"when": {"fact": "event.amount", "op": "gte", "value": 50000},
                 "decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True, "stop": True})
register(T_HOLD, {"when": {"fact": "event.amount", "op": "gte", "value": 20000},
                  "decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False, "stop": False})
register(T_FRAUD_PAYEE, {"when": {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
                         "decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False, "stop": False})
register(T_SMALL_DECLINE, {"when": {"fact": "event.amount", "op": "lte", "value": 100},
                           "decision": "DECLINE", "reason": "CARD_TESTING", "freeze": False, "stop": False})
register(T_UNDEF, {"when": {"fact": "undefined:risk score", "op": "gte", "value": 1},
                   "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": False, "stop": True})

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


# ---------------------------------------------------------------- validation
def test_validation_errors():
    async def go():
        n = Night()
        async with client() as c:
            r = await c.post("/decide", content=b"{not json")
            assert (r.status_code, r.json()) == (400, {"error": "MALFORMED_JSON"})
            r = await c.post("/decide", content=b"[1,2]")
            assert (r.status_code, r.json()) == (400, {"error": "MALFORMED_JSON"})
            assert await send(c, n.login(1, False)) == (400, {"error": "UNKNOWN_SESSION"})
            assert await send(c, n.start()) == (200, ACK)
            bad = n.transfer(2, 100); del bad["amount"]
            assert await send(c, bad) == (400, {"error": "MISSING_FIELD"})
            bad = n.transfer(2, 100, seq=2); bad["rail"] = None
            assert await send(c, bad) == (400, {"error": "MISSING_FIELD"})
            for amount in (0, -5, 10.5, True, "100"):
                assert await send(c, n.transfer(2, amount, seq=2)) == (400, {"error": "INVALID_FIELD"}), amount
            assert await send(c, n.transfer(2, 100, seq=2, rail="SWIFT")) == (400, {"error": "INVALID_FIELD"})
            bad = n.transfer(2, 100, seq=2); bad["ts"] = "2026-12-10 22:02:00"
            assert await send(c, bad) == (400, {"error": "INVALID_FIELD"})
            bad = n.transfer(2, 100, seq=2); del bad["counterparty"]["first_seen"]
            assert await send(c, bad) == (400, {"error": "MISSING_FIELD"})
            bad = n.transfer(2, 100, seq=2); bad["type"] = "TELEPORT"
            assert await send(c, bad) == (400, {"error": "UNKNOWN_TYPE"})
            assert await send(c, n.transfer(2, 100, seq=2, acct="A-404")) == (400, {"error": "UNKNOWN_ACCOUNT"})
            assert await send(c, n.transfer(2, 100, seq=2, rail="INTERNAL", payee="X-1")) == (400, {"error": "UNKNOWN_ACCOUNT"})
            # an invalid event does not take its seq's turn: a valid seq 2 is still accepted
            st, body = await send(c, n.transfer(2, 100, seq=2, memo=None))
            assert st == 200 and body["decision"] == "APPROVE" and body["balance_after"] == 99900
    run(go())


# ---------------------------------------------------------------- idempotency
def test_duplicates_and_payload_mismatch():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_HOLD)])
        async with client() as c:
            await send(c, n.start())
            t = n.transfer(5, 25000)
            first = await send(c, t)
            assert first[1]["decision"] == "HOLD"
            # rules change: a duplicate must still get the first answer
            await send(c, n.ev("RULES_UPDATE", 6, rules=n.ruleset([], "R-2")))
            dup = dict(t, received_at="2026-12-10T22:09:59+06:00")
            assert await send(c, dup) == first
            assert await send(c, dict(t, amount=25001)) == (409, {"error": "PAYLOAD_MISMATCH"})
            assert await send(c, n.start()) == (200, ACK)  # duplicate SESSION_START
    run(go())


# ---------------------------------------------------------------- ordering
def test_out_of_order_wave_is_processed_in_seq_order():
    async def go():
        n = Night(balances={"A-1": 1000, "A-2": 0})
        async with client() as c:
            await send(c, n.start())
            credit = n.salary(1, 5000)   # seq 2
            spend = n.transfer(2, 4000)  # seq 3: only affordable after the salary
            r3 = asyncio.create_task(send(c, spend))
            await asyncio.sleep(0.05)
            r2 = await send(c, credit)
            r3 = await r3
            assert r2[1]["balance_after"] == 6000
            assert r3[1]["decision"] == "APPROVE" and r3[1]["balance_after"] == 2000
    run(go())


def test_lost_event_gap_timeout_and_stale_late_copy():
    async def go():
        n = Night(gap_ms=200, balances={"A-1": 1000, "A-2": 0})
        async with client() as c:
            await send(c, n.start())
            lost = n.salary(1, 5000)     # seq 2: never delivered in time
            spend = n.transfer(2, 4000)  # seq 3
            t0 = asyncio.get_running_loop().time()
            st, body = await send(c, spend)
            waited = asyncio.get_running_loop().time() - t0
            assert 0.18 <= waited < 1.0
            assert body["decision"] == "DECLINE" and body["reason_codes"] == ["INSUFFICIENT_FUNDS"]
            assert await send(c, lost) == (409, {"error": "STALE_SEQ"})
            assert await send(c, n.end(10)) == (200, ACK)
    run(go())


def test_two_lost_events_given_up_together():
    async def go():
        n = Night(gap_ms=200)
        async with client() as c:
            await send(c, n.start())
            n.login(1, False); n.login(2, False)  # seq 2, 3 lost
            t0 = asyncio.get_running_loop().time()
            st, _ = await send(c, n.login(3, True))  # seq 4
            assert st == 200 and asyncio.get_running_loop().time() - t0 < 0.5
    run(go())


# ---------------------------------------------------------------- ledger + pipeline
def test_freeze_then_frozen_and_money_in_still_credited():
    async def go():
        n = Night(rules=[("R-BIG", 10, True, T_BIG), ("R-H", 20, True, T_HOLD)])
        async with client() as c:
            await send(c, n.start())
            st, b = await send(c, n.transfer(1, 60000))
            assert b["decision"] == "DECLINE" and b["matched_rules"] == ["R-BIG"]  # stop: R-H not evaluated
            assert b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
            assert b["reason_codes"] == ["MULE_ACTIVITY"] and b["balance_after"] == 100000
            st, b = await send(c, n.transfer(2, 10))
            assert (b["decision"], b["reason_codes"], b["matched_rules"], b["actions"]) == \
                ("DECLINE", ["ACCOUNT_FROZEN"], [], [])
            st, b = await send(c, n.salary(3, 500))
            assert b["decision"] == "APPROVE" and b["balance_after"] == 100500
    run(go())


def test_insufficient_funds_checked_before_rules():
    async def go():
        n = Night(rules=[("R-BIG", 10, True, T_BIG)], balances={"A-1": 1000, "A-2": 0})
        async with client() as c:
            await send(c, n.start())
            st, b = await send(c, n.transfer(1, 60000))
            assert (b["decision"], b["reason_codes"], b["actions"]) == ("DECLINE", ["INSUFFICIENT_FUNDS"], [])
    run(go())


def test_hold_capacity_per_dhaka_hour():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_HOLD)], capacity=1, balances={"A-1": 200000, "A-2": 0})
        async with client() as c:
            await send(c, n.start())
            _, b1 = await send(c, n.transfer(10, 30000))  # 22:10 HOLD
            _, b2 = await send(c, n.transfer(20, 30000))  # 22:20 capacity used
            _, b3 = await send(c, n.transfer(70, 30000))  # 23:10 new hour
            assert b1["decision"] == "HOLD" and b1["balance_after"] == 170000
            assert b2["decision"] == "APPROVE" and b2["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
            assert b2["matched_rules"] == ["R-H"] and b2["balance_after"] == 140000
            assert b3["decision"] == "HOLD"
    run(go())


def test_analyst_verdicts_and_confirmed_fraud():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_HOLD), ("R-FP", 20, True, T_FRAUD_PAYEE)],
                  balances={"A-1": 100000, "A-2": 0})
        async with client() as c:
            await send(c, n.start())
            hold1 = n.transfer(1, 30000, payee="X-BAD")              # seq 2
            _, b = await send(c, hold1)
            assert b["decision"] == "HOLD" and b["balance_after"] == 70000
            assert b["facts"] == {"counterparty.confirmed_fraud": False}
            await send(c, n.verdict(2, 2, "FRAUD"))                  # released
            _, b = await send(c, n.transfer(3, 10, payee="X-BAD"))   # payee now confirmed fraud
            assert b["decision"] == "DECLINE" and b["matched_rules"] == ["R-FP"]
            assert b["balance_after"] == 100000 and b["facts"]["counterparty.confirmed_fraud"] is True
            # LEGIT on an INTERNAL hold credits the receiver; a repeated verdict does nothing more
            internal = n.transfer(4, 25000, payee="A-2", rail="INTERNAL")
            _, b = await send(c, internal)
            assert b["decision"] == "HOLD" and b["balance_after"] == 75000
            await send(c, n.verdict(5, internal["seq"], "LEGIT"))
            await send(c, n.verdict(6, internal["seq"], "FRAUD"))
            _, b = await send(c, n.salary(7, 1, acct="A-2", cust={**CUST, "id": "C-2"}))
            assert b["balance_after"] == 25001
            _, b = await send(c, n.salary(8, 1))
            assert b["balance_after"] == 75001
    run(go())


def test_approved_internal_transfer_credits_receiver():
    async def go():
        n = Night()
        async with client() as c:
            await send(c, n.start())
            _, b = await send(c, n.transfer(1, 1000, payee="A-2", rail="INTERNAL"))
            assert b["balance_after"] == 99000
            _, b = await send(c, n.salary(2, 1, acct="A-2", cust={**CUST, "id": "C-2"}))
            assert b["balance_after"] == 51001
    run(go())


def test_rules_update_replaces_ruleset_and_undefined_fact_is_missing():
    async def go():
        n = Night(rules=[("R-S", 10, True, T_SMALL_DECLINE)])
        async with client() as c:
            await send(c, n.start())
            _, b = await send(c, n.transfer(1, 50))
            assert b["decision"] == "DECLINE"
            await send(c, n.ev("RULES_UPDATE", 2, rules=n.ruleset([("R-U", 5, True, T_UNDEF),
                                                                   ("R-S", 10, False, T_SMALL_DECLINE)], "R-2")))
            _, b = await send(c, n.transfer(3, 50))
            assert (b["decision"], b["matched_rules"], b["facts"]) == ("APPROVE", [], {})
    run(go())


def test_rush_never_overspends():
    async def go():
        n = Night(balances={"A-1": 10000, "A-2": 0})
        async with client() as c:
            await send(c, n.start())
            evs = [n.transfer(1 + i // 10, 1000) for i in range(30)]
            results = await asyncio.gather(*(send(c, e) for e in reversed(evs)))
            approved = sum(1 for _, b in results if b["decision"] == "APPROVE")
            assert approved == 10
            by_seq = {e["seq"]: b for e, (_, b) in zip(reversed(evs), results)}
            assert [by_seq[s]["decision"] for s in sorted(by_seq)][:10] == ["APPROVE"] * 10
    run(go())


def test_parallel_nights_are_isolated():
    async def go():
        a, b = Night(), Night()
        async with client() as c:
            await asyncio.gather(send(c, a.start()), send(c, b.start()))
            ra, rb = await asyncio.gather(send(c, a.transfer(1, 70000)), send(c, b.transfer(1, 20000)))
            assert ra[1]["balance_after"] == 30000 and rb[1]["balance_after"] == 80000
    run(go())


def test_rule_that_fails_to_compile_is_used_once_it_compiles_late():
    from app.main import COMPILER

    text = "If the amount is 777 Taka or more, decline it as mule activity and keep checking the rest."
    calls = {"n": 0}
    real = COMPILER.compile_text

    async def flaky(t, deadline):
        if t == text:
            calls["n"] += 1
            if calls["n"] <= 2:  # the prefetch and the first compile both fail, like an API outage
                raise RuntimeError("provider down")
            register(text, {"when": {"fact": "event.amount", "op": "gte", "value": 777},
                            "decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False, "stop": False})
        return await real(t, deadline)

    async def go():
        COMPILER.compile_text = flaky
        try:
            n = Night(rules=[("R-L", 10, True, text)])
            async with client() as c:
                await send(c, n.start())
                _, b = await send(c, n.transfer(1, 1000))
                assert b["decision"] == "APPROVE"          # during the outage: fallback never matches
                await asyncio.sleep(1.3)                    # first background retry after 1 s
                _, b = await send(c, n.transfer(2, 1000))
                assert b["decision"] == "DECLINE" and b["matched_rules"] == ["R-L"]
        finally:
            COMPILER.compile_text = real
    run(go())
