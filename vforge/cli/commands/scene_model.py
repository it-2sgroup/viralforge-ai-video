"""`scene-model`: choose which Google Flow video model renders each scene and mark the key scenes.

Key scenes (the hook, the moment that proves the claim, the hero shot with readable packaging) are rendered with the
premium model Veo 3 Quality; every other scene uses the default Omni 1.2 Flash. See `vforge/flow/video_models.py`.
The choice is written to `02_plan/plan.json` (the source of truth) and to the Studio DB (so `gen` and the Web Studio
see it right away); it does not need `plan-validate` to be run again.
"""
from __future__ import annotations

import argparse
import json
import time

from vforge.cli import common as C
from vforge.flow import image_models, video_models


def _parse_scenes(text: str, total: int) -> list:
    out: list = []
    for part in str(text or "").replace(" ", "").split(","):
        if not part:
            continue
        if not part.isdigit() or not (1 <= int(part) <= total):
            raise C.InputError(f"Số cảnh không hợp lệ: `{part}` (video có {total} cảnh, đánh số từ 1).")
        if int(part) not in out:
            out.append(int(part))
    if not out:
        raise C.InputError("Nêu ít nhất một cảnh: --scenes 1,8,14")
    return out


def _view(scenes: list) -> list:
    rows = []
    for idx, sc in enumerate(scenes, 1):
        eff = video_models.resolve(sc)
        img_eff = image_models.resolve(sc)
        rows.append({
            "scene": idx,
            "model": eff,
            "model_label": video_models.label(eff),
            "image_model": img_eff,
            "image_model_label": image_models.label(img_eff),
            "video_input_mode": video_models.normalize_input_mode(sc.get("video_input_mode")),
            "uses_frames_mode": video_models.uses_frames_mode(sc),
            "key_scene": bool(sc.get("key_scene")),
            "explicit": video_models.normalize(sc.get("video_model")) if video_models.normalize(sc.get("video_model")) != video_models.AUTO else "",
            "key_reason": sc.get("key_reason", ""),
        })
    return rows


def _validate_rel_frame(raw: str | None, flag_name: str) -> str | None:
    if raw is None:
        return None
    val = raw.strip()
    if not val:
        return ""
    resolved = C.vf_paths.safe_join(C.PROJECT_ROOT, val)
    if resolved is None:
        raise C.InputError(f"`{flag_name} {val}` phải là đường dẫn tương đối bên trong workspace.")
    if not resolved.exists():
        raise C.InputError(f"File `{flag_name} {val}` không tồn tại trong workspace.")
    return val


