#!/usr/bin/env python3
"""Meaning-preserving rewordings of every rule text with a known answer, run through the deterministic compiler.

    .venv/bin/python stress/paraphrase_fuzz.py [-v]

Each rewording is allowed by Rule Language §1.7, so the expected rule does not change. Every variant is classified:
  OK      the compiler returned the expected rule
  REFUSED the compiler raised; in production that falls back to the LLM (or the previous translation)
  WRONG   the compiler returned a DIFFERENT rule; that rule is used and the LLM is never asked (the dangerous case)
"""
import argparse
import asyncio
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "stress")]
logging.disable(logging.CRITICAL)

from app.compiler.compile import CompileError, RuleCompiler  # noqa: E402
from rule_canon import canon_rule  # noqa: E402

# ---- all texts with a known answer -------------------------------------------------------------------------
def load_cases():
    from rule_corpus import CORPUS
    from hard_corpus import HARD
    from blind_corpus import BLIND
    from blind2_corpus import BLIND2
    from blind3_corpus import BLIND3
    from blind4_corpus import BLIND4
    cases = []
    for name, rows in (("corpus", CORPUS), ("hard", HARD), ("blind", BLIND), ("blind2", BLIND2), ("blind3", BLIND3),
                       ("blind4", BLIND4)):
        for row in rows:
            text, rule = row[-2], row[-1]
            if rule is not None:
                cases.append((name, text, rule))
    return cases


# ---- rewordings (applied outside quoted values only) -------------------------------------------------------
QUOTE = re.compile(r"(\"[^\"]*\"|“[^”]*”)")


def outside_quotes(text, fn):
    parts = QUOTE.split(text)
    return "".join(p if i % 2 else fn(p) for i, p in enumerate(parts))


UNITS = r"(?: Taka| minutes| days| times| percent)?"
SIMPLE = {
    "or_more->at_least": lambda s: re.sub(rf"\b(-?\d+)({UNITS}) or more\b", r"at least \1\2", s),
    "at_least->or_more": lambda s: re.sub(rf"\bat least (-?\d+)({UNITS})", r"\1\2 or more", s),
    "or_less->no_more_than": lambda s: re.sub(rf"\b(-?\d+)({UNITS}) or less\b", r"no more than \1\2", s),
    "no_more_than->or_less": lambda s: re.sub(rf"\bno more than (-?\d+)({UNITS})", r"\1\2 or less", s),
    "drop_Taka": lambda s: re.sub(r"(\d) Taka\b", r"\1", s),
    "neq_wording_a": lambda s: s.replace("is not equal to", "is something other than"),
    "neq_wording_b": lambda s: s.replace("is something other than", "is not equal to"),
    "do_not": lambda s: s.replace("don't", "do not").replace("Don't", "Do not"),
    "curly_apostrophe": lambda s: s.replace("'", "’"),
    "before_this_event": lambda s: re.sub(r"\bbefore this one\b", "before this event", s),
    "during_the_N_minutes": lambda s: re.sub(r"\bin the (\d+) minutes before\b", r"during the \1 minutes before", s),
    "amount_of_this_payment": lambda s: re.sub(r"\bthe amount is\b", "the amount of this payment is", s),
    "If->When": lambda s: re.sub(r"^If ", "When ", s),
}

DEC = {"APPROVE": "approve it", "HOLD": "hold it for the analysts", "DECLINE": "decline it"}
REA = {"ACCOUNT_TAKEOVER": "as an account takeover", "MULE_ACTIVITY": "as mule activity",
       "SOCIAL_ENGINEERING_SCAM": "as a social engineering scam", "CARD_TESTING": "as card testing",
       "DORMANT_REACTIVATION": "as a dormant reactivation", "NONE": "with no fraud reason"}
IF_FORM = re.compile(r"^If (?P<cond>.+), (?:then )?(?:approve|hold|decline) it\b.*$", re.S)


def condition_part(text):
    """The condition of an 'If COND, OUTCOME.' text (outcome = from the LAST ', [then] decide it')."""
    m = None
    for m in re.finditer(r", (?:then )?(?:approve|hold|decline) it\b", text):
        pass
    if not text.startswith("If ") or m is None:
        return None
    return text[3:m.start()]


def outcome_templates(cond, r):
    dec, rea = DEC[r["decision"]], REA[r["reason"]]
    stop = "don't check any further rules" if r["stop"] else "keep checking the rest"
    fr = r["freeze"]
    cap = lambda s: s[0].upper() + s[1:]
    return {
        "outcome_last": f"If {cond}, {dec} {rea}{', freeze the account,' if fr else ''} and {stop}.",
        "outcome_first": f"{cap(dec)} {rea}{' and freeze the account' if fr else ''} when {cond}. "
                         f"{'Once that matches, ' + stop if r['stop'] else 'Then ' + stop}.",
        "outcome_first_if": f"{cap(dec)} {rea}{', freeze the account,' if fr else ''} and {stop} if {cond}.",
        "when_then_two_sentences": f"When {cond}, {dec} {rea}{' and freeze the account' if fr else ''}. "
                                   f"{cap(stop)}.",
    }


def variants(text, rule):
    out = {}
    for name, fn in SIMPLE.items():
        v = outside_quotes(text, fn)
        if v != text:
            out[name] = v
    cond = condition_part(text)
    if cond is not None:
        for name, v in outcome_templates(cond, rule).items():
            if v != text:
                out[name] = v
        # combination: outcome first + comparator synonyms
        v = outside_quotes(outcome_templates(cond, rule)["outcome_first"],
                           lambda s: SIMPLE["or_more->at_least"](SIMPLE["or_less->no_more_than"](s)))
        out["outcome_first+synonyms"] = v
    return out


# ---- run --------------------------------------------------------------------------------------------------
async def compile_det(comp, text):
    comp.cache.clear()
    return await comp.compile_text(text, 0)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", action="store_true", help="print every WRONG / REFUSED variant")
    args = ap.parse_args()
    comp = RuleCompiler(use_llm=False)
    stats = Counter()
    by_kind = defaultdict(Counter)
    wrong, refused = [], []
    for source, text, expected in load_cases():
        for kind, v in variants(text, expected).items():
            try:
                got = await compile_det(comp, v)
                res = "OK" if canon_rule(got) == canon_rule(expected) else "WRONG"
            except CompileError:
                got, res = None, "REFUSED"
            stats[res] += 1
            by_kind[kind][res] += 1
            if res == "WRONG":
                wrong.append((source, kind, v, expected, got))
            elif res == "REFUSED":
                refused.append((source, kind, v))
    total = sum(stats.values())
    print(f"{total} variants: OK {stats['OK']}, REFUSED {stats['REFUSED']}, WRONG {stats['WRONG']}\n")
    print(f"{'rewording':28} {'OK':>5} {'REF':>5} {'WRONG':>6}")
    for kind, c in sorted(by_kind.items()):
        print(f"{kind:28} {c['OK']:5} {c['REFUSED']:5} {c['WRONG']:6}")
    for source, kind, v, expected, got in wrong:
        print(f"\nWRONG [{source} / {kind}]\n  text: {v}")
        print("  expected:", json.dumps(canon_rule(expected), ensure_ascii=False))
        print("  got:     ", json.dumps(canon_rule(got), ensure_ascii=False))
    if args.v:
        for source, kind, v in refused:
            print(f"\nREFUSED [{source} / {kind}] {v}")


if __name__ == "__main__":
    asyncio.run(main())
