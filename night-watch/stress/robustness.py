"""Black-box robustness attack on a running service (no knowledge of the code).

    .venv/bin/python stress/robustness.py --url http://127.0.0.1:8000 [--nights 40] [--mutations 2000]

A  load: many copies of Night 0 at once, every night's events in ONE shuffled out-of-order wave (stagger <= 100 ms)
   with random duplicates; every graded field must equal Night 0's expected answer.
B  gaps: drop 1 / 3 consecutive events; the waiting request must be answered ~1.5 s later (well under 8 s), the late
   copy of a given-up seq must get 409 STALE_SEQ, the night must still finish.
C  races: the same seq sent 10x concurrently -> identical answers; same seq + different payload -> 409.
D  mutation fuzz: every Night 0 event type, fields deleted / retyped / nulled / huge / unicode / nested junk;
   oracle: status in {200, 400, 409}, JSON body, well-formed 200 bodies, answer < 8 s, server never errors.
E  raw HTTP: empty, non-JSON, arrays, invalid UTF-8, 5 MB body, NaN, wrong method/path.
F  many sessions: thousands of SESSION_STARTs; health must stay fast.
"""
import argparse
import asyncio
import copy
import json
import random
import statistics
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
NIGHT0 = json.loads((ROOT.parent / "problems" / "Night_Watch_Night_0.json").read_text())
GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after")
TYPES = {"decision": str, "reason_codes": list, "matched_rules": list, "actions": list}

FAIL = []
LAT = []


def fail(group, msg):
    FAIL.append((group, msg))
    print(f"  FAIL [{group}] {msg}")


def night_events():
    """seq -> (event, expected status, expected body) from the first delivery of each seq."""
    out = {}
    for d in NIGHT0["deliveries"]:
        s = d["event"]["seq"]
        if s not in out:
            out[s] = (d["event"], d["status"], d["body"])
    return out


EVENTS = night_events()
N = max(EVENTS)


def with_sid(ev, sid):
    e = copy.deepcopy(ev)
    e["session_id"] = sid
    return e


async def post(c, ev, raw=None, headers=None):
    t0 = time.monotonic()
    try:
        r = await c.post("/decide", content=raw if raw is not None else json.dumps(ev, ensure_ascii=False).encode(),
                         headers=headers or {"Content-Type": "application/json"})
    except Exception as e:
        LAT.append(time.monotonic() - t0)
        return None, {"_transport": repr(e)}, time.monotonic() - t0
    dt = time.monotonic() - t0
    LAT.append(dt)
    try:
        body = r.json()
    except ValueError:
        body = {"_not_json": r.text[:200]}
    return r.status_code, body, dt


def same_graded(exp_status, exp, status, got):
    if status != exp_status:
        return False
    if exp_status != 200:
        return got.get("error") == exp.get("error")
    return all(got.get(k) == exp.get(k) for k in GRADED)


# ---- A ------------------------------------------------------------------------------------------------------
async def one_night_shuffled(c, rng, dup_rate=0.3):
    sid = f"robust-A-{uuid.uuid4().hex[:10]}"
    ev1, st1, b1 = EVENTS[1]
    status, body, _ = await post(c, with_sid(ev1, sid))
    if not same_graded(st1, b1, status, body):
        fail("A", f"{sid} SESSION_START -> {status} {body}")
        return
    middle = [s for s in range(2, N)]
    sends = middle + [s for s in middle if rng.random() < dup_rate]
    rng.shuffle(sends)

    async def send(s, delay):
        await asyncio.sleep(delay)
        ev, est, eb = EVENTS[s]
        st, b, dt = await post(c, with_sid(ev, sid))
        if not same_graded(est, eb, st, b):
            fail("A", f"{sid} seq={s} {ev['type']}: expected {est} {[eb.get(k) for k in GRADED] if est == 200 else eb}"
                      f", got {st} {[b.get(k) for k in GRADED] if st == 200 else b}")
        if dt > 8:
            fail("A", f"{sid} seq={s} took {dt:.1f}s")

    await asyncio.gather(*(send(s, rng.uniform(0, 0.1)) for s in sends))
    evN, stN, bN = EVENTS[N]
    st, b, _ = await post(c, with_sid(evN, sid))
    if not same_graded(stN, bN, st, b):
        fail("A", f"{sid} SESSION_END -> {st} {b}")


