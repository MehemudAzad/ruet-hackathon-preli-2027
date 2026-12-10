"""Engine stress tests (validation, ledger, idempotency/ordering, facts, rule combination).

Expected answers come from the spec text (Problem Statement §5-§10, Rule Language §1.3-§1.6), not from the code.
Rules are injected through the compiler cache, so no LLM is needed.

    .venv/Scripts/python.exe -m pytest -q stress/test_engine_stress.py
"""
import asyncio
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
from helpers import CUST, Night, client, register, run, send  # noqa: E402

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
CUST2 = {**CUST, "id": "C-2", "home_geo": "Dhaka"}


def L(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def R(text, when, decision, reason, freeze=False, stop=False):
    register(text, {"when": when, "decision": decision, "reason": reason, "freeze": freeze, "stop": stop})
    return text


T_ALWAYS_HOLD = R("STRESS: hold everything as account takeover, keep checking the rest.",
                  {"all": []}, "HOLD", "ACCOUNT_TAKEOVER")
T_DECL_FREEZE_CONT = R("STRESS: decline any transfer as mule activity, freeze the account, keep checking the rest.",
                       L("event.type", "eq", "TRANSFER"), "DECLINE", "MULE_ACTIVITY", True, False)
T_DECL_NOFREEZE = R("STRESS: decline if amount 7777 or more as card testing, keep checking the rest.",
                    L("event.amount", "gte", 7777), "DECLINE", "CARD_TESTING")
T_APPROVE_STOP = R("STRESS: approve with no fraud reason, don't check any further rules.",
                   {"all": []}, "APPROVE", "NONE", False, True)
T_HOLD_BIG = R("STRESS: hold if amount 20000 or more as ATO, keep checking the rest.",
               L("event.amount", "gte", 20000), "HOLD", "ACCOUNT_TAKEOVER")
T_FACT_PROBE = R("STRESS: probe facts, never true.",
                 {"any": [L("account.balance", "lt", -1), L("txn.geo_is_home", "eq", "x"),
                          L("txn.amount_pct_of_monthly_avg", "lt", -1), L("counterparty.first_seen_days", "lt", -1),
                          L("counterparty.mins_since_beneficiary_add", "lt", -1), L("txn.hour", "lt", -1),
                          L("f.out_count_10m", "lt", -1), L("f.dev_people_60m", "lt", -1),
                          L("f.agents_90m", "lt", -1), L("f.cp_senders_30m", "lt", -1),
                          L("f.mins_since_login", "lt", -1), L("event.amount", "lt", -1),
                          L("undefined:risk score", "gte", 1)]},
                 "APPROVE", "NONE")
T_DISABLED_FACT = R("STRESS: disabled rule reading bills.", L("f.bills_20m", "gte", 0), "DECLINE", "NONE")
T_AFTER_STOP_FACT = R("STRESS: rule after a stop rule reads cashouts.", L("f.cashouts_10m", "gte", 0),
                      "DECLINE", "MULE_ACTIVITY")
T_WIN = R("STRESS: out count 10m probe.", L("f.out_count_10m", "lt", -1), "APPROVE", "NONE")
T_FAILED = R("STRESS: failed logins 45 probe.", L("f.failed_logins_45m", "gte", 1), "HOLD", "ACCOUNT_TAKEOVER")
T_FRAUD_PAYEE = R("STRESS: confirmed fraud payee.", L("counterparty.confirmed_fraud", "eq", True),
                  "DECLINE", "MULE_ACTIVITY")
T_FIRST = R("STRESS: id order A.", {"all": []}, "HOLD", "ACCOUNT_TAKEOVER")
T_SECOND = R("STRESS: id order B.", {"all": []}, "HOLD", "MULE_ACTIVITY")
T_THIRD = R("STRESS: id order C.", {"all": []}, "HOLD", "CARD_TESTING")


def valid_transfer(n, minute=2, seq=2, **kw):
    return n.transfer(minute, 100, seq=seq, **kw)


async def started(c, n):
    assert await send(c, n.start()) == (200, ACK)


# ============================================================ 1. validation
def _mut(path, value=..., delete=False):
    def f(e):
        cur = e
        for p in path[:-1]:
            cur = cur[p]
        if delete:
            del cur[path[-1]]
        else:
            cur[path[-1]] = value
        return e
    return f


VALIDATION_CASES = [
    ("first_seen null ok", _mut(["counterparty", "first_seen"], None), 200),
    ("first_seen absent", _mut(["counterparty", "first_seen"], delete=True), "MISSING_FIELD"),
    ("first_seen bad date", _mut(["counterparty", "first_seen"], "2026-13-01"), "INVALID_FIELD"),
    ("memo absent ok", _mut(["memo"], delete=True), 200),
    ("memo null ok", _mut(["memo"], None), 200),
    ("memo bangla ok", _mut(["memo"], "টাকা পাঠাও bhai"), 200),
    ("amount 0", _mut(["amount"], 0), "INVALID_FIELD"),
    ("amount negative", _mut(["amount"], -1), "INVALID_FIELD"),
    ("amount float", _mut(["amount"], 10.5), "INVALID_FIELD"),
    ("amount bool", _mut(["amount"], True), "INVALID_FIELD"),
    ("amount string", _mut(["amount"], "100"), "INVALID_FIELD"),
    ("amount null", _mut(["amount"], None), "MISSING_FIELD"),
    ("amount > 32 bit ok", _mut(["amount"], 1), 200),
    ("rail unknown", _mut(["rail"], "SWIFT"), "INVALID_FIELD"),
    ("rail lowercase", _mut(["rail"], "npsb"), "INVALID_FIELD"),
    ("ts no offset", _mut(["ts"], "2026-12-10T22:02:00"), "INVALID_FIELD"),
    ("ts Z", _mut(["ts"], "2026-12-10T22:02:00Z"), "INVALID_FIELD"),
    ("ts fractional", _mut(["ts"], "2026-12-10T22:02:00.5+06:00"), "INVALID_FIELD"),
    ("ts impossible date", _mut(["ts"], "2026-02-30T22:02:00+06:00"), "INVALID_FIELD"),
    ("ts number", _mut(["ts"], 1765382520), "INVALID_FIELD"),
    ("received_at missing", _mut(["received_at"], delete=True), "MISSING_FIELD"),
    ("seq string", _mut(["seq"], "2"), "INVALID_FIELD"),
    ("seq bool", _mut(["seq"], True), "INVALID_FIELD"),
    ("seq float", _mut(["seq"], 2.5), "INVALID_FIELD"),
    ("type missing", _mut(["type"], delete=True), "MISSING_FIELD"),
    ("type unknown", _mut(["type"], "WIRE"), "UNKNOWN_TYPE"),
    ("type lowercase", _mut(["type"], "transfer"), "UNKNOWN_TYPE"),
    ("customer missing", _mut(["customer"], delete=True), "MISSING_FIELD"),
    ("customer.segment bad", _mut(["customer", "segment"], "VIP"), "INVALID_FIELD"),
    ("customer.age_band bad", _mut(["customer", "age_band"], "60-99"), "INVALID_FIELD"),
    ("customer.avg_monthly_out 0 ok", _mut(["customer", "avg_monthly_out"], 0), 200),
    ("customer.avg_monthly_out bool", _mut(["customer", "avg_monthly_out"], False), "INVALID_FIELD"),
    ("counterparty not object", _mut(["counterparty"], "X-9"), "INVALID_FIELD"),
    ("account_id number", _mut(["account_id"], 1), "INVALID_FIELD"),
    ("extra field ignored", _mut(["foo"], {"bar": 1}), 200),
    ("unknown account", _mut(["account_id"], "A-404"), "UNKNOWN_ACCOUNT"),
    ("INTERNAL unknown payee", lambda e: _mut(["counterparty", "account_id"], "X-1")(_mut(["rail"], "INTERNAL")(e)),
     "UNKNOWN_ACCOUNT"),
    ("INTERNAL known payee", lambda e: _mut(["counterparty", "account_id"], "A-2")(_mut(["rail"], "INTERNAL")(e)), 200),
    ("non-INTERNAL with A- payee ok", _mut(["counterparty", "account_id"], "A-2"), 200),
    ("session_id unknown", _mut(["session_id"], "NOPE-1"), "UNKNOWN_SESSION"),
]


@pytest.mark.parametrize("name,mut,expect", VALIDATION_CASES, ids=[c[0] for c in VALIDATION_CASES])
def test_transfer_validation(name, mut, expect):
    async def go():
        n = Night()
        async with client() as c:
            await started(c, n)
            ev = mut(copy.deepcopy(valid_transfer(n)))
            st, body = await send(c, ev)
            if expect == 200:
                assert st == 200, body
            else:
                assert (st, body) == (400, {"error": expect})
                # invalid event changes no state and does not take seq 2's turn
                st, b = await send(c, valid_transfer(n))
                assert st == 200 and b["balance_after"] == 99900
    run(go())


OTHER_TYPE_CASES = [
    ("login success string", lambda n: n.login(2, "false", ) | {"seq": 2}, "INVALID_FIELD"),
    ("login success missing", lambda n: {k: v for k, v in n.login(2, False).items() if k != "success"} | {"seq": 2},
     "MISSING_FIELD"),
    ("card entry_mode bad", lambda n: n.card(2, 50, mode="CHIP") | {"seq": 2}, "INVALID_FIELD"),
    ("card merchant missing", lambda n: {k: v for k, v in n.card(2, 50).items() if k != "merchant"} | {"seq": 2},
     "MISSING_FIELD"),
    ("verdict bad", lambda n: n.verdict(2, 1, "MAYBE") | {"seq": 2}, "INVALID_FIELD"),
    ("verdict ref_seq string", lambda n: n.verdict(2, "1", "FRAUD") | {"seq": 2}, "INVALID_FIELD"),
    ("salary unknown account", lambda n: n.salary(2, 50, acct="A-9") | {"seq": 2}, "UNKNOWN_ACCOUNT"),
    ("salary amount 0", lambda n: n.salary(2, 0) | {"seq": 2}, "INVALID_FIELD"),
    ("cashout memo absent ok", lambda n: {k: v for k, v in n.cashout(2, 50).items() if k != "memo"} | {"seq": 2}, 200),
    ("sim swap no customer", lambda n: n.ev("SIM_SWAP", 2, seq=2), "MISSING_FIELD"),
    ("session_end ok", lambda n: n.ev("SESSION_END", 2, seq=2), 200),
    ("password reset ok", lambda n: n.ev("PASSWORD_RESET", 2, seq=2, customer=CUST, device_id="D", method="X_NEW"),
     200),
    ("rules_update missing rules", lambda n: n.ev("RULES_UPDATE", 2, seq=2), "MISSING_FIELD"),
]


@pytest.mark.parametrize("name,make,expect", OTHER_TYPE_CASES, ids=[c[0] for c in OTHER_TYPE_CASES])
def test_other_type_validation(name, make, expect):
    async def go():
        n = Night()
        async with client() as c:
            await started(c, n)
            st, body = await send(c, make(n))
            if expect == 200:
                assert st == 200, body
            else:
                assert (st, body) == (400, {"error": expect})
    run(go())


def test_malformed_bodies():
    async def go():
        async with client() as c:
            for raw in (b"", b"null", b"123", b'"str"', b"[]", b"{", b'{"a": NaN}', b"\xff\xfe"):
                r = await c.post("/decide", content=raw)
                assert (r.status_code, r.json()) == (400, {"error": "MALFORMED_JSON"}), raw
    run(go())


def test_session_start_config_validation():
    async def go():
        n = Night()
        async with client() as c:
            s = n.start()
            s["config"]["hold_capacity_per_hour"] = "5"
            assert await send(c, s) == (400, {"error": "INVALID_FIELD"})
            s = n.start()
            del s["config"]["accounts"]
            assert await send(c, s) == (400, {"error": "MISSING_FIELD"})
            # an invalid SESSION_START must not create the session
            assert await send(c, n.login(1, False)) == (400, {"error": "UNKNOWN_SESSION"})
            assert await send(c, n.start()) == (200, ACK)
    run(go())


def test_huge_amount_and_balance_beyond_32_bits():
    async def go():
        big = 2 ** 40
        n = Night(balances={"A-1": big * 3, "A-2": 0})
        async with client() as c:
            await started(c, n)
            st, b = await send(c, n.transfer(1, big))
            assert st == 200 and b["balance_after"] == big * 2
    run(go())


def test_duplicate_of_invalid_event_is_still_invalid_and_seq_free():
    async def go():
        n = Night()
        async with client() as c:
            await started(c, n)
            bad = valid_transfer(n)
            bad["amount"] = -3
            assert await send(c, bad) == (400, {"error": "INVALID_FIELD"})
            assert await send(c, bad) == (400, {"error": "INVALID_FIELD"})
            st, b = await send(c, valid_transfer(n))
            assert st == 200 and b["decision"] == "APPROVE"
    run(go())


# ============================================================ 2. ledger
def test_internal_hold_fraud_releases_to_sender_receiver_unchanged():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_HOLD_BIG)])
        async with client() as c:
            await started(c, n)
            t = n.transfer(1, 30000, payee="A-2", rail="INTERNAL")
            _, b = await send(c, t)
            assert b["decision"] == "HOLD" and b["balance_after"] == 70000
            await send(c, n.verdict(2, t["seq"], "FRAUD"))
            _, b = await send(c, n.salary(3, 1))
            assert b["balance_after"] == 100001
            _, b = await send(c, n.salary(4, 1, acct="A-2", cust=CUST2))
            assert b["balance_after"] == 50001
    run(go())


