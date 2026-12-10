#!/usr/bin/env python3
"""Rule-translation test cases for ANY parser (LLM or hand-written, any language). Standard library only.

  python3 scripts/translation_cases.py export tests/translation_cases.json   # write the cases as JSON
  python3 scripts/translation_cases.py grade  my_outputs.json                # grade a parser's outputs

my_outputs.json is either {"<case id>": <rule>, ...} or a list of {"id": <case id>, "rule": <rule>}, where
<rule> = {"when": <condition>, "decision": ..., "reason": ..., "freeze": ..., "stop": ...}
(Rule Language §1.1). A case with no output, or an output of null, counts as a failure.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from rule_canon import canon_rule  # noqa: E402
from rule_corpus import CORPUS  # noqa: E402

NOTES = [
    "Each case: a rule text exactly as the risk desk speaks it, and its exact compiled rule (Rule Language 1.1).",
    "Output one rule per case: {when, decision, reason, freeze, stop}.",
    "Grading is by meaning: order inside all/any does not matter, nested all-in-all / any-in-any are flattened, "
    "a one-child group equals the child.",
    "'undefined' in an expected rule means the text names something the keyword table does not define: "
    "any fact name that is not a keyword is accepted there (it evaluates as missing).",
    "Values are type-strict: 1 is not true, 7000 is not \"7000\".",
]


def export(path):
    cases = [{"id": i, "text": text, "expected": expected} for i, (text, expected) in enumerate(CORPUS, 1)]
    Path(path).write_text(json.dumps({"notes": NOTES, "cases": cases}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(cases)} cases to {path}")


def grade(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        data = {str(d.get("id")): d.get("rule") for d in data}
    ok = 0
    for i, (text, expected) in enumerate(CORPUS, 1):
        got = data.get(str(i))
        try:
            same = got is not None and canon_rule(got) == canon_rule(expected)
        except Exception as e:  # malformed output
            same, got = False, {"_malformed": repr(e), "output": got}
        ok += same
        print(f"[{'OK ' if same else 'BAD'}] case {i}: {text[:90]}")
        if not same:
            print("   expected:", json.dumps(canon_rule(expected), ensure_ascii=False))
            print("   got:     ", json.dumps(got if got is None or "_malformed" in got else canon_rule(got),
                                             ensure_ascii=False))
    print(f"\n{ok}/{len(CORPUS)} cases correct")
    sys.exit(0 if ok == len(CORPUS) else 1)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("export", "grade"):
        sys.exit(__doc__)
    (export if sys.argv[1] == "export" else grade)(sys.argv[2])
