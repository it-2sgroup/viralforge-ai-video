"""Google Flow page interaction: settings, composer, prompt submission (all UI selectors live here)."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import List, Optional

from vforge.config import defaults
from vforge.flow.common import _attach_reference_image_if_present, _find_uploaded_item
from vforge.flow import matching as flow_matching
from vforge.flow import tracker as flow_tracker
from vforge.flow import ui_labels


MODEL_MENU_TRIGGERS = tuple(f"button[aria-label={ui_labels.quote(label)}]" for label in ui_labels.labels("model_menu"))
MODEL_MENU_TRIGGER = MODEL_MENU_TRIGGERS[0]  # the Vietnamese interface (verified on the real Flow page)
# Video menu items carry `.model-select-option`, while Image menu items (`Nano Banana Pro`, `Nano Banana 2.1`,
# `Nano Banana 2 Lite`) are bare `<flow-menu-item>` elements with no class. `"flow-menu-item"` matches both.
MODEL_MENU_ITEM = "flow-menu-item"


def _model_text(el) -> str:
    return (el.inner_text() or "").replace("arrow_drop_down", "").replace("\n", " ").strip()


def _select_flow_model(page, overlay, fixed_model_name: str, model_pattern) -> str:
    """Select the video/image model in the settings popover and return the model Flow shows afterwards ("" = no
    model control found).

    Current Flow: a menu button (aria-label "Chọn nhóm mô hình") that lists the models as `flow-menu-item`s.
    Older Flow: a `mat-select` with `mat-option`s. The returned text is what Flow really shows, so the caller can tell
    when the requested model could not be selected."""
    def matches(text: str) -> bool:
        return bool(model_pattern.search(text)) if model_pattern is not None else fixed_model_name.lower() in text.lower()

    trigger = ui_labels.first_present(overlay.locator, MODEL_MENU_TRIGGERS)
    if trigger.count() > 0:
        current = _model_text(trigger.first)
        if matches(current):
            return current
        trigger.first.click()
        page.wait_for_timeout(900)
        flt = model_pattern if model_pattern is not None else fixed_model_name
        item = page.locator(MODEL_MENU_ITEM).filter(has_text=flt).first
        if item.count() == 0:
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            return current
        btn = item.locator("button[role='menuitem']").first
        if btn.count() == 0:
            btn = item.locator("button.mat-mdc-menu-item, button").first
        (btn if btn.count() > 0 else item).click()
        page.wait_for_timeout(1200)
        try:
            return _model_text(trigger.first) or current
        except Exception:
            return current

    model_select = overlay.locator("mat-select, button.model-select, [role='combobox']").first
    if model_select.count() == 0:
        return ""
    current = _model_text(model_select)
    if matches(current):
        return current
    model_select.click()
    page.wait_for_timeout(500)
    opt = page.locator("mat-option, [role='option']").filter(has_text=model_pattern if model_pattern is not None else fixed_model_name).first
    if opt.count() == 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        return current
    opt.click()
    page.wait_for_timeout(500)
    try:
        return _model_text(model_select) or fixed_model_name
    except Exception:
        return fixed_model_name


def _parse_leading_int(text: str) -> Optional[int]:
    m = re.search(r"(\d+)", text or "")
    return int(m.group(1)) if m else None


def _select_flow_video_duration(page, overlay, target_sec: int) -> None:
    """Set Google Flow's clip duration control to `target_sec` (capped at `flow_video_duration_sec`, default <= 6s).

    Supports both:
      - `<flow-duration-slider>` (`<mat-slider>` range input) used by Omni 1.2 Flash
      - `<mat-button-toggle>` duration pills ("4 giây", "6 giây" / "4s", "6s") used by Veo 3.1 models"""
    cap = max(4, min(8, int(defaults.get("flow_video_duration_sec"))))
    wanted = max(4, min(cap, int(target_sec or cap)))

    # 1. Slider control (`flow-duration-slider` on Omni 1.2 Flash)
    try:
        slider = overlay.locator("flow-duration-slider input[type='range']")
        if slider.count() > 0:
            val_loc = overlay.locator("flow-duration-slider .duration-slider-value")
            cur_sec = _parse_leading_int(val_loc.first.inner_text()) if val_loc.count() > 0 else None
            if cur_sec != wanted:
                try:
                    slider.first.focus()
                    if cur_sec is not None:
                        step_key = "ArrowLeft" if wanted < cur_sec else "ArrowRight"
                        for _ in range(min(8, abs(cur_sec - wanted))):
                            page.keyboard.press(step_key)
                            page.wait_for_timeout(80)
                    cur_after = _parse_leading_int(val_loc.first.inner_text()) if val_loc.count() > 0 else None
                    if cur_after != wanted:
                        slider.first.evaluate(
                            """(el, v) => {
                                el.value = String(v);
                                el.dispatchEvent(new Event('input', { bubbles: true }));
                                el.dispatchEvent(new Event('change', { bubbles: true }));
                            }""",
                            wanted,
                        )
                        page.wait_for_timeout(250)
                except Exception:
                    pass
            return
    except Exception:
        pass

    # 2. Discrete button toggles ("4 giây" / "6 giây" on Veo 3.1; never pick 8s when cap <= 6)
    candidates = [4, 6] if wanted <= 4 else ([5, 6, 4] if wanted == 5 else [6, 4])
    units = "|".join(re.escape(u) for u in ui_labels.labels("seconds_unit"))
    for sec in candidates:
        if sec > cap:
            continue
        try:
            pat = re.compile(rf"^\s*{sec}\s*(?:{units})\b", re.IGNORECASE)
            btn = overlay.locator("mat-button-toggle").filter(has_text=pat)
            if btn.count() > 0:
                btn.first.click()
                page.wait_for_timeout(300)
                return
        except Exception:
            continue


def _configure_flow_settings_dynamic(
    page,
    media_type: str = "video",  # 'image' | 'video'
    aspect_ratio: str = "9:16",
    use_frames_mode: bool = False,
    fixed_model_name: str = "",
    model_pattern=None,
    video_duration_sec: Optional[int] = None,
) -> str:
    """Configure Google Flow settings and lock an AI model. `model_pattern` (a compiled regex) picks the model option
    by its text instead of `fixed_model_name`; the return value is the model Flow actually shows afterwards, so the
    caller can tell when the requested model could not be selected."""
    selected_model = fixed_model_name
    trig = page.locator("button.settings-trigger-button")
    if trig.count() == 0:
        return selected_model
    trig.first.click()
    page.wait_for_timeout(1000)

    overlay = page.locator(".cdk-overlay-container")

    def pick_model() -> None:
        """Choose the model right after the image/video tab: the options below (resolution, durations) depend on it."""
        nonlocal selected_model
        if not (fixed_model_name or model_pattern is not None):
            return
        try:
            picked = _select_flow_model(page, overlay, fixed_model_name, model_pattern)
            if picked:
                selected_model = picked
        except Exception:
            pass

    if media_type == "image":
        tab = ui_labels.first_present(lambda label: overlay.locator("mat-button-toggle").filter(has_text=label), "images_tab")
        if tab.count() > 0:
            tab.first.click()
            page.wait_for_timeout(600)
        pick_model()
        ar_btn = overlay.locator("mat-button-toggle").filter(has_text=aspect_ratio)
        if ar_btn.count() > 0:
            ar_btn.first.click()
            page.wait_for_timeout(400)
    else:
        tab = ui_labels.first_present(lambda label: overlay.locator("mat-button-toggle").filter(has_text=label), "videos_tab")
        if tab.count() > 0:
            tab.first.click()
            page.wait_for_timeout(600)
        pick_model()
        mode_key = "frames_mode" if use_frames_mode else "ingredients_mode"
        m_btn = ui_labels.first_present(lambda label: overlay.locator("mat-button-toggle").filter(has_text=label), mode_key)
        if m_btn.count() > 0:
            m_btn.first.click()
            page.wait_for_timeout(400)
        vid_ar = "9:16" if aspect_ratio in ("9:16", "3:4", "1:1") else "16:9"
        ar_btn = overlay.locator("mat-button-toggle").filter(has_text=vid_ar)
        if ar_btn.count() > 0:
            ar_btn.first.click()
            page.wait_for_timeout(400)
        res_btn = overlay.locator("mat-button-toggle").filter(has_text="720p")
        if res_btn.count() > 0:
            res_btn.first.click()
            page.wait_for_timeout(300)
        dur_target = int(video_duration_sec) if video_duration_sec else int(defaults.get("flow_video_duration_sec"))
        _select_flow_video_duration(page, overlay, dur_target)

    x1_btn = overlay.locator("mat-button-toggle").filter(has_text="x1")
    if x1_btn.count() > 0:
        x1_btn.first.click()
        page.wait_for_timeout(300)

    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    return selected_model


def _extract_all_image_urls(page) -> List[str]:
    imgs = page.evaluate("""() => {
        return Array.from(document.querySelectorAll('img')).map(img => ({
            src: img.currentSrc || img.src || '',
            w: img.naturalWidth || img.width || 0
        })).filter(x => x.src && x.src.startsWith('http') && !x.src.includes('googleusercontent.com/a/') && (x.w > 120 || x.src.includes('/asb/'))).map(x => x.src);
    }""")
    return list(dict.fromkeys(imgs))


def create_button(page):
    """The composer's submit button ('Bắt đầu tạo' / 'Create'); `count() == 0` when the page has none."""
    return ui_labels.first_present(lambda label: page.locator(f"button[aria-label={ui_labels.quote(label)}]"), "create_button").first