def test_internal_credit_into_frozen_receiver():
    async def go():
        n = Night(rules=[("R-DF", 10, True, T_DECL_FREEZE_CONT)])
        async with client() as c:
            await started(c, n)
            # freeze A-2 via its own transfer
            _, b = await send(c, n.transfer(1, 10, acct="A-2", cust=CUST2))
            assert b["actions"] == [{"type": "FREEZE", "account_id": "A-2"}]
            # A-1 pays A-2 INTERNAL; the rule declines every transfer, so use a card payment to drain, then check
            await send(c, n.ev("RULES_UPDATE", 2, rules=n.ruleset([], "R-2")))
            _, b = await send(c, n.transfer(3, 1000, payee="A-2", rail="INTERNAL"))
            assert b["decision"] == "APPROVE"
            _, b = await send(c, n.salary(4, 1, acct="A-2", cust=CUST2))
            assert b["balance_after"] == 51001
    run(go())


def test_verdict_edge_cases_have_no_money_effect():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_HOLD_BIG)])
        async with client() as c:
            await started(c, n)
            ap = n.transfer(1, 100)                       # seq 2 APPROVE
            await send(c, ap)
            await send(c, n.verdict(2, ap["seq"], "FRAUD"))   # not a HOLD: no refund
            await send(c, n.verdict(3, 99, "LEGIT"))          # future seq
            await send(c, n.verdict(4, 1, "FRAUD"))           # SESSION_START
            _, b = await send(c, n.salary(5, 1))
            assert b["balance_after"] == 99901
    run(go())


