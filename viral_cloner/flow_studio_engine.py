"""Backend Engine for Google Flow AI Video & Image Web Studio.

Replaces paid external APIs by driving the user's existing Google Flow ULTRA subscription
(`https://flow.google.com`) via their session cookies (`flow_cookies.txt`).

Features:
- Real-time background job runner with live progress & console logs for the Web UI
- Image Generation on Google Flow (`Hình ảnh · Nano Banana 2.1 · 9:16 · x1` = 0 credits)
- Video Generation on Google Flow (`Video · 9:16 · 720p · x1`), supporting both:
  * Text-to-Video
  * Image-to-Video (uploading the shot's First-Frame image or product reference image)
- Batch Generation across multiple shots in a single persistent browser session
- Sync & Download existing media from the user's Google Flow project
- Instant FFmpeg Storyboard Assembly (`preview_merged.mp4`) trimming each generated 5-8s AI clip
  to its exact storyboard duration (`1.50s`, `2.80s`, `3.00s`, etc.)
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .flow_generator import (
    FLOW_BASE_URL,
    load_cookies_from_file,
    parse_cookies_any_format,
    verify_flow_session,
    _configure_flow_video_settings,
    _extract_all_video_urls_on_page,
    _attach_reference_image_if_present,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
COOKIE_FILE = PROJECT_ROOT / "flow_cookies.txt"
FLOW_CONFIG_FILE = PROJECT_ROOT / "flow_studio_config.json"


class StudioJobState:
    """Thread-safe state container for background Google Flow generation tasks."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status: str = "idle"  # idle | running | completed | error
        self.current_task: str = ""
        self.current_shot: int = 0
        self.total_steps: int = 0
        self.completed_steps: int = 0
        self.logs: List[str] = []
        self.last_updated: float = time.time()

    def log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        print(line)
        with self.lock:
            self.logs.append(line)
            if len(self.logs) > 250:
                self.logs = self.logs[-250:]
            self.last_updated = time.time()

    def start(self, task_name: str, total_steps: int = 1) -> None:
        with self.lock:
            self.status = "running"
            self.current_task = task_name
            self.current_shot = 0
            self.total_steps = total_steps
            self.completed_steps = 0
            self.last_updated = time.time()
        self.log(f"🚀 Bắt đầu tác vụ: {task_name}")

    def finish(self, success: bool = True, msg: str = "") -> None:
        with self.lock:
            self.status = "completed" if success else "error"
            self.last_updated = time.time()
        if msg:
            self.log(msg)

    def to_dict(self) -> dict:
        with self.lock:
            return {
                "status": self.status,
                "current_task": self.current_task,
                "current_shot": self.current_shot,
                "total_steps": self.total_steps,
                "completed_steps": self.completed_steps,
                "logs": list(self.logs[-80:]),
                "last_updated": self.last_updated,
            }


JOB_STATE = StudioJobState()


def get_flow_config() -> dict:
    """Load or initialize studio configuration (project URL, headless mode, default pack)."""
    default_cfg = {
        "flow_project_url": FLOW_BASE_URL,
        "headless": True,
        "active_work_dir": "work_saiza_max_kleen_30s",
        "active_motif_id": "extreme-stain-transformation",
    }
    if FLOW_CONFIG_FILE.exists():
        try:
            saved = json.loads(FLOW_CONFIG_FILE.read_text(encoding="utf-8"))
            default_cfg.update(saved)
        except Exception:
            pass
    return default_cfg


def save_flow_config(updates: dict) -> dict:
    cfg = get_flow_config()
    cfg.update(updates)
    FLOW_CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def list_all_workspaces_and_packs() -> List[dict]:
    """Scan d:\\project\\work_* folders for all generated production packs."""
    items = []
    for wdir in sorted(PROJECT_ROOT.glob("work_*")):
        if not wdir.is_dir():
            continue
        packs_root = wdir / "05_production_packs"
        if not packs_root.exists():
            continue
        for pdir in sorted(packs_root.iterdir()):
            pjson = pdir / "production_pack.json"
            if pjson.exists():
                try:
                    data = json.loads(pjson.read_text(encoding="utf-8"))
                    items.append({
                        "work_dir": wdir.name,
                        "motif_id": pdir.name,
                        "motif_name_vi": data.get("motif_name_vi", pdir.name),
                        "product_name_vi": data.get("product_name_vi", wdir.name),
                        "target_duration": data.get("target_duration", 30.0),
                        "shot_count": len(data.get("shots", [])),
                        "pack_json_path": str(pjson),
                        "pack_dir": str(pdir),
                    })
                except Exception:
                    pass
    return items


