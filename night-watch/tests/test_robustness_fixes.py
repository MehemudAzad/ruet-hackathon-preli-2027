"""Regression tests for the 10 Dec cross-check fixes (spec audit of steps 1-10)."""
import asyncio
import time

from helpers import CUST, Night, client, register, run, send

T_CUST_AMT = "If the customer's amounts in the hour before add up to 1000 Taka or more, hold it for the analysts " \
             "as an account takeover and keep checking the rest."
T_HOME = "If the payment was made in the customer's home city, decline it as card testing and keep checking the rest."
register(T_CUST_AMT, {"when": {"fact": "f.cust_amt_60m", "op": "gte", "value": 1000}})
register(T_HOME, {"when": {"fact": "txn.geo_is_home", "op": "eq", "value": True}})


def test_interleaved_gaps_expire_together_not_one_after_another():
    """§6.2/§12: 4 separate gaps in one wave -> every waiting event answered ~1 gap timeout after the wave
    (it used to be 1, 2, 3, 4 gap timeouts: 7 gaps reached 10.5 s at the real 1500 ms)."""
    async def go():
        n = Night(gap_ms=300)
        async with client() as c:
            await send(c, n.start())
            evs = [n.login(i, True) for i in range(1, 9)]  # seq 2..9
            sent = [e for e in evs if e["seq"] % 2 == 1]  # 3,5,7,9 arrive; 2,4,6,8 are lost
            t0 = time.monotonic()

            async def timed(e):
                st, b = await send(c, e)
                return st, time.monotonic() - t0

            res = await asyncio.gather(*(timed(e) for e in sent))
            assert all(st == 200 for st, _ in res)
            assert max(dt for _, dt in res) < 0.6, res
            for e in evs:
                if e["seq"] % 2 == 0:  # late copies of every lost seq
                    assert await send(c, e) == (409, {"error": "STALE_SEQ"})
    run(go())


def test_huge_seq_is_cheap_and_later_seqs_are_stale():
    async def go():
        n = Night(gap_ms=100)
        async with client() as c:
            await send(c, n.start())
            far = n.login(1, True)
            far["seq"] = 10**12
            t0 = time.monotonic()
            st, _ = await send(c, far)
            assert st == 200 and time.monotonic() - t0 < 1.0
            late = n.login(2, True)
            late["seq"] = 2
            assert await send(c, late) == (409, {"error": "STALE_SEQ"})
    run(go())


def test_unlisted_fields_are_ignored_by_features():
    """§7.2 "Fields that are not listed ... may appear on any event. Ignore them." f.cust_amt_60m sums amounts over
    transfers AND logins: a decoy amount on a LOGIN must not count."""
    async def go():
        n = Night(rules=[("R-AMT", 10, True, T_CUST_AMT)])
        async with client() as c:
            await send(c, n.start())
            lg = n.login(1, True)
            lg["amount"] = 5000  # not a LOGIN field
            assert (await send(c, lg))[0] == 200
            st, b = await send(c, n.transfer(2, 100))
            assert b["decision"] == "APPROVE" and b["facts"]["f.cust_amt_60m"] == 0, b
    run(go())


def test_unlisted_geo_on_card_payment_is_ignored():
    async def go():
        n = Night(rules=[("R-HOME", 10, True, T_HOME)])
        async with client() as c:
            await send(c, n.start())
            card = n.card(1, 500)
            card["geo"] = CUST["home_geo"]  # CARD_TXN has no geo
            st, b = await send(c, card)
            assert b["decision"] == "APPROVE" and b["facts"]["txn.geo_is_home"] is None, b
    run(go())


def test_duplicate_is_same_payload_except_received_at():
    """Organizer clarification (10 Dec 20:31): same session_id, seq and payload, except received_at may differ."""
    async def go():
        n = Night()
        async with client() as c:
            await send(c, n.start())
            tr = n.transfer(1, 100)
            first = await send(c, tr)
            assert first[0] == 200
            assert await send(c, {**tr, "received_at": ts_later(tr)}) == first
            assert await send(c, {**tr, "memo": "different"}) == (409, {"error": "PAYLOAD_MISMATCH"})
            assert await send(c, {**tr, "amount": 101}) == (409, {"error": "PAYLOAD_MISMATCH"})
    run(go())


def ts_later(ev):
    return ev["ts"][:-8] + "59+06:00"


def test_trailing_slash_and_double_slash_paths():
    async def go():
        n = Night()
        async with client() as c:
            r = await c.post("http://test//decide", json=n.start())  # absolute: httpx reads "//x" as a host
            assert r.status_code == 200 and r.json()["decision"] == "ACK"
            r = await c.post("/decide/", json=n.login(1, True))
            assert r.status_code == 200
            assert (await c.get("http://test//health")).status_code == 200
            r = await c.post("/decide", content=b"[" * 50000 + b"]" * 50000)
            assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}
    run(go())
