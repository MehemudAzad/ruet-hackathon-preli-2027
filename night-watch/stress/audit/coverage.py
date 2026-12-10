"""Which keywords of the table (Rule Language §2) and which operators no known-answer test case uses."""
import json
import sys
from pathlib import Path

NW = Path(__file__).resolve().parents[2]  # the night-watch folder (scripts live in night-watch/stress/audit/)
sys.path[:0] = [str(NW), str(NW / "stress"), str(NW / "tests")]
from app.facts import ALL_KEYWORDS  # noqa: E402
from blind2_corpus import BLIND2  # noqa: E402
from blind3_corpus import BLIND3  # noqa: E402
from blind_corpus import BLIND  # noqa: E402
from hard_corpus import HARD  # noqa: E402
from rule_corpus import CORPUS  # noqa: E402


def all_cases():
    out = [(f"corpus{i}", t, r) for i, (t, r) in enumerate(CORPUS)]
    for name, src in (("hard", HARD), ("blind", BLIND), ("blind2", BLIND2), ("blind3", BLIND3)):
        out += [(f"{name}:{tag}", t, r) for tag, t, r in src]
    return out


def leaves(c):
    if "all" in c or "any" in c:
        for x in c.get("all", c.get("any", [])):
            yield from leaves(x)
    elif "not" in c:
        yield from leaves(c["not"])
    else:
        yield c


if __name__ == "__main__":
    cases = all_cases()
    use, ops = {}, {}
    for tag, _, r in cases:
        for l in leaves(r["when"]):
            use[l["fact"]] = use.get(l["fact"], 0) + 1
            ops[l["op"]] = ops.get(l["op"], 0) + 1
    print(f"{len(cases)} known-answer cases")
    print("keywords used by NO case:", sorted(k for k in ALL_KEYWORDS if k not in use))
    print("keywords used by only 1 case:", sorted(k for k in ALL_KEYWORDS if use.get(k) == 1))
    print("operator counts:", json.dumps(ops))
