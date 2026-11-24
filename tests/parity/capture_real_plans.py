"""Capture / check `plan-validate` results for the developer's real projects (A7). The golden lives OUTSIDE the repo.

    python tests/parity/capture_real_plans.py --projects <dir with <slug>/02_plan/plan.json> --out <file.json>
    python tests/parity/capture_real_plans.py --projects <dir> --out <file.json> --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tests.parity import golden_lib as G  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--projects", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    results = {}
    for plan in sorted(Path(args.projects).glob("*/02_plan/plan.json")):
        results[plan.parent.parent.name] = G.compute_real_plan(plan)
    out = Path(args.out)
    if not args.check:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        print(f"captured {len(results)} real plan(s) -> {out}")
        return 0
    golden = json.loads(out.read_text(encoding="utf-8"))
    problems = G.diff(json.loads(json.dumps(results, sort_keys=True)), golden)
    for p in problems[:30]:
        print("DIFF", p)
    print(f"{len(results)} real plan(s) checked, {len(problems)} difference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
