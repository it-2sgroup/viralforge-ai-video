"""Compute the behaviours that are compared against golden files (see tests/parity/golden/)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.parity import fixtures as fx
from tests.parity import harness as H

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

VF_COMMANDS = [
    "new", "status", "flow-doctor", "flow-login", "flow-rotate", "research-add", "brief-validate",
    "plan-validate", "gen", "edit", "retry", "flow-accounts", "batch", "workspace", "flow-cleanup",
    "research-niche", "analyze-url", "plan", "generate", "postprod",  # the lower-level commands are vf subcommands too
]
VF_SUBCOMMANDS = [("workspace", "init"), ("workspace", "doctor"), ("workspace", "migrate")]
VIRALFORGE_COMMANDS = ["research-niche", "analyze-url", "plan", "generate", "postprod"]
TOLERANCE = {"duration": 0.15}


# ----------------------------------------------------------------------------------------------- helpers
def probe(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(res.stdout)
    video = [s for s in data["streams"] if s["codec_type"] == "video"][0]
    return {
        "duration": round(float(data["format"]["duration"]), 2),
        "width": video["width"],
        "height": video["height"],
        "fps": video["r_frame_rate"],
        "streams": sorted({s["codec_type"] for s in data["streams"]}),
    }


def _db_dump(pid: int) -> dict:
    import vforge.core.database as db

    conn = db.get_db()
    try:
        proj = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        scenes = conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()
        return {"project": dict(proj) if proj else None, "scenes": [dict(s) for s in scenes]}
    finally:
        conn.close()


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ----------------------------------------------------------------------------------------------- computers
def compute_cli_help() -> dict:
    env = {**os.environ, "PYTHONUTF8": "1", "COLUMNS": "100", "NO_COLOR": "1"}

    def help_of(script: str, *cmd: str) -> str:
        res = subprocess.run(
            [sys.executable, script, *cmd, "-h"], cwd=str(H.REPO), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120,
        )
        lines = [ln.rstrip() for ln in (res.stdout or "").replace("\r\n", "\n").split("\n")]
        return "\n".join(lines).strip()

    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "vf": {
            "(root)": help_of("vf.py"),
            **{c: help_of("vf.py", c) for c in VF_COMMANDS},
            **{" ".join(c): help_of("vf.py", *c) for c in VF_SUBCOMMANDS},
        },
        "viralforge": {"(root)": help_of("viralforge.py"), **{c: help_of("viralforge.py", c) for c in VIRALFORGE_COMMANDS}},
    }


def _reduce_openapi(spec: dict) -> dict:
    out: dict = {"paths": {}, "schemas": {}}
    for path, methods in spec.get("paths", {}).items():
        for method, detail in methods.items():
            body = (((detail.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema") or {}
            out["paths"][f"{method.upper()} {path}"] = {
                "params": sorted(
                    f"{p['in']}:{p['name']}:{'req' if p.get('required') else 'opt'}" for p in detail.get("parameters", [])
                ),
                "body": body.get("$ref") or body.get("type"),
            }
    for name, schema in (spec.get("components", {}).get("schemas", {}) or {}).items():
        props = {}
        for key, val in (schema.get("properties") or {}).items():
            props[key] = val.get("type") or ("anyOf" if "anyOf" in val else val.get("$ref", "?"))
        out["schemas"][name] = {"properties": props, "required": sorted(schema.get("required", []))}
    return out


def compute_openapi() -> dict:
    import vforge.studio.server as srv

    return _reduce_openapi(srv.app.openapi())


def compute_db_schema() -> dict:
    import vforge.core.database as db

    with H.sandbox() as sb:
        conn = db.get_db()
        try:
            objects = conn.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).fetchall()
            tables = [r["name"] for r in objects if r["type"] == "table"]
            counts = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"] for t in tables}
            users = sorted((r["username"], r["role"]) for r in conn.execute("SELECT username, role FROM users"))
            titles = sorted(r["title"] for r in conn.execute("SELECT title FROM projects"))
            return {
                "objects": [{"type": r["type"], "name": r["name"], "sql": " ".join((r["sql"] or "").split())} for r in objects],
                "row_counts": counts,
                "users": [list(u) for u in users],
                "seed_project_titles": titles,
            }
        finally:
            conn.close()


def compute_project_flow() -> dict:
    from vforge.cli.commands import plan_io

    out: dict = {}
    with H.sandbox() as sb:
        slug = "fixture-demo"

        def step(name: str, *argv: str) -> dict:
            code, text = H.run_vf(*argv, "--json")
            data = {"exit": code, "json": H.normalize(H.extract_json(text), sb.root)}
            out[name] = data
            return data

        step("new", "new", slug, "--title", "Fixture Demo", "--product", "Demo Product", "--scenes", "3", "--duration", "12")
        pdir = sb.projects / slug
        out["manifest_after_new"] = H.normalize(json.loads((pdir / "project.json").read_text(encoding="utf-8")), sb.root)
        out["brief_template"] = H.normalize(json.loads((pdir / "01_research" / "brief.json").read_text(encoding="utf-8")), sb.root)
        out["dirs_after_new"] = sorted(
            p.relative_to(pdir).as_posix() for p in pdir.rglob("*") if p.is_dir()
        )
        step("status_after_new", "status", slug)
        step("brief_validate_ok", "brief-validate", slug)
        step("status_missing_project", "status", "no-such-project")

        # broken brief
        step("new_bad_brief", "new", "bad-brief", "--title", "Bad Brief")
        bad_brief_path = sb.projects / "bad-brief" / "01_research" / "brief.json"
        bad = json.loads(bad_brief_path.read_text(encoding="utf-8"))
        bad.pop("usps")
        bad["visual_anchors"].pop("product_anchor")
        bad_brief_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        step("brief_validate_bad", "brief-validate", "bad-brief")

        # valid plan + sync to DB
        fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
        plan = fx.make_plan("reference/demo_ref.png")
        plan_path = pdir / "02_plan" / "plan.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        step("plan_validate_ok", "plan-validate", slug)
        manifest = json.loads((pdir / "project.json").read_text(encoding="utf-8"))
        pid = int(manifest["db_project_id"])
        out["manifest_after_plan"] = H.normalize(manifest, sb.root)
        out["plan_after_validate"] = H.normalize(json.loads(plan_path.read_text(encoding="utf-8")), sb.root)
        out["db_after_sync"] = H.normalize(_db_dump(pid), sb.root)
        step("status_after_plan", "status", slug)

        exported = plan_io.export_project_to_plan_json(pid, sb.root / "exported_plan.json")
        out["exported_plan"] = H.normalize(exported, sb.root)

        # re-import must be idempotent (same scene rows, no duplicates)
        step("plan_validate_again", "plan-validate", slug)
        out["scene_count_after_reimport"] = len(_db_dump(pid)["scenes"])

        # broken plan
        step("new_bad_plan", "new", "bad-plan", "--title", "Bad Plan")
        bad_plan = fx.make_bad_plan("reference/missing.png")
        (sb.projects / "bad-plan" / "02_plan" / "plan.json").write_text(json.dumps(bad_plan, ensure_ascii=False), encoding="utf-8")
        step("plan_validate_bad", "plan-validate", "bad-plan")
    return out


def compute_assemble() -> dict:
    import vforge.core.database as db
    import vforge.flow.worker as fw

    out: dict = {}
    with H.sandbox() as sb:
        slug = "fixture-assemble"
        H.run_vf("new", slug, "--title", "Assemble", "--json")
        fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
        plan = fx.make_plan("reference/demo_ref.png")
        pdir = sb.projects / slug
        (pdir / "02_plan" / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        H.run_vf("plan-validate", slug, "--json")
        pid = int(json.loads((pdir / "project.json").read_text(encoding="utf-8"))["db_project_id"])

        raw_seconds = [8.0, 8.0, 4.0]
        conn = db.get_db()
        scenes = conn.execute("SELECT id, scene_order FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()
        proj_dir = sb.storage / f"proj_{pid}"
        for sc, secs in zip(scenes, raw_seconds):
            clip = fx.make_clip(proj_dir / f"scene_{sc['id']}_clip.mp4", secs)
            conn.execute(
                "UPDATE scenes SET video_clip_relpath = ? WHERE id = ?",
                (clip.relative_to(sb.root).as_posix(), sc["id"]),
            )
        conn.commit()
        conn.close()

        rel = fw.assemble_project_video(pid, None, 1.55)
        out["silent_returns_relpath"] = bool(rel)
        out["silent_probe"] = probe(sb.root / rel) if rel else None

        for sc in scenes:
            fx.make_wav(proj_dir / "elevenlabs_voices" / f"scene_{sc['scene_order']:02d}_fitted.wav", 5.0)
        rel2 = fw.assemble_project_video(pid, None, 1.55)
        out["voiced_returns_relpath"] = bool(rel2)
        out["voiced_probe"] = probe(sb.root / rel2) if rel2 else None
    return out


def compute_real_plan(plan_path: Path) -> dict:
    """plan-validate result for a *real* plan.json, run in a sandbox. Read-only for the source project: the plan and
    the reference images it mentions are copied into the sandbox; nothing is written back. The result is kept
    outside the repository (it may mention brand names), see tests/parity/capture_real_plans.py."""
    import shutil

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    rels = {s.get("ref_image_relpath") for s in plan.get("scenes", [])} | set(plan.get("reference_assets") or [])
    with H.sandbox() as sb:
        H.run_vf("new", "real-check", "--title", "Real Check", "--json")
        pdir = sb.projects / "real-check"
        shutil.copy2(plan_path, pdir / "02_plan" / "plan.json")
        for rel in sorted(r for r in rels if r):
            src = H.REPO / rel
            if src.is_file():
                dst = sb.root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        code, text = H.run_vf("plan-validate", "real-check", "--json")
        data = H.normalize(H.extract_json(text), sb.root)
        data.pop("db_project_id", None)
        data.pop("summary", None)
        return {"exit": code, "result": data}


COMPUTERS = {
    "cli_help": compute_cli_help,
    "openapi": compute_openapi,
    "db_schema": compute_db_schema,
    "project_flow": compute_project_flow,
    "assemble_probe": compute_assemble,
}


def compute_all() -> dict:
    return {name: fn() for name, fn in COMPUTERS.items()}


# ----------------------------------------------------------------------------------------------- compare
def diff(actual, golden, path: str = "$") -> list[str]:
    """Structural comparison with a small tolerance for float durations produced by ffmpeg."""
    out: list[str] = []
    if isinstance(golden, dict) and isinstance(actual, dict):
        for key in sorted(set(golden) | set(actual)):
            if key not in actual:
                out.append(f"{path}.{key}: missing in actual")
            elif key not in golden:
                out.append(f"{path}.{key}: unexpected key in actual")
            else:
                out.extend(diff(actual[key], golden[key], f"{path}.{key}"))
    elif isinstance(golden, list) and isinstance(actual, list):
        if len(golden) != len(actual):
            out.append(f"{path}: list length {len(actual)} != golden {len(golden)}")
        for i, (a, g) in enumerate(zip(actual, golden)):
            out.extend(diff(a, g, f"{path}[{i}]"))
    elif isinstance(golden, float) and isinstance(actual, (int, float)):
        tol = TOLERANCE.get(path.rsplit(".", 1)[-1], 0.0)
        if abs(actual - golden) > tol:
            out.append(f"{path}: {actual} != golden {golden} (tol {tol})")
    elif actual != golden:
        out.append(f"{path}: {str(actual)[:160]!r} != golden {str(golden)[:160]!r}")
    return out


def load_golden(name: str) -> dict:
    return json.loads((GOLDEN_DIR / f"{name}.json").read_text(encoding="utf-8"))


def write_golden(name: str, data: dict) -> None:
    _write_json(GOLDEN_DIR / f"{name}.json", json.loads(json.dumps(data, sort_keys=True)))
