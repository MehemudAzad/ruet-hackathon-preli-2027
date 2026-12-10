"""The deterministic English -> rule compiler against every corpus (no LLM, no cache)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "stress"), str(ROOT / "scripts"), str(ROOT / "tests")]

from compile_check import canon_rule  # noqa: E402
from hard_corpus import HARD  # noqa: E402
from rule_corpus import CORPUS  # noqa: E402

from app.compiler.compile import RuleCompiler  # noqa: E402
from app.compiler.rulebased import compile_when  # noqa: E402

CASES = [(f"corpus-{i}", t, r) for i, (t, r) in enumerate(CORPUS)] + list(HARD)
try:
    from blind_corpus import BLIND  # written blind from the PDF, without looking at the parser

    CASES += [(f"blind-{tag}", t, r) for tag, t, r in BLIND]
except ImportError:
    pass
try:
    from blind2_corpus import BLIND2

    CASES += [(f"blind2-{tag}", t, r) for tag, t, r in BLIND2]
except ImportError:
    pass
_tm = ROOT / "stress" / "teammate_cases.json"
if _tm.exists():
    import json

    CASES += [(f"teammate-{c['id']}", c["text"], c["expected"])
              for c in json.loads(_tm.read_text(encoding="utf-8"))["cases"]]
try:
    from blind3_corpus import BLIND3

    CASES += [(f"blind3-{tag}", t, r) for tag, t, r in BLIND3]
except ImportError:
    pass


@pytest.mark.parametrize("tag,text,expected", CASES, ids=[c[0] for c in CASES])
def test_rulebased(tag, text, expected):
    got = RuleCompiler._finalize(text, {"when": compile_when(text)})
    assert canon_rule(got) == canon_rule(expected)