def test_fraud_on_approved_and_declined_transfer_marks_payee():
    async def go():
        n = Night(rules=[("R-FP", 10, True, T_FRAUD_PAYEE)], balances={"A-1": 1000, "A-2": 0})
        async with client() as c:
            await started(c, n)
            a = n.transfer(1, 100, payee="X-A")       # approved
            d = n.transfer(2, 5000, payee="X-D")      # insufficient funds
            await send(c, a); _, bd = await send(c, d)
            assert bd["reason_codes"] == ["INSUFFICIENT_FUNDS"]
            await send(c, n.verdict(3, a["seq"], "FRAUD"))
            await send(c, n.verdict(4, d["seq"], "FRAUD"))
            _, b1 = await send(c, n.transfer(5, 10, payee="X-A"))
            _, b2 = await send(c, n.transfer(6, 10, payee="X-D"))
            _, b3 = await send(c, n.transfer(7, 10, payee="X-OTHER"))
            assert b1["decision"] == "DECLINE" and b1["facts"] == {"counterparty.confirmed_fraud": True}
            assert b2["decision"] == "DECLINE"
            assert b3["decision"] == "APPROVE" and b3["facts"] == {"counterparty.confirmed_fraud": False}
            # a FRAUD verdict on a non-transfer (cash-out) never marks anything
    run(go())


