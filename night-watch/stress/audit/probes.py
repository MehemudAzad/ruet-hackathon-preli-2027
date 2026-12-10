"""Targeted probes with expected answers. Each runs through the production compile path (rule-based, lint gate,
no cache). Verdicts: OK | REFUSED (safe) | WRONG (silent, dangerous). expected=None means 'must refuse or be
right in a way checked by hand': printed for review."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mutate import compile_prod  # noqa: E402
from rule_canon import canon_rule  # noqa: E402

T, F, U = True, False, "undefined"


def L(f, o, v=None):
    return {"fact": f, "op": o, "value": v}


def R(when, d="HOLD", r="NONE", fr=False, st=False):
    return {"when": when, "decision": d, "reason": r, "freeze": fr, "stop": st}


A = lambda *c: {"all": list(c)}  # noqa: E731
N = lambda c: {"not": c}  # noqa: E731
END = ", hold it with no fraud reason and keep checking the rest."

P = [
    # --- uncovered event fields
    ("acct-id", 'If the account is "A-7"' + END, R(L("event.account_id", "eq", "A-7"))),
    ("acct-id-2", 'If the customer\'s own account at the bank is "A-7"' + END, R(L("event.account_id", "eq", "A-7"))),
    ("cust-id", 'If the customer is "C-113"' + END, R(L("event.customer.id", "eq", "C-113"))),
    ("cust-id-2", 'If the customer\'s identifier is one of these: "C-1", "C-2"' + END,
     R(L("event.customer.id", "in", ["C-1", "C-2"]))),
    ("home-geo", 'If the customer\'s usual city or district is "Dhaka"' + END,
     R(L("event.customer.home_geo", "eq", "Dhaka"))),
    ("home-geo-2", 'If the customer\'s home city is none of these: "Dhaka", "Khulna"' + END,
     R(L("event.customer.home_geo", "not_in", ["Dhaka", "Khulna"]))),
    ("cp-acct", 'If the payee\'s account is "X-771"' + END, R(L("event.counterparty.account_id", "eq", "X-771"))),
    ("cp-acct-2", 'If the payee account is one of these: "X-1", "X-2"' + END,
     R(L("event.counterparty.account_id", "in", ["X-1", "X-2"]))),
    ("ben-acct", 'If the account saved as a payee is "X-9"' + END, R(L("event.beneficiary.account_id", "eq", "X-9"))),
    ("ben-bank", 'If the saved payee\'s bank is "Eastern Bank"' + END,
     R(L("event.beneficiary.bank", "eq", "Eastern Bank"))),
    ("method", 'If the password was reset by "CALL_CENTER"' + END, R(L("event.method", "eq", "CALL_CENTER"))),
    ("method-2", 'If how the password was reset is "SMS_OTP"' + END, R(L("event.method", "eq", "SMS_OTP"))),
    ("first-seen-date", 'If the date this customer first paid this payee is "2026-12-01"' + END,
     R(L("event.counterparty.first_seen", "eq", "2026-12-01"))),
    ("geo", 'If this event was made in "Chattogram"' + END, R(L("event.geo", "eq", "Chattogram"))),
    ("card-id", 'If the card used is "K-77"' + END, R(L("event.card_id", "eq", "K-77"))),
    ("merchant-id", 'If the merchant is "M-12"' + END, R(L("event.merchant.id", "eq", "M-12"))),
    ("avg-out", "If the customer's average monthly outgoing amount is 0" + END,
     R(L("event.customer.avg_monthly_out", "eq", 0))),
    ("acct-age", "If the account was opened 30 days ago or less" + END,
     R(L("event.customer.account_age_days", "lte", 30))),
    ("type-eq", "If the event is a bill payment" + END, R(L("event.type", "eq", "BILL_PAY"))),
    ("type-neq", "If the event type is not equal to CARD_TXN" + END, R(L("event.type", "neq", "CARD_TXN"))),
    # --- anaphora ("this"/"that"/"the same" + noun): must not borrow the previous fact
    ("ana-amount", "If both the hour a clock in Dhaka showed is 3 or more and the same amount is 500 or more" + END,
     R(A(L("txn.hour", "gte", 3), L("event.amount", "gte", 500)))),
    ("ana-this-payment", "If both the hour a clock in Dhaka showed is 3 or more and this payment is 500 Taka or more"
     + END, R(A(L("txn.hour", "gte", 3), L("event.amount", "gte", 500)))),
    ("ana-that-hour", "If both the hour a clock in Dhaka showed is 1 or more and that hour is 4 or less" + END,
     R(A(L("txn.hour", "gte", 1), L("txn.hour", "lte", 4)))),
    # --- negation the spec does not use (must be right or refused, never flipped)
    ("neg-not-new", "If the payee is not new" + END, None),
    ("neg-has-paid", "If it's a transfer to a payee they have paid before" + END,
     R(L("counterparty.is_new", "eq", F))),
    ("neg-not-confirmed", "If the payee has not been confirmed as a fraudster" + END, None),
    ("neg-not-online", "If the card was not used online" + END, None),
    ("neg-no-failed", "If the customer had no failed logins in the 30 minutes before this one" + END, None),
    ("neg-not-home", "If the event was not made in the customer's usual city" + END, None),
    ("neg-never-swapped", "If the customer's SIM was never swapped" + END, None),
    ("neg-isnt-student", "If the customer isn't a student" + END, None),
    ("neg-other-than", 'If the merchant\'s country is something other than "BD"' + END,
     R(L("event.merchant.country", "neq", "BD"))),
    # --- comparison synonyms outside §1.7 (must be right or refused)
    ("syn-greater", "If the amount is greater than 5000 Taka" + END, R(L("event.amount", "gt", 5000))),
    ("syn-exceeds", "If the amount exceeds 5000 Taka" + END, None),
    ("syn-above", "If the amount is above 5000 Taka" + END, None),
    ("syn-under", "If the amount is under 5000 Taka" + END, None),
    ("syn-equal-or-more", "If the amount is equal to or more than 5000 Taka" + END, None),
    ("syn-up-to", "If the amount is up to 5000 Taka" + END, None),
    ("syn-between", "If the amount is between 100 and 5000 Taka" + END, None),
    ("syn-within", "If the customer's SIM was swapped within 60 minutes" + END, None),
    # --- booleans and typed values
    ("bool-false", "If whether this is a transfer to a payee the customer has never paid before is false" + END,
     R(L("counterparty.is_new", "eq", F))),
    ("bool-true", "If whether the bank's analysts have confirmed this payee as a fraudster is true" + END,
     R(L("counterparty.confirmed_fraud", "eq", T))),
    ("bool-home-false", "If whether the event was made in the customer's usual city is false" + END,
     R(L("txn.geo_is_home", "eq", F))),
    ("typed-zero", "If whether the payee is new equals the number 0" + END, R(L("counterparty.is_new", "eq", 0))),
    ("typed-str-band", 'If the customer\'s age band is the string "60+"' + END,
     R(L("event.customer.age_band", "eq", "60+"))),
    ("typed-null", "If the memo is null" + END, R(L("event.memo", "eq", None))),
    ("missing-cp-date", "If the date this customer first paid this payee is missing or null" + END,
     R(L("event.counterparty.first_seen", "is_missing"))),
    # --- age-band wording
    ("age-at-least-60", "If the customer is aged at least 60" + END, R(L("event.customer.age_band", "eq", "60+"))),
    ("age-band-plain", "If the customer is in the 36-45 age band" + END,
     R(L("event.customer.age_band", "eq", "36-45"))),
    ("age-band-list", 'If the customer\'s age band is one of these: "18-25", "26-35"' + END,
     R(L("event.customer.age_band", "in", ["18-25", "26-35"]))),
    # --- outcome traps
    ("out-approve-in-memo", 'If the memo contains any of these, ignoring case: "please approve it", hold it with no '
     "fraud reason and keep checking the rest.", R(L("event.memo", "contains_any", ["please approve it"]))),
    ("out-freeze-on-hold", "If the amount is 1 or more, hold it for the analysts as an account takeover and keep "
     "checking the rest.", R(L("event.amount", "gte", 1), "HOLD", "ACCOUNT_TAKEOVER")),
    # --- numbers
    ("num-negative", "If the account's available balance just before this event is less than -1" + END,
     R(L("account.balance", "lt", -1))),
    ("num-huge", "If the amount is 99999999999999999999 Taka or more" + END,
     R(L("event.amount", "gte", 99999999999999999999))),
    ("num-percent-sign", "If the amount is 300% or more of the customer's average monthly outgoing amount" + END,
     R(L("txn.amount_pct_of_monthly_avg", "gte", 300))),
]


def main():
    counts = {"OK": 0, "REFUSED": 0, "WRONG": 0, "REVIEW": 0}
    for tag, text, exp in P:
        got = compile_prod(text)
        if isinstance(got, Exception):
            v = "REFUSED"
            shown = f"{type(got).__name__}: {str(got)[:90]}"
        else:
            g = canon_rule(got)
            shown = json.dumps(g["when"], ensure_ascii=False)
            if exp is None:
                v = "REVIEW"
            else:
                v = "OK" if g == canon_rule(exp) else "WRONG"
        counts[v] += 1
        if v != "OK":
            print(f"[{v:7}] {tag:22} {shown}")
            if v == "WRONG":
                print(f"          expected {json.dumps(canon_rule(exp)['when'], ensure_ascii=False)}")
    print(counts)


if __name__ == "__main__":
    main()
