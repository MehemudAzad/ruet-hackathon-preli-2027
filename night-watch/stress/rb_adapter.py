"""Adapter: the rule-based compiler as text -> full compiled rule (for run_corpus.py --compiler)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.compiler.compile import RuleCompiler  # noqa: E402
from app.compiler.rulebased import compile_when  # noqa: E402


def compile_rule(text):
    return RuleCompiler._finalize(text, {"when": compile_when(text)})