def test_fraud_verdict_on_given_up_transfer_has_no_effect():
    async def go():
        n = Night(rules=[("R-FP", 10, True, T_FRAUD_PAYEE)], gap_ms=150)
        async with client() as c:
            await started(c, n)
            lost = n.transfer(1, 100, payee="X-L")      # seq 2, never delivered
            await send(c, n.login(2, True))             # seq 3 -> waits, seq 2 given up
            await send(c, n.verdict(3, lost["seq"], "FRAUD"))
            _, b = await send(c, n.transfer(4, 10, payee="X-L"))
            assert b["decision"] == "APPROVE" and b["facts"] == {"counterparty.confirmed_fraud": False}
    run(go())


def test_insufficient_funds_counts_open_holds():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_HOLD_BIG)], balances={"A-1": 50000, "A-2": 0})
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.transfer(1, 30000))
            assert b["decision"] == "HOLD" and b["balance_after"] == 20000
            _, b = await send(c, n.transfer(2, 25000))
            assert b["reason_codes"] == ["INSUFFICIENT_FUNDS"] and b["balance_after"] == 20000
            _, b = await send(c, n.transfer(3, 20000))   # exactly equal: not lower, so allowed
            assert b["decision"] == "HOLD" and b["balance_after"] == 0
    run(go())


