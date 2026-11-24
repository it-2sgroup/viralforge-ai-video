"""The parity suite (and, later, every operator command) must never write into the repository tree.

Snapshot = relative path + size of every file under the repo (ignored files included) before and after running the
whole suite; `.git`, `__pycache__`, the temporary `plan/` folder and live Chrome profiles are excluded.
"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

from tests.parity import golden_lib as G
from tests.parity import harness as H

SKIP_DIRS = {".git", "__pycache__", "plan", ".cache"}


def snapshot(repo: Path) -> dict[str, int]:
    snap: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(repo):
        rel_dir = Path(dirpath).relative_to(repo)
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and not d.startswith("chrome_flow_profile")
        ]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                snap[(rel_dir / name).as_posix()] = path.stat().st_size
            except OSError:
                continue
    return snap


class RepoStaysCleanTests(unittest.TestCase):
    def test_running_the_parity_computations_does_not_touch_the_repo_tree(self) -> None:
        before = snapshot(H.REPO)
        G.compute_all()
        after = snapshot(H.REPO)
        added = sorted(set(after) - set(before))
        removed = sorted(set(before) - set(after))
        changed = sorted(k for k in before.keys() & after.keys() if before[k] != after[k])
        self.assertEqual([], added, "files were created inside the repo")
        self.assertEqual([], removed, "files were removed from the repo")
        self.assertEqual([], changed, "files were modified inside the repo")


if __name__ == "__main__":
    unittest.main()
