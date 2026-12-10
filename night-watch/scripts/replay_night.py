#!/usr/bin/env python3
"""Replay a night file (Night_Watch_Night_0.json format) against a running service and grade every check.

    python3 -I scripts/replay_night.py ../Night_Watch_Night_0.json --url http://127.0.0.1:8000

Deliveries with wave "seq" are sent one at a time. Consecutive deliveries of any other wave form a block that is
sent concurrently, in the block's "order" from the night's "waves" list when given, with a small stagger.
Session ids get a random suffix so the same night can be replayed many times against one server.
Standard library only.
"""
import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after")


def post(url, event, timeout=10.0):
    data = json.dumps(event).encode()
    req = urllib.request.Request(url + "/decide", data=data, headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    except Exception as e:  # timeout / connection
        return None, {"_transport_error": str(e)}, time.monotonic() - t0
    try:
        body = json.loads(body)
    except ValueError:
        body = {"_not_json": body.decode(errors="replace")}
    return status, body, time.monotonic() - t0


def grade(expected_status, expected, status, got):
    """List of (check, ok, expected, got)."""
    checks = [("status", status == expected_status, expected_status, status)]
    if "error" in expected:
        checks.append(("error", got.get("error") == expected["error"], expected["error"], got.get("error")))
        return checks
    for k in GRADED:
        if k in expected and not (k == "balance_after" and expected[k] is None):
            checks.append((k, got.get(k) == expected[k], expected[k], got.get(k)))
    for k, v in (expected.get("facts") or {}).items():
        gv = (got.get("facts") or {}).get(k, None)
        checks.append((f"facts.{k}", gv == v and type(gv) is type(v), v, gv))
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("night")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--stagger-ms", type=float, default=50)
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    night = json.load(open(args.night, encoding="utf-8"))
    suffix = "-" + uuid.uuid4().hex[:8]
    deliveries = night["deliveries"]
    waves = night.get("waves", [])

    # group deliveries
    groups, i = [], 0
    while i < len(deliveries):
        d = deliveries[i]
        if d.get("wave", "seq") == "seq":
            groups.append([d])
            i += 1
            continue
        key = (d.get("wave"), d.get("block"))
        j = i
        while j < len(deliveries) and (deliveries[j].get("wave"), deliveries[j].get("block")) == key:
            j += 1
        block = deliveries[i:j]
        b = d.get("block")
        if isinstance(b, int) and b < len(waves) and waves[b].get("order"):
            order = waves[b]["order"]
            block.sort(key=lambda x: order.index(x["event"]["seq"]) if x["event"]["seq"] in order else 1e9)
        groups.append(block)
        i = j

    results = []  # (delivery, status, body, secs)
    lock = threading.Lock()

    def send(d):
        ev = dict(d["event"])
        ev["session_id"] = str(ev.get("session_id")) + suffix
        status, body, secs = post(args.url, ev)
        with lock:
            results.append((d, status, body, secs))

    for g in groups:
        if len(g) == 1:
            send(g[0])
            continue
        threads = []
        for d in g:
            th = threading.Thread(target=send, args=(d,))
            th.start()
            threads.append(th)
            time.sleep(args.stagger_ms / 1000.0)
        for th in threads:
            th.join()

    total = passed = 0
    for d, status, body, secs in sorted(results, key=lambda r: deliveries.index(r[0])):
        checks = grade(d["status"], d["body"], status, body)
        ok_all = all(c[1] for c in checks)
        total += len(checks)
        passed += sum(c[1] for c in checks)
        ev = d["event"]
        mark = "PASS" if ok_all else "FAIL"
        print(f"[{mark}] seq={ev.get('seq')} {ev.get('type')} wave={d.get('wave')} -> {status} "
              f"{body.get('decision', body.get('error'))} ({secs*1000:.0f} ms)")
        for name, ok, exp, got in checks:
            if not ok or args.verbose:
                print(f"     {'ok ' if ok else 'BAD'} {name}: expected {json.dumps(exp, ensure_ascii=False)} "
                      f"got {json.dumps(got, ensure_ascii=False)}")
    print(f"\n{passed}/{total} checks passed")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