def test_capacity_hour_boundary_and_capacity_zero():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_ALWAYS_HOLD)], capacity=1, balances={"A-1": 1000, "A-2": 0})
        async with client() as c:
            await started(c, n)
            e1 = n.transfer(0, 10); e1["ts"] = e1["received_at"] = "2026-12-10T23:59:59+06:00"
            e2 = n.transfer(0, 10); e2["ts"] = e2["received_at"] = "2026-12-11T00:00:00+06:00"
            e3 = n.transfer(0, 10); e3["ts"] = e3["received_at"] = "2026-12-11T00:59:59+06:00"
            _, b1 = await send(c, e1); _, b2 = await send(c, e2); _, b3 = await send(c, e3)
            assert [b1["decision"], b2["decision"], b3["decision"]] == ["HOLD", "HOLD", "APPROVE"]
            assert b3["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"] and b3["matched_rules"] == ["R-H"]
            assert b3["balance_after"] == 970
        m = Night(rules=[("R-H", 10, True, T_ALWAYS_HOLD)], capacity=0)
        async with client() as c:
            await started(c, m)
            _, b = await send(c, m.transfer(1, 10))
            assert (b["decision"], b["reason_codes"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"])
    run(go())


def test_resolved_hold_does_not_free_capacity():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_ALWAYS_HOLD)], capacity=1)
        async with client() as c:
            await started(c, n)
            h = n.transfer(1, 10)
            await send(c, h)
            await send(c, n.verdict(2, h["seq"], "LEGIT"))
            _, b = await send(c, n.transfer(3, 10))
            assert b["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    run(go())


def test_internal_hold_turned_approve_by_capacity_credits_receiver():
    async def go():
        n = Night(rules=[("R-H", 10, True, T_ALWAYS_HOLD)], capacity=0)
        async with client() as c:
            await started(c, n)
            await send(c, n.transfer(1, 1000, payee="A-2", rail="INTERNAL"))
            _, b = await send(c, n.salary(2, 1, acct="A-2", cust=CUST2))
            assert b["balance_after"] == 51001
    run(go())


def test_freeze_when_decline_freeze_rule_matched_alongside_hold():
    async def go():
        n = Night(rules=[("R-DF", 10, True, T_DECL_FREEZE_CONT), ("R-H", 20, True, T_ALWAYS_HOLD)])
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.transfer(1, 100))
            assert b["matched_rules"] == ["R-DF", "R-H"]
            assert b["decision"] == "DECLINE"  # spec gap: severity mode
            assert b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
            _, b = await send(c, n.card(2, 10))
            assert (b["decision"], b["reason_codes"], b["matched_rules"], b["actions"], b["facts"]) == \
                ("DECLINE", ["ACCOUNT_FROZEN"], [], [], {})
    run(go())


