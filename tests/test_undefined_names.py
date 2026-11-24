"""Static guard for mechanical refactors: no function may reference a global name that its module does not define,
import or get from a builtin (the classic leftover of moving code between modules). Uses the standard `symtable`."""
from __future__ import annotations

import builtins
import symtable
import tempfile
import unittest
from pathlib import Path

from tests.parity import harness as H

REPO = H.REPO
SKIP_PARTS = {"__pycache__", "projects", "studio_storage", "plan", "tests", ".git"}
MODULE_DUNDERS = {"__file__", "__name__", "__doc__", "__spec__", "__package__", "__builtins__", "__annotations__", "__path__", "__class__"}


def python_files() -> list[Path]:
    files = []
    for path in REPO.rglob("*.py"):
        rel = path.relative_to(REPO)
        if any(part in SKIP_PARTS for part in rel.parts):
            continue
        files.append(path)
    return sorted(files)


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def undefined_names(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    top = symtable.symtable(source, str(path), "exec")
    if any(line.strip().startswith("from ") and line.strip().endswith("import *") for line in source.splitlines()):
        return []  # star imports make the namespace unknowable statically
    defined = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known = defined | set(dir(builtins)) | MODULE_DUNDERS
    problems: list[str] = []

    def visit(table: symtable.SymbolTable, is_module: bool) -> None:
        for sym in table.get_symbols():
            name = sym.get_name()
            if not sym.is_referenced() or name in known:
                continue
            if is_module or sym.is_global():
                problems.append(f"{_rel(path)}: `{name}` used in `{table.get_name()}` (line {table.get_lineno()}) is not defined in the module")
        for child in table.get_children():
            visit(child, False)

    visit(top, True)
    return problems


BAD_MODULE = (
    "import os\n"
    "\n"
    "def f():\n"
    "    return os.getcwd() + helper_that_was_moved()\n"
    "\n"
    "GOOD = [x for x in range(3)]\n"
)
GOOD_MODULE = (
    "import os\n"
    "\n"
    "def f(a):\n"
    "    b = [i for i in a]\n"
    "    return os.getcwd(), b, len\n"
)


class UndefinedNamesTests(unittest.TestCase):
    def test_the_checker_itself_detects_a_leftover_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.py"
            bad.write_text(BAD_MODULE, encoding="utf-8")
            found = undefined_names(bad)
            self.assertEqual(1, len(found), found)
            self.assertIn("helper_that_was_moved", found[0])
            good = Path(tmp) / "good.py"
            good.write_text(GOOD_MODULE, encoding="utf-8")
            self.assertEqual([], undefined_names(good))

    def test_no_module_references_an_undefined_global(self) -> None:
        problems: list[str] = []
        for path in python_files():
            problems.extend(undefined_names(path))
        self.assertEqual([], problems, "\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
