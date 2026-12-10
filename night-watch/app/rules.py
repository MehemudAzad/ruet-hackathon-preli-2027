"""Condition evaluation (Rule Language §1.3-1.4) and turning matched rules into one decision."""
from __future__ import annotations

import os
import unicodedata

from .util import MISSING, is_num, jeq, jtype

OPS = frozenset({"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"})
DECISIONS = ("APPROVE", "HOLD", "DECLINE")
REASONS = (
    "ACCOUNT_TAKEOVER",
    "MULE_ACTIVITY",
    "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING",
    "DORMANT_REACTIVATION",
    "NONE",
)


def _fold(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def eval_leaf(fact, op: str, value) -> bool:
    if op == "is_missing":
        return fact is MISSING
    if fact is MISSING:
        return False  # every other operator, including neq and not_in
    if op in ("eq", "neq"):
        if jtype(fact) != jtype(value):
            return False
        return (fact == value) if op == "eq" else (fact != value)
    if op in ("gt", "gte", "lt", "lte"):
        if not is_num(fact) or not is_num(value):
            return False
        return {"gt": fact > value, "gte": fact >= value, "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        found = any(jeq(e, fact) for e in value)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        hay = _fold(fact)
        return any(isinstance(e, str) and _fold(e) in hay for e in value)
    return False


def evaluate(cond: dict, get_fact) -> bool:
    if "all" in cond:
        return all(evaluate(c, get_fact) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, get_fact) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], get_fact)
    return eval_leaf(get_fact(cond["fact"]), cond["op"], cond.get("value"))


def leaf_facts(cond: dict, out: list[str]) -> list[str]:
    """Every fact name a condition reads, in order of first appearance."""
    if "all" in cond or "any" in cond:
        for c in cond.get("all", cond.get("any", [])):
            leaf_facts(c, out)
    elif "not" in cond:
        leaf_facts(cond["not"], out)
    elif "fact" in cond and cond["fact"] not in out:
        out.append(cond["fact"])
    return out


# ---------------------------------------------------------------------------
# 🔴 HUMAN DECISION (spec gap): how several matched rules become one answer.
# Neither document says what happens when two non-stop rules match with different decisions, nor how reason_codes
# are built from several matched rules. Organizer clarification (Discord, 10 Dec 20:31 / 21:06): the strictest
# decision wins (DECLINE > HOLD > APPROVE); reason_codes come ONLY from matched rules whose decision is the winning
# one; NONE is left out when there are other codes. The defaults below follow that.
#   DECISION_MODE  = "severity" -> the most severe matched decision wins (DECLINE > HOLD > APPROVE).
#                                  Step 6 ("any matched DECLINE rule has freeze") reads this way.
#                    "first"    -> the first matched rule (in evaluation order) decides.
#   REASONS_MODE   = "all"      -> reasons of every matched rule, in evaluation order.
#                    "decisive" -> only reasons of matched rules whose decision equals the final one.
#   REASONS_DEDUP / REASONS_DROP_NONE: remove repeated codes / drop NONE when another code is present.
# Override with environment variables of the same names.
# ---------------------------------------------------------------------------
DECISION_MODE = os.environ.get("DECISION_MODE", "severity")
REASONS_MODE = os.environ.get("REASONS_MODE", "decisive")
REASONS_DEDUP = os.environ.get("REASONS_DEDUP", "1") == "1"
REASONS_DROP_NONE = os.environ.get("REASONS_DROP_NONE", "1") == "1"

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def combine(matched: list[dict], default: dict) -> tuple[str, list[str]]:
    """(decision, reason_codes) from the matched compiled rules, in evaluation order."""
    if not matched:
        return default.get("decision", "APPROVE"), [default.get("reason", "NONE")]
    if DECISION_MODE == "first":
        decision = matched[0]["decision"]
    else:
        decision = max((m["decision"] for m in matched), key=lambda d: SEVERITY.get(d, 0))
    source = matched if REASONS_MODE == "all" else [m for m in matched if m["decision"] == decision]
    reasons = [m["reason"] for m in source]
    if REASONS_DEDUP:
        reasons = list(dict.fromkeys(reasons))
    if REASONS_DROP_NONE and any(r != "NONE" for r in reasons):
        reasons = [r for r in reasons if r != "NONE"]
    return decision, reasons or ["NONE"]