def load_pack_detail(work_dir: str, motif_id: str) -> Optional[dict]:
    """Load full production_pack.json along with live status of generated images & video clips."""
    pdir = PROJECT_ROOT / work_dir / "05_production_packs" / motif_id
    pjson = pdir / "production_pack.json"
    if not pjson.exists():
        return None

    data = json.loads(pjson.read_text(encoding="utf-8"))
    clips_dir = pdir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    # Check product reference images in work_dir
    w_path = PROJECT_ROOT / work_dir
    ref_images = []
    for ext in ("*.png", "*.jpg", "*.jpeg"):
        for f in w_path.glob(ext):
            if "flow_" not in f.name and "preview" not in f.name:
                ref_images.append(f"/media/{work_dir}/{f.name}")

    for s in data.get("shots", []):
        s_num = int(s["shot_number"])
        # Check First-Frame image
        img_url = None
        for cand_name in (f"shot_{s_num:02d}_first_frame.jpg", f"shot_{s_num:02d}_first_frame.png"):
            cand_path = pdir / cand_name
            if cand_path.exists() and cand_path.stat().st_size > 1000:
                img_url = f"/media/{work_dir}/05_production_packs/{motif_id}/{cand_name}?t={int(cand_path.stat().st_mtime)}"
                break
        s["first_frame_url"] = img_url

        # Check generated Video clip
        clip_name = f"shot_{s_num:02d}.mp4"
        clip_path = clips_dir / clip_name
        if clip_path.exists() and clip_path.stat().st_size > 5000:
            s["video_clip_url"] = f"/media/{work_dir}/05_production_packs/{motif_id}/clips/{clip_name}?t={int(clip_path.stat().st_mtime)}"
            s["video_size_kb"] = round(clip_path.stat().st_size / 1024, 1)
        else:
            s["video_clip_url"] = None
            s["video_size_kb"] = 0

    # Check assembled preview video
    merged_path = pdir / "preview_merged.mp4"
    if merged_path.exists() and merged_path.stat().st_size > 10000:
        data["merged_video_url"] = f"/media/{work_dir}/05_production_packs/{motif_id}/preview_merged.mp4?t={int(merged_path.stat().st_mtime)}"
    else:
        data["merged_video_url"] = None

    data["work_dir"] = work_dir
    data["ref_images"] = ref_images
    return data


def update_shot_prompts(
    work_dir: str,
    motif_id: str,
    shot_number: int,
    voiceover_vi: Optional[str] = None,
    on_screen_text_vi: Optional[str] = None,
    image_prompt_en: Optional[str] = None,
    video_motion_prompt_en: Optional[str] = None,
) -> bool:
    """Save user edits to a shot's prompts or voiceover directly into production_pack.json."""
    pdir = PROJECT_ROOT / work_dir / "05_production_packs" / motif_id
    pjson = pdir / "production_pack.json"
    if not pjson.exists():
        return False

    data = json.loads(pjson.read_text(encoding="utf-8"))
    updated = False
    for s in data.get("shots", []):
        if int(s["shot_number"]) == int(shot_number):
            if voiceover_vi is not None:
                s["voiceover_vi"] = voiceover_vi.strip()
                s["word_count"] = len(s["voiceover_vi"].split())
            if on_screen_text_vi is not None:
                s["on_screen_text_vi"] = on_screen_text_vi.strip()
            if image_prompt_en is not None:
                s["image_prompt_en"] = image_prompt_en.strip()
            if video_motion_prompt_en is not None:
                s["video_motion_prompt_en"] = video_motion_prompt_en.strip()
            updated = True
            break

    if updated:
        data["full_voiceover_vi"] = " ".join(s.get("voiceover_vi", "") for s in data.get("shots", []))
        pjson.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        (pdir / "voiceover_script.txt").write_text(data["full_voiceover_vi"] + "\n", encoding="utf-8")
    return updated


