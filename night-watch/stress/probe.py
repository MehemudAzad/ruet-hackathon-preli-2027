"""Print what the rule-based compiler makes of free phrasings (no expected answers: eyeball them)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.compiler.compile import RuleCompiler  # noqa: E402
from app.compiler.rulebased import compile_when  # noqa: E402

T = [
    "Hold it for the analysts as an account takeover and keep checking the rest when both of these are true: the customer failed to log in at least 2 times in the 45 minutes before this one, and the customer's SIM was swapped no more than 60 minutes ago.",
    "If the available balance just before this payment is less than 5000 Taka, decline it with no fraud reason and keep checking the rest.",
    "When the customer's account was opened less than 30 days ago and the amount is more than 20000 Taka, hold it for the analysts as mule activity, and keep checking the rest.",
    "Decline it as card testing and don't check any further rules if the card was used online and the merchant's category is one of these: \"GIFT_CARDS\", \"CRYPTO\".",
    "If the payee's account has received transfers from 5 or more different accounts in the 30 minutes before this one, counting this one, decline it as mule activity, freeze the account and don't check any further rules.",
    "If either the transfer goes over NPSB or the payee's bank is \"Eastern Bank\", hold it for the analysts with no fraud reason and keep checking the rest.",
    "Approve it with no fraud reason and don't check any further rules if the salary was paid by \"ACME Ltd\".",
    "If the remittance came from \"AE\", approve it with no fraud reason and keep checking the rest.",
    "If the customer's segment is not equal to STUDENT and it is not the case that the customer is aged 60 or more, approve it with no fraud reason and keep checking the rest.",
    "If this account's latest outgoing payment (a transfer, MFS cash-out, card payment or bill payment) was 1 minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
    "If the customer's most recent password reset was done by \"CALL_CENTER\" and the reset was 15 minutes ago or less, decline it as an account takeover and freeze the account. Don't check any further rules.",
    "If the bill is for \"ELECTRICITY\" and the amount is at least 10000 Taka, hold it for the analysts with no fraud reason and keep checking the rest.",
    "If the MFS agent is \"AG-77\", decline it as mule activity and keep checking the rest.",
    "If the largest MFS cash-out this account made in the 45 minutes before this one was 5000 Taka or more, and this customer made 3 or more MFS cash-outs in the 60 minutes before this one, decline it as mule activity and keep checking the rest.",
    "If the number of different devices this customer logged in from in the 60 minutes before this one is 2 or more, hold it for the analysts as an account takeover and keep checking the rest.",
    "If the rail is INTERNAL and the payee account is \"A-200\", approve it with no fraud reason and keep checking the rest.",
    "If the customer is in the 46-59 age band, hold it with no fraud reason and keep checking the rest.",
    "If the customer is a business customer, approve it with no fraud reason and keep checking the rest.",
    "If the customer's latest device change was 10 minutes ago or less and the device used is something other than \"D-1\", hold it for the analysts as an account takeover and keep checking the rest.",
    "If the card's merchant is \"M-9\" and the merchant's country is \"NG\", decline it as card testing and keep checking the rest.",
]
TABLE_WORDING = [
    "If the customer moved the account from an old device to a new one 20 minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
    "If the customer's SIM card was replaced 30 minutes ago or less, decline it as an account takeover and keep checking the rest.",
    "If the customer saved this payee as a new beneficiary 5 minutes ago or less, hold it for the analysts as a social engineering scam and keep checking the rest.",
    "If cash was taken out of this account through a mobile financial services agent 3 or more times in the 10 minutes before this one, decline it as mule activity and keep checking the rest.",
    "If the sum of the amounts of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) of the same account in the 30 minutes before this one, the current event also counts, is 40000 or more, hold it for the analysts as an account takeover and keep checking the rest.",
    "If the total of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from this account in the 30 minutes before this one, with this one included, is 40000 or more, hold it for the analysts as an account takeover and keep checking the rest.",
    "If the number of different accounts that sent transfers to the same payee account in the 60 minutes before this one, where this one does not count, is 3 or more, hold it for the analysts as mule activity and keep checking the rest.",
    "If the number of earlier card payments of the same card whose time is in the 30 minutes before this event is 4 or more, decline it as card testing and keep checking the rest.",
    "If the number of earlier logins of the same device whose login failed, in the 30 minutes before this event, is 2 or more, decline it as an account takeover and keep checking the rest.",
    "If the whole minutes since the latest earlier SIM swap of the same customer is 30 or less, hold it for the analysts as an account takeover and keep checking the rest.",
    "If the memo of the latest earlier transfer of the same account contains any of these, ignoring case: \"loan\", hold it with no fraud reason and keep checking the rest.",
    "If it is not the case that the customer is something nobody defined, decline it as an account takeover, freeze the account, and don't check any further rules.",
]
for t in (T + TABLE_WORDING) if len(sys.argv) < 2 else [sys.argv[1]]:
    try:
        r = RuleCompiler._finalize(t, {"when": compile_when(t)})
        print(json.dumps(r["when"], ensure_ascii=False), "|", r["decision"], r["reason"], r["freeze"], r["stop"])
    except Exception as e:  # noqa: BLE001
        print("ERROR", e)
