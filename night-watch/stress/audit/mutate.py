"""Meaning-CHANGING mutations of every known-answer text. For each mutation the new expected rule is derived
mechanically (keyword table structure from app.features.FEATURES), then the parser runs through the production
compile path (rule-based only, lint gate on, no cache). A parser that ignores a word gives the OLD answer: those
are the dangerous silent failures.

Outcome per mutation: OK | REFUSED (safe: falls back) | WRONG (different rule) | IGNORED (old rule unchanged)."""
import asyncio
import copy
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

NW = Path(__file__).resolve().parents[2]  # the night-watch folder (scripts live in night-watch/stress/audit/)
sys.path[:0] = [str(NW), str(NW / "tests"), str(Path(__file__).parent)]
from app.compiler.compile import RuleCompiler  # noqa: E402
from app.features import FEATURES  # noqa: E402
from coverage import all_cases  # noqa: E402
from rule_canon import canon_rule  # noqa: E402

COMP = RuleCompiler(use_llm=False)


def compile_prod(text):
    COMP.cache.clear()
    try:
        return asyncio.run(COMP.compile_text(text, time.monotonic() + 5))
    except Exception as e:  # noqa: BLE001
        return e


def leaves(c, path=()):
    if "all" in c or "any" in c:
        k = "all" if "all" in c else "any"
        for i, x in enumerate(c[k]):
            yield from leaves(x, path + (k, i))
    elif "not" in c:
        yield from leaves(c["not"], path + ("not",))
    else:
        yield path, c


def sig(f):
    return (f.kind, frozenset(f.types), f.key, f.include_current, f.value, f.filt)


def twin(name, window=None, inc=None):
    """The feature with the same signature but another window / include flag, or 'undefined'."""
    f = FEATURES[name]
    want_w = f.window if window is None else window
    want_inc = f.include_current if inc is None else inc
    for g in FEATURES.values():
        if (g.kind, frozenset(g.types), g.key, g.value, g.filt) == (f.kind, frozenset(f.types), f.key, f.value,
                                                                     f.filt) \
                and g.window == want_w and g.include_current == want_inc:
            return g.name
    return "undefined"


CMP = [  # (regex on text, new text, leaf op before, leaf op after)
    (r"(-?\d+)((?: Taka| minutes| days| percent| times)?) or more\b", r"less than \1\2", "gte", "lt"),
    (r"\bat least (-?\d+)", r"less than \1", "gte", "lt"),
    (r"(-?\d+)((?: Taka| minutes| days| percent| times)?(?: ago)?) or less\b", r"more than \1\2", "lte", "gt"),
    (r"\bno more than (-?\d+)", r"more than \1", "lte", "gt"),
    (r"(?<!no )\bmore than (-?\d+)", r"\1 or less", "gt", "lte"),
    (r"\bless than (-?\d+)", r"\1 or more", "lt", "gte"),
]


def unique_leaf(rule, pred):
    hits = [(p, l) for p, l in leaves(rule["when"]) if pred(l)]
    return hits[0] if len(hits) == 1 else (None, None)


def set_leaf(rule, path, new):
    r = copy.deepcopy(rule)
    node = r["when"]
    for step in path:
        node = node[step]
    node.clear()
    node.update(new)
    return r