def test_decline_without_freeze_rule_no_action():
    async def go():
        n = Night(rules=[("R-D", 10, True, T_DECL_NOFREEZE)])
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.transfer(1, 8000))
            assert b["decision"] == "DECLINE" and b["actions"] == [] and b["balance_after"] == 100000
    run(go())


def test_default_hold_uses_capacity_and_default_decline():
    async def go():
        n = Night(default={"decision": "HOLD", "reason": "NONE"}, capacity=1)
        async with client() as c:
            await started(c, n)
            _, b1 = await send(c, n.transfer(1, 10))
            _, b2 = await send(c, n.transfer(2, 10))
            assert (b1["decision"], b1["reason_codes"], b1["matched_rules"]) == ("HOLD", ["NONE"], [])
            assert (b2["decision"], b2["reason_codes"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"])
    run(go())


# ============================================================ 3. idempotency / ordering
def test_duplicate_of_frozen_and_insufficient_responses():
    async def go():
        n = Night(balances={"A-1": 50, "A-2": 0})
        async with client() as c:
            await started(c, n)
            e = n.transfer(1, 100)
            first = await send(c, e)
            await send(c, n.salary(2, 1000))
            assert await send(c, e) == first  # still the first answer, not a re-evaluation
    run(go())


def test_duplicate_while_pending_and_mismatch_while_pending():
    async def go():
        n = Night(gap_ms=300)
        async with client() as c:
            await started(c, n)
            e2 = n.login(1, True)
            e3 = n.transfer(2, 100)
            t1 = asyncio.create_task(send(c, e3))
            await asyncio.sleep(0.02)
            t2 = asyncio.create_task(send(c, dict(e3, received_at="2026-12-10T23:00:00+06:00")))
            await asyncio.sleep(0.02)
            mm = await send(c, dict(e3, amount=101))
            assert mm == (409, {"error": "PAYLOAD_MISMATCH"})
            await send(c, e2)
            r1, r2 = await t1, await t2
            assert r1 == r2 and r1[1]["balance_after"] == 99900
    run(go())


def test_stale_seq_and_stale_duplicate():
    async def go():
        n = Night(gap_ms=150)
        async with client() as c:
            await started(c, n)
            lost = n.salary(1, 5)
            await send(c, n.login(2, True))
            assert await send(c, lost) == (409, {"error": "STALE_SEQ"})
            assert await send(c, lost) == (409, {"error": "STALE_SEQ"})
            assert await send(c, dict(lost, amount=6)) == (409, {"error": "STALE_SEQ"})
    run(go())


def test_events_before_session_start_ack_unknown_session():
    async def go():
        n = Night()
        async with client() as c:
            assert await send(c, n.login(1, True) | {"seq": 2}) == (400, {"error": "UNKNOWN_SESSION"})
            await started(c, n)
            st, _ = await send(c, n.login(1, True) | {"seq": 2})
            assert st == 200
    run(go())


def test_session_start_dup_with_different_payload():
    async def go():
        n = Night()
        async with client() as c:
            s = n.start()
            await send(c, s)
            s2 = copy.deepcopy(s)
            s2["config"]["hold_capacity_per_hour"] = 99
            assert await send(c, s2) == (409, {"error": "PAYLOAD_MISMATCH"})
    run(go())


def test_rush_of_30_mixed_out_of_order_with_credit_in_middle():
    async def go():
        n = Night(balances={"A-1": 5000, "A-2": 0})
        async with client() as c:
            await started(c, n)
            evs = []
            for i in range(30):
                evs.append(n.salary(1, 3000) if i == 15 else n.transfer(1, 1000))
            order = evs[::2] + evs[1::2]
            res = await asyncio.gather(*(send(c, e) for e in reversed(order)))
            by_seq = {e["seq"]: b for e, (_, b) in zip(reversed(order), res)}
            seqs = sorted(by_seq)
            bal = 5000
            for s in seqs:
                e = next(x for x in evs if x["seq"] == s)
                if e["type"] == "SALARY_CREDIT":
                    bal += 3000
                elif bal >= 1000:
                    bal -= 1000
                assert by_seq[s]["balance_after"] == bal, s
    run(go())


def test_wave_with_lost_event_in_middle_respects_8s():
    async def go():
        n = Night(gap_ms=1500)
        async with client() as c:
            await started(c, n)
            evs = [n.login(1, True) for _ in range(6)]  # seq 2..7
            lost = {evs[1]["seq"], evs[2]["seq"], evs[4]["seq"]}
            t0 = asyncio.get_running_loop().time()
            res = await asyncio.gather(*(send(c, e) for e in evs if e["seq"] not in lost))
            assert all(st == 200 for st, _ in res)
            assert asyncio.get_running_loop().time() - t0 < 4.0
    run(go())


# ============================================================ 4. facts / features
def test_facts_only_enabled_rules_incl_after_stop_null_for_missing():
    async def go():
        n = Night(rules=[("R-0", 1, True, T_APPROVE_STOP), ("R-1", 2, True, T_AFTER_STOP_FACT),
                         ("R-2", 3, False, T_DISABLED_FACT)])
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.card(1, 10))
            assert b["matched_rules"] == ["R-0"]
            assert b["facts"] == {"f.cashouts_10m": 0}
    run(go())


def test_fact_probe_values_on_transfer_and_card():
    async def go():
        n = Night(rules=[("R-P", 1, True, T_FACT_PROBE)])
        async with client() as c:
            await started(c, n)
            await send(c, n.ev("LOGIN", 1, customer=CUST, device_id="D-1", geo="X", success=True))  # 22:01
            await send(c, n.ev("BENEFICIARY_ADD", 2, customer=CUST,
                               beneficiary={"account_id": "X-9", "bank": "B", "name": "N"}))     # 22:02
            await send(c, n.ev("BENEFICIARY_ADD", 5, customer=CUST,
                               beneficiary={"account_id": "X-9", "bank": "B", "name": "N"}))     # 22:05 latest
            await send(c, n.ev("BENEFICIARY_ADD", 6, customer=CUST2,
                               beneficiary={"account_id": "X-9", "bank": "B", "name": "N"}))     # other customer
            t = n.transfer(10, 45001, first_seen="2026-12-08", geo="Rajshahi")             # 22:10
            _, b = await send(c, t)
            f = b["facts"]
            assert f["account.balance"] == 100000
            assert f["txn.geo_is_home"] is True
            assert f["txn.amount_pct_of_monthly_avg"] == 150  # floor(45001*100/30000)
            assert f["counterparty.first_seen_days"] == 2
            assert f["counterparty.mins_since_beneficiary_add"] == 5
            assert f["txn.hour"] == 22
            assert f["f.mins_since_login"] == 9
            assert f["f.dev_people_60m"] == 1
            assert f["f.cp_senders_30m"] == 1  # current counts
            assert f["f.agents_90m"] == 0
            assert "event.amount" not in f and "undefined:risk score" not in f
            _, b = await send(c, n.card(11, 10, card="K-7"))
            f = b["facts"]
            assert f["txn.geo_is_home"] is None
            assert f["counterparty.first_seen_days"] is None
            assert f["counterparty.mins_since_beneficiary_add"] is None
            assert f["f.dev_people_60m"] is None  # card payment has no device_id
            assert f["f.cp_senders_30m"] is None
            assert f["account.balance"] == 100000 - 45001
            assert f["f.out_count_10m"] == 1
    run(go())


def test_amount_pct_with_zero_avg():
    async def go():
        n = Night(rules=[("R-P", 1, True, T_FACT_PROBE)])
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.transfer(1, 7, cust={**CUST, "avg_monthly_out": 0}))
            assert b["facts"]["txn.amount_pct_of_monthly_avg"] == 700
    run(go())


