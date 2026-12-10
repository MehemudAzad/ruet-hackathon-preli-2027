"""Blind rule texts for testing the English -> rule compiler without looking at its code.

Same format as stress/hard_corpus.py: (tag, text, expected compiled rule). Every text follows Rule Language §1.7.
Every expected translation comes only from the keyword table (§2: window, key, include-current, filter) and §1.3-1.5.
A feature whose window / include-current combination is not in the table, or anything else the table does not
define (an unknown score), is written as U = "undefined" (a missing fact).
Wordings are deliberately different from tests/rule_corpus.py and stress/hard_corpus.py.
"""

T, F = True, False
U = "undefined"


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def rule(when, decision, reason, freeze=False, stop=False):
    return {"when": when, "decision": decision, "reason": reason, "freeze": freeze, "stop": stop}


def A(*c):
    return {"all": list(c)}


def O(*c):
    return {"any": list(c)}


def N(c):
    return {"not": c}


OUT4 = "outgoing payments (transfers, MFS cash-outs, card payments or bill payments)"

BLIND = [
    # ------------------------------------------------------------------ account-keyed cash-out features
    ("b-agents-inc-and-cashmax",
     "Decline it as mule activity and keep checking the rest if both this account's MFS cash-outs in the 90 minutes "
     "before this one, counting this cash-out too, were paid out by 4 or more different MFS agents, and the largest "
     "earlier MFS cash-out from this account in the 45 minutes before this one was 25000 Taka or more.",
     rule(A(leaf("f.agents_90m", "gte", 4), leaf("f.cash_max_45m", "gte", 25000)), "DECLINE", "MULE_ACTIVITY")),
    ("b-bills-gt-biller-neq",
     "When both this account has paid more than 3 bills in the 20 minutes before this one and the kind of bill "
     "being paid is something other than \"ELECTRICITY\", hold it for the analysts with no fraud reason. Keep "
     "checking the rest.",
     rule(A(leaf("f.bills_20m", "gt", 3), leaf("event.biller_category", "neq", "ELECTRICITY")), "HOLD", "NONE")),
    ("b-cashouts10-agent-list",
     "Decline it as mule activity and keep checking the rest if both this account made 2 or more MFS cash-outs in "
     "the 10 minutes before this one and the MFS agent paying out this cash-out is one of these: \"AG-7\", "
     "\"AG-12\".",
     rule(A(leaf("f.cashouts_10m", "gte", 2), leaf("event.agent_id", "in", ["AG-7", "AG-12"])), "DECLINE",
          "MULE_ACTIVITY")),
    ("b-cash-customer-student",
     "Hold it for the analysts as mule activity and keep checking the rest if both the customer is a student and "
     "they made 3 or more MFS cash-outs in the 60 minutes before this one.",
     rule(A(leaf("event.customer.segment", "eq", "STUDENT"), leaf("f.cash_count_60m", "gte", 3)), "HOLD",
          "MULE_ACTIVITY")),

    # ------------------------------------------------------------------ card-keyed features
    ("b-card30-lt-approve-stop",
     "Approve it with no fraud reason and don't check any further rules if both the card used here made less than "
     "2 card payments in the 30 minutes before this one and the merchant's category is \"GROCERY\".",
     rule(A(leaf("f.card_30m", "lt", 2), leaf("event.merchant.category", "eq", "GROCERY")), "APPROVE", "NONE",
          F, T)),
    ("b-card5-online-freeze",
     "If both this card made 3 or more card payments in the 5 minutes before this one and this payment was made "
     "online, decline it as card testing, freeze the account, and don't check any further rules.",
     rule(A(leaf("f.card_cnt_5m", "gte", 3), leaf("event.entry_mode", "eq", "ONLINE")), "DECLINE", "CARD_TESTING",
          T, T)),
    ("b-card10-and-card15",
     "Hold it for the analysts as card testing and keep checking the rest when both the same card was tried for at "
     "least 4 card payments in the 10 minutes before this one and it was used for 6 or more card payments in the "
     "15 minutes before this one.",
     rule(A(leaf("f.card_count_10m", "gte", 4), leaf("f.card_txn_15m", "gte", 6)), "HOLD", "CARD_TESTING")),
    ("b-cardmax120-inc",
     "If the biggest card payment on this card in the 120 minutes before this one, this payment included, is 75000 "
     "Taka or more, decline it as card testing and keep checking the rest.",
     rule(leaf("f.card_max_120m", "gte", 75000), "DECLINE", "CARD_TESTING")),
    ("b-cardmax30-exc-and-amount",
     "Decline it as card testing and keep checking the rest when both the largest earlier card payment on this card "
     "in the 30 minutes before this one, not counting this one, is less than 200 Taka and this amount is 10000 Taka "
     "or more.",
     rule(A(leaf("f.card_max_30m", "lt", 200), leaf("event.amount", "gte", 10000)), "DECLINE", "CARD_TESTING")),
    ("b-cardmax30-inc-UNDEFINED",
     "If the largest card payment on this card in the 30 minutes before this one, counting this payment as well, is "
     "more than 50000 Taka, hold it for the analysts as card testing and keep checking the rest.",
     rule(leaf(U, "gt", 50000), "HOLD", "CARD_TESTING")),

    # ------------------------------------------------------------------ payee-keyed features
    ("b-cp30-inc-freeze",
     "If 5 or more different accounts have sent transfers to this payee account in the 30 minutes before this one, "
     "this transfer included, decline it as mule activity, freeze the account, and don't check any further rules.",
     rule(leaf("f.cp_senders_30m", "gte", 5), "DECLINE", "MULE_ACTIVITY", T, T)),
    ("b-cp30-exc-UNDEFINED",
     "Hold it for the analysts as mule activity and keep checking the rest if 2 or more different accounts sent "
     "transfers to this payee account in the 30 minutes before this one, not counting this transfer.",
     rule(leaf(U, "gte", 2), "HOLD", "MULE_ACTIVITY")),
    ("b-senders15-inc-beftn",
     "If both 3 or more different accounts sent transfers to this payee account in the 15 minutes before this one, "
     "counting this transfer, and it was sent by BEFTN, hold it for the analysts as mule activity and keep checking "
     "the rest.",
     rule(A(leaf("f.senders_15m", "gte", 3), leaf("event.rail", "eq", "BEFTN")), "HOLD", "MULE_ACTIVITY")),
    ("b-payers60-exc-new-not-rtgs",
     "Hold it for the analysts as mule activity and keep checking the rest when three things are true: 6 or more "
     "different accounts sent transfers to this payee account in the 60 minutes before this one, not counting this "
     "transfer; this customer has never paid this payee before; and it is not the case that the rail is RTGS.",
     rule(A(leaf("f.payers_60m", "gte", 6), leaf("counterparty.is_new", "eq", T),
            N(leaf("event.rail", "eq", "RTGS"))), "HOLD", "MULE_ACTIVITY")),

    # ------------------------------------------------------------------ customer / device features
    ("b-cust-amt-young-account",
     "If both the customer's account was opened less than 30 days ago and the amounts of this customer's transfers "
     "and logins in the 60 minutes before this one come to more than 200000 Taka in total, hold it for the "
     "analysts as mule activity, and keep checking the rest.",
     rule(A(leaf("event.customer.account_age_days", "lt", 30), leaf("f.cust_amt_60m", "gt", 200000)), "HOLD",
          "MULE_ACTIVITY")),
    ("b-not-dev-fail",
     "If it is not the case that this device had less than 2 failed logins in the 30 minutes before this event, "
     "hold it for the analysts as an account takeover and keep checking the rest.",
     rule(N(leaf("f.dev_fail_30m", "lt", 2)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("b-dev-people-or-dev-big",
     "Decline it as an account takeover and keep checking the rest if any one of these two things is true: 3 or "
     "more different customers used this device for logins or transfers in the 60 minutes before this one; this "
     "device was used for 2 or more transfers or MFS cash-outs of at least 10000 Taka each in the 60 minutes "
     "before this one.",
     rule(O(leaf("f.dev_people_60m", "gte", 3), leaf("f.dev_big_60m", "gte", 2)), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("b-devices-and-failed60",
     "If both the customer logged in on at least 4 different devices in the 60 minutes before this event and they "
     "had 5 or more failed logins in the 60 minutes before this event, hold it for the analysts as an account "
     "takeover and keep checking the rest.",
     rule(A(leaf("f.devices_60m", "gte", 4), leaf("f.failed_logins_60m", "gte", 5)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("b-failed15-UNDEFINED",
     "If the customer failed to log in 3 or more times in the 15 minutes before this one, decline it as an account "
     "takeover and keep checking the rest.",
     rule(leaf(U, "gte", 3), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("b-memos-list",
     "Hold it for the analysts as a social engineering scam and keep checking the rest if any one of these two "
     "things is true: the memo on this account's most recent earlier transfer is one of these: \"loan\", \"Loan\"; "
     "the memo of its latest earlier transfer or MFS cash-out is missing or null.",
     rule(O(leaf("f.last_memo", "in", ["loan", "Loan"]), leaf("f.last_out_memo", "is_missing")), "HOLD",
          "SOCIAL_ENGINEERING_SCAM")),
    ("b-reset-call-center-freeze-continue",
     "If both the customer's password was reset 30 minutes ago or less and the method used for their latest "
     "password reset was \"CALL_CENTER\", decline it as an account takeover, freeze the account, and keep checking "
     "the rest.",
     rule(A(leaf("f.mins_since_reset", "lte", 30), leaf("f.last_reset_method", "eq", "CALL_CENTER")), "DECLINE",
          "ACCOUNT_TAKEOVER", T, F)),
    ("b-new-device-neq",
     "Hold it for the analysts as an account takeover and keep checking the rest when both the customer's latest "
     "device change was less than 15 minutes ago and the device they moved to in that change is something other "
     "than \"D-77\".",
     rule(A(leaf("f.mins_since_device_change", "lt", 15), leaf("f.new_device", "neq", "D-77")), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("b-login-or-fail",
     "If either the customer's latest successful login was more than 600 minutes ago or their latest failed login "
     "was 2 minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(O(leaf("f.mins_since_login", "gt", 600), leaf("f.mins_since_fail", "lte", 2)), "HOLD",
          "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ outgoing-payment features
    ("b-mins-since-out-dormant",
     "Decline it as a dormant reactivation and keep checking the rest if both the customer was last active 365 days "
     "or more before tonight and this account's latest earlier outgoing payment (a transfer, MFS cash-out, card "
     "payment or bill payment) was less than 2 minutes ago.",
     rule(A(leaf("event.customer.last_active_days", "gte", 365), leaf("f.mins_since_out", "lt", 2)), "DECLINE",
          "DORMANT_REACTIVATION")),
    ("b-out-cnt60-or-count30",
     f"Hold it for the analysts as an account takeover and keep checking the rest if either this account sent 10 or "
     f"more {OUT4} in the 60 minutes before this payment, or it sent 8 or more {OUT4} in the 30 minutes before this "
     f"payment.",
     rule(O(leaf("f.out_cnt_60m", "gte", 10), leaf("f.out_count_30m", "gte", 8)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("b-out-count15-amount",
     f"Hold it for the analysts as mule activity and keep checking the rest when both this account made 3 or more "
     f"{OUT4} in the 15 minutes before this one and the amount is more than 20000 Taka.",
     rule(A(leaf("f.out_count_15m", "gte", 3), leaf("event.amount", "gt", 20000)), "HOLD", "MULE_ACTIVITY")),
    ("b-out-new-sum-first-seen-missing",
     "Decline it as a social engineering scam and keep checking the rest if both this account sent transfers "
     "totalling 80000 Taka or more to payees it had never paid before in the 90 minutes before this one and the "
     "date this customer first paid the current payee is missing or null.",
     rule(A(leaf("f.out_new_sum_90m", "gte", 80000), leaf("event.counterparty.first_seen", "is_missing")),
          "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("b-out-sum30-inc-and-sum15-exc",
     f"If both the total of this account's {OUT4} in the 30 minutes before this one, counting this payment, is "
     f"100000 Taka or more, and the total of its {OUT4} in the 15 minutes before this one, not counting this "
     f"payment, is less than 5000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(A(leaf("f.out_sum_30m_inc", "gte", 100000), leaf("f.out_sum_15m", "lt", 5000)), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("b-out-sum90-inc-UNDEFINED",
     f"Decline it as mule activity and keep checking the rest if the total of this account's {OUT4} in the 90 "
     f"minutes before this one, counting this payment as well, is 300000 Taka or more.",
     rule(leaf(U, "gte", 300000), "DECLINE", "MULE_ACTIVITY")),

    # ------------------------------------------------------------------ built-in facts
    ("b-builtin-balance-pct-hour",
     "If any one of these is true: what the customer could still spend from this account just before this event is "
     "less than 1000 Taka; the amount is 500 percent or more of the customer's average monthly outgoing amount; or "
     "the hour on a Dhaka clock when this happened is less than 5, decline it as a dormant reactivation and keep "
     "checking the rest.",
     rule(O(leaf("account.balance", "lt", 1000), leaf("txn.amount_pct_of_monthly_avg", "gte", 500),
            leaf("txn.hour", "lt", 5)), "DECLINE", "DORMANT_REACTIVATION")),
    ("b-builtin-first-seen-days-beneficiary",
     "Hold it for the analysts as a social engineering scam and keep checking the rest if both this customer first "
     "paid this payee 3 days ago or less and they last added this payee as a beneficiary 1440 minutes ago or less.",
     rule(A(leaf("counterparty.first_seen_days", "lte", 3), leaf("counterparty.mins_since_beneficiary_add", "lte",
                                                                  1440)), "HOLD", "SOCIAL_ENGINEERING_SCAM")),

    # ------------------------------------------------------------------ typed values
    ("b-type-hour-string",
     "If the hour on a Dhaka clock when this happened equals the string \"3\", decline it with no fraud reason and "
     "keep checking the rest.",
     rule(leaf("txn.hour", "eq", "3"), "DECLINE", "NONE")),
    ("b-type-success-number",
     "If whether the login worked equals the number 0, hold it for the analysts as an account takeover and keep "
     "checking the rest.",
     rule(leaf("event.success", "eq", 0), "HOLD", "ACCOUNT_TAKEOVER")),
    ("b-type-geo-home-string",
     "Approve it with no fraud reason and keep checking the rest if whether this was made in the customer's usual "
     "city or district equals the string \"false\".",
     rule(leaf("txn.geo_is_home", "eq", "false"), "APPROVE", "NONE")),

    # ------------------------------------------------------------------ empty lists / groups
    ("b-empty-in-rail",
     "If the rail is one of an empty list of values, which is never true, decline it as mule activity and don't "
     "check any further rules.",
     rule(leaf("event.rail", "in", []), "DECLINE", "MULE_ACTIVITY", F, T)),
    ("b-empty-not-in-source-country",
     "Hold it for the analysts with no fraud reason and keep checking the rest if the country the remittance came "
     "from is none of an empty list of values, which is always true.",
     rule(leaf("event.source_country", "not_in", []), "HOLD", "NONE")),
    ("b-empty-all-inside-any",
     "Decline it as an account takeover and keep checking the rest if either the amount is 1000000 Taka or more or "
     "all of an empty list of conditions are met, which is always true.",
     rule(O(leaf("event.amount", "gte", 1000000), A()), "DECLINE", "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ nested groups
    ("b-nest3-sim-failed25",
     "Decline it as an account takeover and keep checking the rest when both the amount is 20000 Taka or more and "
     "either it was made somewhere other than the customer's home city, or both their SIM was swapped 120 minutes "
     "ago or less and they failed to log in 2 or more times in the 25 minutes before this one.",
     rule(A(leaf("event.amount", "gte", 20000),
            O(leaf("txn.geo_is_home", "eq", F),
              A(leaf("f.mins_since_sim_swap", "lte", 120), leaf("f.failed_25m", "gte", 2)))),
          "DECLINE", "ACCOUNT_TAKEOVER")),
    ("b-nest4-transfer-mule",
     "Decline it as mule activity, freeze the account, and don't check any further rules when two things are both "
     "true: the event is a transfer; and any one of these holds: the bank's analysts have confirmed this payee as a "
     "fraudster, or both this customer added the payee as a beneficiary 5 minutes ago or less and either it was "
     "sent by NPSB or 4 or more different accounts sent transfers to this payee account in the 60 minutes before "
     "this one, counting this transfer.",
     rule(A(leaf("event.type", "eq", "TRANSFER"),
            O(leaf("counterparty.confirmed_fraud", "eq", T),
              A(leaf("counterparty.mins_since_beneficiary_add", "lte", 5),
                O(leaf("event.rail", "eq", "NPSB"), leaf("f.senders_to_cp_60m", "gte", 4))))),
          "DECLINE", "MULE_ACTIVITY", T, T)),
    ("b-nest-not-over-any",
     f"Hold it for the analysts as mule activity and keep checking the rest if any one of these two things is true: "
     f"first, it is not the case that either the rail is INTERNAL or the payee's bank is one of these: \"Byte City "
     f"Bank\"; second, both this account's largest earlier transfer in the 60 minutes before this one was 40000 Taka "
     f"or more and it made 2 or more {OUT4} in the 10 minutes before this one.",
     rule(O(N(O(leaf("event.rail", "eq", "INTERNAL"), leaf("event.counterparty.bank", "in", ["Byte City Bank"]))),
            A(leaf("f.tr_max_60m", "gte", 40000), leaf("f.out_count_10m", "gte", 2))),
          "HOLD", "MULE_ACTIVITY")),
    ("b-nest-card-testing",
     "Decline it as card testing and keep checking the rest when any one of these is true: this card was used for 5 "
     "or more card payments of 100 Taka or less in the 10 minutes before this one; or all of these: the card was "
     "used online; the merchant's country is none of these: \"BD\"; and either the merchant's category contains any "
     "of these, ignoring case: \"gift\", \"voucher\", or the amount is less than 50 Taka.",
     rule(O(leaf("f.small_card_10m", "gte", 5),
            A(leaf("event.entry_mode", "eq", "ONLINE"), leaf("event.merchant.country", "not_in", ["BD"]),
              O(leaf("event.merchant.category", "contains_any", ["gift", "voucher"]), leaf("event.amount", "lt", 50)))),
          "DECLINE", "CARD_TESTING")),

    # ------------------------------------------------------------------ plain-word enums / event fields
    ("b-enum-age-band-expat",
     "Approve it with no fraud reason and keep checking the rest if both the customer is in the 26-35 age band and "
     "they belong to the expat family segment.",
     rule(A(leaf("event.customer.age_band", "eq", "26-35"), leaf("event.customer.segment", "eq", "EXPAT_FAMILY")),
          "APPROVE", "NONE")),
    ("b-enum-elderly-memo-bangla",
     "Hold it for the analysts as a social engineering scam and keep checking the rest if both the customer is "
     "elderly and the memo contains any of these, ignoring case: \"OTP\", \"lottery\", \"পুরস্কার\".",
     rule(A(leaf("event.customer.segment", "eq", "ELDERLY"),
            leaf("event.memo", "contains_any", ["OTP", "lottery", "পুরস্কার"])), "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("b-login-false-geo-none-of",
     "If both whether the login worked is false and the place this event was made is none of these: \"Dhaka\", "
     "\"Gazipur\", decline it as an account takeover and keep checking the rest.",
     rule(A(leaf("event.success", "eq", F), leaf("event.geo", "not_in", ["Dhaka", "Gazipur"])), "DECLINE",
          "ACCOUNT_TAKEOVER")),
    ("b-unknown-score-UNDEFINED",
     "Decline it as an account takeover and keep checking the rest if both the device's trust score is less than 40 "
     "and the amount is 5000 Taka or more.",
     rule(A(leaf(U, "lt", 40), leaf("event.amount", "gte", 5000)), "DECLINE", "ACCOUNT_TAKEOVER")),
]