def cmd_scene_model(args: argparse.Namespace) -> int:
    C.load_dotenv_file()
    C.init_db()
    slug = C.normalize_slug(args.slug)
    pdir = C.get_project_dir(slug)
    plan_path = pdir / "02_plan" / "plan.json"
    if not plan_path.is_file():
        raise C.InputError(f"Thiếu `{plan_path}`: viết kịch bản trước rồi chạy `vf plan-validate {slug}`.")
    data = C.read_json(plan_path)
    scenes = data.get("scenes") or []
    if not scenes:
        raise C.InputError("Danh sách `scenes` trong plan.json đang trống.")

    img_model_arg = getattr(args, "image_model", None)
    input_mode_arg = getattr(args, "input_mode", None)
    start_frame_arg = _validate_rel_frame(getattr(args, "start_frame", None), "--start-frame")
    end_frame_arg = _validate_rel_frame(getattr(args, "end_frame", None), "--end-frame")
    end_prompt_arg = getattr(args, "end_image_prompt", None)

    change = (
        args.model is not None
        or img_model_arg is not None
        or input_mode_arg is not None
        or start_frame_arg is not None
        or end_frame_arg is not None
        or end_prompt_arg is not None
        or args.key
        or args.no_key
        or args.reason is not None
    )
    if args.key and args.no_key:
        raise C.InputError("Chọn một trong hai: --key hoặc --no-key.")
    if args.model is not None and not video_models.is_valid(args.model):
        raise C.InputError(f"Model video không hợp lệ: `{args.model}`. Chọn: auto, {', '.join(video_models.MODELS)}.")
    if img_model_arg is not None and not image_models.is_valid(img_model_arg):
        raise C.InputError(f"Model tạo ảnh không hợp lệ: `{img_model_arg}`. Chọn: auto, {', '.join(image_models.MODELS)}.")
    if input_mode_arg is not None and not video_models.is_valid_input_mode(input_mode_arg):
        raise C.InputError(f"Chế độ đầu vào không hợp lệ: `{input_mode_arg}`. Chọn: {', '.join(video_models.INPUT_MODES)}.")

    changed: list = []
    if change:
        if not args.scenes:
            raise C.InputError("Nêu cảnh cần đổi: --scenes 1,8,14")
        wanted = _parse_scenes(args.scenes, len(scenes))
        for n in wanted:
            sc = scenes[n - 1]
            if args.model is not None:
                sc["video_model"] = video_models.normalize(args.model)
            if img_model_arg is not None:
                sc["image_model"] = image_models.normalize(img_model_arg)
            if input_mode_arg is not None:
                sc["video_input_mode"] = video_models.normalize_input_mode(input_mode_arg)
            if start_frame_arg is not None:
                sc["start_frame_relpath"] = start_frame_arg
            if end_frame_arg is not None:
                sc["end_frame_relpath"] = end_frame_arg
            if end_prompt_arg is not None:
                sc["end_image_prompt"] = end_prompt_arg.strip()
            if args.key:
                sc["key_scene"] = True
            if args.no_key:
                sc["key_scene"] = False
            if args.reason is not None:
                sc["key_reason"] = args.reason.strip()
            changed.append(n)
        plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        pid = 0
        mp = pdir / "project.json"
        if mp.is_file():
            pid = int(C.read_json(mp).get("db_project_id") or 0)
        if pid > 0:
            conn = C.get_db()
            try:
                for n in changed:
                    sc = scenes[n - 1]
                    stored_v = "" if video_models.normalize(sc.get("video_model")) == video_models.AUTO else video_models.normalize(sc.get("video_model"))
                    stored_i = "" if image_models.normalize(sc.get("image_model")) == image_models.AUTO else image_models.normalize(sc.get("image_model"))
                    stored_m = "" if video_models.normalize_input_mode(sc.get("video_input_mode")) == video_models.MODE_AUTO else video_models.normalize_input_mode(sc.get("video_input_mode"))
                    conn.execute(
                        """UPDATE scenes
                           SET video_model = ?, image_model = ?, video_input_mode = ?,
                               start_frame_relpath = ?, end_frame_relpath = ?, end_image_prompt = ?,
                               key_scene = ?, key_reason = ?, updated_at = ?
                           WHERE project_id = ? AND scene_order = ?""",
                        (
                            stored_v,
                            stored_i,
                            stored_m,
                            str(sc.get("start_frame_relpath") or ""),
                            str(sc.get("end_frame_relpath") or ""),
                            str(sc.get("end_image_prompt") or ""),
                            1 if sc.get("key_scene") else 0,
                            str(sc.get("key_reason") or ""),
                            time.time(),
                            pid,
                            n,
                        ),
                    )
                conn.commit()
            finally:
                conn.close()

    rows = _view(scenes)
    premium = [r["scene"] for r in rows if r["model"] == video_models.PREMIUM_MODEL]
    budget = video_models.premium_budget(len(scenes))
    _errors, warnings = video_models.check_plan_scenes(scenes)
    summary = (
        f"Đã cập nhật cảnh {', '.join(map(str, changed))}. " if changed else ""
    ) + f"{len(premium)}/{len(scenes)} cảnh dùng {video_models.label(video_models.PREMIUM_MODEL)}" + (f" (cảnh {', '.join(map(str, premium))})" if premium else "") + f", còn lại dùng {video_models.label(video_models.DEFAULT_MODEL)}. Mức khuyến nghị tối đa: {budget} cảnh cao cấp."
    C.emit_output({"ok": True, "command": "scene-model", "summary": summary, "premium_budget": budget, "scenes": rows, "warnings": warnings}, as_json=args.json)
    return 0
