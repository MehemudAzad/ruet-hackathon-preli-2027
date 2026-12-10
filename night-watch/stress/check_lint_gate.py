"""The lint gate in compile.py rejects a parse that loses a number or a quoted value. It must never reject a correct
parse: run the real compile path (cache bypassed) over every corpus text and report any rejection."""
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "stress"), str(ROOT / "tests")]
from blind2_corpus import BLIND2  # noqa: E402
from blind3_corpus import BLIND3  # noqa: E402
from blind_corpus import BLIND  # noqa: E402
from hard_corpus import HARD  # noqa: E402
from rule_corpus import CORPUS  # noqa: E402

from app.compiler.compile import RuleCompiler  # noqa: E402

texts = [t for t, _ in CORPUS] + [t for _, t, _ in HARD + BLIND + BLIND2 + BLIND3]
comp = RuleCompiler(use_llm=False)
comp.cache.clear()
bad = 0
for t in texts:
    try:
        asyncio.run(comp.compile_text(t, time.monotonic() + 5))
    except Exception as e:  # noqa: BLE001
        bad += 1
        print("REJECTED:", e, "|", t[:100])
print(f"{len(texts) - bad}/{len(texts)} compile through the production path")