def _configure_flow_image_settings(page) -> None:
    """Open Google Flow settings popover and select: Hình ảnh -> 9:16 -> Nano Banana 2.1 -> x1 (0 credits)."""
    trig = page.locator("button.settings-trigger-button")
    if trig.count() == 0:
        return
    trig.first.click()
    page.wait_for_timeout(1000)

    overlay = page.locator(".cdk-overlay-container")
    img_btn = overlay.locator("mat-button-toggle").filter(has_text="Hình ảnh")
    if img_btn.count() > 0:
        img_btn.first.click()
        page.wait_for_timeout(700)

    ar_btn = overlay.locator("mat-button-toggle").filter(has_text="9:16")
    if ar_btn.count() > 0:
        ar_btn.first.click()
        page.wait_for_timeout(400)

    x1_btn = overlay.locator("mat-button-toggle").filter(has_text="x1")
    if x1_btn.count() > 0:
        x1_btn.first.click()
        page.wait_for_timeout(400)

    page.keyboard.press("Escape")
    page.wait_for_timeout(600)


def _extract_all_image_urls_on_page(page) -> List[str]:
    """Extract all generated image URLs from the Google Flow project gallery."""
    imgs = page.evaluate("""() => {
        return Array.from(document.querySelectorAll('img')).map(img => ({
            src: img.currentSrc || img.src || '',
            w: img.naturalWidth || img.width || 0,
            h: img.naturalHeight || img.height || 0
        })).filter(x => x.src && x.src.startsWith('http') && !x.src.includes('googleusercontent.com/a/') && (x.w > 120 || x.src.includes('/asb/') || x.src.includes(' fife'))).map(x => x.src);
    }""")
    return list(dict.fromkeys(imgs))


