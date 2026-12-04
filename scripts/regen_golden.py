"""Rewrite the golden snapshots under tests/golden/ (AGENTS.md, "Golden
snapshots").

Refuses to run unless ``PSSLIFT_GOLDEN_REGEN=1``, so it is never run by
accident to make a failing test pass. Review the diff before keeping it.

    PSSLIFT_GOLDEN_REGEN=1 packages/python/bin/python scripts/regen_golden.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests" / "lift")]

from psslift.lift.pss_writer import write  # noqa: E402
import pss_cases  # noqa: E402
from psslift import frontend  # noqa: E402


def main() -> int:
    if os.environ.get("PSSLIFT_GOLDEN_REGEN") != "1":
        print("regen_golden.py: set PSSLIFT_GOLDEN_REGEN=1 to rewrite goldens",
              file=sys.stderr)
        return 2
    pss_cases.GOLDEN_PSS.mkdir(parents=True, exist_ok=True)
    cases = dict(pss_cases.CASES)
    if frontend.REPO_UVM.is_dir():
        import model_cases
        cases.update(model_cases.CASES)
    else:
        print("regen_golden.py: packages/uvm/src absent; model goldens kept",
              file=sys.stderr)
    outputs = {pss_cases.GOLDEN_PSS / f"{name}.pss": (lambda b=build: write(b()))
               for name, build in cases.items()}
    if frontend.REPO_UVM.is_dir():
        model_cases.GOLDEN_SV.mkdir(parents=True, exist_ok=True)
        outputs.update({model_cases.GOLDEN_SV / f"{name}.sv": build
                        for name, (_p, _r, build) in model_cases.SV_CASES.items()})
        model_cases.GOLDEN_FLOW.mkdir(parents=True, exist_ok=True)
        outputs.update({model_cases.GOLDEN_FLOW / f"{name}.yaml": build
                        for name, build in model_cases.FLOW_CASES.items()})
    for path, build in sorted(outputs.items()):
        text = build()
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != text:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"{'updated' if old is not None else 'created'} "
                  f"{path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
