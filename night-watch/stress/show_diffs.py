"""Print every corpus entry the rule-based compiler gets wrong, with text, expected and got."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "stress"), str(ROOT / "scripts"), str(ROOT / "tests")]
from compile_check import canon_rule  # noqa: E402

from app.compiler.compile import RuleCompiler  # noqa: E402
from app.compiler.rulebased import compile_when  # noqa: E402

which = sys.argv[1] if len(sys.argv) > 1 else "blind"
if which == "blind":
    from blind_corpus import BLIND as CASES
elif which == "blind2":
    from blind2_corpus import BLIND2 as CASES
elif which == "blind3":
    from blind3_corpus import BLIND3 as CASES
elif which == "teammate":
    _d = json.loads((ROOT / "stress" / "teammate_cases.json").read_text(encoding="utf-8"))
    CASES = [(str(c["id"]), c["text"], c["expected"]) for c in _d["cases"]]
else:
    from hard_corpus import HARD as CASES

bad = 0
for tag, t, exp in CASES:
    try:
        got = canon_rule(RuleCompiler._finalize(t, {"when": compile_when(t)}))
    except Exception as e:  # noqa: BLE001
        got = f"ERROR {e}"
    e = canon_rule(exp)
    if got != e:
        bad += 1
        print("##", tag, "\n  TEXT:", t, "\n  EXP: ", json.dumps(e, ensure_ascii=False))
        print("  GOT: ", got if isinstance(got, str) else json.dumps(got, ensure_ascii=False))
print(f"{len(CASES) - bad}/{len(CASES)} correct")
