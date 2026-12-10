"""Structure and outcome-placement probes; printed for review (rule-based production path, no cache)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from mutate import compile_prod  # noqa: E402

TEXTS = {
    "neither-nor": "If neither the amount is 5000 Taka or more nor the payee is new, hold it with no fraud reason and "
                   "keep checking the rest.",
    "either-3": "If either the amount is 5000 Taka or more, or the rail is RTGS, or the customer is elderly, hold it "
                "with no fraud reason and keep checking the rest.",
    "both-then-or": "If both the amount is 5000 Taka or more and the rail is RTGS, or the customer is elderly, hold it "
                    "with no fraud reason and keep checking the rest.",
    "not-scope-list": "Hold it with no fraud reason and keep checking the rest if it is not the case that the amount is "
                      "5000 Taka or more, and the customer is elderly.",
    "not-of-both": "Hold it with no fraud reason and keep checking the rest if it is not the case that both the amount "
                   "is 5000 Taka or more and the customer is elderly.",
    "unless": "Hold it with no fraud reason and keep checking the rest unless the amount is 5000 Taka or more.",
    "outcome-middle": "If the amount is 5000 Taka or more, decline it as card testing, provided the card was used "
                      "online, and keep checking the rest.",
    "decline-the-payment": "If the amount is 5000 Taka or more, decline the payment as card testing and keep checking "
                           "the rest.",
    "stop-variant": "If the amount is 5000 Taka or more, decline it as card testing and stop checking further rules.",
    "two-outcomes": "If the amount is 5000 Taka or more, decline it as card testing and keep checking the rest. "
                    "Otherwise hold it with no fraud reason.",
    "only-if": "Decline it as card testing and keep checking the rest only if the amount is 5000 Taka or more.",
    "as-long-as": "Decline it as card testing and keep checking the rest as long as the amount is 5000 Taka or more.",
    "whenever": "Whenever the amount is 5000 Taka or more, decline it as card testing and keep checking the rest.",
    "in-case": "In case the amount is 5000 Taka or more, decline it as card testing and keep checking the rest.",
    "quote-with-or-more": 'If the memo contains any of these, ignoring case: "500 or more", hold it with no fraud '
                          "reason and keep checking the rest.",
    "and-in-list-plain": "If the customer's segment is one of these: STUDENT and ELDERLY, hold it with no fraud reason "
                         "and keep checking the rest.",
}

for tag, t in TEXTS.items():
    got = compile_prod(t)
    if isinstance(got, Exception):
        print(f"{tag:20} REFUSED")
    else:
        print(f"{tag:20} {json.dumps(got['when'], ensure_ascii=False)} | {got['decision']} {got['reason']} "
              f"freeze={got['freeze']} stop={got['stop']}")