def _clear_composer_attachment_chip(page) -> None:
    try:
        for _ in range(7):
            clear_btns = page.locator('button:has-text("close"), ' + ui_labels.css_attr("button", "aria-label", "remove_attachment", op="*="))
            if clear_btns.count() > 0 and clear_btns.first.is_visible():
                clear_btns.first.click(timeout=1200)
                page.wait_for_timeout(280)
            else:
                break
    except Exception:
        pass


def ensure_clean_rgb_png(image_path: Path, cache_dir: Optional[Path] = None) -> Path:
    """Ensure `image_path` has genuine RGB PNG bytes (Flow serves generated images as WebP bytes even when saved as
    `.jpg`, which triggers an upload `(!)` chip inside `Khung hình` Start/End slots unless normalized to real PNG)."""
    if not image_path or not image_path.exists():
        return image_path
    try:
        head = image_path.read_bytes()[:12]
        if head.startswith(b"\x89PNG\r\n\x1a\n") and image_path.suffix.lower() == ".png":
            return image_path
        if cache_dir is None:
            return image_path
        cache_dir.mkdir(parents=True, exist_ok=True)
        mtime_tag = int(image_path.stat().st_mtime)
        safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", image_path.stem)[:48] or "frame"
        out_png = cache_dir / f"{safe_stem}_{mtime_tag}.png"
        if not out_png.exists():
            try:
                from PIL import Image

                Image.open(image_path).convert("RGB").save(out_png, "PNG")
            except ImportError:  # Pillow is optional: ffmpeg (a hard requirement of the toolkit) does the same conversion
                import shutil
                import subprocess

                ffmpeg = shutil.which("ffmpeg")
                if not ffmpeg:
                    return image_path
                subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(image_path), "-frames:v", "1", "-pix_fmt", "rgb24", str(out_png)], capture_output=True, check=True, timeout=60)
        return out_png
    except Exception:
        return image_path


