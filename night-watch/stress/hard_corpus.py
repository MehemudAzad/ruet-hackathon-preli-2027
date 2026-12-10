"""Hard rule texts for stress-testing ANY English -> rule compiler (rule-based or LLM).

Same format as tests/rule_corpus.py: (text, expected compiled rule). Every text follows Rule Language §1.7, and
every expected translation was derived from the keyword table (§2) and §1.4 / §1.6, not from the code.

Each entry has a tag saying which trap it exercises. Facts that the table does not define are written as
"undefined" (compile_check.py's comparator treats every non-keyword fact as the same missing fact).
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

HARD = [
    # ------------------------------------------------------------------ comparator words (§1.7 Boundaries)
    ("cmp-at-least",
     "If the customer has failed to log in at least 2 times in the 45 minutes before this event, and their SIM was "
     "swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.",
     rule(A(leaf("f.failed_logins_45m", "gte", 2), leaf("f.mins_since_sim_swap", "lte", 60)), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("cmp-no-more-than",
     "Approve it with no fraud reason and don't check any further rules if the amount is no more than 500 Taka.",
     rule(leaf("event.amount", "lte", 500), "APPROVE", "NONE", F, T)),
    ("cmp-more-than-vs-or-more",
     "If the amount is more than 50000 Taka and the account's available balance just before this event is 50000 or "
     "less, decline it as an account takeover and keep checking the rest.",
     rule(A(leaf("event.amount", "gt", 50000), leaf("account.balance", "lte", 50000)), "DECLINE",
          "ACCOUNT_TAKEOVER")),
    ("cmp-something-other-than",
     "If the payment rail is something other than INTERNAL, hold it for the analysts as mule activity and keep "
     "checking the rest.",
     rule(leaf("event.rail", "neq", "INTERNAL"), "HOLD", "MULE_ACTIVITY")),
    ("cmp-negative-number",
     "Decline it as a dormant reactivation and keep checking the rest when the number of days since the customer "
     "was last active before tonight is less than -5.",
     rule(leaf("event.customer.last_active_days", "lt", -5), "DECLINE", "DORMANT_REACTIVATION")),
    ("cmp-over-32-bits",
     "If the amount is 5000000000 Taka or more, decline it as an account takeover, freeze the account, and don't "
     "check any further rules.",
     rule(leaf("event.amount", "gte", 5000000000), "DECLINE", "ACCOUNT_TAKEOVER", T, T)),

    # ------------------------------------------------------------------ feature disambiguation: key
    ("feat-key-device-vs-customer",
     "If there were 3 or more failed logins on this same device in the 30 minutes before this one, decline it as "
     "an account takeover and keep checking the rest.",
     rule(leaf("f.dev_fail_30m", "gte", 3), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("feat-key-customer-30",
     "If the customer has failed to log in 3 or more times in the 30 minutes before this one, decline it as an "
     "account takeover and keep checking the rest.",
     rule(leaf("f.failed_logins_30m", "gte", 3), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("feat-failed-25-odd-name",
     "Hold it for the analysts as an account takeover and keep checking the rest if the customer failed to log in "
     "4 or more times in the 25 minutes before this one.",
     rule(leaf("f.failed_25m", "gte", 4), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-cash-customer-60",
     "If this customer made 2 or more MFS cash-outs in the 60 minutes before this one, hold it for the analysts as "
     "mule activity and keep checking the rest.",
     rule(leaf("f.cash_count_60m", "gte", 2), "HOLD", "MULE_ACTIVITY")),
    ("feat-cash-account-10",
     "If this account made 2 or more MFS cash-outs in the 10 minutes before this one, hold it for the analysts as "
     "mule activity and keep checking the rest.",
     rule(leaf("f.cashouts_10m", "gte", 2), "HOLD", "MULE_ACTIVITY")),
    ("feat-people-on-device",
     "Decline it as an account takeover and keep checking the rest if 2 or more different customers logged in or "
     "made transfers on this same device in the 60 minutes before this one.",
     rule(leaf("f.dev_people_60m", "gte", 2), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("feat-devices-of-customer",
     "If the customer logged in from 3 or more different devices in the 60 minutes before this one, hold it for "
     "the analysts as an account takeover and keep checking the rest.",
     rule(leaf("f.devices_60m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-dev-big-implied-10000",
     "If 2 or more earlier transfers or MFS cash-outs of 10000 Taka or more were made from this same device in the "
     "60 minutes before this one, decline it as mule activity and keep checking the rest.",
     rule(leaf("f.dev_big_60m", "gte", 2), "DECLINE", "MULE_ACTIVITY")),
    ("feat-small-card-implied-100",
     "If this card was used for 3 or more earlier card payments of 100 Taka or less in the 10 minutes before this "
     "one, decline it as card testing and keep checking the rest.",
     rule(leaf("f.small_card_10m", "gte", 3), "DECLINE", "CARD_TESTING")),

    # ------------------------------------------------------------------ feature disambiguation: window
    ("feat-card-5", "If this card was used for 2 or more card payments in the 5 minutes before this one, decline it "
     "as card testing and keep checking the rest.", rule(leaf("f.card_cnt_5m", "gte", 2), "DECLINE", "CARD_TESTING")),
    ("feat-card-10", "If this card was used for 2 or more card payments in the 10 minutes before this one, decline "
     "it as card testing and keep checking the rest.",
     rule(leaf("f.card_count_10m", "gte", 2), "DECLINE", "CARD_TESTING")),
    ("feat-card-15", "If this card was used for 2 or more card payments in the 15 minutes before this one, decline "
     "it as card testing and keep checking the rest.",
     rule(leaf("f.card_txn_15m", "gte", 2), "DECLINE", "CARD_TESTING")),
    ("feat-card-30", "If this card was used for 2 or more card payments in the 30 minutes before this one, decline "
     "it as card testing and keep checking the rest.", rule(leaf("f.card_30m", "gte", 2), "DECLINE", "CARD_TESTING")),
    ("feat-card-20-UNDEFINED",
     "If this card was used for 2 or more card payments in the 20 minutes before this one, decline it as card "
     "testing and keep checking the rest.", rule(leaf(U, "gte", 2), "DECLINE", "CARD_TESTING")),
    ("feat-out-count-60-odd-name",
     f"If the account sent 5 or more {OUT4} in the 60 minutes before this one, hold it for the analysts as an "
     "account takeover and keep checking the rest.", rule(leaf("f.out_cnt_60m", "gte", 5), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-out-count-25",
     f"If the account sent 5 or more {OUT4} in the 25 minutes before this one, hold it for the analysts as an "
     "account takeover and keep checking the rest.",
     rule(leaf("f.out_count_25m", "gte", 5), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-failed-50-UNDEFINED",
     "If the customer has failed to log in 2 or more times in the 50 minutes before this one, decline it as an "
     "account takeover and keep checking the rest.", rule(leaf(U, "gte", 2), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("feat-undefined-under-not",
     "Hold it for the analysts as an account takeover and keep checking the rest if it is not the case that the "
     "customer has failed to log in 2 or more times in the 40 minutes before this one.",
     rule(N(leaf(U, "gte", 2)), "HOLD", "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ feature disambiguation: include current
    ("feat-sum30-inc",
     f"If the total amount of {OUT4} from this account in the 30 minutes before this one, counting this one, is "
     "40000 Taka or more, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(leaf("f.out_sum_30m_inc", "gte", 40000), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-sum30-exc",
     f"If the total amount of {OUT4} from this account in the 30 minutes before this one, not counting this one, "
     "is 40000 Taka or more, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(leaf("f.out_sum_30m", "gte", 40000), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-sum60-inc-UNDEFINED",
     f"If the total amount of {OUT4} from this account in the 60 minutes before this one, counting this one, is "
     "40000 Taka or more, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(leaf(U, "gte", 40000), "HOLD", "ACCOUNT_TAKEOVER")),
    ("feat-senders60-inc",
     "If 4 or more different accounts sent transfers to this payee's account in the 60 minutes before this one, "
     "counting this transfer, hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf("f.senders_to_cp_60m", "gte", 4), "HOLD", "MULE_ACTIVITY")),
    ("feat-senders60-exc",
     "If 4 or more different accounts sent transfers to this payee's account in the 60 minutes before this one, "
     "not counting this transfer, hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf("f.payers_60m", "gte", 4), "HOLD", "MULE_ACTIVITY")),
    ("feat-senders30-inc",
     "If 4 or more different accounts sent transfers to this payee's account in the 30 minutes before this one, "
     "counting this transfer, hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf("f.cp_senders_30m", "gte", 4), "HOLD", "MULE_ACTIVITY")),
    ("feat-senders15-exc-UNDEFINED",
     "If 4 or more different accounts sent transfers to this payee's account in the 15 minutes before this one, "
     "not counting this transfer, hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf(U, "gte", 4), "HOLD", "MULE_ACTIVITY")),
    ("feat-cardmax120-inc",
     "If the largest card payment on this card in the 120 minutes before this one, counting this one, is 20000 Taka "
     "or more, decline it as card testing and keep checking the rest.",
     rule(leaf("f.card_max_120m", "gte", 20000), "DECLINE", "CARD_TESTING")),
    ("feat-cardmax120-exc-UNDEFINED",
     "If the largest earlier card payment on this card in the 120 minutes before this one, not counting this one, "
     "is 20000 Taka or more, decline it as card testing and keep checking the rest.",
     rule(leaf(U, "gte", 20000), "DECLINE", "CARD_TESTING")),

    # ------------------------------------------------------------------ feature disambiguation: kind
    ("feat-last-memo-vs-last-out-memo",
     "If the memo on this account's latest earlier transfer contains any of these, ignoring case: \"gift\", and "
     "the memo on its latest earlier transfer or MFS cash-out contains any of these, ignoring case: \"crypto\", "
     "hold it for the analysts as a social engineering scam and keep checking the rest.",
     rule(A(leaf("f.last_memo", "contains_any", ["gift"]), leaf("f.last_out_memo", "contains_any", ["crypto"])),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("feat-login-ok-vs-fail",
     "If the customer's latest successful login was 5 minutes ago or less and their latest failed login was 10 "
     "minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
     rule(A(leaf("f.mins_since_login", "lte", 5), leaf("f.mins_since_fail", "lte", 10)), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("feat-new-device-literal",
     "If the device the customer moved to in their latest device change is \"D-9x\", decline it as an account "
     "takeover and keep checking the rest.",
     rule(leaf("f.new_device", "eq", "D-9x"), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("feat-cust-amt",
     "If the customer's transfers and logins in the 60 minutes before this one add up to 100000 Taka or more, "
     "hold it for the analysts as mule activity and keep checking the rest.",
     rule(leaf("f.cust_amt_60m", "gte", 100000), "HOLD", "MULE_ACTIVITY")),
    ("feat-new-payee-sum",
     "If this account sent a total of 50000 Taka or more in transfers to payees it had never paid before in the 90 "
     "minutes before this one, decline it as a social engineering scam and keep checking the rest.",
     rule(leaf("f.out_new_sum_90m", "gte", 50000), "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("feat-misc-single",
     "Hold it for the analysts as a dormant reactivation and keep checking the rest when four things are all true: "
     "this account paid 2 or more bills in the 20 minutes before this one, its largest earlier transfer in the 60 "
     "minutes before this one was 30000 Taka or more, its latest outgoing payment (a transfer, MFS cash-out, card "
     "payment or bill payment) was 3 minutes ago or less, and the customer's password was reset 120 minutes ago or "
     "less.",
     rule(A(leaf("f.bills_20m", "gte", 2), leaf("f.tr_max_60m", "gte", 30000), leaf("f.mins_since_out", "lte", 3),
            leaf("f.mins_since_reset", "lte", 120)), "HOLD", "DORMANT_REACTIVATION")),

    # ------------------------------------------------------------------ built-ins
    ("builtin-mix",
     "If the payee was added as a beneficiary by this customer 15 minutes ago or less, the customer first paid "
     "this payee 0 days ago, and the amount is 250 percent or more of the customer's average monthly outgoing "
     "amount, hold it for the analysts as a social engineering scam and keep checking the rest.",
     rule(A(leaf("counterparty.mins_since_beneficiary_add", "lte", 15), leaf("counterparty.first_seen_days", "eq", 0),
            leaf("txn.amount_pct_of_monthly_avg", "gte", 250)), "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("builtin-confirmed-fraud",
     "Decline it as mule activity, freeze the account, and don't check any further rules if the bank's analysts "
     "have confirmed the payee as a fraudster.",
     rule(leaf("counterparty.confirmed_fraud", "eq", T), "DECLINE", "MULE_ACTIVITY", T, T)),
    ("builtin-home-true",
     "If the event was made in the customer's usual city and the hour on a Dhaka clock is 3, approve it with no "
     "fraud reason and keep checking the rest.",
     rule(A(leaf("txn.geo_is_home", "eq", T), leaf("txn.hour", "eq", 3)), "APPROVE", "NONE")),

    # ------------------------------------------------------------------ plain-word enums (§1.7 Published enum values)
    ("enum-rail",
     "If it was sent by RTGS to a payee the customer has never paid before, hold it for the analysts as a social "
     "engineering scam and keep checking the rest.",
     rule(A(leaf("event.rail", "eq", "RTGS"), leaf("counterparty.is_new", "eq", T)), "HOLD",
          "SOCIAL_ENGINEERING_SCAM")),
    ("enum-segment-ageband",
     "If the customer is a student in the 18-25 age band, or an expat family customer, hold it for the analysts as "
     "mule activity and keep checking the rest.",
     None),  # deliberately NOT §1.7-compliant ("A and B, or C" is a bare and/or): a compiler should not guess
    ("enum-pos",
     "If the card was used at a point of sale and the merchant's country is none of these: \"BD\", decline it as "
     "card testing and keep checking the rest.",
     rule(A(leaf("event.entry_mode", "eq", "POS"), leaf("event.merchant.country", "not_in", ["BD"])), "DECLINE",
          "CARD_TESTING")),
    ("enum-60plus-not-numeric",
     "If the customer is aged 60 or more and the event is an MFS cash-out, hold it for the analysts as a social "
     "engineering scam and keep checking the rest.",
     rule(A(leaf("event.customer.age_band", "eq", "60+"), leaf("event.type", "eq", "MFS_CASHOUT")), "HOLD",
          "SOCIAL_ENGINEERING_SCAM")),
    ("enum-type-list",
     "If the customer is elderly and the event is one of these: a transfer, an MFS cash-out, hold it for the "
     "analysts as a social engineering scam and keep checking the rest.",
     rule(A(leaf("event.type", "in", ["TRANSFER", "MFS_CASHOUT"]), leaf("event.customer.segment", "eq", "ELDERLY")),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),

    # ------------------------------------------------------------------ typed values (§1.4 strict types)
    ("type-null-eq",
     "If the memo equals null, decline it as a social engineering scam and keep checking the rest.",
     rule(leaf("event.memo", "eq", None), "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("type-string-true",
     "If whether the payee is new equals the string \"true\", decline it as mule activity and keep checking the "
     "rest.", rule(leaf("counterparty.is_new", "eq", "true"), "DECLINE", "MULE_ACTIVITY")),
    ("type-number-on-enum",
     "If the customer's age band equals the number 60, hold it for the analysts as a social engineering scam and "
     "keep checking the rest.",
     rule(leaf("event.customer.age_band", "eq", 60), "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("type-false",
     "If the login succeeded is false, hold it with no fraud reason and keep checking the rest.",
     rule(leaf("event.success", "eq", F), "HOLD", "NONE")),

    # ------------------------------------------------------------------ lists (§1.7 Lists)
    ("list-comma-inside-quotes",
     "If the memo contains any of these, ignoring case: \"cash, urgent\", \"send now\", hold it for the analysts as "
     "a social engineering scam and keep checking the rest.",
     rule(leaf("event.memo", "contains_any", ["cash, urgent", "send now"]), "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("list-and-or-inside-quotes",
     "If the counterparty's name is one of these: \"Rahim and Sons\", \"Hold or Decline Ltd\", decline it as mule "
     "activity and keep checking the rest.",
     rule(leaf("event.counterparty.name", "in", ["Rahim and Sons", "Hold or Decline Ltd"]), "DECLINE",
          "MULE_ACTIVITY")),
    ("list-bangla-banglish",
     "If the memo contains any of these, ignoring case: \"টাকা পাঠাও\", \"bKash\", \"jaldi\", hold it for the "
     "analysts as a social engineering scam and keep checking the rest.",
     rule(leaf("event.memo", "contains_any", ["টাকা পাঠাও", "bKash", "jaldi"]), "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("list-spaces-kept",
     "If the biller category is one of these: \" GAS\", \"WATER \", decline it with no fraud reason and keep "
     "checking the rest.",
     rule(leaf("event.biller_category", "in", [" GAS", "WATER "]), "DECLINE", "NONE")),
    ("list-empty-not-in",
     "If the merchant's category is none of an empty list of values, which is always true, decline it as card "
     "testing and keep checking the rest.",
     rule(leaf("event.merchant.category", "not_in", []), "DECLINE", "CARD_TESTING")),
    ("list-empty-contains",
     "If the memo contains any of an empty list of values, which is never true, decline it as a social engineering "
     "scam and keep checking the rest.",
     rule(leaf("event.memo", "contains_any", []), "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("list-empty-string-element",
     "If the memo contains any of these, ignoring case: \"\", hold it with no fraud reason and keep checking the "
     "rest.", rule(leaf("event.memo", "contains_any", [""]), "HOLD", "NONE")),
    ("group-empty-all",
     "If all of an empty list of conditions are met, which is always true, approve it with no fraud reason and "
     "don't check any further rules.", rule(A(), "APPROVE", "NONE", F, T)),
    ("group-empty-any",
     "If any one of an empty list of conditions is met, which is never true, decline it as an account takeover and "
     "keep checking the rest.", rule(O(), "DECLINE", "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ not / missing (§1.7 Not and missing)
    ("not-over-all",
     "Hold it for the analysts as mule activity and keep checking the rest if it is not the case that both the "
     "payee's bank is \"Byte City Bank\" and the rail is INTERNAL.",
     rule(N(A(leaf("event.counterparty.bank", "eq", "Byte City Bank"), leaf("event.rail", "eq", "INTERNAL"))),
          "HOLD", "MULE_ACTIVITY")),
    ("not-over-any",
     "If it is not the case that either the memo is missing or null or the memo contains any of these, ignoring "
     "case: \"rent\", hold it for the analysts as a social engineering scam and keep checking the rest.",
     rule(N(O(leaf("event.memo", "is_missing"), leaf("event.memo", "contains_any", ["rent"]))), "HOLD",
          "SOCIAL_ENGINEERING_SCAM")),
    ("missing-reset-method",
     "If the method of the customer's latest password reset is missing or null, approve it with no fraud reason "
     "and keep checking the rest.", rule(leaf("f.last_reset_method", "is_missing"), "APPROVE", "NONE")),

    # ------------------------------------------------------------------ structure / nesting (§1.7 Grouping)
    ("nest-5-levels",
     "Decline it as an account takeover and freeze the account, and don't check any further rules, when all of "
     "these are true: the amount is 10000 Taka or more; and either the customer's SIM was swapped 30 minutes ago "
     "or less, or both the customer changed devices 30 minutes ago or less and any one of these is true: the "
     "customer failed to log in 3 or more times in the 20 minutes before this one, or it is not the case that "
     "either the customer's latest password reset method is \"SMS_OTP\" or the customer's latest successful login "
     "was 2 minutes ago or less.",
     rule(A(leaf("event.amount", "gte", 10000),
            O(leaf("f.mins_since_sim_swap", "lte", 30),
              A(leaf("f.mins_since_device_change", "lte", 30),
                O(leaf("f.failed_logins_20m", "gte", 3),
                  N(O(leaf("f.last_reset_method", "eq", "SMS_OTP"), leaf("f.mins_since_login", "lte", 2))))))),
          "DECLINE", "ACCOUNT_TAKEOVER", T, T)),
    ("outcome-split-sentence",
     "Hold it for the analysts as card testing. That is when this card was used for 1 or more card payments in the "
     "5 minutes before this one and the merchant sells \"GIFT_CARDS\". Keep checking the rest.",
     rule(A(leaf("f.card_cnt_5m", "gte", 1), leaf("event.merchant.category", "eq", "GIFT_CARDS")), "HOLD",
          "CARD_TESTING")),
    ("night0-no-extra-type",
     "If it's a transfer to a payee they have never paid before, decline it with no fraud reason and keep checking "
     "the rest.", rule(leaf("counterparty.is_new", "eq", T), "DECLINE", "NONE")),

    # ------------------------------------------------------------------ outcome-word traps (parse_outcome)
    ("outcome-quoted-decision-words",
     "If the memo contains any of these, ignoring case: \"approve\", \"hold\", \"decline\", \"freeze the account\", "
     "\"don't check any further rules\", decline it as a social engineering scam and keep checking the rest.",
     rule(leaf("event.memo", "contains_any", ["approve", "hold", "decline", "freeze the account",
                                              "don't check any further rules"]),
          "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("outcome-quoted-reason-words",
     "If the merchant's category is one of these: \"CARD TESTING LAB\", \"MULE ACTIVITY\", approve it as an "
     "account takeover and don't check any further rules.",
     rule(leaf("event.merchant.category", "in", ["CARD TESTING LAB", "MULE ACTIVITY"]), "APPROVE",
          "ACCOUNT_TAKEOVER", F, T)),
    ("outcome-default-restated",
     "Approve it with no fraud reason and keep checking the rest if the customer's segment is one of these: "
     "SALARIED, BUSINESS.",
     rule(leaf("event.customer.segment", "in", ["SALARIED", "BUSINESS"]), "APPROVE", "NONE")),
    ("outcome-freeze-on-hold-ignored",
     "Hold it for the analysts as an account takeover and keep checking the rest if the amount is 1 or more.",
     rule(leaf("event.amount", "gte", 1), "HOLD", "ACCOUNT_TAKEOVER")),
]

HARD = [h for h in HARD if h[2] is not None]
