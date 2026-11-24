"""Capture or check the parity golden files.

    python tests/parity/capture_golden.py            # write golden files (baseline only)
    python tests/parity/capture_golden.py --check    # compare, exit 1 on any difference
    python tests/parity/capture_golden.py --only project_flow openapi
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tests.parity import golden_lib as G  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only", nargs="*", default=[])
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    names = args.only or list(G.COMPUTERS)
    failed = False
    for name in names:
        actual = G.COMPUTERS[name]()
        if args.check:
            golden = G.load_golden(name)
            if name == "cli_help" and golden.get("python") != actual.get("python"):
                print(f"SKIP {name}: golden captured on Python {golden.get('python')}, running {actual.get('python')}")
                continue
            problems = G.diff(actual, golden)
            if problems:
                failed = True
                print(f"DIFF {name}: {len(problems)} difference(s)")
                for p in problems[:25]:
                    print("   ", p)
            else:
                print(f"OK   {name}")
        else:
            G.write_golden(name, actual)
            print(f"wrote {name}.json")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