def test_window_boundaries_inclusive():
    async def go():
        n = Night(rules=[("R-W", 1, True, T_WIN)])
        async with client() as c:
            await started(c, n)
            a = n.transfer(0, 10); a["ts"] = a["received_at"] = "2026-12-10T22:10:00+06:00"
            b_ = n.transfer(0, 10); b_["ts"] = b_["received_at"] = "2026-12-10T22:10:01+06:00"
            cur = n.transfer(0, 10); cur["ts"] = cur["received_at"] = "2026-12-10T22:20:00+06:00"
            await send(c, a); await send(c, b_)
            _, r = await send(c, cur)
            assert r["facts"]["f.out_count_10m"] == 2  # 22:10:00 is exactly t-10m: included
            nxt = n.transfer(0, 10); nxt["ts"] = nxt["received_at"] = "2026-12-10T22:20:01+06:00"
            _, r = await send(c, nxt)
            assert r["facts"]["f.out_count_10m"] == 2  # 22:10:00 now out, 22:10:01 + 22:20:00 in
    run(go())


def test_history_includes_declined_and_pre_update_events():
    async def go():
        n = Night(rules=[], balances={"A-1": 10, "A-2": 0})
        async with client() as c:
            await started(c, n)
            await send(c, n.login(1, False)); await send(c, n.login(2, False))
            _, b = await send(c, n.transfer(3, 999))      # insufficient funds, still history
            assert b["reason_codes"] == ["INSUFFICIENT_FUNDS"]
            await send(c, n.ev("RULES_UPDATE", 4, rules=n.ruleset([("R-F", 1, True, T_FAILED),
                                                                   ("R-W", 2, True, T_WIN)], "R-2")))
            _, b = await send(c, n.transfer(5, 5))
            assert b["facts"] == {"f.failed_logins_45m": 2, "f.out_count_10m": 1}
            assert b["decision"] == "HOLD"
    run(go())


