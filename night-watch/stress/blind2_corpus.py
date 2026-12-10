"""Second blind set of rule texts for the English -> rule compiler, written without looking at its code.

Same format as stress/blind_corpus.py and stress/hard_corpus.py: (tag, text, expected compiled rule).
Style: a tired, chatty but precise risk officer talking on a call - long sentences, outcome first, last or in the
middle, passive voice, paraphrases of the keyword table's own "Meaning" wording. Every text still follows §1.7.
Every expected translation comes only from the keyword table (§2) and §1.3-1.5. A feature whose window /
include-current combination is not in the table, or anything else the table does not define (an unknown score),
is written as U = "undefined" (a missing fact).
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
OUT4_ONE = "outgoing payment (a transfer, MFS cash-out, card payment or bill payment)"

BLIND2 = [
    # ------------------------------------------------------------------ account-keyed cash-out features
    ("c-agents-cashouts-cashmax",
     "Okay, next one, bear with me. When three things come together, namely that the MFS cash-outs of this same "
     "account whose time is in the 90 minutes before this event, with this cash-out itself counted too if it "
     "qualifies, were paid out by 3 or more different MFS agents, that 2 or more earlier MFS cash-outs of the same "
     "account fall in the 10 minutes before this event, the current one not counted, and that the largest amount "
     "among the earlier MFS cash-outs of the same account in the 45 minutes before this event, this one not "
     "counting, is more than 30000 Taka, then decline it as mule activity and keep checking the rest.",
     rule(A(leaf("f.agents_90m", "gte", 3), leaf("f.cashouts_10m", "gte", 2), leaf("f.cash_max_45m", "gt", 30000)),
          "DECLINE", "MULE_ACTIVITY")),
    ("c-bills-biller-balance",
     "Hold it for the analysts with no fraud reason, and keep checking the rest, when all three of these are true: "
     "4 or more earlier bill payments were made from the same account in the 20 minutes before this event, this one "
     "not counting; the kind of bill being paid is one of these: \"GAS\", \"WATER\"; and what this customer could "
     "still spend from the account just before this event is less than 2000 Taka.",
     rule(A(leaf("f.bills_20m", "gte", 4), leaf("event.biller_category", "in", ["GAS", "WATER"]),
            leaf("account.balance", "lt", 2000)), "HOLD", "NONE")),
    ("c-cash-count-student-age",
     "Hold it for the analysts as mule activity and keep checking the rest. That one's for when three things are "
     "true at once: 3 or more earlier MFS cash-outs were made by this same customer in the 60 minutes before this "
     "event, the current one not counted; the customer is a student; and they're in the 18-25 age band.",
     rule(A(leaf("f.cash_count_60m", "gte", 3), leaf("event.customer.segment", "eq", "STUDENT"),
            leaf("event.customer.age_band", "eq", "18-25")), "HOLD", "MULE_ACTIVITY")),

    # ------------------------------------------------------------------ card-keyed features
    ("c-card30-card5-cardmax30-any",
     "Here's one: decline it as card testing, freeze the account, and don't check any further rules. It applies "
     "when any one of these three is true: the same card was used for more than 5 earlier card payments whose time "
     "is in the 30 minutes before this one, the current payment not counted; 3 or more earlier card payments of the "
     "same card fall in the 5 minutes before this one, again not counting this payment; or the largest amount among "
     "the earlier card payments of the same card in the 30 minutes before this one, this payment not counting, is "
     "50 Taka or less.",
     rule(O(leaf("f.card_30m", "gt", 5), leaf("f.card_cnt_5m", "gte", 3), leaf("f.card_max_30m", "lte", 50)),
          "DECLINE", "CARD_TESTING", T, T)),
    ("c-card10-smallcard10",
     "Alright. When both of these line up, that the same card has 4 or more earlier card payments in the 10 minutes "
     "before this one, the current event not counted, and that 3 or more of the same card's earlier card payments "
     "of 100 Taka or less fall in the 10 minutes before this one, the current event again not counted, then hold "
     "it for the analysts as card testing, and keep checking the rest.",
     rule(A(leaf("f.card_count_10m", "gte", 4), leaf("f.small_card_10m", "gte", 3)), "HOLD", "CARD_TESTING")),
    ("c-cardmax120-inc-txn15-pos",
     "Decline it as card testing and keep checking the rest; that's said for when all of these hold: the largest "
     "amount among the card payments of the same card in the 120 minutes before this event, this payment included "
     "if it qualifies, is 60000 Taka or more; at least 2 earlier card payments were made with the same card in the "
     "15 minutes before this event, this one not counted; and the card was used at a point of sale.",
     rule(A(leaf("f.card_max_120m", "gte", 60000), leaf("f.card_txn_15m", "gte", 2),
            leaf("event.entry_mode", "eq", "POS")), "DECLINE", "CARD_TESTING")),

    # ------------------------------------------------------------------ payee-keyed features
    ("c-cp30-inc-npsb-freeze",
     "Right, so: if the number of different accounts that sent transfers to the same payee account in the 30 "
     "minutes before this one, with this transfer counted too if it qualifies, is 4 or more, and on top of that "
     "this one is sent by NPSB, then decline it as mule activity, freeze the account, and don't check any further "
     "rules.",
     rule(A(leaf("f.cp_senders_30m", "gte", 4), leaf("event.rail", "eq", "NPSB")), "DECLINE", "MULE_ACTIVITY", T, T)),
    ("c-senders15-or-senders60-inc",
     "Hold it for the analysts as mule activity and keep checking the rest if either 3 or more different accounts "
     "sent transfers to the same payee account in the 15 minutes before this one, counting this transfer too if it "
     "qualifies, or 7 or more different accounts sent transfers to the same payee account in the 60 minutes before "
     "this one, this transfer again counted if it qualifies.",
     rule(O(leaf("f.senders_15m", "gte", 3), leaf("f.senders_to_cp_60m", "gte", 7)), "HOLD", "MULE_ACTIVITY")),
    ("c-payers60-confirmed-fraud",
     "Decline it as mule activity and don't check any further rules when both of these are true: the number of "
     "different accounts that sent earlier transfers to the same payee account in the 60 minutes before this "
     "event, the current event not counted, is 5 or more, and the bank's analysts have confirmed this payee as a "
     "fraudster.",
     rule(A(leaf("f.payers_60m", "gte", 5), leaf("counterparty.confirmed_fraud", "eq", T)), "DECLINE",
          "MULE_ACTIVITY", F, T)),

    # ------------------------------------------------------------------ customer / device features
    ("c-cust-amt-avg-monthly",
     "Okay, this one's long but simple. Hold it for the analysts as an account takeover and keep checking the rest. "
     "It applies when both the amounts of this customer's earlier transfers and logins in the 60 minutes before "
     "this event, the current event not counting, come to more than 150000 Taka, and the customer's average "
     "monthly outgoing amount is less than 20000 Taka.",
     rule(A(leaf("f.cust_amt_60m", "gt", 150000), leaf("event.customer.avg_monthly_out", "lt", 20000)), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("c-devbig-devpeople-device-neq",
     "Decline it as an account takeover and keep checking the rest when all of these are true: the same device was "
     "used for 2 or more earlier transfers or MFS cash-outs of at least 10000 Taka each in the 60 minutes before "
     "this one, this one not counting; 2 or more different customers used the same device for logins or transfers "
     "in the 60 minutes before this one, again the current event not counting; and the device used is something "
     "other than \"D-100\".",
     rule(A(leaf("f.dev_big_60m", "gte", 2), leaf("f.dev_people_60m", "gte", 2),
            leaf("event.device_id", "neq", "D-100")), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("c-not-devfail-devices",
     "Hold it for the analysts as an account takeover and keep checking the rest if it is not the case that both "
     "the same device had less than 3 earlier failed logins in the 30 minutes before this event, the current event "
     "not counted, and this customer's earlier logins in the 60 minutes before this event came from less than 2 "
     "different devices, this one not counting.",
     rule(N(A(leaf("f.dev_fail_30m", "lt", 3), leaf("f.devices_60m", "lt", 2))), "HOLD", "ACCOUNT_TAKEOVER")),
    ("c-failed25-or-failed20-freeze-continue",
     "Decline it as an account takeover and freeze the account, and keep checking the rest, if either this "
     "customer had 4 or more failed logins in the 25 minutes before this event, the current event not counting, or "
     "they had 3 or more failed logins in the 20 minutes before this event, also not counting the current one.",
     rule(O(leaf("f.failed_25m", "gte", 4), leaf("f.failed_logins_20m", "gte", 3)), "DECLINE", "ACCOUNT_TAKEOVER",
          T, F)),
    ("c-login-false-failed30-failed45",
     "Here's one: hold it for the analysts as an account takeover and keep checking the rest. It applies when all "
     "of these hold: whether the login worked is false; the customer failed to log in 2 or more times in the 30 "
     "minutes before this one; and they failed to log in 5 or more times in the 45 minutes before this one.",
     rule(A(leaf("event.success", "eq", F), leaf("f.failed_logins_30m", "gte", 2),
            leaf("f.failed_logins_45m", "gte", 5)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("c-failed60-outcount15-outcount30",
     f"Hold it for the analysts as an account takeover and keep checking the rest when any one of these three is "
     f"true: the customer failed to log in 6 or more times in the 60 minutes before this event, not counting the "
     f"current one; the same account made 3 or more {OUT4} in the 15 minutes before this one, this payment not "
     f"counted; or the same account made 5 or more {OUT4} in the 30 minutes before this one, again not counting "
     f"this payment.",
     rule(O(leaf("f.failed_logins_60m", "gte", 6), leaf("f.out_count_15m", "gte", 3),
            leaf("f.out_count_30m", "gte", 5)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("c-lastmemo-lastoutmemo",
     "Hold it for the analysts as a social engineering scam and keep checking the rest when both the memo of the "
     "latest earlier transfer of the same account contains any of these, ignoring case: \"invest\", \"profit\", and "
     "the memo of the latest earlier transfer or MFS cash-out of the same account is something other than "
     "\"salary\".",
     rule(A(leaf("f.last_memo", "contains_any", ["invest", "profit"]), leaf("f.last_out_memo", "neq", "salary")),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("c-reset-method-mins-reset",
     "Decline it as an account takeover, freeze the account, and don't check any further rules, when both the "
     "method used for this customer's latest earlier password reset was \"SMS_OTP\" and that latest earlier "
     "password reset of theirs was 20 minutes ago or less.",
     rule(A(leaf("f.last_reset_method", "eq", "SMS_OTP"), leaf("f.mins_since_reset", "lte", 20)), "DECLINE",
          "ACCOUNT_TAKEOVER", T, T)),
    ("c-device-change-new-device",
     "Hold it for the analysts as an account takeover and keep checking the rest if both this customer's latest "
     "earlier device change was less than 30 minutes ago and the new device recorded on that latest earlier device "
     "change is one of these: \"D-9\", \"D-10\".",
     rule(A(leaf("f.mins_since_device_change", "lt", 30), leaf("f.new_device", "in", ["D-9", "D-10"])), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("c-login-recent-not-fail",
     "Approve it with no fraud reason and keep checking the rest when both this customer's latest earlier "
     "successful login was 5 minutes ago or less and it is not the case that their latest earlier failed login was "
     "less than 60 minutes ago.",
     rule(A(leaf("f.mins_since_login", "lte", 5), N(leaf("f.mins_since_fail", "lt", 60))), "APPROVE", "NONE")),

    # ------------------------------------------------------------------ outgoing-payment features
    ("c-dormant-minsout-simswap",
     f"Decline it as a dormant reactivation and keep checking the rest when three things are true: this customer "
     f"was last active 180 days or more before tonight; the latest earlier {OUT4_ONE} of the same account was more "
     f"than 10000 minutes ago; and the latest earlier SIM swap of this customer was 1440 minutes ago or less.",
     rule(A(leaf("event.customer.last_active_days", "gte", 180), leaf("f.mins_since_out", "gt", 10000),
            leaf("f.mins_since_sim_swap", "lte", 1440)), "DECLINE", "DORMANT_REACTIVATION")),
    ("c-outcnt60-outcount10",
     f"Hold it for the analysts as mule activity and keep checking the rest if both the same account made 12 or "
     f"more {OUT4} in the 60 minutes before this one, this payment not counted, and it made 4 or more {OUT4} in "
     f"the 10 minutes before this one, again not counting this payment.",
     rule(A(leaf("f.out_cnt_60m", "gte", 12), leaf("f.out_count_10m", "gte", 4)), "HOLD", "MULE_ACTIVITY")),
    ("c-amount-and-outcount20-or-25",
     f"Decline it as an account takeover and keep checking the rest when both the amount is 10000 Taka or more and "
     f"either the same account made 5 or more {OUT4} in the 20 minutes before this one, or it made 6 or more "
     f"{OUT4} in the 25 minutes before this one, the current payment not counting either way.",
     rule(A(leaf("event.amount", "gte", 10000),
            O(leaf("f.out_count_20m", "gte", 5), leaf("f.out_count_25m", "gte", 6))), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("c-outnewsum90-isnew",
     "Hold it for the analysts as a social engineering scam and keep checking the rest. It applies when both the "
     "amounts of the same account's earlier transfers whose date of first paying the payee was missing or null, in "
     "the 90 minutes before this one, this transfer not counting, come to 50000 Taka or more, and this is a "
     "transfer to a payee this customer has never paid before.",
     rule(A(leaf("f.out_new_sum_90m", "gte", 50000), leaf("counterparty.is_new", "eq", T)), "HOLD",
          "SOCIAL_ENGINEERING_SCAM")),
    ("c-outsum30-inc-vs-exc",
     f"Decline it as mule activity and keep checking the rest if both the total of the same account's {OUT4} in "
     f"the 30 minutes before this one, with this payment counted too if it qualifies, is 200000 Taka or more, and "
     f"the total of its earlier {OUT4} in the 30 minutes before this one, this payment not counted, is less than "
     f"20000 Taka.",
     rule(A(leaf("f.out_sum_30m_inc", "gte", 200000), leaf("f.out_sum_30m", "lt", 20000)), "DECLINE",
          "MULE_ACTIVITY")),
    ("c-outsum15-or-60-and-90",
     f"Hold it for the analysts as an account takeover and keep checking the rest when either the total of the "
     f"same account's {OUT4} in the 15 minutes before this one, the current one not counting, is more than 50000 "
     f"Taka, or both the total of its {OUT4} in the 60 minutes before this one, not counting this one, is 100000 "
     f"Taka or more and the total of its {OUT4} in the 90 minutes before this one, not counting this one, is less "
     f"than 150000 Taka.",
     rule(O(leaf("f.out_sum_15m", "gt", 50000),
            A(leaf("f.out_sum_60m", "gte", 100000), leaf("f.out_sum_90m", "lt", 150000))), "HOLD",
          "ACCOUNT_TAKEOVER")),
    ("c-trmax60-rtgs-bank",
     "Decline it as a social engineering scam and keep checking the rest when all of these are true: the largest "
     "amount among the same account's earlier transfers in the 60 minutes before this event, this one not counted, "
     "is 100000 Taka or more; it's sent by RTGS; and the payee's bank is one of these: \"Northgate Bank\", "
     "\"Riverside Bank\".",
     rule(A(leaf("f.tr_max_60m", "gte", 100000), leaf("event.rail", "eq", "RTGS"),
            leaf("event.counterparty.bank", "in", ["Northgate Bank", "Riverside Bank"])), "DECLINE",
          "SOCIAL_ENGINEERING_SCAM")),

    # ------------------------------------------------------------------ built-in facts
    ("c-builtin-pct-hour-range",
     "Hold it for the analysts as a social engineering scam and keep checking the rest when all three are true: "
     "this amount, taken as a whole percentage of the customer's average monthly outgoing amount, is 300 or more; "
     "the hour a clock in Dhaka showed when this happened is 1 or more; and the hour a clock in Dhaka showed when "
     "this happened is less than 5.",
     rule(A(leaf("txn.amount_pct_of_monthly_avg", "gte", 300), leaf("txn.hour", "gte", 1), leaf("txn.hour", "lt", 5)),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("c-builtin-geo-firstseen-benef",
     "Decline it as a social engineering scam and keep checking the rest when all of these are true: whether this "
     "was made in the customer's usual city or district is false; this customer first paid this payee 7 days ago "
     "or less, counted on a calendar in Dhaka; and the full minutes that had passed since this customer last added "
     "this payee as a beneficiary are less than 60.",
     rule(A(leaf("txn.geo_is_home", "eq", F), leaf("counterparty.first_seen_days", "lte", 7),
            leaf("counterparty.mins_since_beneficiary_add", "lt", 60)), "DECLINE", "SOCIAL_ENGINEERING_SCAM")),

    # ------------------------------------------------------------------ nested groups
    ("c-nest4-cashout-mule",
     "Here's a long one, so stay with me: decline it as mule activity, freeze the account, and don't check any "
     "further rules. It applies when both the event is an MFS cash-out and any one of these is true: the amount is "
     "40000 Taka or more; or both the customer's account was opened less than 60 days ago and either the customer "
     "is in the business segment or the MFS agent who paid the cash out is one of these: \"AG-5\", \"AG-6\".",
     rule(A(leaf("event.type", "eq", "MFS_CASHOUT"),
            O(leaf("event.amount", "gte", 40000),
              A(leaf("event.customer.account_age_days", "lt", 60),
                O(leaf("event.customer.segment", "eq", "BUSINESS"), leaf("event.agent_id", "in", ["AG-5", "AG-6"]))))),
          "DECLINE", "MULE_ACTIVITY", T, T)),
    ("c-nest3-remit-not-salary",
     "Hold it for the analysts with no fraud reason and keep checking the rest when either the country the "
     "incoming remittance came from is one of these: \"AE\", \"MY\", or both the amount is 100000 Taka or more and "
     "it is not the case that whoever paid the salary is one of these: \"Acme Ltd\", \"Delta Corp\".",
     rule(O(leaf("event.source_country", "in", ["AE", "MY"]),
            A(leaf("event.amount", "gte", 100000), N(leaf("event.source", "in", ["Acme Ltd", "Delta Corp"])))),
          "HOLD", "NONE")),
    ("c-nest3-card-merchant",
     "Decline it as card testing and keep checking the rest when either the merchant is one of these: \"M-404\", "
     "\"M-405\", or all of these are true: the card used is \"C-1\"; the merchant's category is something other "
     "than \"TRAVEL\"; and either the amount is less than 20 Taka or 6 or more earlier card payments of the same "
     "card fall in the 15 minutes before this one, the current payment not counted.",
     rule(O(leaf("event.merchant.id", "in", ["M-404", "M-405"]),
            A(leaf("event.card_id", "eq", "C-1"), leaf("event.merchant.category", "neq", "TRAVEL"),
              O(leaf("event.amount", "lt", 20), leaf("f.card_txn_15m", "gte", 6)))),
          "DECLINE", "CARD_TESTING")),

    # ------------------------------------------------------------------ event fields
    ("c-device-change-event-fields",
     "Hold it for the analysts as an account takeover and keep checking the rest when all of these are true: the "
     "event is a device change; the device before the change is missing or null; and the device after the change "
     "is one of these: \"D-1\", \"D-2\".",
     rule(A(leaf("event.type", "eq", "DEVICE_CHANGE"), leaf("event.old_device_id", "is_missing"),
            leaf("event.new_device_id", "in", ["D-1", "D-2"])), "HOLD", "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ undefined (missing) facts
    ("c-failed90-UNDEFINED",
     "Long night, I know. If this customer failed to log in 3 or more times in the 90 minutes before this event, "
     "the current event not counting, then decline it as an account takeover and keep checking the rest.",
     rule(leaf(U, "gte", 3), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("c-cardmax120-exc-UNDEFINED",
     "Hold it for the analysts as card testing and keep checking the rest when the largest amount among the "
     "earlier card payments of the same card in the 120 minutes before this one, this payment not counted, is "
     "40000 Taka or more.",
     rule(leaf(U, "gte", 40000), "HOLD", "CARD_TESTING")),
    ("c-senders15-exc-UNDEFINED",
     "Decline it as mule activity and keep checking the rest when both 2 or more different accounts sent earlier "
     "transfers to the same payee account in the 15 minutes before this one, the current transfer not counting, "
     "and the rail is INTERNAL.",
     rule(A(leaf(U, "gte", 2), leaf("event.rail", "eq", "INTERNAL")), "DECLINE", "MULE_ACTIVITY")),
    ("c-score-or-outcount45-UNDEFINED",
     f"Decline it as an account takeover and keep checking the rest if either this customer's behavioural risk "
     f"score is more than 80 or the same account made 3 or more {OUT4} in the 45 minutes before this one, this "
     f"payment not counted.",
     rule(O(leaf(U, "gt", 80), leaf(U, "gte", 3)), "DECLINE", "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ typed values
    ("c-type-isnew-string",
     "Approve it with no fraud reason and keep checking the rest if whether this is a transfer to a payee this "
     "customer has never paid before equals the string \"true\".",
     rule(leaf("counterparty.is_new", "eq", "true"), "APPROVE", "NONE")),
    ("c-type-refseq-string",
     "Hold it for the analysts with no fraud reason and keep checking the rest when both the analysts' verdict is "
     "FRAUD and the seq of the earlier event that verdict concerns equals the string \"42\".",
     rule(A(leaf("event.verdict", "eq", "FRAUD"), leaf("event.ref_seq", "eq", "42")), "HOLD", "NONE")),

    # ------------------------------------------------------------------ empty lists / groups
    ("c-empty-contains-payee-name",
     "Decline it as a social engineering scam and don't check any further rules if the payee's name contains any "
     "of an empty list of values, ignoring case, which is never true.",
     rule(leaf("event.counterparty.name", "contains_any", []), "DECLINE", "SOCIAL_ENGINEERING_SCAM", F, T)),
    ("c-empty-any-inside-any",
     "Hold it for the analysts as an account takeover and keep checking the rest when either the saved payee's "
     "name contains any of these, ignoring case: \"helpdesk\", or any one of an empty list of conditions is met, "
     "which is never true.",
     rule(O(leaf("event.beneficiary.name", "contains_any", ["helpdesk"]), O()), "HOLD", "ACCOUNT_TAKEOVER")),
]