def mutations(text, exp):
    q_masked = re.sub(r'"[^"]*"', lambda m: "\x00" * len(m.group(0)), text)  # never mutate inside quotes
    # 1. comparison flips (only where exactly one leaf has that op and number)
    for pat, rep, op0, op1 in CMP:
        ms = list(re.finditer(pat, q_masked))
        if len(ms) != 1:
            continue
        m = ms[0]
        n = int(m.group(1))
        path, leaf = unique_leaf(exp, lambda l: l["op"] == op0 and l.get("value") == n)
        if path is None:
            continue
        new_text = text[:m.start()] + m.expand(rep) + text[m.end():]
        yield f"cmp {op0}->{op1}", new_text, set_leaf(exp, path, {**leaf, "op": op1})
    # 2. number change on a comparison value
    for m in re.finditer(r"(?<![\w.-])(\d+)(?= (?:Taka|minutes ago|days ago|percent|times|or more|or less))|"
                         r"(?:at least|more than|less than|no more than) (\d+)", q_masked):
        n = int(m.group(1) or m.group(2))
        path, leaf = unique_leaf(exp, lambda l: l.get("value") == n and l["op"] in ("gt", "gte", "lt", "lte", "eq"))
        if path is None:
            continue
        g = 1 if m.group(1) else 2
        new_text = text[:m.start(g)] + str(n + 7) + text[m.end(g):]
        yield "number +7", new_text, set_leaf(exp, path, {**leaf, "value": n + 7})
        break
    # 3. window change on a feature leaf
    for m in re.finditer(r"\bin the (\d+) minutes\b", q_masked):
        w = int(m.group(1))
        path, leaf = unique_leaf(exp, lambda l: l["fact"] in FEATURES and FEATURES[l["fact"]].window == w)
        if path is None:
            continue
        for w2 in (5, 10, 15, 20, 25, 30, 45, 60, 90, 120, 40):
            if w2 == w:
                continue
            new_fact = twin(leaf["fact"], window=w2)
            new_text = text[:m.start(1)] + str(w2) + text[m.end(1):]
            yield f"window {w}->{w2}", new_text, set_leaf(exp, path, {**leaf, "fact": new_fact})
        break
    # 4. include-current flip
    m = re.search(r"\b(not counting|counting)( this \w+)", q_masked)
    if m:
        path, leaf = unique_leaf(exp, lambda l: l["fact"] in FEATURES and FEATURES[l["fact"]].window is not None)
        if path is not None:
            inc_now = m.group(1) == "counting"
            new_fact = twin(leaf["fact"], inc=not inc_now)
            new_text = text[:m.start(1)] + ("not counting" if inc_now else "counting") + text[m.end(1):]
            yield "include flip", new_text, set_leaf(exp, path, {**leaf, "fact": new_fact})
    # 5. a quoted value changed
    qs = re.findall(r'"([^"]*)"', text)
    if qs and len(set(qs)) == len(qs) and qs[0]:
        old = qs[0]
        new = old + "Zq"

        def fix(v):
            if v == old:
                return new
            if isinstance(v, list):
                return [new if x == old else x for x in v]
            return v
        r = copy.deepcopy(exp)
        for _, l in leaves(r["when"]):
            l["value"] = fix(l.get("value"))
        yield "quote changed", text.replace(f'"{old}"', f'"{new}"', 1), r


def main():
    res = Counter()
    bad = []
    for tag, text, exp in all_cases():
        try:
            base = canon_rule(exp)
        except Exception:  # noqa: BLE001
            continue
        for kind, mtext, mexp in mutations(text, exp):
            got = compile_prod(mtext)
            want = canon_rule(mexp)
            if isinstance(got, Exception):
                res[(kind.split()[0], "REFUSED")] += 1
                continue
            g = canon_rule(got)
            if g == want:
                res[(kind.split()[0], "OK")] += 1
            else:
                verdict = "IGNORED" if g == base else "WRONG"
                res[(kind.split()[0], verdict)] += 1
                bad.append((verdict, kind, tag, mtext, want, g))
    kinds = sorted({k for k, _ in res})
    print(f"{'mutation':10} {'OK':>5} {'REFUSED':>8} {'WRONG':>6} {'IGNORED':>8}")
    for k in kinds:
        print(f"{k:10} {res[(k, 'OK')]:5} {res[(k, 'REFUSED')]:8} {res[(k, 'WRONG')]:6} {res[(k, 'IGNORED')]:8}")
    Path(__file__).with_name("mutation_failures.json").write_text(
        json.dumps([dict(verdict=v, kind=k, tag=t, text=x, expected=w, got=g) for v, k, t, x, w, g in bad],
                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(bad)} failures written to mutation_failures.json")


if __name__ == "__main__":
    main()