def run_flow_generation_worker(
    work_dir: str,
    motif_id: str,
    shot_numbers: List[int],
    gen_mode: str = "video",  # 'image' | 'video' | 'both'
    use_first_frame: bool = True,
) -> None:
    """Background worker that drives Google Flow ULTRA via Playwright to create Images and/or Videos."""
    from playwright.sync_api import sync_playwright

    pdir = PROJECT_ROOT / work_dir / "05_production_packs" / motif_id
    pjson = pdir / "production_pack.json"
    if not pjson.exists():
        JOB_STATE.finish(False, f"❌ Không tìm thấy hồ sơ sản xuất: {pjson}")
        return

    try:
        _, pw_cookies = load_cookies_from_file(COOKIE_FILE)
    except Exception as e:
        JOB_STATE.finish(False, f"❌ Lỗi đọc file cookie: {e}")
        return

    if not pw_cookies:
        JOB_STATE.finish(False, "❌ Chưa có Cookie Google Flow! Hãy dán Cookie ở Tab Cài đặt.")
        return

    cfg = get_flow_config()
    flow_url = cfg.get("flow_project_url") or FLOW_BASE_URL
    headless = bool(cfg.get("headless", True))

    pack_data = json.loads(pjson.read_text(encoding="utf-8"))
    clips_dir = pdir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    target_shots = [s for s in pack_data.get("shots", []) if int(s["shot_number"]) in shot_numbers]
    total_steps = len(target_shots) * (2 if gen_mode == "both" else 1)
    JOB_STATE.start(f"Google Flow Auto ({gen_mode.upper()}) cho {len(target_shots)} cảnh", total_steps=total_steps)

    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=headless)
            except Exception:
                browser = p.chromium.launch(channel="msedge", headless=headless)

            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            context.add_cookies(pw_cookies)
            page = context.new_page()

            JOB_STATE.log(f"🌐 Đang mở dự án Google Flow ULTRA: {flow_url} ...")
            page.goto(flow_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(7000)
            JOB_STATE.log(f"✅ Đã kết nối Google Flow: {page.title()}")

            # 1. Handle IMAGE generation if gen_mode in ('image', 'both')
            if gen_mode in ("image", "both"):
                JOB_STATE.log("⚙️ Đang chuyển Google Flow sang chế độ: [Hình ảnh · Nano Banana 2.1 · 9:16 Dọc · x1 (0 tín dụng)]...")
                _configure_flow_image_settings(page)
                known_imgs = set(_extract_all_image_urls_on_page(page))

                for s in target_shots:
                    s_num = int(s["shot_number"])
                    JOB_STATE.current_shot = s_num
                    out_img = pdir / f"shot_{s_num:02d}_first_frame.jpg"

                    # Clean prompt (strip Midjourney flags like --ar 9:16 --style raw --v 6.1)
                    raw_img_prompt = s.get("image_prompt_en", "")
                    clean_img_prompt = raw_img_prompt.split("--ar")[0].strip()

                    JOB_STATE.log(f"🖼️ [Shot #{s_num:02d}] Đang gửi Image Prompt lên Nano Banana 2.1 (0 tín dụng)...")

                    # Attach SAIZA product pouch reference if shot is CTA-EARLY (5), RE-HOOK (6), or CTA-CLOSE (12)
                    w_path = PROJECT_ROOT / work_dir
                    pouch_ref = w_path / "saiza_pouch_ref.png"
                    sheets_ref = w_path / "saiza_sheets_ref.png"
                    if s["phase"] in ("CTA-EARLY", "CTA-CLOSE") and pouch_ref.exists():
                        JOB_STATE.log(f"   📎 Đính kèm ảnh mẫu bao bì thật `saiza_pouch_ref.png` cho Shot #{s_num:02d}...")
                        _attach_reference_image_if_present(page, pouch_ref)
                    elif s["phase"] == "RE-HOOK" and sheets_ref.exists():
                        JOB_STATE.log(f"   📎 Đính kèm ảnh mẫu tờ giấy xanh `saiza_sheets_ref.png` cho Shot #{s_num:02d}...")
                        _attach_reference_image_if_present(page, sheets_ref)

                    prompt_box = page.locator('div[contenteditable="true"]').first
                    prompt_box.click()
                    page.wait_for_timeout(200)
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    prompt_box.fill(clean_img_prompt)
                    page.wait_for_timeout(600)

                    submit_btn = page.locator('button[aria-label="Bắt đầu tạo"]').first
                    if submit_btn.count() > 0:
                        submit_btn.click()
                    else:
                        page.keyboard.press("Enter")

                    t0 = time.time()
                    saved_img = False
                    while time.time() - t0 < 120:
                        page.wait_for_timeout(5000)
                        cur_imgs = _extract_all_image_urls_on_page(page)
                        new_imgs = [u for u in cur_imgs if u not in known_imgs]
                        if new_imgs:
                            new_u = new_imgs[0]
                            known_imgs.update(new_imgs)
                            resp = context.request.get(new_u, timeout=45000)
                            if resp.ok and len(resp.body()) > 5000:
                                out_img.write_bytes(resp.body())
                                kb = len(resp.body()) // 1024
                                JOB_STATE.log(f"🎉 [Shot #{s_num:02d}] Đã tạo và tải xong ảnh First-Frame `{out_img.name}` ({kb} KB)!")
                                saved_img = True
                                break
                    if not saved_img:
                        JOB_STATE.log(f"⚠️ [Shot #{s_num:02d}] Hết thời gian chờ tạo ảnh First-Frame.")
                    JOB_STATE.completed_steps += 1

            # 2. Handle VIDEO generation if gen_mode in ('video', 'both')
            if gen_mode in ("video", "both"):
                JOB_STATE.log("⚙️ Đang chuyển Google Flow sang chế độ: [Video · 9:16 Dọc · 720p · x1]...")
                _configure_flow_video_settings(page, use_frames_mode=use_first_frame)
                existing_vids = _extract_all_video_urls_on_page(page)
                known_vids = {v["src"] for v in existing_vids if v.get("src")}

                for s in target_shots:
                    s_num = int(s["shot_number"])
                    JOB_STATE.current_shot = s_num
                    out_clip = clips_dir / f"shot_{s_num:02d}.mp4"
                    first_frame_img = pdir / f"shot_{s_num:02d}_first_frame.jpg"

                    if use_first_frame and first_frame_img.exists():
                        JOB_STATE.log(f"🖼️ [Shot #{s_num:02d}] Đang đính kèm ảnh First-Frame `{first_frame_img.name}` làm khung hình bắt đầu...")
                        _attach_reference_image_if_present(page, first_frame_img)

                    vid_prompt = s.get("video_motion_prompt_en", "")
                    JOB_STATE.log(f"🎬 [Shot #{s_num:02d}] Đang gửi Video Motion Prompt lên Google Flow Veo...")

                    prompt_box = page.locator('div[contenteditable="true"]').first
                    prompt_box.click()
                    page.wait_for_timeout(200)
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Backspace")
                    prompt_box.fill(vid_prompt)
                    page.wait_for_timeout(600)

                    submit_btn = page.locator('button[aria-label="Bắt đầu tạo"]').first
                    if submit_btn.count() > 0:
                        submit_btn.click()
                    else:
                        page.keyboard.press("Enter")

                    t0 = time.time()
                    saved_vid = False
                    while time.time() - t0 < 240:
                        page.wait_for_timeout(8000)
                        cur_vids = _extract_all_video_urls_on_page(page)
                        new_vids = [v["src"] for v in cur_vids if v.get("src") and v["src"] not in known_vids]
                        elapsed = int(time.time() - t0)
                        JOB_STATE.log(f"   ⏳ Đang đợi Google Flow render video Shot #{s_num:02d}... ({elapsed}s)")
                        if new_vids:
                            new_u = new_vids[0]
                            known_vids.update(new_vids)
                            dl_resp = context.request.get(new_u, timeout=60000)
                            if dl_resp.ok and len(dl_resp.body()) > 10000:
                                out_clip.write_bytes(dl_resp.body())
                                mb = len(dl_resp.body()) / (1024 * 1024)
                                JOB_STATE.log(f"🎉 [Shot #{s_num:02d}] Đã tải xong video `{out_clip.name}` ({mb:.2f} MB)!")
                                saved_vid = True
                                break
                    if not saved_vid:
                        JOB_STATE.log(f"⚠️ [Shot #{s_num:02d}] Hết thời gian chờ (240s) khi tạo video.")
                    JOB_STATE.completed_steps += 1

            browser.close()

        # Automatically build merged preview if 1+ clips exist
        assemble_preview_video(work_dir, motif_id)
        JOB_STATE.finish(True, "✅ Đã hoàn tất toàn bộ tiến trình tự động trên Google Flow ULTRA!")
    except Exception as e:
        JOB_STATE.finish(False, f"❌ Lỗi trong quá trình chạy Google Flow: {e}")


def assemble_preview_video(work_dir: str, motif_id: str) -> Optional[Path]:
    """Trim each existing `clips/shot_XX.mp4` to its exact storyboard duration and merge into `preview_merged.mp4`."""
    pdir = PROJECT_ROOT / work_dir / "05_production_packs" / motif_id
    pjson = pdir / "production_pack.json"
    if not pjson.exists():
        return None

    data = json.loads(pjson.read_text(encoding="utf-8"))
    clips_dir = pdir / "clips"
    trimmed_dir = pdir / "_trimmed_temp"
    trimmed_dir.mkdir(parents=True, exist_ok=True)

    trimmed_files: List[Path] = []
    for s in data.get("shots", []):
        s_num = int(s["shot_number"])
        dur = float(s.get("duration", 2.0))
        src_clip = clips_dir / f"shot_{s_num:02d}.mp4"
        if not src_clip.exists() or src_clip.stat().st_size < 10000:
            continue

        trim_out = trimmed_dir / f"trim_{s_num:02d}.mp4"
        cmd = [
            "ffmpeg", "-y",
            "-i", str(src_clip),
            "-t", f"{dur:.2f}",
            "-vf", "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2,fps=24",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            str(trim_out),
        ]
        try:
            subprocess.run(cmd, capture_output=True, check=True, timeout=45)
            if trim_out.exists():
                trimmed_files.append(trim_out)
        except Exception:
            pass

    if not trimmed_files:
        return None

    concat_list = trimmed_dir / "concat.txt"
    concat_lines = [f"file '{f.resolve().as_posix()}'" for f in trimmed_files]
    concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    merged_out = pdir / "preview_merged.mp4"
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                "-i", str(concat_list),
                "-c", "copy",
                str(merged_out),
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )
        JOB_STATE.log(f"🎬 Đã ghép {len(trimmed_files)} cảnh thành video xem trước: `preview_merged.mp4`!")
        return merged_out
    except Exception as e:
        JOB_STATE.log(f"⚠️ Lỗi khi ghép preview_merged.mp4: {e}")
        return None
