"""`brief-validate` and `plan-validate`."""
from __future__ import annotations

import argparse
import json
import re
import time

from vforge.cli import common as C


def cmd_brief_validate(args: argparse.Namespace) -> int:
    slug = args.slug.strip().lower()
    brief_path = C.get_project_dir(slug) / "01_research" / "brief.json"
    if not brief_path.exists():
        C.emit_output({"ok": False, "command": "brief-validate", "summary": f"Thiếu file `{brief_path}`"}, as_json=args.json)
        return 1

    data = C.read_json(brief_path)
    errors = []
    for req_key in ("product_name_vi", "usps", "pain_points", "visual_triggers", "visual_anchors"):
        if not data.get(req_key):
            errors.append(f"Thiếu trường `{req_key}` trong brief.json")
    va = data.get("visual_anchors") or {}
    for ak in ("character_anchor", "environment_anchor", "product_anchor"):
        if not va.get(ak):
            errors.append(f"Thiếu `{ak}` trong visual_anchors")

    ok = len(errors) == 0
    C.safe_report_step(slug, "brief", "done" if ok else "error", "Brief hợp lệ." if ok else "Brief chưa đạt: " + "; ".join(errors[:3]))
    C.emit_output(
        {
            "ok": ok,
            "command": "brief-validate",
            "summary": "Hồ sơ `brief.json` hợp lệ 100%!" if ok else f"Phát hiện {len(errors)} lỗi trong `brief.json`",
            "errors": errors,
        },
        as_json=args.json,
    )
    return 0 if ok else 1


