"""One simulated night: sequencing, ledger, decision pipeline (Problem Statement §6, §10)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field

from .compiler.compile import CompileError, RuleCompiler
from .facts import MONEY_IN, MONEY_OUT, FactContext, is_reported
from .features import Rec
from .rules import combine, evaluate, leaf_facts
from .util import MISSING, hour_bucket, parse_ts

log = logging.getLogger("nightwatch.session")

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}

# Time budgets (seconds). The grader's per-request limit is 8 s.
COMPILE_BUDGET_S = float(os.environ.get("COMPILE_BUDGET_S", "7.0"))  # from the ruleset event's arrival
# A money event waits for its ruleset's compile at most this long (from its own arrival), then uses what is ready:
# every rule the parser compiled, and for a rule still waiting on a slow LLM its previous translation or "never
# matches" (= the parser alone). The LLM answer, when it comes, is used from the next event on. 4 s covers ~90% of
# LLM answers and leaves 4 s of the grader's 8 s for network time.
RULE_WAIT_S = float(os.environ.get("RULE_WAIT_S", "4.0"))
LATE_RETRIES = int(os.environ.get("LATE_RETRIES", "8"))  # background retries for a rule that missed its deadline


# Problem Statement §7.2/§7.3: the envelope plus the fields each type lists. "Fields that are not listed in this
# document may appear on any event. Ignore them." -> unlisted fields are dropped before anything reads the event
# (a decoy "amount" on a LOGIN must not reach f.cust_amt_60m, a "geo" on a CARD_TXN must not reach txn.geo_is_home).
ENVELOPE = ("session_id", "seq", "type", "ts", "received_at")
LISTED = {
    "ANALYST_VERDICT": ("ref_seq", "verdict"),
    "BENEFICIARY_ADD": ("customer", "beneficiary"),
    "BILL_PAY": ("customer", "account_id", "amount", "biller_category"),
    "CARD_TXN": ("customer", "account_id", "amount", "card_id", "merchant", "entry_mode"),
    "DEVICE_CHANGE": ("customer", "old_device_id", "new_device_id"),
    "LOGIN": ("customer", "device_id", "geo", "success"),
    "MFS_CASHOUT": ("customer", "account_id", "amount", "agent_id", "geo", "memo"),
    "PASSWORD_RESET": ("customer", "device_id", "method"),
    "REMITTANCE_IN": ("customer", "account_id", "amount", "source_country"),
    "RULES_UPDATE": ("rules",),
    "SALARY_CREDIT": ("customer", "account_id", "amount", "source"),
    "SESSION_END": (),
    "SESSION_START": ("config",),
    "SIM_SWAP": ("customer",),
    "TRANSFER": ("customer", "account_id", "amount", "rail", "device_id", "geo", "counterparty", "memo"),
}


def listed_only(ev: dict) -> dict:
    keep = LISTED.get(ev.get("type"))
    if keep is None:
        return ev
    return {k: v for k, v in ev.items() if k in ENVELOPE or k in keep}


def fingerprint(ev: dict) -> str:
    # Organizer clarification (Discord, 10 Dec 20:31): "A duplicate has the same session_id, seq, and payload, except
    # that received_at may differ." -> every field but received_at is compared.
    return json.dumps({k: v for k, v in ev.items() if k != "received_at"}, sort_keys=True, ensure_ascii=False)


def _never() -> dict:
    return {"any": []}


# --------------------------------------------------------------------------------------------------------
class Ruleset:
    """A ruleset compiled in the background. ACK is answered at once; money events wait for the compile."""

    def __init__(self, raw: dict, compiler: RuleCompiler, prev: "Ruleset | None", arrival: float):
        self.version = raw.get("version")
        self.default = raw.get("default") or {"decision": "APPROVE", "reason": "NONE"}
        self.meta = [r for r in raw.get("rules", []) if isinstance(r, dict)]
        self.prev = prev
        self.done: dict[str, dict] = {}
        self.failed: list[str] = []
        self.deadline = arrival + COMPILE_BUDGET_S
        self._ordered: list[dict] | None = None
        self._ordered_all: list[dict] = []
        self.fact_names: list[str] = []
        self.task = asyncio.ensure_future(self._compile_all(compiler))

    async def _compile_one(self, compiler: RuleCompiler, meta: dict):
        rid = meta.get("id")
        try:
            rule = await compiler.compile_text(meta.get("text", ""), self.deadline)
        except Exception as e:  # CompileError, network, anything: fall back, never 422
            log.warning("rule %s failed to compile in time: %r", rid, e)
            self.failed.append(rid)
            rule = self._fallback(rid)
            asyncio.ensure_future(self._late_compile(compiler, meta))
        self.done[rid] = rule

    async def _late_compile(self, compiler: RuleCompiler, meta: dict):
        """Keep retrying a rule that missed its deadline (e.g. an API outage); use it as soon as it compiles."""
        rid = meta.get("id")
        for attempt in range(LATE_RETRIES):
            await asyncio.sleep(min(2 ** attempt, 10))
            try:
                rule = await compiler.compile_text(meta.get("text", ""), time.monotonic() + 20)
            except Exception as e:
                log.warning("late compile of rule %s, attempt %d failed: %r", rid, attempt + 1, e)
                continue
            self.done[rid] = rule
            if rid in self.failed:
                self.failed.remove(rid)
            if self._ordered is not None:
                self._build()
            log.info("rule %s compiled late; in force from now on", rid)
            return

    def _fallback(self, rid) -> dict:
        # 🔴 HUMAN DECISION: on a compile failure we keep this rule id's previous translation if the last
        # ruleset had one (most updates restate rules), otherwise the rule never matches. We never answer 422,
        # since 422 is never the expected answer.
        if self.prev is not None:
            for r in self.prev._ordered_all:
                if r["id"] == rid:
                    return {k: r[k] for k in ("when", "decision", "reason", "freeze", "stop")}
        return {"when": _never(), "decision": "APPROVE", "reason": "NONE", "freeze": False, "stop": False}

    async def _compile_all(self, compiler: RuleCompiler):
        # disabled rules are skipped completely, so they are never sent to the compiler
        await asyncio.gather(*(self._compile_one(compiler, m) for m in self.meta if m.get("enabled") is True))
        self._build()

    def _build(self):
        all_rules = []
        for m in self.meta:
            rid = m.get("id")
            c = self.done.get(rid) or self._fallback(rid)
            all_rules.append({"id": rid, "priority": m.get("priority", 0), "enabled": m.get("enabled", True), **c})
        self._ordered_all = all_rules
        enabled = [r for r in all_rules if r["enabled"] is True]
        enabled.sort(key=lambda r: (r["priority"], r["id"]))
        names: list[str] = []
        for r in enabled:
            leaf_facts(r["when"], names)
        self.fact_names = [n for n in names if is_reported(n)]
        self._ordered = enabled

    async def rules(self, timeout: float) -> list[dict]:
        if self._ordered is None:
            try:
                await asyncio.wait_for(asyncio.shield(self.task), max(0.01, timeout))
            except asyncio.TimeoutError:
                log.error("ruleset %s not compiled in time; using what is ready", self.version)
                self._build()
        return self._ordered


# --------------------------------------------------------------------------------------------------------
@dataclass
class Pending:
    ev: dict
    fp: str
    fut: asyncio.Future
    arrival: float


class Session:
    def __init__(self, sid: str, start_ev: dict, compiler: RuleCompiler):
        cfg = start_ev["config"]
        self.sid = sid
        self.compiler = compiler
        self.accounts = {a["account_id"]: {"customer_id": a["customer_id"], "avail": a["balance"]}
                         for a in cfg["accounts"]}
        self.capacity = cfg["hold_capacity_per_hour"]
        self.gap_s = cfg["gap_timeout_ms"] / 1000.0
        self.frozen: set[str] = set()
        self.holds: dict[int, dict] = {}
        self.hold_used: dict[str, int] = defaultdict(int)
        self.fraud_payees: set = set()
        self.history: list[Rec] = []
        self.events: dict[int, dict] = {}
        self.responses: dict[int, tuple[int, dict, str]] = {}
        self.skipped: list[tuple[int, int]] = []  # given-up seq ranges [lo, hi) at or above next_seq
        self.pending: dict[int, Pending] = {}
        self.next_seq = 1
        self.ruleset: Ruleset | None = None
        self.draining = False
        self.gap_handle: asyncio.TimerHandle | None = None
        self.last_activity = time.monotonic()

    # ---- sequencing -----------------------------------------------------------------------------------
    async def submit(self, ev: dict, arrival: float) -> tuple[int, dict]:
        self.last_activity = time.monotonic()
        seq = ev["seq"]
        fp = fingerprint(ev)
        if seq in self.responses:
            status, body, first_fp = self.responses[seq]
            return (status, body) if first_fp == fp else (409, {"error": "PAYLOAD_MISMATCH"})
        if seq in self.pending:
            p = self.pending[seq]
            if p.fp != fp:
                return 409, {"error": "PAYLOAD_MISMATCH"}
            return await asyncio.shield(p.fut)
        if seq < self.next_seq or self._skip_range(seq):  # its slot was given up
            return 409, {"error": "STALE_SEQ"}
        p = Pending(ev, fp, asyncio.get_running_loop().create_future(), arrival)
        self.pending[seq] = p
        self._prefetch(ev, arrival)
        self._kick()
        self._arm_gap()
        return await asyncio.shield(p.fut)

    def _prefetch(self, ev: dict, arrival: float):
        """Start compiling a ruleset as soon as it arrives, even if it is waiting behind a gap."""
        rs = ev.get("rules") if ev["type"] == "RULES_UPDATE" else (
            ev.get("config", {}).get("rules") if ev["type"] == "SESSION_START" else None)
        if not isinstance(rs, dict):
            return
        for r in rs.get("rules", []):
            if isinstance(r, dict) and r.get("enabled") is True and isinstance(r.get("text"), str):
                t = asyncio.ensure_future(self.compiler.compile_text(r["text"], arrival + COMPILE_BUDGET_S))
                t.add_done_callback(lambda f: f.cancelled() or f.exception())

    def _kick(self):
        if not self.draining:
            asyncio.ensure_future(self._drain())

    async def _drain(self):
        if self.draining:
            return
        self.draining = True
        try:
            while True:
                r = self._skip_range(self.next_seq)
                if r is not None:  # given up (possibly while an earlier event was still being processed)
                    self.next_seq = r[1]
                    continue
                if self.next_seq not in self.pending:
                    break
                p = self.pending[self.next_seq]
                seq = self.next_seq
                try:
                    status, body = await self._process(p.ev, p.arrival)
                except Exception:
                    log.exception("processing failed: session %s seq %s", self.sid, seq)
                    status, body = 500, {"error": "INTERNAL"}
                self.responses[seq] = (status, body, p.fp)
                del self.pending[seq]
                self.next_seq += 1
                if not p.fut.done():
                    p.fut.set_result((status, body))
        finally:
            self.draining = False
            self.skipped = [(lo, hi) for lo, hi in self.skipped if hi > self.next_seq]
        self._arm_gap()

    # 🟡 JUDGEMENT (gap timeout, §6.2): a missing seq is given up gap_timeout after the FIRST event above it arrived,
    # independently of how busy the night is. So every gap of a wave expires ~1.5 s after the wave, even while an
    # earlier event still waits for its rules, and a request never queues behind gaps one after another (which
    # pushed waves with several drops past 8 s). Late copies of a dropped event come >= 4 s later: STALE_SEQ.
    def _skip_range(self, seq: int) -> tuple[int, int] | None:
        for lo, hi in self.skipped:
            if lo <= seq < hi:
                return lo, hi
        return None

    def _first_gap(self) -> tuple[int, int, float] | None:
        """(lowest missing seq, the pending seq right above it, when it expires), or None if nothing is missing."""
        if not self.pending:
            return None
        top = max(self.pending)
        s = self.next_seq
        while s < top:
            if s in self.pending:
                s += 1
                continue
            r = self._skip_range(s)
            if r is not None:
                s = r[1]
                continue
            above = [q for q in self.pending if q > s]
            return s, min(above), min(self.pending[q].arrival for q in above) + self.gap_s
        return None

    def _arm_gap(self):
        self._cancel_gap()
        g = self._first_gap()
        if g is not None:
            delay = max(0.0, g[2] - time.monotonic())
            self.gap_handle = asyncio.get_running_loop().call_later(delay, self._on_gap)

    def _cancel_gap(self):
        if self.gap_handle is not None:
            self.gap_handle.cancel()
            self.gap_handle = None

    def _on_gap(self):
        self.gap_handle = None
        now = time.monotonic() + 0.001
        while (g := self._first_gap()) is not None and g[2] <= now:
            lo, hi, _ = g
            self.skipped.append((lo, hi))
            log.info("session %s: gave up seq %s..%s", self.sid, lo, hi - 1)
        self._kick()
        self._arm_gap()

    # ---- processing -----------------------------------------------------------------------------------
    async def _process(self, ev: dict, arrival: float) -> tuple[int, dict]:
        ev = listed_only(ev)  # unlisted fields are ignored everywhere: facts, features, history
        typ = ev["type"]
        t = parse_ts(ev["ts"])
        if typ == "SESSION_START":
            if self.ruleset is None:
                self.ruleset = Ruleset(ev["config"]["rules"], self.compiler, None, arrival)
            resp = (200, dict(ACK))
        elif typ == "RULES_UPDATE":
            self.ruleset = Ruleset(ev["rules"], self.compiler, self.ruleset, arrival)
            resp = (200, dict(ACK))
        elif typ == "ANALYST_VERDICT":
            self._verdict(ev)
            resp = (200, dict(ACK))
        elif typ in MONEY_IN:
            resp = (200, self._money_in(ev))
        elif typ in MONEY_OUT:
            resp = (200, await self._money_out(ev, t, arrival))
        else:
            resp = (200, dict(ACK))
        self.history.append(Rec(ev["seq"], typ, t, ev))
        self.events[ev["seq"]] = ev
        return resp

    def _money_in(self, ev: dict) -> dict:
        a = self.accounts[ev["account_id"]]
        a["avail"] += ev["amount"]
        return {"decision": "APPROVE", "reason_codes": ["NONE"], "matched_rules": [], "actions": [],
                "balance_after": a["avail"], "facts": {},
                "explanation": f"Money in: credited {ev['amount']} to {ev['account_id']}. No rules apply."}

    async def _money_out(self, ev: dict, t: int, arrival: float) -> dict:
        acct, amt, seq = ev["account_id"], ev["amount"], ev["seq"]
        a = self.accounts[acct]
        if acct in self.frozen:
            return self._resp("DECLINE", ["ACCOUNT_FROZEN"], [], [], a["avail"], {},
                              f"Declined: account {acct} is frozen.")
        if a["avail"] < amt:
            return self._resp("DECLINE", ["INSUFFICIENT_FUNDS"], [], [], a["avail"], {},
                              f"Declined: available balance {a['avail']} is lower than the amount {amt}.")

        rs = self.ruleset
        rules = await rs.rules(timeout=arrival + RULE_WAIT_S - time.monotonic())
        ctx = FactContext(ev, t, self.history, a["avail"], self.fraud_payees)
        matched = []
        for r in rules:
            if evaluate(r["when"], ctx.get):
                matched.append(r)
                if r["stop"]:
                    break
        facts = {n: (None if (v := ctx.get(n)) is MISSING else v) for n in rs.fact_names}
        decision, reasons = combine(matched, rs.default)
        matched_ids = [m["id"] for m in matched]
        note = ""

        if decision == "HOLD":  # step 5: analyst capacity for the Dhaka clock hour the event happened in
            bucket = hour_bucket(ev["ts"])
            if self.hold_used[bucket] >= self.capacity:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
                note = f" Hold capacity for hour {bucket[-2:]}:00 is used up, so it is approved."
            else:
                self.hold_used[bucket] += 1

        actions = []
        if decision == "DECLINE" and any(m["decision"] == "DECLINE" and m["freeze"] for m in matched):
            actions = [{"type": "FREEZE", "account_id": acct}]
            self.frozen.add(acct)

        internal_to = ev["counterparty"]["account_id"] if ev["type"] == "TRANSFER" and ev["rail"] == "INTERNAL" else None
        if decision == "APPROVE":
            a["avail"] -= amt
            if internal_to is not None:
                self.accounts[internal_to]["avail"] += amt
        elif decision == "HOLD":
            a["avail"] -= amt
            self.holds[seq] = {"account_id": acct, "amount": amt, "open": True, "internal_to": internal_to}

        by = ", ".join(f"{m['id']} ({m['decision']} {m['reason']})" for m in matched) or f"default ({rs.default})"
        fact_txt = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in facts.items())
        expl = f"{decision} by {by}; facts: {fact_txt}.{note}"
        return self._resp(decision, reasons, matched_ids, actions, a["avail"], facts, expl)

    @staticmethod
    def _resp(decision, reasons, matched, actions, balance, facts, explanation) -> dict:
        return {"decision": decision, "reason_codes": reasons, "matched_rules": matched, "actions": actions,
                "balance_after": balance, "facts": facts, "explanation": explanation}

    def _verdict(self, ev: dict):
        ref = ev["ref_seq"]
        target = self.events.get(ref)  # only events this night actually processed
        if target is None:
            return
        hold = self.holds.get(ref)
        if hold is not None and hold["open"]:
            hold["open"] = False
            if ev["verdict"] == "FRAUD":
                self.accounts[hold["account_id"]]["avail"] += hold["amount"]  # released
            elif hold["internal_to"] is not None:
                self.accounts[hold["internal_to"]]["avail"] += hold["amount"]  # captured + credited
        if ev["verdict"] == "FRAUD" and target["type"] == "TRANSFER":
            self.fraud_payees.add(target["counterparty"]["account_id"])