def _find_frame_slot_button(page, slot_key: str):
    """Find the visible 'Bắt đầu' / 'Kết thúc' ('Start' / 'End') slot button in Google Flow's Frames composer."""
    pat = ui_labels.text_regex(slot_key, exact=True)
    btns = page.locator("button").filter(has_text=pat)
    for i in range(min(btns.count(), 10)):
        cand = btns.nth(i)
        try:
            if cand.is_visible():
                return cand
        except Exception:
            continue
    for label in ui_labels.labels(slot_key):
        loc = page.get_by_text(label, exact=True)
        for i in range(min(loc.count(), 10)):
            try:
                if loc.nth(i).is_visible():
                    return loc.nth(i)
            except Exception:
                continue
    return None


def _attach_frame_slot(page, slot_key: str, image_path: Optional[Path], cache_dir: Optional[Path] = None) -> bool:
    """Attach a Start Frame (`start_frame_slot`) or End Frame (`end_frame_slot`) in Google Flow's `Khung hình` mode."""
    if not image_path or not image_path.exists():
        return False
    clean_png = ensure_clean_rgb_png(image_path, cache_dir=cache_dir)

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(350)

    slot_btn = _find_frame_slot_button(page, slot_key)
    if slot_btn is None:
        return False

    try:
        slot_btn.click()
        page.wait_for_timeout(1000)
        overlay = page.locator(".cdk-overlay-container")
        apply_pat = ui_labels.text_regex("apply_frame")

        # 1. Reuse if already in 'Tệp tải lên' / 'Uploads'
        up_tab = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=True), "uploads_tab")
        if up_tab.count() > 0 and up_tab.first.is_visible():
            up_tab.first.click()
            page.wait_for_timeout(700)
            existing = _find_uploaded_item(overlay, clean_png.name)
            if existing is not None:
                existing.click()
                page.wait_for_timeout(650)
                ins = overlay.locator("button").filter(has_text=apply_pat)
                if ins.count() > 0 and ins.first.is_visible():
                    ins.first.click()
                    page.wait_for_timeout(800)
                return True

        # 2. Upload genuine PNG
        upload_btn = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=False), "upload_content")
        if upload_btn.count() == 0:
            upload_btn = ui_labels.first_present(lambda label: page.get_by_text(label, exact=False), "upload_content")
        if upload_btn.count() > 0 and upload_btn.first.is_visible():
            with page.expect_file_chooser(timeout=12000) as fc_info:
                upload_btn.first.click()
            fc_info.value.set_files(str(clean_png))
            for _ in range(18):
                page.wait_for_timeout(1000)
                has_pct = page.evaluate(
                    """() => Array.from(document.querySelectorAll('*')).some(el => /^\\d{1,2}%$/.test((el.innerText || '').trim()))"""
                )
                if not has_pct:
                    break
            page.wait_for_timeout(1600)

            # 3. If slot still shows its placeholder text, pick the uploaded file from Uploads tab
            if _find_frame_slot_button(page, slot_key) is not None:
                if page.locator(".cdk-overlay-backdrop").count() == 0:
                    again = _find_frame_slot_button(page, slot_key)
                    if again is not None:
                        again.click()
                        page.wait_for_timeout(900)
                overlay = page.locator(".cdk-overlay-container")
                up_tab = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=True), "uploads_tab")
                if up_tab.count() > 0 and up_tab.first.is_visible():
                    up_tab.first.click()
                    page.wait_for_timeout(800)
                item = _find_uploaded_item(overlay, clean_png.name)
                if item is not None:
                    item.click()
                    page.wait_for_timeout(650)
                ins = overlay.locator("button").filter(has_text=apply_pat)
                if ins.count() > 0 and ins.first.is_visible():
                    ins.first.click()
                    page.wait_for_timeout(800)
            return True
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
    return False


