#!/usr/bin/env python3
"""Build a hidden-style night (new wording, more features) and its expected answers.

Expected answers come from an ORACLE server: the same engine, but started with RULE_SEED_PATH pointing to the
correct translations of this night's texts. Replaying the night against the normal server then shows how many
checks are lost purely by translation.

    .venv/Scripts/python.exe stress/make_hidden_night.py --oracle http://127.0.0.1:8767 --out stress/hidden_night.json
    (write the oracle seed first with --seed-only)
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "stress")]
from hard_corpus import HARD  # noqa: E402

H = {tag: (text, r) for tag, text, r in HARD}

R1 = [("R-ATO-1", 10, "cmp-at-least"), ("R-CT-1", 20, "feat-small-card-implied-100"),
      ("R-MULE-1", 30, "feat-senders60-inc"), ("R-SE-1", 40, "list-bangla-banglish"),
      ("R-DR-1", 50, "builtin-mix")]
R2 = [("R-ATO-1", 10, "feat-key-customer-30"), ("R-CT-1", 20, "feat-card-5"),
      ("R-MULE-1", 30, "builtin-confirmed-fraud"), ("R-SE-1", 40, "enum-60plus-not-numeric"),
      ("R-SUM-1", 50, "feat-sum30-inc")]


def ruleset(version, spec):
    return {"version": version, "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": i, "priority": p, "enabled": True, "text": H[tag][0]} for i, p, tag in spec]}


def cust(cid, seg="SALARIED", band="26-35", avg=30000, home="Rajshahi", last=1):
    return {"id": cid, "segment": seg, "age_band": band, "account_age_days": 900, "last_active_days": last,
            "avg_monthly_out": avg, "home_geo": home}


C1, C2, C3 = cust("C-1"), cust("C-2", "ELDERLY", "60+", 20000, "Khulna"), cust("C-3", "STUDENT", "18-25", 5000)


def ts(h, m, s=0):
    day = 10 if h >= 12 else 11
    return f"2026-12-{day}T{h:02d}:{m:02d}:{s:02d}+06:00"


def build_events():
    ev = []

    def add(typ, at, **kw):
        e = {"session_id": "S-HID", "seq": len(ev) + 1, "type": typ, "ts": at, "received_at": at, **kw}
        ev.append(e)

    accounts = [{"account_id": "A-1", "customer_id": "C-1", "balance": 200000},
                {"account_id": "A-2", "customer_id": "C-2", "balance": 150000},
                {"account_id": "A-3", "customer_id": "C-3", "balance": 40000}]
    add("SESSION_START", ts(22, 0), config={"night_start": ts(22, 0), "night_end": ts(4, 0),
                                            "hold_capacity_per_hour": 3, "gap_timeout_ms": 1500,
                                            "accounts": accounts, "rules": ruleset("R-1", R1)})
    tr = lambda c, acct, amt, at, payee, first=None, memo=None, rail="NPSB", dev="D-1", geo="Dhaka": add(
        "TRANSFER", at, customer=c, account_id=acct, amount=amt, rail=rail, device_id=dev, geo=geo,
        counterparty={"account_id": payee, "bank": "Other Bank", "name": "X", "first_seen": first}, memo=memo)
    card = lambda c, acct, amt, at, card="K-3": add(
        "CARD_TXN", at, customer=c, account_id=acct, amount=amt, card_id=card,
        merchant={"id": "M-1", "category": "GIFT_CARDS", "country": "US"}, entry_mode="ONLINE")
    login = lambda c, at, ok, dev="D-9": add("LOGIN", at, customer=c, device_id=dev, geo="Dhaka", success=ok)

    login(C1, ts(22, 5), False)
    login(C1, ts(22, 10), False)
    add("SIM_SWAP", ts(22, 12), customer=C1)
    tr(C1, "A-1", 9000, ts(22, 20), "X-50")                      # ATO-1: 2 failed in 45m + swap 8m ago
    for i, m in enumerate((21, 22, 23)):
        card(C3, "A-3", 50, ts(22, m))                           # small card payments
    card(C3, "A-3", 7000, ts(22, 25))                            # card testing
    tr(C2, "A-2", 3000, ts(22, 30), "X-77", memo="tk pathao jaldi")  # SE-1 via Banglish
    tr(C1, "A-1", 2000, ts(22, 31), "X-77", first="2026-12-01")
    tr(C3, "A-3", 1000, ts(22, 32), "X-77", first="2026-11-01")
    tr(C2, "A-2", 1500, ts(22, 33), "X-77", first="2026-12-09")  # MULE-1: 4 senders to X-77 incl. this
    add("BENEFICIARY_ADD", ts(22, 40), customer=C2,
        beneficiary={"account_id": "X-88", "bank": "B", "name": "N"})
    tr(C2, "A-2", 60000, ts(22, 45), "X-88", first="2026-12-10")  # builtin-mix: 5 min since add, 0 days, 300 %
    add("ANALYST_VERDICT", ts(22, 50), ref_seq=13, verdict="FRAUD")  # X-77 becomes confirmed fraud
    add("RULES_UPDATE", ts(23, 0), rules=ruleset("R-2", R2))
    login(C1, ts(23, 1), False)
    tr(C1, "A-1", 5000, ts(23, 5), "X-51")                       # ATO-1 v2: failed_logins_30m (1+... )
    card(C3, "A-3", 20, ts(23, 6))
    card(C3, "A-3", 30, ts(23, 7))
    card(C3, "A-3", 40, ts(23, 9))                               # card_cnt_5m = 2
    tr(C3, "A-3", 500, ts(23, 10), "X-77", first="2026-11-01")   # confirmed fraud payee
    add("MFS_CASHOUT", ts(23, 12), customer=C2, account_id="A-2", amount=4000, agent_id="G-1", geo="Khulna",
        memo=None)                                               # 60+ and MFS
    tr(C1, "A-1", 30000, ts(23, 15), "X-52", first="2026-01-01")
    tr(C1, "A-1", 15000, ts(23, 20), "X-53", first="2026-01-01")  # out_sum_30m_inc >= 40000
    add("SESSION_END", ts(23, 30))
    return ev


def post(url, e):
    req = urllib.request.Request(url + "/decide", data=json.dumps(e).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed-only", action="store_true")
    ap.add_argument("--oracle")
    ap.add_argument("--out", default=str(ROOT / "stress" / "hidden_night.json"))
    a = ap.parse_args()
    if a.seed_only:
        seed = {H[tag][0]: H[tag][1] for _, _, tag in R1 + R2}
        (ROOT / "stress" / "oracle_seed.json").write_text(json.dumps(seed, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")
        print("wrote stress/oracle_seed.json")
        return
    deliveries = []
    for e in build_events():
        st, body = post(a.oracle, e)
        deliveries.append({"wave": "seq", "event": e, "status": st, "body": body})
        print(e["seq"], e["type"], st, body.get("decision"), body.get("matched_rules"), body.get("facts"))
    Path(a.out).write_text(json.dumps({"night": "HIDDEN-SIM", "waves": [], "deliveries": deliveries},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
