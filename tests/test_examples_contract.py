"""Phase 7: the neutral example project, JSON schemas and the contract (version, changelog, fingerprint)."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path

from vforge.core import paths, workspace as ws
from tests.parity import fixtures as fx
from tests.parity import harness as H
from tests.test_workspace import run_cli

REPO = H.REPO
SCHEMAS = REPO / "schemas"


# ---------------------------------------------------------------------------------------------------- mini validator
def validate(instance, schema, where: str = "$") -> list[str]:
    """The subset of JSON Schema the shipped schemas use (no external dependency)."""
    problems: list[str] = []
    expected = schema.get("type")
    kinds = {"object": dict, "array": list, "string": str, "number": (int, float), "integer": int, "boolean": bool}
    if expected:
        ok = isinstance(instance, kinds[expected]) and not (expected in ("number", "integer") and isinstance(instance, bool))
        if not ok:
            return [f"{where}: expected {expected}, got {type(instance).__name__}"]
    if "enum" in schema and instance not in schema["enum"]:
        problems.append(f"{where}: {instance!r} not in {schema['enum']}")
    if isinstance(instance, str) and len(instance) < schema.get("minLength", 0):
        problems.append(f"{where}: shorter than {schema['minLength']}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            problems.append(f"{where}: {instance} < {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            problems.append(f"{where}: {instance} > {schema['maximum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            problems.append(f"{where}: {instance} <= {schema['exclusiveMinimum']}")
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance or instance[key] in (None, "", [], {}):
                problems.append(f"{where}: missing or empty required `{key}`")
        for key, sub in schema.get("properties", {}).items():
            if key in instance:
                problems += validate(instance[key], sub, f"{where}.{key}")
    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            problems.append(f"{where}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            problems.append(f"{where}: more than {schema['maxItems']} items")
        if "items" in schema:
            for i, item in enumerate(instance):
                problems += validate(item, schema["items"], f"{where}[{i}]")
    return problems


def load_schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


class ExampleProjectTests(unittest.TestCase):
    def test_the_example_plan_and_brief_satisfy_the_schemas(self) -> None:
        plan = json.loads((REPO / "examples/demo-product/project/02_plan/plan.json").read_text(encoding="utf-8"))
        brief = json.loads((REPO / "examples/demo-product/project/01_research/brief.json").read_text(encoding="utf-8"))
        self.assertEqual([], validate(plan, load_schema("plan.schema.json")))
        self.assertEqual([], validate(brief, load_schema("brief.schema.json")))

    def test_init_with_example_gives_a_project_that_validates_with_no_errors_or_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "ws"
            code, _data, out = run_cli("workspace", "init", str(target), "--with-example", "--json")
            self.assertEqual(0, code, out)
            env = {"VF_WORKSPACE": str(target)}
            code, data, out = run_cli("brief-validate", "demo-product", "--json", env=env)
            self.assertEqual(0, code, out)
            code, data, out = run_cli("plan-validate", "demo-product", "--json", env=env)
            self.assertEqual(0, code, out)
            self.assertEqual([], data["errors"])
            self.assertEqual([], data["warnings"])
            self.assertEqual(4, data["total_scenes"])
            code, data, out = run_cli("status", "demo-product", "--json", env=env)
            self.assertEqual(0, code, out)

    def test_init_with_example_is_idempotent_and_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "ws"
            ws.init_workspace(target, with_example=True)
            plan = target / "projects" / "demo-product" / "02_plan" / "plan.json"
            plan.write_text('{"edited": true}', encoding="utf-8")
            info = ws.init_workspace(target, with_example=True)
            self.assertEqual('{"edited": true}', plan.read_text(encoding="utf-8"))
            self.assertIn("projects/demo-product/", info["kept"])

    def test_example_stays_small_and_brand_neutral(self) -> None:
        total = sum(p.stat().st_size for p in (REPO / "examples").rglob("*") if p.is_file())
        self.assertLess(total, 2 * 1024 * 1024)
        text = " ".join(p.read_text(encoding="utf-8").lower() for p in (REPO / "examples").rglob("*") if p.suffix in (".json", ".md"))
        for brand in ("saiza", "papacart", "max-kleen"):
            self.assertNotIn(brand, text)


class SchemaTests(unittest.TestCase):
    def test_schemas_are_valid_json_with_id_and_version(self) -> None:
        for name in ("brief.schema.json", "plan.schema.json"):
            schema = load_schema(name)
            self.assertIn("$id", schema, name)
            self.assertIn("version", schema, name)
            self.assertEqual("object", schema["type"], name)

    def test_what_the_cli_generates_conforms(self) -> None:
        plan = fx.make_plan("reference/demo_ref.png")
        self.assertEqual([], validate(plan, load_schema("plan.schema.json")))
        with H.sandbox() as sb:
            H.run_vf("new", "s1", "--title", "S", "--json")
            brief = json.loads((sb.projects / "s1" / "01_research" / "brief.json").read_text(encoding="utf-8"))
        self.assertEqual([], validate(brief, load_schema("brief.schema.json")))

    def test_broken_documents_are_rejected(self) -> None:
        plan_schema, brief_schema = load_schema("plan.schema.json"), load_schema("brief.schema.json")
        self.assertTrue(validate({}, plan_schema))
        self.assertTrue(validate({"scenes": []}, plan_schema))
        self.assertTrue(validate({"scenes": [{"image_prompt": "x", "video_prompt": "", "voiceover_vi": "v", "duration_sec": 3}]}, plan_schema))
        self.assertTrue(validate({"scenes": [{"image_prompt": "x", "video_prompt": "y", "voiceover_vi": "v", "duration_sec": "3"}]}, plan_schema))
        self.assertTrue(validate({"scenes": [{"image_prompt": "x", "video_prompt": "y", "voiceover_vi": "v", "duration_sec": 6.5}]}, plan_schema))
        self.assertTrue(validate({"scenes": [{"image_prompt": "x", "video_prompt": "y", "voiceover_vi": "v", "duration_sec": 4.0, "ref_image_relpaths": ["a", "b", "c", "d", "e", "f"]}]}, plan_schema))
        self.assertTrue(validate({"product_name_vi": "p"}, brief_schema))
        self.assertTrue(validate({"product_name_vi": "p", "usps": ["a"], "pain_points": ["b"], "visual_triggers": ["c"],
                                  "visual_anchors": {"character_anchor": "x"}}, brief_schema))


class ContractTests(unittest.TestCase):
    """The public contract (CLI help, Studio routes/models, schemas, workspace layout) may only change together with
    a new VERSION and a CHANGELOG entry: `python tests/contract/update_fingerprint.py` refuses to re-stamp otherwise."""

    def _fingerprint(self) -> str:
        digest = hashlib.sha256()
        for rel in ("tests/parity/golden/cli_help.json", "tests/parity/golden/openapi.json", "schemas/brief.schema.json", "schemas/plan.schema.json"):
            digest.update(rel.encode())
            digest.update((REPO / rel).read_bytes().replace(b"\r\n", b"\n"))
        digest.update(f"layout_version={paths.LAYOUT_VERSION}".encode())
        for name in sorted(ws.WORKSPACE_DIRS) + sorted(ws.RENDERED_FILES.values()):
            digest.update(name.encode())
        return digest.hexdigest()

    def test_version_file_and_changelog_agree(self) -> None:
        version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"## [{version}]", changelog)
        self.assertEqual(version, paths.toolkit_version())

    def test_contract_fingerprint_matches_the_recorded_one(self) -> None:
        recorded = json.loads((REPO / "tests/contract/fingerprint.json").read_text(encoding="utf-8"))
        version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(
            recorded["fingerprint"], self._fingerprint(),
            "The public contract changed (CLI help, Studio routes, schemas or workspace layout). Bump VERSION, add a CHANGELOG "
            "entry, then run: python tests/contract/update_fingerprint.py",
        )
        self.assertEqual(version, recorded["version"], "VERSION changed without re-stamping tests/contract/fingerprint.json")


if __name__ == "__main__":
    unittest.main()
