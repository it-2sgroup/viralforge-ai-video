"""Re-stamp tests/contract/fingerprint.json after an intentional change of the public contract.

Refuses to run unless VERSION differs from the recorded version (or the fingerprint is new), so a contract change can
never be re-stamped without a version bump. Also checks that CHANGELOG.md has a section for the new version.

    python tests/contract/update_fingerprint.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from tests.test_p7_examples_schemas import ContractTests  # noqa: E402


def main() -> int:
    target = REPO / "tests" / "contract" / "fingerprint.json"
    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    fingerprint = ContractTests()._fingerprint()
    previous = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    if previous.get("fingerprint") == fingerprint and previous.get("version") == version:
        print("fingerprint already up to date")
        return 0
    if previous and previous.get("version") == version and previous.get("fingerprint") != fingerprint:
        print(f"The contract changed but VERSION is still {version}. Bump VERSION (semver) and add a CHANGELOG entry first.")
        return 1
    if f"## [{version}]" not in (REPO / "CHANGELOG.md").read_text(encoding="utf-8"):
        print(f"CHANGELOG.md has no section `## [{version}]`.")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"version": version, "fingerprint": fingerprint}, indent=2) + "\n", encoding="utf-8")
    print(f"recorded contract fingerprint for version {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