async def group_a(c, nights):
    print(f"A: {nights} nights of Night 0 at once, each one shuffled wave with ~30% duplicates")
    rng = random.Random(1)
    t0 = time.monotonic()
    await asyncio.gather(*(one_night_shuffled(c, random.Random(rng.random())) for _ in range(nights)))
    print(f"  done in {time.monotonic() - t0:.1f}s")


# ---- B ------------------------------------------------------------------------------------------------------
async def group_b(c):
    print("B: dropped events / gap timeout / late copies")
    for drop in ([3], [2, 3, 4]):
        sid = f"robust-B-{uuid.uuid4().hex[:10]}"
        await post(c, with_sid(EVENTS[1][0], sid))
        for s in range(2, drop[0]):
            await post(c, with_sid(EVENTS[s][0], sid))
        nxt = drop[-1] + 1
        t0 = time.monotonic()
        st, b, dt = await post(c, with_sid(EVENTS[nxt][0], sid))
        if st != 200 or not (1.3 <= dt <= 3.0):
            fail("B", f"drop {drop}: waiting seq {nxt} answered {st} after {dt:.2f}s (want 200 after ~1.5s)")
        else:
            print(f"  drop {drop}: seq {nxt} answered after {dt:.2f}s")
        for s in drop:  # late copies (the grader sends them >= 4 s later; order of magnitude is what matters here)
            st, b, _ = await post(c, with_sid(EVENTS[s][0], sid))
            if st != 409 or b.get("error") != "STALE_SEQ":
                fail("B", f"late copy of given-up seq {s} -> {st} {b} (want 409 STALE_SEQ)")
            st2, b2, _ = await post(c, with_sid(EVENTS[s][0], sid))
            if (st2, b2) != (st, b):
                fail("B", f"second late copy of seq {s} answered differently: {st2} {b2}")
        for s in range(nxt + 1, N + 1):
            st, b, dt = await post(c, with_sid(EVENTS[s][0], sid))
            if st not in (200,) or dt > 8:
                fail("B", f"after gap, seq {s} -> {st} {b} {dt:.1f}s")
        # duplicate of an answered seq after the gap: identical
        st, b, _ = await post(c, with_sid(EVENTS[nxt][0], sid))
        if st != 200:
            fail("B", f"duplicate of seq {nxt} after the night -> {st} {b}")
    # a seq far ahead with nothing before it: answered after one gap timeout, not 8 s
    sid = f"robust-B-{uuid.uuid4().hex[:10]}"
    await post(c, with_sid(EVENTS[1][0], sid))
    ev = with_sid(EVENTS[N - 1][0], sid)
    st, b, dt = await post(c, ev)
    print(f"  seq {N - 1} with seqs 2..{N - 2} all missing: {st} after {dt:.2f}s")
    if dt > 3.5:
        fail("B", f"far-ahead seq answered after {dt:.2f}s")


# ---- C ------------------------------------------------------------------------------------------------------
async def group_c(c):
    print("C: concurrent duplicates and payload mismatch")
    for s in range(2, N):
        sid = f"robust-C-{uuid.uuid4().hex[:10]}"
        await post(c, with_sid(EVENTS[1][0], sid))
        for k in range(2, s):
            await post(c, with_sid(EVENTS[k][0], sid))
        ev = with_sid(EVENTS[s][0], sid)
        res = await asyncio.gather(*(post(c, ev) for _ in range(10)))
        bodies = {json.dumps(r[1], sort_keys=True) for r in res}
        stats = {r[0] for r in res}
        if len(bodies) != 1 or len(stats) != 1:
            fail("C", f"seq {s} x10 concurrently gave {len(bodies)} different answers: {stats}")
        alt = copy.deepcopy(ev)  # one real difference that keeps the event valid
        if "amount" in alt:
            alt["amount"] += 1
        elif "rules" in alt:
            alt["rules"]["version"] = str(alt["rules"].get("version")) + "-x"
        elif "device_id" in alt:
            alt["device_id"] += "-x"
        else:
            alt["customer"]["home_geo"] = str(alt["customer"].get("home_geo")) + "-x"
        st, b, _ = await post(c, alt)
        if alt != ev and (st != 409 or b.get("error") != "PAYLOAD_MISMATCH"):
            fail("C", f"seq {s} different payload -> {st} {b} (want 409 PAYLOAD_MISMATCH)")
        # duplicate where only received_at differs must NOT be a mismatch
        dup = copy.deepcopy(ev)
        dup["received_at"] = ev.get("received_at", ev["ts"])
        st, b, _ = await post(c, dup)
        if st == 409:
            fail("C", f"seq {s} duplicate differing only in received_at -> 409 {b}")