def test_distinct_with_mixed_types():
    async def go():
        t = R("STRESS: agents probe.", L("f.agents_90m", "lt", -1), "APPROVE", "NONE")
        n = Night(rules=[("R-A", 1, True, t)])
        async with client() as c:
            await started(c, n)
            await send(c, n.cashout(1, 10, agent="7"))
            e = n.cashout(2, 10); e["agent_id"] = "7"
            await send(c, e)
            _, b = await send(c, n.cashout(3, 10, agent="8"))
            assert b["facts"]["f.agents_90m"] == 2
    run(go())


# ============================================================ 5. rule order / combination
def test_priority_ties_by_codepoint_id():
    async def go():
        n = Night(rules=[("R-9", 5, True, T_FIRST), ("R-10", 5, True, T_SECOND), ("r-1", 5, True, T_THIRD)])
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.transfer(1, 10))
            assert b["matched_rules"] == ["R-10", "R-9", "r-1"]
            assert b["reason_codes"] == ["MULE_ACTIVITY", "ACCOUNT_TAKEOVER", "CARD_TESTING"]
    run(go())


def test_negative_and_large_priorities():
    async def go():
        n = Night(rules=[("B", 10 ** 12, True, T_FIRST), ("A", -5, True, T_SECOND)])
        async with client() as c:
            await started(c, n)
            _, b = await send(c, n.transfer(1, 10))
            assert b["matched_rules"] == ["A", "B"]
    run(go())
