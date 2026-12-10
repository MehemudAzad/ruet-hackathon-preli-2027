"""Builders for synthetic nights, and an in-process client (no network)."""
import asyncio
import itertools
import uuid

import httpx

from app.compiler.compile import RuleCompiler
from app.main import COMPILER, app

CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 1000,
        "last_active_days": 1, "avg_monthly_out": 30000, "home_geo": "Rajshahi"}
CUST2 = {**CUST, "id": "C-2", "home_geo": "Dhaka"}

_counter = itertools.count()


def register(text: str, rule: dict):
    """Put a verified translation in the compiler cache, so tests never need an LLM."""
    COMPILER.cache[text] = RuleCompiler._finalize(text, rule)


def ts(minute: int, hour: int = 22, day: int = 10) -> str:
    h, m = hour + minute // 60, minute % 60
    d = day + h // 24
    h = h % 24
    return f"2026-12-{d:02d}T{h:02d}:{m:02d}:00+06:00"


class Night:
    def __init__(self, rules=None, balances=None, capacity=5, gap_ms=300, default=None):
        self.sid = "T-" + uuid.uuid4().hex[:10]
        self.seq = 0
        self.rules = rules or []
        self.balances = balances or {"A-1": 100000, "A-2": 50000}
        self.capacity = capacity
        self.gap_ms = gap_ms
        self.default = default or {"decision": "APPROVE", "reason": "NONE"}

    def ruleset(self, rules=None, version="R-1"):
        return {"version": version, "default": self.default, "rules": [
            {"id": rid, "priority": prio, "enabled": en, "text": text}
            for rid, prio, en, text in (rules if rules is not None else self.rules)]}

    def ev(self, typ, minute, seq=None, **fields):
        if seq is None:
            self.seq += 1
            seq = self.seq
        e = {"session_id": self.sid, "seq": seq, "type": typ, "ts": ts(minute), "received_at": ts(minute)}
        e.update(fields)
        return e

    def start(self):
        self.seq = max(self.seq, 1)
        return self.ev("SESSION_START", 0, seq=1, config={
            "night_start": ts(0), "night_end": ts(0, hour=4, day=11),
            "hold_capacity_per_hour": self.capacity, "gap_timeout_ms": self.gap_ms,
            "accounts": [{"account_id": a, "customer_id": "C-" + a[2:], "balance": b}
                         for a, b in self.balances.items()],
            "rules": self.ruleset()})

    def transfer(self, minute, amount, payee="X-9", first_seen=None, acct="A-1", cust=CUST, rail="NPSB",
                 device="D-1", geo="Dhaka", memo=None, **kw):
        e = self.ev("TRANSFER", minute, customer=cust, account_id=acct, amount=amount, rail=rail,
                    device_id=device, geo=geo, memo=memo,
                    counterparty={"account_id": payee, "bank": "B", "name": "N", "first_seen": first_seen}, **kw)
        return e

    def cashout(self, minute, amount, agent="AG-1", acct="A-1", cust=CUST, geo="Dhaka", memo=None):
        return self.ev("MFS_CASHOUT", minute, customer=cust, account_id=acct, amount=amount, agent_id=agent,
                       geo=geo, memo=memo)

    def card(self, minute, amount, card="K-1", acct="A-1", cust=CUST, country="BD", mode="POS"):
        return self.ev("CARD_TXN", minute, customer=cust, account_id=acct, amount=amount, card_id=card,
                       merchant={"id": "M-1", "category": "GROCERY", "country": country}, entry_mode=mode)

    def bill(self, minute, amount, acct="A-1", cust=CUST):
        return self.ev("BILL_PAY", minute, customer=cust, account_id=acct, amount=amount,
                       biller_category="ELECTRICITY")

    def login(self, minute, success, device="D-1", cust=CUST, geo="Dhaka"):
        return self.ev("LOGIN", minute, customer=cust, device_id=device, geo=geo, success=success)

    def salary(self, minute, amount, acct="A-1", cust=CUST):
        return self.ev("SALARY_CREDIT", minute, customer=cust, account_id=acct, amount=amount, source="ACME")

    def verdict(self, minute, ref, verdict):
        return self.ev("ANALYST_VERDICT", minute, ref_seq=ref, verdict=verdict)

    def end(self, minute):
        return self.ev("SESSION_END", minute)


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def send(c, ev):
    r = await c.post("/decide", json=ev)
    return r.status_code, r.json()


def run(coro):
    return asyncio.run(coro)