def _research_waiver(slug: str, pdir, args: argparse.Namespace) -> str:
    """Non-empty (the warning to show) when the research-depth gate does not apply to this video:
    - `--script-provided --reason "..."`: the person supplied the full script and prompts; the exemption and its reason
      are recorded in `project.json` (`research_waiver`) so it is visible and auditable, not a silent skip;
    - an existing `research_waiver` in `project.json` (same video, validated again later);
    - `skip_research_depth_gate` in the person's `autonomy.json`."""
    from vforge.core import autonomy

    manifest_path = pdir / "project.json"
    try:
        manifest = C.read_json(manifest_path) if manifest_path.exists() else {}
    except C.InputError:
        manifest = {}
    if getattr(args, "script_provided", False):
        reason = (getattr(args, "reason", "") or "").strip()
        if not reason:
            raise C.InputError("`--script-provided` cần `--reason \"...\"` (vì sao bỏ qua nghiên cứu sâu, ví dụ: người dùng đã đưa kịch bản và prompt đầy đủ).")
        manifest["research_waiver"] = {"script_provided": True, "reason": reason, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "set_by": "plan-validate --script-provided"}
        manifest["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    waiver = manifest.get("research_waiver")
    if isinstance(waiver, dict) and waiver.get("script_provided"):
        return f"Bỏ qua cổng độ sâu nghiên cứu: kịch bản có sẵn do người dùng cung cấp ({waiver.get('reason', '')}). Đã ghi vào project.json (research_waiver)."
    if autonomy.get("skip_research_depth_gate"):
        return "Bỏ qua cổng độ sâu nghiên cứu theo `skip_research_depth_gate` trong autonomy.json của workspace."
    return ""


def cmd_plan_validate(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = args.slug.strip().lower()
    pdir = C.get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"
    if not plan_path.exists():
        C.emit_output({"ok": False, "command": "plan-validate", "summary": f"Thiếu file `{plan_path}`"}, as_json=args.json)
        return 1

    data = C.read_json(plan_path)
    scenes = data.get("scenes") or []
    errors = []
    warnings = []

    try:  # optional packaging hints from the brief; a missing/corrupt brief must not break plan validation
        brief = C.read_json(pdir / "01_research" / "brief.json") if (pdir / "01_research" / "brief.json").exists() else {}
    except C.InputError:
        brief = {}
    sheet_only_tokens = list(brief.get("sheet_only_refs") or [])  # declared per product in brief.json, no default
    packaging_refs = list(brief.get("packaging_ref_images") or [])

    if not scenes:
        errors.append("Danh sách `scenes` trong plan.json đang trống.")

    min_dur = float(C.defaults.get("min_scene_duration_sec"))
    max_dur = float(C.defaults.get("max_scene_duration_sec"))
    max_refs = int(C.defaults.get("max_ref_images"))

    total_dur = 0.0
    for idx, sc in enumerate(scenes, 1):
        dur = float(sc.get("duration_sec") or 0)
        total_dur += dur
        if dur < min_dur or dur > max_dur:
            errors.append(f"Cảnh #{idx:02d}: duration_sec={dur}s nằm ngoài khoảng cho phép ({min_dur}s - {max_dur}s; tối đa {max_dur:g}s mỗi cảnh).")

        img_p = (sc.get("image_prompt") or "").strip()
        vid_p = (sc.get("video_prompt") or "").strip()
        vo = (sc.get("voiceover_vi") or "").strip()
        ref_list = sc.get("ref_image_relpaths")
        if isinstance(ref_list, list) and ref_list:
            ref_img = "|".join(str(x).strip() for x in ref_list if str(x).strip())
            sc["ref_image_relpath"] = ref_img
        else:
            ref_img = (sc.get("ref_image_relpath") or "").strip()

        if "[CONSISTENCY LOCK:" not in img_p or "[CONSISTENCY LOCK:" not in vid_p:
            errors.append(f"Cảnh #{idx:02d}: Thiếu tiền tố `[CONSISTENCY LOCK: ...]` trong image_prompt hoặc video_prompt.")

        end_img_p = (sc.get("end_image_prompt") or "").strip()
        if end_img_p and "[CONSISTENCY LOCK:" not in end_img_p:
            warnings.append(f"Cảnh #{idx:02d}: `end_image_prompt` nên bắt đầu bằng `[CONSISTENCY LOCK: ...]` để giữ đồng nhất với khung hình đầu.")

        for bad_w in C.VEO_FORBIDDEN_WORDS:
            if re.search(rf"\b{bad_w}\b", vid_p, flags=re.IGNORECASE):
                errors.append(f"Cảnh #{idx:02d}: `video_prompt` chứa từ `{bad_w}` dễ bị bộ lọc Google Flow Veo treo. Hãy đổi sang `pass`.")

        if "[" not in vo or "]" not in vo:
            warnings.append(f"Cảnh #{idx:02d}: `voiceover_vi` chưa có thẻ biểu cảm ElevenLabs v3 (`[excited gasp]`, `[exclaims]`, `[chuckles]`...). Hệ thống sẽ tự động gắn thêm.")

        # Check word speed (~2.5 to 5.2 words/sec excluding bracket tags)
        plain_vo = re.sub(r"\[[^\]]+\]", "", vo).strip()
        w_count = len(plain_vo.split())
        wps = w_count / max(dur, 1.0)
        if wps > 5.8:
            warnings.append(f"Cảnh #{idx:02d}: Lời thoại hơi dài ({w_count} chữ / {dur}s = {wps:.1f} chữ/giây). Nên rút gọn còn <= {int(dur*4.5)} chữ.")

        ref_parts = [p.strip() for p in ref_img.split("|") if p.strip()]
        if len(ref_parts) > max_refs:
            errors.append(f"Cảnh #{idx:02d}: Tối đa {max_refs} ảnh tham chiếu mỗi cảnh (đang gắn {len(ref_parts)} ảnh).")
        for rp in ref_parts:
            ref_path = C.vf_paths.safe_join(C.PROJECT_ROOT, rp)  # same rule as the renderer: relative, inside the workspace
            if ref_path is None:
                errors.append(f"Cảnh #{idx:02d}: Ảnh tham chiếu `{rp}` phải là đường dẫn tương đối trong workspace (ví dụ reference/anh.png).")
            elif not ref_path.exists():
                errors.append(f"Cảnh #{idx:02d}: File ảnh tham chiếu `{rp}` không tồn tại.")

        for slot_key, slot_label in (("start_frame_relpath", "khung hình đầu"), ("end_frame_relpath", "khung hình cuối")):
            fp_raw = (sc.get(slot_key) or "").strip()
            if not fp_raw:
                continue
            fp_path = C.vf_paths.safe_join(C.PROJECT_ROOT, fp_raw)
            if fp_path is None:
                errors.append(f"Cảnh #{idx:02d}: Ảnh {slot_label} `{fp_raw}` phải là đường dẫn tương đối trong workspace.")
            elif not fp_path.exists():
                errors.append(f"Cảnh #{idx:02d}: File ảnh {slot_label} `{fp_raw}` không tồn tại.")

        # Warn if the prompt mentions pouch/bag/packaging but none of ref_parts include a packaging ref (all are sheet-only).
        if ref_parts and all(any(tok in rp for tok in sheet_only_tokens) for rp in ref_parts) and any(w in vid_p.lower() for w in ["pouch", "bag", "túi", "packaging", "pack"]):
            hint = f"`{packaging_refs[0]}`" if packaging_refs else "ảnh có mặt trước bao bì thật"
            warnings.append(
                f"Cảnh #{idx:02d}: Prompt nhắc tới túi/bao bì nhưng đang gắn `{ref_img}` (chỉ có phần sản phẩm bên trong, dễ làm AI tự bịa bao bì). Đề xuất đổi sang {hint}."
            )

    from vforge.flow import video_models

    model_errors, model_warnings = video_models.check_plan_scenes(scenes)
    errors.extend(model_errors)
    warnings.extend(model_warnings)

    waiver_note = _research_waiver(slug, pdir, args)
    if waiver_note:
        warnings.append(waiver_note)
    elif not getattr(args, "skip_depth_check", False):
        from vforge.cli.commands.deep_research import started_at
        from vforge.research import evidence

        pid0 = C.register_video(slug)
        rep = evidence.analyze(pdir, started_at=started_at(pid0, pdir))
        if rep["has_plan"] and not rep["passed"]:
            errors.append(f"Nghiên cứu chưa đủ sâu (mức {rep['depth']}, {rep['score']}/100). Chạy `vf research-check {slug}` để xem còn thiếu gì: " + " | ".join(rep["next_actions"][:3]))
        elif not rep["has_plan"]:
            warnings.append("Chưa có kế hoạch nghiên cứu sâu (`vf research-plan`). Kịch bản dựa trên nghiên cứu nông thường kém đột phá; chạy `vf research-plan` rồi `vf research-check --strict` trước khi viết plan.")

    ok = len(errors) == 0
    db_pid = 0
    if ok:
        C.safe_report_step(slug, "plan", "done", f"Kịch bản {len(scenes)} cảnh, tổng {total_dur:.1f}s, đã qua kiểm tra." + (f" {len(warnings)} cảnh báo." if warnings else ""))
    else:
        C.safe_report_step(slug, "plan", "error", f"Kế hoạch có {len(errors)} lỗi: " + "; ".join(errors[:3]))
    if ok and args.sync_db:
        from vforge.cli.commands.plan_io import import_plan_json_to_db
        from vforge.core import plan_identity
        manifest_path = pdir / "project.json"
        existing_pid = 0
        campaign_id = 0
        conn_id = C.get_db()
        try:
            warnings.extend(plan_identity.fix_plan_file(slug, plan_path, C.read_json(manifest_path) if manifest_path.exists() else {}, conn_id))
        finally:
            conn_id.close()
        data = C.read_json(plan_path)
        if manifest_path.exists():
            m = C.read_json(manifest_path)
            existing_pid = int(m.get("db_project_id") or 0)
            campaign_id = C.manifest_campaign_id(m)
            if m.get("campaign") and not campaign_id:
                warnings.append(f"Chiến dịch `{m['campaign']}` trong project.json không tồn tại; video được tạo trong một chiến dịch riêng. Tạo bằng `vf campaign new` rồi `vf campaign add`.")
        if existing_pid > 0 and not int(data.get("project_id") or 0):
            data["project_id"] = existing_pid
            plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        db_pid = import_plan_json_to_db(plan_path, campaign_id)
        if int(data.get("project_id") or 0) != db_pid:
            data["project_id"] = db_pid
            plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if manifest_path.exists():
            m = C.read_json(manifest_path)
            m["db_project_id"] = db_pid
            m["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            manifest_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        C.safe_report_step(slug, "validate", "done", f"Đã đồng bộ {len(scenes)} cảnh vào Studio (project_id={db_pid}). Sẵn sàng tạo ảnh và video.")

    C.emit_output(
        {
            "ok": ok,
            "command": "plan-validate",
            "summary": f"Kế hoạch `plan.json` ({len(scenes)} cảnh, tổng {total_dur:.1f}s) {'HỢP LỆ' if ok else 'CÓ LỖI'}!" + (f" Đã đồng bộ vào DB (project_id={db_pid})." if db_pid else ""),
            "total_scenes": len(scenes),
            "total_duration_sec": round(total_dur, 2),
            "db_project_id": db_pid,
            "errors": errors,
            "warnings": warnings,
        },
        as_json=args.json,
    )
    return 0 if ok else 1