def _submit_scene_to_flow_composer(
    page,
    sc: dict,
    media_type: str,
    attach_img,
    sniffer: flow_matching.FlowNetworkSniffer,
    tracker: flow_tracker.UserJobTracker,
    use_frames_mode: bool = False,
    start_frame: Optional[Path] = None,
    end_frame: Optional[Path] = None,
    png_cache_dir: Optional[Path] = None,
    prompt_override: Optional[str] = None,
) -> None:
    """Attach reference ingredients (up to `max_ref_images` = 5 in Ingredients mode) OR Start/End frames (`Khung hình`
    mode for hard physical scenes), fill the prompt into Google Flow's composer, and click 'Bắt đầu tạo'."""
    sc_id = int(sc["id"])
    sc_order = int(sc["scene_order"])
    max_refs = max(1, int(defaults.get("max_ref_images")))

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(350)

    _clear_composer_attachment_chip(page)

    if media_type == "video" and use_frames_mode:
        attached_slots: List[str] = []
        if start_frame and start_frame.exists():
            if _attach_frame_slot(page, "start_frame_slot", start_frame, cache_dir=png_cache_dir):
                attached_slots.append(f"Đầu=`{start_frame.name}`")
            page.wait_for_timeout(450)
        if end_frame and end_frame.exists():
            if _attach_frame_slot(page, "end_frame_slot", end_frame, cache_dir=png_cache_dir):
                attached_slots.append(f"Cuối=`{end_frame.name}`")
            page.wait_for_timeout(450)
        if attached_slots:
            tracker.log(f"🖼️ [Cảnh #{sc_order:02d}] Đã gắn Khung hình Đầu → Cuối ({', '.join(attached_slots)})!")
    else:
        if attach_img is None:
            img_list: List[Path] = []
        elif isinstance(attach_img, (list, tuple)):
            img_list = [Path(p) for p in attach_img if p and Path(p).exists()][:max_refs]
        else:
            p_single = Path(attach_img)
            img_list = [p_single] if p_single.exists() else []

        if img_list:
            names = ", ".join(f"`{p.name}`" for p in img_list)
            tracker.log(f"📎 [Cảnh #{sc_order:02d}] Đang đính kèm {len(img_list)} ảnh tham chiếu ({names})...")
            attached_names = []
            for p_img in img_list:
                clean_p = ensure_clean_rgb_png(p_img, cache_dir=png_cache_dir) if png_cache_dir else p_img
                if _attach_reference_image_if_present(page, clean_p):
                    attached_names.append(p_img.name)
                if page.locator(".cdk-overlay-backdrop").count() > 0:
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(250)
            if attached_names:
                tracker.log(f"   ✅ Đã đính kèm {len(attached_names)}/{len(img_list)} ảnh ({', '.join(attached_names)}) vào Cảnh #{sc_order:02d}!")

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

    if prompt_override is not None:
        prompt_txt = prompt_override.split("--ar")[0].strip()
    elif media_type == "image":
        prompt_txt = (sc["image_prompt"] or sc["description_vi"] or "").split("--ar")[0].strip()
    else:
        prompt_txt = (sc["video_prompt"] or sc["description_vi"] or "").strip()

    sniffer.register_scene(sc_id, prompt_txt)
    prev_ack = sniffer.last_submit_ack_ts

    pbox = page.locator('div[contenteditable="true"]').first
    pbox.click(force=True)
    page.wait_for_timeout(150)
    try:
        page.keyboard.press("ControlOrMeta+A")
        page.keyboard.press("Backspace")
    except Exception:
        pass
    pbox.fill(prompt_txt)
    page.keyboard.type(" ")
    page.wait_for_timeout(450)

    sbtn = create_button(page)
    if sbtn.count() > 0:
        try:
            for _ in range(12):
                if sbtn.is_enabled():
                    break
                page.wait_for_timeout(400)
        except Exception:
            pass
        sbtn.click()
    else:
        page.keyboard.press("Enter")

    tracker.log(f"🚀 [Cảnh #{sc_order:02d}] Đã bắn lệnh lên hàng đợi GPU Google Flow (Chế độ Song Song)!")

    # Wait briefly (~2.0-3.5s) until Google Flow accepts the request into its queue before submitting the next scene
    t_sub = time.time()
    while time.time() - t_sub < 3.5:
        page.wait_for_timeout(450)
        if sniffer.last_submit_ack_ts > prev_ack and time.time() - t_sub >= 1.6:
            break
    page.wait_for_timeout(400)