# ---- D ------------------------------------------------------------------------------------------------------
JUNK = [None, True, False, 0, -1, 1.5, 10**30, -10**30, "", " ", "x" * 10000, "১২৩", "\u0000", "NaN", [], {}, [1, 2],
        {"a": {"b": {"c": [None]}}}, "2026-12-10T25:61:61+06:00", "2026-12-10T10:00:00Z", 1e308, -0.0]


def paths(obj, pre=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield pre + (k,)
            yield from paths(v, pre + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield pre + (i,)
            yield from paths(v, pre + (i,))


def setp(obj, path, val, delete=False):
    for p in path[:-1]:
        obj = obj[p]
    if delete:
        if isinstance(obj, dict):
            obj.pop(path[-1], None)
        else:
            obj.pop(path[-1])
    else:
        obj[path[-1]] = val


def check_200(b):
    for k, t in TYPES.items():
        if not isinstance(b.get(k), t):
            return f"field {k} is {type(b.get(k)).__name__}"
    if b["decision"] in ("APPROVE", "HOLD", "DECLINE"):
        if not isinstance(b.get("balance_after"), (int, float)) or isinstance(b.get("balance_after"), bool):
            return "balance_after not a number"
        if not isinstance(b.get("facts"), dict):
            return "facts not an object"
        if not isinstance(b.get("explanation"), str):
            return "explanation not a string"
    elif b["decision"] != "ACK":
        return f"decision {b['decision']!r}"
    return None


async def group_d(c, n):
    print(f"D: {n} mutated events (one fresh night each), oracle = never 5xx / never hang / always JSON")
    rng = random.Random(7)
    samples = {}
    for s in range(2, N + 1):
        samples.setdefault(EVENTS[s][0]["type"], s)
    sem = asyncio.Semaphore(30)
    counts = {}

    async def one(i):
        async with sem:
            s = rng.choice(list(samples.values()))
            sid = f"robust-D-{i}-{uuid.uuid4().hex[:6]}"
            st, b, _ = await post(c, with_sid(EVENTS[1][0], sid))
            ev = with_sid(EVENTS[s][0], sid)
            ev["seq"] = 2
            ps = [p for p in paths(ev) if p not in (("session_id",), ("seq",))]
            for _ in range(rng.choice((1, 1, 1, 2, 3))):
                p = rng.choice(ps)
                try:
                    if rng.random() < 0.3:
                        setp(ev, p, None, delete=True)
                    else:
                        setp(ev, p, copy.deepcopy(rng.choice(JUNK)))
                except (KeyError, IndexError, TypeError):
                    pass
                ps = [q for q in paths(ev) if q not in (("session_id",), ("seq",))] or ps
            st, b, dt = await post(c, ev)
            counts[st] = counts.get(st, 0) + 1
            if st not in (200, 400, 409):
                fail("D", f"{ev.get('type')} -> {st} {str(b)[:150]} | event {json.dumps(ev)[:300]}")
            elif "_not_json" in b:
                fail("D", f"non-JSON body {b}")
            elif st == 200:
                prob = check_200(b)
                if prob:
                    fail("D", f"malformed 200 ({prob}): {str(b)[:200]} | event {json.dumps(ev)[:300]}")
            elif not isinstance(b.get("error"), str):
                fail("D", f"{st} without error code: {b}")
            if dt > 8:
                fail("D", f"took {dt:.1f}s")
            # the night must still be usable afterwards
            end = with_sid(EVENTS[N][0], sid)
            end["seq"] = 3
            st2, b2, dt2 = await post(c, end)
            if st2 not in (200, 400, 409):
                fail("D", f"night broken after mutation: SESSION_END -> {st2} {b2}")

    await asyncio.gather(*(one(i) for i in range(n)))
    print(f"  statuses: {dict(sorted(counts.items(), key=lambda x: str(x[0])))}")


# ---- E ------------------------------------------------------------------------------------------------------
async def group_e(c):
    print("E: raw HTTP abuse")
    sid = f"robust-E-{uuid.uuid4().hex[:10]}"
    await post(c, with_sid(EVENTS[1][0], sid))
    good = with_sid(EVENTS[2][0], sid)
    cases = [
        ("empty body", b""),
        ("not json", b"hello"),
        ("json array", b"[1,2,3]"),
        ("json string", b'"x"'),
        ("json null", b"null"),
        ("invalid utf-8", b'{"session_id": "\xff\xfe"}'),
        ("NaN amount", json.dumps(good).replace(str(good.get("amount", 0)), "NaN", 1).encode()),
        ("Infinity", b'{"session_id": "' + sid.encode() + b'", "seq": Infinity}'),
        ("trailing garbage", json.dumps(good).encode() + b"}}}"),
        ("deep nesting", b"[" * 100000 + b"]" * 100000),
        ("5 MB memo", json.dumps({**good, "memo": "a" * 5_000_000}).encode()),
        ("BOM", b"\xef\xbb\xbf" + json.dumps(good).encode()),
    ]
    for name, raw in cases:
        st, b, dt = await post(c, None, raw=raw)
        ok = st in (400, 409, 200) and "_not_json" not in b and dt < 8
        print(f"  {name:18} -> {st} {str(b)[:70]} ({dt * 1000:.0f} ms){'' if ok else '   <-- FAIL'}")
        if not ok:
            fail("E", f"{name} -> {st} {b}")
    for method, path in (("GET", "/decide"), ("POST", "/health"), ("GET", "/nope"), ("PUT", "/decide")):
        r = await c.request(method, path)
        print(f"  {method} {path:8} -> {r.status_code}")
        if r.status_code >= 500:
            fail("E", f"{method} {path} -> {r.status_code}")
    st, b, _ = await post(c, good, headers={"Content-Type": "text/plain"})
    print(f"  text/plain content-type on a valid event -> {st} {b.get('decision', b)}")
    r = await c.get("/health")
    if r.status_code != 200:
        fail("E", f"health after abuse -> {r.status_code}")


# ---- F ------------------------------------------------------------------------------------------------------
async def group_f(c, n):
    print(f"F: {n} sessions started")
    sem = asyncio.Semaphore(50)

    async def one(i):
        async with sem:
            await post(c, with_sid(EVENTS[1][0], f"robust-F-{i}-{uuid.uuid4().hex[:6]}"))

    t0 = time.monotonic()
    await asyncio.gather(*(one(i) for i in range(n)))
    t1 = time.monotonic()
    r = await c.get("/health")
    h = time.monotonic() - t1
    print(f"  {n} starts in {t1 - t0:.1f}s; health after: {r.status_code} in {h * 1000:.0f} ms")
    sid = f"robust-F-check-{uuid.uuid4().hex[:6]}"
    ok = True
    for s in range(1, N + 1):
        ev, est, eb = EVENTS[s]
        st, b, _ = await post(c, with_sid(ev, sid))
        ok &= same_graded(est, eb, st, b)
    if not ok:
        fail("F", "Night 0 wrong after many sessions")
    print(f"  Night 0 after that: {'40/40-style OK' if ok else 'WRONG'}")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--nights", type=int, default=40)
    ap.add_argument("--mutations", type=int, default=2000)
    ap.add_argument("--sessions", type=int, default=3000)
    ap.add_argument("--only", default="ABCDEF")
    a = ap.parse_args()
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=50)
    async with httpx.AsyncClient(base_url=a.url, timeout=10.0, limits=limits) as c:
        r = await c.get("/health")
        print("health:", r.status_code, r.text)
        for g, fn in (("A", lambda: group_a(c, a.nights)), ("B", lambda: group_b(c)), ("C", lambda: group_c(c)),
                      ("D", lambda: group_d(c, a.mutations)), ("E", lambda: group_e(c)),
                      ("F", lambda: group_f(c, a.sessions))):
            if g in a.only:
                await fn()
    if LAT:
        q = sorted(LAT)
        print(f"\nlatency over {len(q)} requests: median {statistics.median(q) * 1000:.0f} ms, "
              f"p99 {q[int(len(q) * .99)] * 1000:.0f} ms, max {q[-1] * 1000:.0f} ms (gap waits included)")
    print(f"\n{len(FAIL)} failures")
    for g, m in FAIL[:40]:
        print(f"  [{g}] {m[:300]}")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    asyncio.run(main())
