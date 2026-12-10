#!/usr/bin/env python3
"""Score the current compiler (no API key) and its deterministic pieces against the hard corpus.

    .venv/Scripts/python.exe stress/run_corpus.py [--compiler module:function]

--compiler lets you plug in any other compiler: a function text -> {"when", "decision", "reason", "freeze", "stop"}.
"""
import argparse
import asyncio
import importlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "scripts"), str(ROOT / "stress")]

from app.compiler.compile import RuleCompiler, lint, normalize_condition, parse_outcome  # noqa: E402
from compile_check import canon_rule  # noqa: E402
from hard_corpus import HARD  # noqa: E402
from rule_corpus import CORPUS  # noqa: E402

OUTCOME_KEYS = ("decision", "reason", "freeze", "stop")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler", help="module:function taking text, returning a compiled rule")
    ap.add_argument("-v", action="store_true")
    args = ap.parse_args()

    cases = [("corpus", t, r) for t, r in CORPUS] + [(tag, t, r) for tag, t, r in HARD]

    # 1. deterministic outcome parser
    bad_outcome = []
    for tag, text, exp in cases:
        got = parse_outcome(text)
        for k in OUTCOME_KEYS:
            if got.get(k, "<unparsed>") != exp[k]:
                bad_outcome.append((tag, k, exp[k], got.get(k, "<unparsed>")))
    print(f"[outcome parser] {len(cases) - len({b[0] + str(i) for i, b in enumerate(bad_outcome)})} fields-ok cases; "
          f"{len(bad_outcome)} wrong fields")
    for b in bad_outcome:
        print("   BAD", b)

    # 2. lint false positives on CORRECT translations (each one makes the LLM retry a right answer)
    fp = []
    for tag, text, exp in cases:
        p = lint(text, normalize_condition(exp["when"]))
        if p:
            fp.append((tag, p))
    print(f"[lint] {len(fp)} correct translations flagged as suspicious")
    for tag, p in fp:
        print("   ", tag, p)

    # 3. the compiler as it runs in production without OPENAI_API_KEY (or a plugged-in one)
    if args.compiler:
        mod, fn = args.compiler.split(":")
        compile_fn = getattr(importlib.import_module(mod), fn)
    else:
        comp = RuleCompiler(use_llm=False)

        def compile_fn(text):
            return asyncio.run(comp.compile_text(text, time.monotonic() + 5))

    ok, err, diff = 0, 0, []
    for tag, text, exp in cases:
        try:
            got = compile_fn(text)
        except Exception as e:  # noqa: BLE001
            err += 1
            if args.v:
                print(f"   [ERROR] {tag}: {e}")
            continue
        if canon_rule(got) == canon_rule(exp):
            ok += 1
        else:
            diff.append(tag)
            print(f"   [DIFF] {tag}\n      expected {json.dumps(canon_rule(exp), ensure_ascii=False)}"
                  f"\n      got      {json.dumps(canon_rule(got), ensure_ascii=False)}")
    print(f"[compiler] {ok}/{len(cases)} correct, {err} failed to compile, {len(diff)} wrong")


if __name__ == "__main__":
    main()
