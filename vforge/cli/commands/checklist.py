"""`checklist`: contact sheets for the agent to look at, every machine check, and the questions only eyes can answer."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Dict, List

from vforge.cli import common as C
from vforge.config import defaults
from vforge.core import scene_media
from vforge.media import checklist as mk


def _ref_paths(scene: dict, extra: List[str]) -> List[Path]:
    rels = [p.strip() for p in str(scene.get("ref_image_relpath") or "").split("|") if p.strip()] + list(extra)
    out = []
    for rel in rels:
        path = C.vf_paths.safe_join(C.PROJECT_ROOT, rel)
        if path is not None and path.is_file() and path not in out:
            out.append(path)
    return out[:1]


def cmd_checklist(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    pdir = C.get_project_dir(slug)
    out_dir = pdir / "04_edit" / "checklist"
    state_path = out_dir / "checklist.json"
    if args.set:  # `--set <id>=pass|fail`: the agent records what it saw on the sheets
        state = C.read_json(state_path) if state_path.exists() else None
        if not state:
            raise C.InputError(f"Chưa có checklist: chạy `vf checklist {slug}` trước.")
        for spec in args.set:
            key, _, verdict = spec.partition("=")
            item = next((i for i in state["items"] if i["id"] == key.strip()), None)
            if item is None or verdict.strip() not in ("pass", "fail"):
                raise C.InputError(f"`--set {spec}`: dùng `<id>=pass|fail` với id có trong checklist.json.")
            item["status"], item["checked_at"] = verdict.strip(), time.strftime("%Y-%m-%dT%H:%M:%S%z")
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        failed = [i["id"] for i in state["items"] if i["status"] == "fail"]
        pending = [i["id"] for i in state["items"] if i["status"] == "pending_visual_review"]
        C.emit_output({"ok": not failed, "command": "checklist", "summary": f"{len(failed)} mục không đạt, {len(pending)} mục chưa xem.", "failed": failed, "pending": pending}, as_json=args.json)
        return 0 if not failed else C.EXIT_RUNTIME

    pid = C._ensure_synced_db_project(slug)
    if pid <= 0:
        raise C.InputError(f"Chưa có `plan.json` hợp lệ cho `{slug}`.")
    conn = C.get_db()
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()]
        aspect = conn.execute("SELECT aspect_ratio FROM projects WHERE id = ?", (pid,)).fetchone()["aspect_ratio"] or "9:16"
    finally:
        conn.close()
    brief_path = pdir / "01_research" / "brief.json"
    brief = C.read_json(brief_path) if brief_path.exists() else {}
    images: Dict[int, Path] = {}
    clips: Dict[int, Path] = {}
    for r in rows:
        od = int(r["scene_order"])
        for rel, bucket in ((r["first_frame_relpath"], images), (r["video_clip_relpath"], clips)):
            if rel and (C.PROJECT_ROOT / rel).is_file():
                bucket[od] = C.PROJECT_ROOT / rel
    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / "frames"
    sheets: Dict[str, str] = {}

    if images and args.kind in ("all", "images"):
        if mk.contact_sheet([(f"{od:02d}", p) for od, p in sorted(images.items())], out_dir / "images_sheet.jpg"):
            sheets["images"] = str(out_dir / "images_sheet.jpg")
    cells = []
    for od, clip in sorted(clips.items()) if args.kind in ("all", "videos") else []:
        dur = mk.video_duration(clip) or 3.0
        for tag, t in (("a", 0.3), ("b", dur / 2), ("c", max(0.0, dur - 0.3))):
            if mk.frame_at(clip, t, work / f"{od:02d}{tag}.jpg"):
                cells.append((f"{od:02d}{tag}", work / f"{od:02d}{tag}.jpg"))
    if cells and mk.contact_sheet(cells, out_dir / "clips_sheet.jpg", cols=6, cell_w=180, cell_h=320):
        sheets["clips"] = str(out_dir / "clips_sheet.jpg")  # per scene: start, middle, end
    compare = []
    ranking = []
    for r in rows:
        od = int(r["scene_order"])
        refs = _ref_paths(r, args.ref)
        mid = work / f"{od:02d}b.jpg"
        shown = mid if mid.is_file() else images.get(od)
        if refs and shown:
            compare += [(f"ref{od:02d}", refs[0]), (f"{od:02d}", shown)]
            sim = mk.color_similarity(refs[0], shown)
            if sim is not None:
                ranking.append({"scene": od, "color_overlap": sim})
    if compare and mk.contact_sheet(compare, out_dir / "reference_vs_frames.jpg", cols=4, cell_w=270, cell_h=480):
        sheets["reference_vs_frames"] = str(out_dir / "reference_vs_frames.jpg")
    ranking.sort(key=lambda x: x["color_overlap"])

    checks: List[dict] = []
    scene_orders = [int(r["scene_order"]) for r in rows]
    for od in scene_orders:
        if od not in images and args.kind in ("all", "images"):
            checks.append({"scene": od, "code": "missing", "severity": "error", "detail": "chưa có ảnh", "kind": "image"})
        if od not in clips and args.kind in ("all", "videos"):
            checks.append({"scene": od, "code": "missing", "severity": "error", "detail": "chưa có clip", "kind": "video"})
    kinds = ("image",) if args.kind == "images" else ("video",) if args.kind == "videos" else ("image", "video")
    checks += scene_media.audit_project(pid, scene_orders, kinds)
    for r in rows:
        od = int(r["scene_order"])
        if od in clips and mk.video_duration(clips[od]) is not None:
            got, want = float(mk.video_duration(clips[od])), float(r["duration_sec"] or 0)
            if want and got + 0.3 < want / max(1.0, defaults.speed(None)):
                checks.append({"scene": od, "code": "short_clip", "severity": "warning", "detail": f"clip dài {got:.1f}s, ngắn hơn mức cần cho cảnh {want:.1f}s", "kind": "video"})

    items = []
    for qi, q in enumerate(mk.questions(brief, args.expect), 1):
        items.append({"id": f"q{qi}", "text": q, "status": "pending_visual_review"})
    state = {"slug": slug, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "sheets": sheets, "machine_checks": checks,
             "look_first": ranking[:5], "items": items, "aspect": aspect}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    errors = [c for c in checks if c.get("severity") == "error"]
    C.emit_output(
        {
            "ok": not errors,
            "command": "checklist",
            "summary": (f"{len(errors)} lỗi máy kiểm được (xem machine_checks). " if errors else "Máy kiểm xong, không thấy lỗi. ")
            + f"Xem {len(sheets)} bảng ảnh bằng read_file rồi ghi kết quả: `vf checklist {slug} --set q1=pass --set q2=fail`.",
            "sheets": sheets,
            "machine_checks": checks,
            "look_first": ranking[:5],
            "questions": items,
            "state_file": str(state_path),
        },
        as_json=args.json,
    )
    return 0 if not errors else C.EXIT_RUNTIME
