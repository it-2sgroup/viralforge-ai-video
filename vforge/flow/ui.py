"""Google Flow page interaction: settings, composer, prompt submission (all UI selectors live here)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import List

from vforge.flow.common import _attach_reference_image_if_present
from vforge.flow import matching as flow_matching
from vforge.flow import tracker as flow_tracker
from vforge.flow import ui_labels


MODEL_MENU_TRIGGERS = tuple(f"button[aria-label={ui_labels.quote(label)}]" for label in ui_labels.labels("model_menu"))
MODEL_MENU_TRIGGER = MODEL_MENU_TRIGGERS[0]  # the Vietnamese interface (verified on the real Flow page)
MODEL_MENU_ITEM = "flow-menu-item.model-select-option"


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


def _configure_flow_settings_dynamic(
    page,
    media_type: str = "video",  # 'image' | 'video'
    aspect_ratio: str = "9:16",
    use_frames_mode: bool = False,
    fixed_model_name: str = "",
    model_pattern=None,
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
        for _ in range(5):
            clear_btns = page.locator('button:has-text("close"), ' + ui_labels.css_attr("button", "aria-label", "remove_attachment", op="*="))
            if clear_btns.count() > 0 and clear_btns.first.is_visible():
                clear_btns.first.click(timeout=1200)
                page.wait_for_timeout(280)
            else:
                break
    except Exception:
        pass


def _submit_scene_to_flow_composer(
    page,
    sc: dict,
    media_type: str,
    attach_img,
    sniffer: flow_matching.FlowNetworkSniffer,
    tracker: flow_tracker.UserJobTracker,
) -> None:
    """Attach 1 or multiple reference images (up to 3 in Google Flow Ingredients mode), fill the prompt into
    Google Flow's composer, and click the create button ('Bắt đầu tạo') without waiting for the full render to finish."""
    sc_id = int(sc["id"])
    sc_order = int(sc["scene_order"])

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(350)

    _clear_composer_attachment_chip(page)

    if attach_img is None:
        img_list: List[Path] = []
    elif isinstance(attach_img, (list, tuple)):
        img_list = [Path(p) for p in attach_img if p and Path(p).exists()][:3]
    else:
        p_single = Path(attach_img)
        img_list = [p_single] if p_single.exists() else []

    if img_list:
        names = ", ".join(f"`{p.name}`" for p in img_list)
        tracker.log(f"📎 [Cảnh #{sc_order:02d}] Đang đính kèm {len(img_list)} ảnh tham chiếu ({names})...")
        attached_names = []
        for p_img in img_list:
            if _attach_reference_image_if_present(page, p_img):
                attached_names.append(p_img.name)
            if page.locator(".cdk-overlay-backdrop").count() > 0:
                page.keyboard.press("Escape")
                page.wait_for_timeout(250)
        if attached_names:
            tracker.log(f"   ✅ Đã đính kèm {len(attached_names)}/{len(img_list)} ảnh ({', '.join(attached_names)}) vào Cảnh #{sc_order:02d}!")

    if page.locator(".cdk-overlay-backdrop").count() > 0:
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

    if media_type == "image":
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
    page.wait_for_timeout(350)

    sbtn = create_button(page)
    if sbtn.count() > 0:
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
