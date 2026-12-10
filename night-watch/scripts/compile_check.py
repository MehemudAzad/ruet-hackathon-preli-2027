#!/usr/bin/env python3
"""Test the LLM rule compiler against tests/rule_corpus.py (needs OPENAI_API_KEY).

    OPENAI_API_KEY=sk-... .venv/bin/python scripts/compile_check.py            # whole corpus
    OPENAI_API_KEY=sk-... .venv/bin/python scripts/compile_check.py --text "If the amount ..."

Comparison is by meaning: nested all-in-all / any-in-any are flattened, children are order-insensitive, and every
fact name outside the keyword table counts as the same "undefined" fact (it evaluates as missing either way).
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from app.compiler.compile import RuleCompiler  # noqa: E402
from app.facts import ALL_KEYWORDS  # noqa: E402

RuleCompiler._persist = lambda self, text, rule: None  # test runs must never write the server's runtime cache


def canon(c):
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        kids = []
        for x in c[k]:
            x = canon(x)
            kids.extend(x[k] if k in x else [x])  # flatten same-kind nesting
        if len(kids) == 1:
            return kids[0]
        return {k: sorted(kids, key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))}
    if "not" in c:
        return {"not": canon(c["not"])}
    fact = c["fact"] if c["fact"] in ALL_KEYWORDS else "undefined"
    return {"fact": fact, "op": c["op"], "value": None if c["op"] == "is_missing" else c.get("value")}


def canon_rule(r):
    return {"when": canon(r["when"]), **{k: r[k] for k in ("decision", "reason", "freeze", "stop")}}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text")
    ap.add_argument("--repeat", type=int, default=1, help="compile each text N times to check stability")
    args = ap.parse_args()

    if args.text:
        comp = RuleCompiler(use_llm=True)
        comp.cache.clear()
        t0 = time.monotonic()
        r = await comp.compile_text(args.text, time.monotonic() + 30)
        print(json.dumps(r, indent=1, ensure_ascii=False), f"\n{time.monotonic() - t0:.2f}s")
        return

    from rule_corpus import CORPUS

    ok = 0
    total = 0
    slowest = 0.0
    comp = RuleCompiler(use_llm=True)  # one warm HTTP client, like the server
    for text, expected in CORPUS:
        for _ in range(args.repeat):
            comp.cache.clear()
            total += 1
            t0 = time.monotonic()
            try:
                got = await comp.compile_text(text, time.monotonic() + 30)
            except Exception as e:
                print(f"[ERROR] {e}\n   {text[:110]}")
                continue
            secs = time.monotonic() - t0
            slowest = max(slowest, secs)
            if canon_rule(got) == canon_rule(expected):
                ok += 1
                print(f"[ OK ] {secs:4.1f}s {text[:100]}")
            else:
                print(f"[DIFF] {secs:4.1f}s {text[:100]}")
                print("   expected:", json.dumps(canon_rule(expected), ensure_ascii=False))
                print("   got:     ", json.dumps(canon_rule(got), ensure_ascii=False))
    print(f"\n{ok}/{total} translations correct; slowest {slowest:.1f}s")


if __name__ == "__main__":
    asyncio.run(main())
