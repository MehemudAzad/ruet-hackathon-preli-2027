"""Compare compiled rules by meaning (standard library only).

* all/any children are order-insensitive; all-inside-all and any-inside-any are flattened; a one-child group is
  the child itself;
* every fact name that is not a keyword of the table counts as the same "undefined" fact (it evaluates as
  missing either way);
* is_missing ignores its value.
"""
import json

from app.facts import ALL_KEYWORDS


def canon(c):
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        kids = []
        for x in c[k]:
            x = canon(x)
            kids.extend(x[k] if k in x else [x])
        if len(kids) == 1:
            return kids[0]
        return {k: sorted(kids, key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))}
    if "not" in c:
        return {"not": canon(c["not"])}
    fact = c.get("fact") if c.get("fact") in ALL_KEYWORDS else "undefined"
    return {"fact": fact, "op": c.get("op"), "value": None if c.get("op") == "is_missing" else c.get("value")}


def canon_rule(r):
    return {"when": canon(r["when"]), **{k: r.get(k) for k in ("decision", "reason", "freeze", "stop")}}
