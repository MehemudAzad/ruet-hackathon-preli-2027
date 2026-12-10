"""Third blind set of rule texts for the English -> rule compiler, written without looking at its code.

Same format as stress/blind_corpus.py and stress/blind2_corpus.py: (tag, text, expected compiled rule).
Style: imitates the Night 0 examples of Rule Language §1.7 (R-ATO-02 said twice, R-ATO-03) as closely as possible:
a risk officer speaking plainly, outcome first or last, one or two sentences, nothing extra. Realistic rules the
desk would push live, 2-4 conditions each. Expected translations come only from the keyword table (§2) and
§1.3-1.5. Anything the table does not define is written as U = "undefined" (a missing fact).
Contains 3 undefined facts, 2 "not" groups and 2 nested any-inside-all groups.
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

BLIND3 = [
    # ------------------------------------------------------------------ account takeover
    ("d-ato-sim-reset-newpayee",
     "If the customer's SIM was swapped 30 minutes ago or less, and their latest password reset was 30 minutes ago "
     "or less, and it's a transfer to a payee they have never paid before, then decline it as an account takeover, "
     "freeze the account, and don't check any further rules.",
     rule(A(leaf("f.mins_since_sim_swap", "lte", 30), leaf("f.mins_since_reset", "lte", 30),
            leaf("counterparty.is_new", "eq", T)), "DECLINE", "ACCOUNT_TAKEOVER", T, T)),
    ("d-ato-failed20-devchange",
     "Hold it for the analysts as an account takeover and keep checking the rest when the customer has failed to "
     "log in 3 or more times in the 20 minutes before this event and their latest device change was 15 minutes ago "
     "or less.",
     rule(A(leaf("f.failed_logins_20m", "gte", 3), leaf("f.mins_since_device_change", "lte", 15)),
          "HOLD", "ACCOUNT_TAKEOVER")),
    ("d-ato-devices60-pct",
     "If the customer's logins in the 60 minutes before this event came from 3 or more different devices, and "
     "the amount as a percentage of their average monthly outgoing amount is 300 or more, decline it as an account "
     "takeover and keep checking the rest.",
     rule(A(leaf("f.devices_60m", "gte", 3), leaf("txn.amount_pct_of_monthly_avg", "gte", 300)),
          "DECLINE", "ACCOUNT_TAKEOVER")),
    ("d-ato-reset-callcenter-rtgs",
     "Decline it as an account takeover, freeze the account, and don't check any further rules when three things "
     "come together: the method of the customer's latest password reset is \"CALL_CENTER\", that reset was 60 "
     "minutes ago or less, and it's sent by RTGS.",
     rule(A(leaf("f.last_reset_method", "eq", "CALL_CENTER"), leaf("f.mins_since_reset", "lte", 60),
            leaf("event.rail", "eq", "RTGS")), "DECLINE", "ACCOUNT_TAKEOVER", T, T)),
    ("d-ato-devfail-devpeople",
     "If this device has had 4 or more failed logins in the 30 minutes before this event, and 3 or more different "
     "customers used this same device for logins or transfers in the 60 minutes before this event, hold it for the "
     "analysts as an account takeover and keep checking the rest.",
     rule(A(leaf("f.dev_fail_30m", "gte", 4), leaf("f.dev_people_60m", "gte", 3)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("d-ato-failed25-geo-false",
     "Decline it as an account takeover and keep checking the rest when the customer had 2 or more failed "
     "logins in the 25 minutes before this event, and whether this event was made in the customer's home city "
     "or district is false.",
     rule(A(leaf("f.failed_25m", "gte", 2), leaf("txn.geo_is_home", "eq", F)), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("d-ato-NOT-login-home",
     "Hold it for the analysts as an account takeover and keep checking the rest if the customer's latest failed "
     "login was 10 minutes ago or less, and it is not the case that both their latest successful login was 120 "
     "minutes ago or less and this event was made in their home city or district.",
     rule(A(leaf("f.mins_since_fail", "lte", 10),
            N(A(leaf("f.mins_since_login", "lte", 120), leaf("txn.geo_is_home", "eq", T)))),
          "HOLD", "ACCOUNT_TAKEOVER")),
    ("d-ato-out15-sim120",
     "If the account already sent 3 or more " + OUT4 + " in the 15 minutes before this one, and the customer's SIM "
     "was swapped 120 minutes ago or less, decline it as an account takeover, freeze the account, and don't check "
     "any further rules.",
     rule(A(leaf("f.out_count_15m", "gte", 3), leaf("f.mins_since_sim_swap", "lte", 120)),
          "DECLINE", "ACCOUNT_TAKEOVER", T, T)),
    ("d-ato-UNDEF-riskscore-benadd",
     "If the customer's login risk score is 70 or more and this payee was added as a beneficiary 20 minutes ago or "
     "less, decline it as an account takeover and keep checking the rest.",
     rule(A(leaf(U, "gte", 70), leaf("counterparty.mins_since_beneficiary_add", "lte", 20)),
          "DECLINE", "ACCOUNT_TAKEOVER")),
    ("d-ato-UNDEF-failed15-amount",
     "Hold it for the analysts as an account takeover and keep checking the rest if the customer has failed to log "
     "in 2 or more times in the 15 minutes before this event and the amount is 20000 Taka or more.",
     rule(A(leaf(U, "gte", 2), leaf("event.amount", "gte", 20000)), "HOLD", "ACCOUNT_TAKEOVER")),

    # ------------------------------------------------------------------ mule activity
    ("d-mule-senders15-inc-small",
     "If this payee account received transfers from 4 or more different accounts in the 15 minutes before this "
     "one, with this transfer counted as well, and the amount is less than 5000 Taka, hold it for the analysts as mule "
     "activity and keep checking the rest.",
     rule(A(leaf("f.senders_15m", "gte", 4), leaf("event.amount", "lt", 5000)), "HOLD", "MULE_ACTIVITY")),
    ("d-mule-sendcp60-inc-bank",
     "Decline it as mule activity, freeze the account, and don't check any further rules when this payee account "
     "received transfers from 8 or more different accounts in the 60 minutes before this one, with this transfer "
     "counted as well, and the payee's bank is one of these: \"Bank Asia\", \"Dhaka Bank\".",
     rule(A(leaf("f.senders_to_cp_60m", "gte", 8),
            leaf("event.counterparty.bank", "in", ["Bank Asia", "Dhaka Bank"])), "DECLINE", "MULE_ACTIVITY", T, T)),
    ("d-mule-payers60-exc-firstseen",
     "If this payee account received transfers from 5 or more different accounts in the 60 minutes before this "
     "one, leaving this transfer out of the count, and the customer first paid this payee 1 day ago or less, hold it for "
     "the analysts as mule activity and keep checking the rest.",
     rule(A(leaf("f.payers_60m", "gte", 5), leaf("counterparty.first_seen_days", "lte", 1)),
          "HOLD", "MULE_ACTIVITY")),
    ("d-mule-NEST-cashcount-agents-cashmax",
     "Decline it as mule activity and keep checking the rest when the customer took 2 or more MFS cash-outs in the "
     "60 minutes before this one, and either this account's MFS cash-outs in the 90 minutes before this one, with "
     "this cash-out counted as well, went through 3 or more different MFS agents, or the biggest MFS cash-out "
     "this account had in the 45 minutes before this one, leaving this cash-out out, is 20000 Taka or "
     "more.",
     rule(A(leaf("f.cash_count_60m", "gte", 2),
            O(leaf("f.agents_90m", "gte", 3), leaf("f.cash_max_45m", "gte", 20000))), "DECLINE", "MULE_ACTIVITY")),
    ("d-mule-cashouts10-student-band",
     "If this account had 2 or more MFS cash-outs in the 10 minutes before this one, and the customer is a "
     "student, and their age band is 18-25, hold it for the analysts as mule activity and keep checking the rest.",
     rule(A(leaf("f.cashouts_10m", "gte", 2), leaf("event.customer.segment", "eq", "STUDENT"),
            leaf("event.customer.age_band", "eq", "18-25")), "HOLD", "MULE_ACTIVITY")),
    ("d-mule-devbig-young-account",
     "Decline it as mule activity and keep checking the rest if this device carried 2 or more transfers or MFS cash-outs, "
     "each of 10000 Taka or more, in the 60 minutes before this one, and the account was opened less than "
     "60 days ago.",
     rule(A(leaf("f.dev_big_60m", "gte", 2), leaf("event.customer.account_age_days", "lt", 60)),
          "DECLINE", "MULE_ACTIVITY")),
    ("d-mule-outnew90-benadd",
     "If the transfers from this account to payees it was paying for the first time, in the 90 minutes before this "
     "one, come to a total of more than 150000 Taka, and this payee was added as a beneficiary 60 minutes ago or less, hold "
     "it for the analysts as mule activity and keep checking the rest.",
     rule(A(leaf("f.out_new_sum_90m", "gt", 150000), leaf("counterparty.mins_since_beneficiary_add", "lte", 60)),
          "HOLD", "MULE_ACTIVITY")),
    ("d-mule-custamt-segments",
     "Hold it for the analysts as mule activity and keep checking the rest when the customer's transfers and logins "
     "in the 60 minutes before this one carry a total amount of 100000 Taka or more, and the "
     "customer's segment is one of these: student, expat family.",
     rule(A(leaf("f.cust_amt_60m", "gte", 100000),
            leaf("event.customer.segment", "in", ["STUDENT", "EXPAT_FAMILY"])), "HOLD", "MULE_ACTIVITY")),
    ("d-mule-UNDEF-distinct-payees-trmax",
     "If this account sent transfers to 4 or more different payees in the 30 minutes before this one, and the "
     "largest earlier transfer from this account in the 60 minutes before this one is 40000 Taka or more, decline "
     "it as mule activity and keep checking the rest.",
     rule(A(leaf(U, "gte", 4), leaf("f.tr_max_60m", "gte", 40000)), "DECLINE", "MULE_ACTIVITY")),
    ("d-mule-NOT-rail-business",
     "Hold it for the analysts as mule activity and keep checking the rest if this payee account received "
     "transfers from 3 or more different accounts in the 30 minutes before this one, with this transfer counted as well, and it "
     "is not the case that either it's sent by RTGS or the customer is a business customer.",
     rule(A(leaf("f.cp_senders_30m", "gte", 3),
            N(O(leaf("event.rail", "eq", "RTGS"), leaf("event.customer.segment", "eq", "BUSINESS")))),
          "HOLD", "MULE_ACTIVITY")),

    # ------------------------------------------------------------------ social engineering scam
    ("d-se-newpayee-amount-memo",
     "If it's a transfer to a payee the customer has never paid before, and the amount is 25000 Taka or more, and "
     "the memo contains any of these, ignoring case: \"customs\", \"parcel\", \"lottery\", hold it for the analysts "
     "as a social engineering scam and keep checking the rest.",
     rule(A(leaf("counterparty.is_new", "eq", T), leaf("event.amount", "gte", 25000),
            leaf("event.memo", "contains_any", ["customs", "parcel", "lottery"])),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("d-se-elderly-smsotp-amount",
     "Decline it as a social engineering scam and keep checking the rest when three things come together: the "
     "customer is elderly, the method of their latest password reset is \"SMS_OTP\", and the amount is 50000 Taka "
     "or more.",
     rule(A(leaf("event.customer.segment", "eq", "ELDERLY"), leaf("f.last_reset_method", "eq", "SMS_OTP"),
            leaf("event.amount", "gte", 50000)), "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("d-se-benadd-lastoutmemo",
     "If this payee was added as a beneficiary 15 minutes ago or less, and the memo of this account's latest "
     "earlier transfer or MFS cash-out contains any of these, ignoring case: \"police\", \"arrest\", decline it as a "
     "social engineering scam, freeze the account, and don't check any further rules.",
     rule(A(leaf("counterparty.mins_since_beneficiary_add", "lte", 15),
            leaf("f.last_out_memo", "contains_any", ["police", "arrest"])),
          "DECLINE", "SOCIAL_ENGINEERING_SCAM", T, T)),
    ("d-se-pct-lastmemo",
     "Hold it for the analysts as a social engineering scam and keep checking the rest if the amount as a "
     "percentage of the customer's average monthly outgoing amount is more than 250, and the memo written on "
     "the previous transfer from this account contains any of these, ignoring case: \"refund\", \"KYC\".",
     rule(A(leaf("txn.amount_pct_of_monthly_avg", "gt", 250), leaf("f.last_memo", "contains_any", ["refund", "KYC"])),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("d-se-confirmed-rail",
     "If the bank's analysts have confirmed this payee as a fraudster, and the rail is one of these: NPSB, BEFTN, "
     "decline it as a social engineering scam, freeze the account, and don't check any further rules.",
     rule(A(leaf("counterparty.confirmed_fraud", "eq", T), leaf("event.rail", "in", ["NPSB", "BEFTN"])),
          "DECLINE", "SOCIAL_ENGINEERING_SCAM", T, T)),
    ("d-se-NEST-aged60-any",
     "Hold it for the analysts as a social engineering scam and keep checking the rest when the customer is aged 60 "
     "or more and any one of these is true: the hour on a clock in Dhaka is less than 6; the memo contains any of "
     "these, ignoring case: \"urgent\"; or both it's a transfer to a payee they have never paid before and the "
     "amount is 30000 Taka or more.",
     rule(A(leaf("event.customer.age_band", "eq", "60+"),
            O(leaf("txn.hour", "lt", 6), leaf("event.memo", "contains_any", ["urgent"]),
              A(leaf("counterparty.is_new", "eq", T), leaf("event.amount", "gte", 30000)))),
          "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("d-se-benadd-memo-missing",
     "If this payee was added as a beneficiary 10 minutes ago or less, the memo is missing or null, and the amount "
     "is 40000 Taka or more, hold it for the analysts as a social engineering scam and keep checking the rest.",
     rule(A(leaf("counterparty.mins_since_beneficiary_add", "lte", 10), leaf("event.memo", "is_missing"),
            leaf("event.amount", "gte", 40000)), "HOLD", "SOCIAL_ENGINEERING_SCAM")),

    # ------------------------------------------------------------------ card testing
    ("d-ct-smallcard-online",
     "Decline it as card testing, freeze the account, and don't check any further rules if this card made 3 or more "
     "card payments, each for 100 Taka or less, in the 10 minutes before this one, and the card was used online for this "
     "payment.",
     rule(A(leaf("f.small_card_10m", "gte", 3), leaf("event.entry_mode", "eq", "ONLINE")),
          "DECLINE", "CARD_TESTING", T, T)),
    ("d-ct-card5-country-none",
     "If this card was used for 4 or more card payments in the 5 minutes before this one, and the merchant's "
     "country is none of these: \"BD\", hold it for the analysts as card testing and keep checking the rest.",
     rule(A(leaf("f.card_cnt_5m", "gte", 4), leaf("event.merchant.country", "not_in", ["BD"])),
          "HOLD", "CARD_TESTING")),
    ("d-ct-cardmax30-card10-amount",
     "Decline it as card testing and keep checking the rest when three things come together: the highest amount "
     "among this card's card payments in the 30 minutes before this one, leaving this payment out, is less than 50 Taka; "
     "this card made 2 or more card payments in the 10 minutes before this one; and the amount is more than 15000 "
     "Taka.",
     rule(A(leaf("f.card_max_30m", "lt", 50), leaf("f.card_count_10m", "gte", 2), leaf("event.amount", "gt", 15000)),
          "DECLINE", "CARD_TESTING")),
    ("d-ct-card30-card15-category",
     "Hold it for the analysts as card testing and keep checking the rest if this card made 5 or more card payments "
     "in the 30 minutes before this one, and 3 or more card payments in the 15 minutes before this one, and the "
     "merchant's category is one of these: \"DIGITAL_GOODS\", \"GAMING\".",
     rule(A(leaf("f.card_30m", "gte", 5), leaf("f.card_txn_15m", "gte", 3),
            leaf("event.merchant.category", "in", ["DIGITAL_GOODS", "GAMING"])), "HOLD", "CARD_TESTING")),
    ("d-ct-cardmax120-inc-pos",
     "If the highest amount among this card's card payments in the 120 minutes before this one, with this payment "
     "counted as well, is 60000 Taka or more, and the card was used at a point of sale, decline it as card testing and keep "
     "checking the rest.",
     rule(A(leaf("f.card_max_120m", "gte", 60000), leaf("event.entry_mode", "eq", "POS")),
          "DECLINE", "CARD_TESTING")),

    # ------------------------------------------------------------------ dormant reactivation
    ("d-dr-lastactive-sim-out60",
     "Decline it as a dormant reactivation, freeze the account, and don't check any further rules when three things "
     "come together: the customer was last active 365 or more days before tonight, their SIM was swapped 1440 "
     "minutes ago or less, and the account made 2 or more " + OUT4 + " in the 60 minutes before this one.",
     rule(A(leaf("event.customer.last_active_days", "gte", 365), leaf("f.mins_since_sim_swap", "lte", 1440),
            leaf("f.out_cnt_60m", "gte", 2)), "DECLINE", "DORMANT_REACTIVATION", T, T)),
    ("d-dr-lastactive-outsum30inc",
     "If the customer was last active 180 or more days before tonight, and this account's " + OUT4 + " in the 30 "
     "minutes before this one, with this one counted as well, come to a total of 80000 Taka or more, hold it for "
     "the analysts as a dormant reactivation and keep checking the rest.",
     rule(A(leaf("event.customer.last_active_days", "gte", 180), leaf("f.out_sum_30m_inc", "gte", 80000)),
          "HOLD", "DORMANT_REACTIVATION")),
    ("d-dr-lastactive-outsum60-balance",
     "Hold it for the analysts as a dormant reactivation and keep checking the rest if the customer was last active "
     "more than 90 days before tonight, this account's " + OUT4 + " in the 60 minutes before this one come to a "
     "total of more than 50000 Taka, and the balance the customer could still spend just before this event is less "
     "than 1000 Taka.",
     rule(A(leaf("event.customer.last_active_days", "gt", 90), leaf("f.out_sum_60m", "gt", 50000),
            leaf("account.balance", "lt", 1000)), "HOLD", "DORMANT_REACTIVATION")),
]
