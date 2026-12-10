"""Blind set 4: 45 rule texts written WITHOUT reading rulebased.py, in the desk's register (Rule Language §1.7).

Emphasis on what the earlier sets touch least: rarely used features, windows that look plausible but are not in the
keyword table (must be undefined), include-current traps, event fields, typed values, empty groups, deep nesting.
"""
U = "undefined"


def L(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def A(*c):
    return {"all": list(c)}


def O(*c):
    return {"any": list(c)}


def N(c):
    return {"not": c}


def R(when, decision, reason, freeze=False, stop=False):
    return {"when": when, "decision": decision, "reason": reason, "freeze": freeze, "stop": stop}


BLIND4 = [
    # --- MFS cash-out features: key and window ---
    ("If this account made 3 or more MFS cash-outs in the 10 minutes before this one, decline it as mule activity "
     "and keep checking the rest.",
     R(L("f.cashouts_10m", "gte", 3), "DECLINE", "MULE_ACTIVITY")),
    ("If the customer made 4 or more MFS cash-outs in the 60 minutes before this one, hold it for the analysts as "
     "mule activity and keep checking the rest.",
     R(L("f.cash_count_60m", "gte", 4), "HOLD", "MULE_ACTIVITY")),
    ("If this account made 3 or more MFS cash-outs in the 30 minutes before this one, decline it as mule activity "
     "and keep checking the rest.",
     R(L(U, "gte", 3), "DECLINE", "MULE_ACTIVITY")),
    ("If the number of different MFS agents this account used for MFS cash-outs in the 90 minutes before this one, "
     "not counting this cash-out, is 3 or more, decline it as mule activity and keep checking the rest.",
     R(L(U, "gte", 3), "DECLINE", "MULE_ACTIVITY")),
    ("If the MFS agent who paid the cash out is \"AG-9\", decline it as mule activity, freeze the account, and don't "
     "check any further rules.",
     R(L("event.agent_id", "eq", "AG-9"), "DECLINE", "MULE_ACTIVITY", True, True)),
    # --- login / device features ---
    ("Hold it for the analysts as an account takeover and keep checking the rest when the customer logged in from 3 "
     "or more different devices in the 60 minutes before this event.",
     R(L("f.devices_60m", "gte", 3), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If there were 2 or more failed logins on this device in the 30 minutes before this one, decline it as an "
     "account takeover and don't check any further rules.",
     R(L("f.dev_fail_30m", "gte", 2), "DECLINE", "ACCOUNT_TAKEOVER", False, True)),
    ("If there were 2 or more failed logins on this device in the 60 minutes before this one, decline it as an "
     "account takeover and don't check any further rules.",
     R(L(U, "gte", 2), "DECLINE", "ACCOUNT_TAKEOVER", False, True)),
    ("If the customer's last successful login was 5 minutes ago or less and their last failed login was 10 minutes "
     "ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
     R(A(L("f.mins_since_login", "lte", 5), L("f.mins_since_fail", "lte", 10)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If the new device from the customer's latest device change is \"D-77\", decline it as an account takeover and "
     "keep checking the rest.",
     R(L("f.new_device", "eq", "D-77"), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("If the device used for this transfer is \"D-ff02\" and 2 or more different customers logged in or made "
     "transfers on this device in the 60 minutes before this one, decline it as an account takeover and keep "
     "checking the rest.",
     R(A(L("event.device_id", "eq", "D-ff02"), L("f.dev_people_60m", "gte", 2)), "DECLINE", "ACCOUNT_TAKEOVER")),
    ("If 2 or more earlier transfers or MFS cash-outs of 10000 Taka or more were made from this device in the 60 "
     "minutes before this one, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.dev_big_60m", "gte", 2), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If the method of the customer's latest password reset is one of these: \"CALL_CENTER\", \"BRANCH\", and their "
     "SIM was swapped 120 minutes ago or less, decline it as an account takeover, freeze the account, and don't "
     "check any further rules.",
     R(A(L("f.last_reset_method", "in", ["CALL_CENTER", "BRANCH"]), L("f.mins_since_sim_swap", "lte", 120)),
       "DECLINE", "ACCOUNT_TAKEOVER", True, True)),
    # --- sums, maxima, minutes since ---
    ("If the total amount of the customer's earlier transfers or logins in the 60 minutes before this one is 100000 "
     "Taka or more, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.cust_amt_60m", "gte", 100000), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If this account sent a total of 50000 Taka or more in transfers to payees it had never paid before, in the 90 "
     "minutes before this one, decline it as mule activity and keep checking the rest.",
     R(L("f.out_new_sum_90m", "gte", 50000), "DECLINE", "MULE_ACTIVITY")),
    ("If the largest transfer this account made in the 60 minutes before this one was more than 40000 Taka, hold it "
     "for the analysts as an account takeover and keep checking the rest.",
     R(L("f.tr_max_60m", "gt", 40000), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If the largest transfer this account made in the 30 minutes before this one was more than 40000 Taka, decline "
     "it as mule activity and keep checking the rest.",
     R(L(U, "gt", 40000), "DECLINE", "MULE_ACTIVITY")),
    ("If 2 or more bill payments were made from this account in the 20 minutes before this one, decline it as card "
     "testing and keep checking the rest.",
     R(L("f.bills_20m", "gte", 2), "DECLINE", "CARD_TESTING")),
    ("If the same card was used for 2 or more earlier card payments in the 15 minutes before this one, hold it for "
     "the analysts as card testing and keep checking the rest.",
     R(L("f.card_txn_15m", "gte", 2), "HOLD", "CARD_TESTING")),
    ("If the same card was used for 3 or more earlier card payments in the 20 minutes before this one, decline it as "
     "card testing and keep checking the rest.",
     R(L(U, "gte", 3), "DECLINE", "CARD_TESTING")),
    ("If the largest card payment on this card in the 120 minutes before this one, counting this payment, is 50000 "
     "Taka or more, decline it as card testing, freeze the account, and don't check any further rules.",
     R(L("f.card_max_120m", "gte", 50000), "DECLINE", "CARD_TESTING", True, True)),
    ("If this account sent outgoing payments (transfers, MFS cash-outs, card payments or bill payments) totalling "
     "80000 Taka or more in the 90 minutes before this one, hold it for the analysts as an account takeover and keep "
     "checking the rest.",
     R(L("f.out_sum_90m", "gte", 80000), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If this account's latest outgoing payment (a transfer, MFS cash-out, card payment or bill payment) was 2 "
     "minutes ago or less, hold it for the analysts as card testing and keep checking the rest.",
     R(L("f.mins_since_out", "lte", 2), "HOLD", "CARD_TESTING")),
    ("If this account made 3 or more transfers in the 10 minutes before this one, decline it as mule activity and "
     "keep checking the rest.",
     R(L(U, "gte", 3), "DECLINE", "MULE_ACTIVITY")),
    ("If this account made at least 2 outgoing payments (transfers, MFS cash-outs, card payments or bill payments) "
     "in the 25 minutes before this one, and it sent a total of 20000 Taka or more in outgoing payments (transfers, "
     "MFS cash-outs, card payments or bill payments) in the 15 minutes before this one, hold it for the analysts as "
     "an account takeover and keep checking the rest.",
     R(A(L("f.out_count_25m", "gte", 2), L("f.out_sum_15m", "gte", 20000)), "HOLD", "ACCOUNT_TAKEOVER")),
    # --- payee ---
    ("If 4 or more different accounts sent transfers to this payee's account in the 30 minutes before this one, "
     "counting this transfer, decline it as mule activity, freeze the account, and don't check any further rules.",
     R(L("f.cp_senders_30m", "gte", 4), "DECLINE", "MULE_ACTIVITY", True, True)),
    ("If the memo of this account's latest earlier transfer contains any of these, ignoring case: \"loan\", \"ধার\", "
     "decline it as a social engineering scam and keep checking the rest.",
     R(L("f.last_memo", "contains_any", ["loan", "ধার"]), "DECLINE", "SOCIAL_ENGINEERING_SCAM")),
    ("If the customer first paid this payee 365 days ago or more, approve it with no fraud reason and don't check any "
     "further rules.",
     R(L("counterparty.first_seen_days", "gte", 365), "APPROVE", "NONE", False, True)),
    ("If the date this customer first paid this payee is missing or null and the rail is one of these: \"NPSB\", "
     "\"BEFTN\", hold it for the analysts as mule activity and keep checking the rest.",
     R(A(L("event.counterparty.first_seen", "is_missing"), L("event.rail", "in", ["NPSB", "BEFTN"])),
       "HOLD", "MULE_ACTIVITY")),
    ("If the transfer is sent by RTGS and the payee's bank is something other than \"Byte City Bank\", hold it for "
     "the analysts as mule activity and keep checking the rest.",
     R(A(L("event.rail", "eq", "RTGS"), L("event.counterparty.bank", "neq", "Byte City Bank")),
       "HOLD", "MULE_ACTIVITY")),
    ("If the payee's name contains any of these, ignoring case: \"traders\", \"enterprise\", and the bank's analysts "
     "have confirmed the payee as a fraudster, decline it as mule activity, freeze the account, and don't check any "
     "further rules.",
     R(A(L("event.counterparty.name", "contains_any", ["traders", "enterprise"]),
         L("counterparty.confirmed_fraud", "eq", True)), "DECLINE", "MULE_ACTIVITY", True, True)),
    ("If whether the analysts have confirmed this payee as a fraudster is false, and this customer added the payee "
     "as a beneficiary 5 minutes ago or less, hold it for the analysts as a social engineering scam and keep checking "
     "the rest.",
     R(A(L("counterparty.confirmed_fraud", "eq", False), L("counterparty.mins_since_beneficiary_add", "lte", 5)),
       "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    # --- customer / event fields / built-ins ---
    ("If what the customer could still spend from the account just before this event is less than 5000 Taka and the "
     "amount is more than 4000 Taka, hold it for the analysts as an account takeover and keep checking the rest.",
     R(A(L("account.balance", "lt", 5000), L("event.amount", "gt", 4000)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If the account was opened 30 days ago or less and the customer is a student, decline it as mule activity and "
     "keep checking the rest.",
     R(A(L("event.customer.account_age_days", "lte", 30), L("event.customer.segment", "eq", "STUDENT")),
       "DECLINE", "MULE_ACTIVITY")),
    ("If the customer's average monthly outgoing amount is 0 and the amount is 1000 Taka or more, hold it for the "
     "analysts as a dormant reactivation and keep checking the rest.",
     R(A(L("event.customer.avg_monthly_out", "eq", 0), L("event.amount", "gte", 1000)),
       "HOLD", "DORMANT_REACTIVATION")),
    ("If the event was made in the customer's home city or district, approve it with no fraud reason and keep "
     "checking the rest.",
     R(L("txn.geo_is_home", "eq", True), "APPROVE", "NONE")),
    ("If the place this event was made is none of these: \"Dhaka\", \"Chattogram\", and the customer's home city is "
     "\"Dhaka\", hold it for the analysts as an account takeover and keep checking the rest.",
     R(A(L("event.geo", "not_in", ["Dhaka", "Chattogram"]), L("event.customer.home_geo", "eq", "Dhaka")),
       "HOLD", "ACCOUNT_TAKEOVER")),
    ("If the merchant's category is one of these: \"GIFT_CARDS\", \"CRYPTO\", and the card was used online, decline "
     "it as card testing and keep checking the rest.",
     R(A(L("event.merchant.category", "in", ["GIFT_CARDS", "CRYPTO"]), L("event.entry_mode", "eq", "ONLINE")),
       "DECLINE", "CARD_TESTING")),
    ("If the kind of bill is not equal to \"ELECTRICITY\" and the amount is more than 20000 Taka, hold it for the "
     "analysts as a social engineering scam and keep checking the rest.",
     R(A(L("event.biller_category", "neq", "ELECTRICITY"), L("event.amount", "gt", 20000)),
       "HOLD", "SOCIAL_ENGINEERING_SCAM")),
    ("If the hour on a clock in Dhaka when this happened is less than 5 and the amount is at least 250 percent of "
     "the customer's average monthly outgoing amount, hold it for the analysts as an account takeover and keep "
     "checking the rest.",
     R(A(L("txn.hour", "lt", 5), L("txn.amount_pct_of_monthly_avg", "gte", 250)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If either the amount equals the string \"5000\" or the customer's segment is \"GENERAL\", decline it as card "
     "testing and keep checking the rest.",
     R(O(L("event.amount", "eq", "5000"), L("event.customer.segment", "eq", "GENERAL")), "DECLINE", "CARD_TESTING")),
    ("If the memo is something other than \"\", hold it for the analysts with no fraud reason and keep checking the "
     "rest.",
     R(L("event.memo", "neq", ""), "HOLD", "NONE")),
    # --- undefined under not, empty groups, nesting ---
    ("If it is not the case that the customer's credit score is 700 or more, hold it for the analysts as an account "
     "takeover and keep checking the rest.",
     R(N(L(U, "gte", 700)), "HOLD", "ACCOUNT_TAKEOVER")),
    ("If any one of an empty list of conditions is met, which is never true, decline it as card testing and keep "
     "checking the rest.",
     R(O(), "DECLINE", "CARD_TESTING")),
    ("Decline it as an account takeover and keep checking the rest if all of these are true: the amount is more "
     "than 10000 Taka; either the customer's SIM was swapped 30 minutes ago or less or their password was reset 30 "
     "minutes ago or less; and it is not the case that both this is an internal transfer and the customer first "
     "paid this payee 100 days ago or more.",
     R(A(L("event.amount", "gt", 10000),
         O(L("f.mins_since_sim_swap", "lte", 30), L("f.mins_since_reset", "lte", 30)),
         N(A(L("event.rail", "eq", "INTERNAL"), L("counterparty.first_seen_days", "gte", 100)))),
       "DECLINE", "ACCOUNT_TAKEOVER")),
]
