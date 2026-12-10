"""Regression tests for the rule-based parser bugs found by paraphrase_fuzz.py / probing (see PARSER_REVIEW.md).

Each case is the full rule-based path of RuleCompiler (parser + guards), LLM off: either the exact `when`, or
REFUSED (so the server would hand the text to the LLM instead of running a wrong rule).
"""
import asyncio
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
logging.disable(logging.CRITICAL)

from app.compiler.compile import CompileError, RuleCompiler  # noqa: E402
from rule_canon import canon  # noqa: E402

TAIL = ", hold it for the analysts as mule activity and keep checking the rest."
AGE = "event.customer.age_band"
REFUSED = "REFUSED"


def L(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


CASES = [
    # bug 1: numeric comparison on the string age band (never matched)
    ("the customer is aged at least 60", L(AGE, "eq", "60+")),
    ("the customer is aged 60 or more", L(AGE, "eq", "60+")),
    ("the customer is aged 25 or less", L(AGE, "eq", "18-25")),
    ("the customer is aged no more than 25", L(AGE, "eq", "18-25")),
    ("the customer is aged at least 46", L(AGE, "in", ["46-59", "60+"])),
    ("the customer is aged 18 to 25", REFUSED),          # parsed as eq 25
    ("the customer is aged at least 30", REFUSED),       # not a band boundary
    ("the customer's age band equals the number 60", L(AGE, "eq", 60)),  # typed value, said as such
    # bug 2: "this amount" took the previous clause's fact
    ("the hour on a clock in Dhaka is 1 or more and this amount is more than 500",
     {"all": [L("event.amount", "gt", 500), L("txn.hour", "gte", 1)]}),
    ("the hour on a clock in Dhaka is less than 6 and this amount is 10000 or more",
     {"all": [L("event.amount", "gte", 10000), L("txn.hour", "lt", 6)]}),
    ("the hour on a clock in Dhaka is at least 1 and that hour is no more than 4",   # real anaphora still works
     {"all": [L("txn.hour", "gte", 1), L("txn.hour", "lte", 4)]}),
    # bug 3: inline negation silently dropped (rule flipped)
    ("the customer is not aged 60 or more", REFUSED),
    ("the customer is not a student", REFUSED),
    ("the transfer was not sent by RTGS", REFUSED),
    ("the rail isn't RTGS", REFUSED),
    ("the rail is not RTGS", REFUSED),
    ("the card payment was not made online", REFUSED),
    ("the payee is not a confirmed fraudster", REFUSED),
    ("the event did not happen in the customer's home city", REFUSED),
    ("the login was not successful", REFUSED),
    ('the merchant\'s country is not "BD"', REFUSED),
    ("the amount is not 500 Taka or more", REFUSED),
    ("the payee was not first paid 30 days ago or more", REFUSED),
    ("the account did not make 3 or more outgoing payments (transfers, MFS cash-outs, card payments or bill "
     "payments) in the 10 minutes before this one", REFUSED),
    # negations the parser does handle stay on the fast path
    ("the event was not made in the customer's home city", L("txn.geo_is_home", "eq", False)),
    ('the merchant\'s country is not equal to "BD"', L("event.merchant.country", "neq", "BD")),
    ("it is not the case that the memo is missing or null", {"not": L("event.memo", "is_missing")}),
    ("the amount is no more than 500 Taka", L("event.amount", "lte", 500)),
    ('the memo contains any of these, ignoring case: "not", "never"', L("event.memo", "contains_any", ["not", "never"])),
    # AUDIT_BUGS.md (teammate's audit, 10 Dec): every WRONG must now be OK or REFUSED
    ("the amount is greater than 5000 Taka", REFUSED),     # was eq 5000
    ("the amount exceeds 5000 Taka", REFUSED),
    ("the amount is above 5000 Taka", REFUSED),
    ("the amount is under 5000 Taka", REFUSED),
    ("the amount is up to 5000 Taka", REFUSED),
    ("the amount is between 100 and 5000 Taka", REFUSED),
    ("the payee has not been confirmed as a fraudster", REFUSED),
    ("the card was not used online", REFUSED),
    ("the login did not succeed", REFUSED),
    ("the customer has not changed devices 30 minutes ago or less", REFUSED),
    ("neither the amount is 5000 Taka or more nor the payee is new", REFUSED),
    ("the payee is new unless the amount is 5000 Taka or more", REFUSED),
    ("both the hour a clock in Dhaka showed is 3 or more and the same amount is 500 or more",
     {"all": [L("event.amount", "gte", 500), L("txn.hour", "gte", 3)]}),
    ("the customer is aged 46 or more", L(AGE, "in", ["46-59", "60+"])),
    ('the customer\'s own account at the bank is "A-7"', L("event.account_id", "eq", "A-7")),
    ('the customer\'s home city is none of these: "Dhaka", "Khulna"',
     L("event.customer.home_geo", "not_in", ["Dhaka", "Khulna"])),
    ('the account saved as a payee is "X-9"', L("event.beneficiary.account_id", "eq", "X-9")),
    ("the customer's SIM was swapped within 60 minutes", REFUSED),   # was undefined eq 60
    # ... and what must keep working
    ("the event was not made in the customer's usual city", L("txn.geo_is_home", "eq", False)),
    ("it's a transfer to a payee they have never paid before", L("counterparty.is_new", "eq", True)),
    ("the customer's transfers and logins in the 60 minutes before this one add up to 100000 Taka or more",
     L("f.cust_amt_60m", "gte", 100000)),
]


@pytest.mark.parametrize("cond,expected", CASES, ids=[c[0][:60] for c in CASES])
def test_rule_based_path(cond, expected):
    comp = RuleCompiler(use_llm=False)

    async def go():
        return await comp.compile_text("If " + cond + TAIL, 0)

    if expected == REFUSED:
        with pytest.raises(CompileError):
            asyncio.run(go())
    else:
        assert canon(asyncio.run(go())["when"]) == canon(expected)
