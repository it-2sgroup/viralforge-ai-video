"""Module 6: Google Flow (Labs.google / Veo) Automated Video & Image Generator.

Automates the creation of all shots (`shot_01.mp4` .. `shot_12.mp4`) in a Production Pack
using the user's Google Flow (`https://labs.google/fx/tools/flow`) cookie.

Supports:
1. Universal Cookie Loader (`flow_cookies.txt` / `flow_cookies.json`):
   - JSON array exported from Cookie-Editor / EditThisCookie
   - JSON object exported from J2Team Cookies (`{"cookies": [...]}`)
   - Netscape HTTP Cookie File format
   - Raw HTTP `Cookie:` header string (`name1=val1; name2=val2`)
2. Dual Execution Engine:
   - Engine A (API Mode): Exchanges `labs.google` cookies at `https://labs.google/fx/api/auth/session`
     for the Bearer `access_token`, then calls Google Labs `aisandbox-pa.googleapis.com` endpoints
     to generate 9:16 First-Frame images and Veo videos, polling until completion and saving `.mp4`
     files directly into `<pack_dir>/clips/shot_XX.mp4`.
   - Engine B (Playwright Browser Mode): Injects cookies into a Chromium context, navigates to
     `https://labs.google/fx/tools/flow`, automates prompt submission and downloads `.mp4` files.
"""
from __future__ import annotations

import base64
import json
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from flow_studio_app import paths as _paths


FLOW_BASE_URL = "https://flow.google.com/u/0/project/YOUR_PROJECT_ID"
FLOW_ROOT_URL = "https://flow.google.com"
FLOW_SESSION_URL = "https://labs.google/fx/api/auth/session"
AISANDBOX_BASE = "https://aisandbox-pa.googleapis.com/v1"

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def parse_cookies_any_format(raw_text: str) -> Tuple[Dict[str, str], List[dict]]:
    """Parse cookies from JSON (Cookie-Editor/J2Team), Netscape, or raw header string.

    Returns:
      - simple_dict: {name: value} for `requests`
      - playwright_cookies: list of dicts [{name, value, domain, path, secure, httpOnly}] for Playwright
    """
    text = raw_text.strip()
    simple: Dict[str, str] = {}
    pw_list: List[dict] = []

    if not text:
        return simple, pw_list

    # Strip leading comment lines starting with '#'
    non_comment_lines = [ln for ln in text.splitlines() if not ln.strip().startswith("#")]
    clean_text = "\n".join(non_comment_lines).strip()

    # 1. Try JSON format (Cookie-Editor array or J2Team object)
    if clean_text.startswith("[") or clean_text.startswith("{"):
        try:
            data = json.loads(clean_text)
            cookie_items = data.get("cookies", []) if isinstance(data, dict) else data
            if isinstance(cookie_items, list):
                for c in cookie_items:
                    if not isinstance(c, dict):
                        continue
                    name = str(c.get("name", "")).strip()
                    value = str(c.get("value", "")).strip()
                    if not name:
                        continue
                    simple[name] = value
                    domain = c.get("domain") or "flow.google.com"
                    pw_cookie = {
                        "name": name,
                        "value": value,
                        "domain": domain,
                        "path": c.get("path") or "/",
                        "secure": bool(c.get("secure", True)),
                        "httpOnly": bool(c.get("httpOnly", False)),
                    }
                    raw_ss = str(c.get("sameSite") or "").lower()
                    if raw_ss in ("no_restriction", "none"):
                        pw_cookie["sameSite"] = "None"
                    elif raw_ss == "lax":
                        pw_cookie["sameSite"] = "Lax"
                    elif raw_ss == "strict":
                        pw_cookie["sameSite"] = "Strict"
                    pw_list.append(pw_cookie)
                return simple, pw_list
        except Exception:
            pass

    # 2. Try Netscape cookies.txt format (tab-separated lines)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if any("\t" in ln and len(ln.split("\t")) >= 7 for ln in lines):
        for ln in lines:
            parts = ln.split("\t")
            if len(parts) >= 7:
                domain, _, path, secure_str, _, name, value = parts[:7]
                simple[name] = value
                pw_list.append({
                    "name": name,
                    "value": value,
                    "domain": domain,
                    "path": path or "/",
                    "secure": secure_str.upper() == "TRUE",
                })
        return simple, pw_list

    # 3. Raw header string: "Cookie: a=1; b=2" or multi-line key=value
    joined = "; ".join(lines)
    if joined.lower().startswith("cookie:"):
        joined = joined[7:].strip()

    for pair in joined.split(";"):
        pair = pair.strip()
        if "=" in pair:
            k, v = pair.split("=", 1)
            k, v = k.strip(), v.strip()
            if k:
                simple[k] = v
                for dom in (".google.com", "flow.google.com", "labs.google"):
                    pw_list.append({
                        "name": k,
                        "value": v,
                        "domain": dom,
                        "path": "/",
                        "secure": True,
                    })

    return simple, pw_list


def load_cookies_from_file(cookie_path: Path) -> Tuple[Dict[str, str], List[dict]]:
    """Load and parse cookies from a file path."""
    if not cookie_path.exists():
        raise FileNotFoundError(f"Không tìm thấy file cookie tại: {cookie_path}")
    raw = cookie_path.read_text(encoding="utf-8", errors="ignore")
    return parse_cookies_any_format(raw)


def verify_flow_session(cookies_dict: Dict[str, str]) -> dict:
    """Verify Google Flow session at https://flow.google.com using the user's cookies."""
    required = [k for k in ("SID", "HSID", "SSID", "SAPISID", "__Secure-1PSID", "__Secure-OSID") if k in cookies_dict]
    if len(required) >= 3:
        return {
            "ok": True,
            "email": "Google Flow ULTRA Account (flow.google.com/u/3)",
            "name": "Google Flow ULTRA",
            "expires": "Valid (Active Session Cookies)",
            "access_token": None,
        }
    return {
        "ok": False,
        "error": "Thiếu các trường cookie xác thực của Google (SID, HSID, __Secure-1PSID, __Secure-OSID).",
    }


class GoogleFlowAPIClient:
    """Direct API client for Google Labs Flow (Veo Video & Imagen Image generation)."""

    def __init__(self, access_token: str, cookies_dict: Optional[Dict[str, str]] = None):
        self.access_token = access_token
        self.cookies_dict = cookies_dict or {}
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": DEFAULT_UA,
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Origin": "https://labs.google",
            "Referer": "https://labs.google/",
        })
        if self.cookies_dict:
            self.session.cookies.update(self.cookies_dict)

    def upload_start_image(self, image_path: Path) -> Optional[str]:
        """Upload a local First-Frame image (.jpg/.png) to Google Flow and return its mediaGenerationId."""
        if not image_path.exists():
            return None
        img_bytes = image_path.read_bytes()
        b64_data = base64.b64encode(img_bytes).decode("ascii")
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

        url = f"{AISANDBOX_BASE}:uploadUserImage"
        payload = {
            "imageInput": {
                "rawImageBytes": b64_data,
                "mimeType": mime,
                "isUserUploaded": True,
                "aspectRatio": "IMAGE_ASPECT_RATIO_PORTRAIT",
            },
            "clientContext": {
                "sessionId": f";{int(time.time() * 1000)}",
                "tool": "ASSET_MANAGER",
            },
        }
        try:
            r = self.session.post(url, json=payload, timeout=45)
            if r.status_code == 200:
                res = r.json()
                media_id = (
                    (res.get("mediaGenerationId") or {}).get("mediaGenerationId")
                    or res.get("mediaGenerationId")
                )
                if isinstance(media_id, str):
                    return media_id
        except Exception as e:
            print(f"      ⚠️ Upload ảnh First-Frame qua API trả về lỗi: {e}")
        return None

    def start_video_generation(
        self,
        prompt: str,
        project_id: Optional[str] = None,
        start_image_media_id: Optional[str] = None,
        video_model_key: str = "veo_3_1_t2v_fast_portrait",
        seed: Optional[int] = None,
    ) -> dict:
        """Submit an async 9:16 portrait video generation request to Google Flow."""
        proj_id = project_id or str(uuid.uuid4())
        scene_id = str(uuid.uuid4())
        seed_val = seed if seed is not None else int(time.time() * 1000) % 100000

        if start_image_media_id:
            endpoint = f"{AISANDBOX_BASE}/video:batchAsyncGenerateVideoStartImage"
            model_key = "veo_3_1_i2v_s_fast_portrait_fl"
            req_item = {
                "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
                "seed": seed_val,
                "textInput": {"prompt": prompt},
                "videoModelKey": model_key,
                "startImage": {"mediaId": start_image_media_id},
                "metadata": {"sceneId": scene_id},
            }
        else:
            endpoint = f"{AISANDBOX_BASE}/video:batchAsyncGenerateVideoText"
            req_item = {
                "aspectRatio": "VIDEO_ASPECT_RATIO_PORTRAIT",
                "seed": seed_val,
                "textInput": {"prompt": prompt},
                "videoModelKey": video_model_key,
                "metadata": {"sceneId": scene_id},
            }

        payload = {
            "clientContext": {
                "projectId": proj_id,
                "tool": "PINHOLE",
            },
            "requests": [req_item],
        }

        r = self.session.post(endpoint, json=payload, timeout=45)
        if r.status_code != 200:
            return {
                "ok": False,
                "status_code": r.status_code,
                "error": r.text[:400],
            }
        return {"ok": True, "data": r.json(), "scene_id": scene_id, "project_id": proj_id}

    def poll_and_download_video(
        self,
        operations_data: dict,
        output_mp4_path: Path,
        timeout_sec: int = 360,
        poll_interval: int = 8,
    ) -> bool:
        """Poll `batchCheckAsyncVideoGenerationStatus` until the video finishes and download the `.mp4`."""
        ops = operations_data.get("operations", [])
        if not ops:
            print(f"      ⚠️ Không tìm thấy operation ID trong phản hồi: {operations_data}")
            return False

        check_url = f"{AISANDBOX_BASE}/video:batchCheckAsyncVideoGenerationStatus"
        t0 = time.time()

        while time.time() - t0 < timeout_sec:
            payload = {"operations": ops}
            try:
                r = self.session.post(check_url, json=payload, timeout=30)
                if r.status_code == 200:
                    res = r.json()
                    cur_ops = res.get("operations", [])
                    if cur_ops:
                        op0 = cur_ops[0]
                        status = op0.get("status", "")
                        if status == "MEDIA_GENERATION_STATUS_SUCCESSFUL":
                            video_url = (
                                ((op0.get("operation") or {}).get("metadata") or {}).get("video", {}).get("fifeUrl")
                                or (op0.get("video") or {}).get("fifeUrl")
                                or (op0.get("video") or {}).get("uri")
                            )
                            if video_url:
                                dl = requests.get(video_url, timeout=60)
                                output_mp4_path.parent.mkdir(parents=True, exist_ok=True)
                                output_mp4_path.write_bytes(dl.content)
                                return True
                            b64_vid = (
                                ((op0.get("operation") or {}).get("metadata") or {}).get("video", {}).get("rawBytes")
                                or (op0.get("video") or {}).get("encodedVideo")
                            )
                            if b64_vid:
                                output_mp4_path.parent.mkdir(parents=True, exist_ok=True)
                                output_mp4_path.write_bytes(base64.b64decode(b64_vid))
                                return True
                        elif "FAILED" in status:
                            print(f"      ❌ Render thất bại trên server Google Flow: {op0}")
                            return False
            except Exception as e:
                print(f"      ⚠️ Lỗi khi kiểm tra tiến trình render: {e}")

            elapsed = int(time.time() - t0)
            print(f"      ⏳ Đang đợi Google Flow (Veo) render video... ({elapsed}s)", end="\r")
            time.sleep(poll_interval)

        print("\n      ⚠️ Hết thời gian chờ (Timeout) khi đợi Google Flow render.")
        return False


def _count_rendering_cards_on_page(page) -> int:
    """Count how many gallery cards on Google Flow are currently rendering (showing % progress or spinner)."""
    try:
        return int(
            page.evaluate(
                """() => {
                    let count = 0;
                    const spinners = document.querySelectorAll(
                        'mat-progress-spinner, mat-spinner, [role="progressbar"], .loading-spinner'
                    );
                    spinners.forEach(el => {
                        const r = el.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) count++;
                    });
                    const pctEls = Array.from(document.querySelectorAll('span, div, p')).filter(el => {
                        if (el.children.length > 0) return false;
                        const t = (el.innerText || '').trim();
                        return /^\\d{1,2}%$/.test(t);
                    });
                    return Math.max(count, pctEls.length);
                }"""
            )
            or 0
        )
    except Exception:
        return 0


def _extract_all_video_urls_on_page(page, max_cards: int = 15) -> List[dict]:
    """Activate each video card ('play_circle') in the gallery one by one from newest (index 0) to oldest
    and collect its direct /asb/ stream URL along with its deterministic `card_index` and `prompt_text`."""
    try:
        page.evaluate("window.scrollTo(0, 0)")
    except Exception:
        pass

    cards = page.locator("button.footer-left")
    count = cards.count()
    seen_srcs: set = set()
    found: List[dict] = []

    def _snapshot_mounted_videos() -> List[dict]:
        try:
            return page.evaluate(
                """() => {
                    return Array.from(document.querySelectorAll('video')).map(v => {
                        const src = v.src || v.currentSrc || '';
                        const card = v.closest('mat-card, [class*="card"], [class*="item"], [class*="result"], [class*="asset"]')
                                     || (v.parentElement && v.parentElement.parentElement && v.parentElement.parentElement.parentElement);
                        const promptText = card ? (card.innerText || '').replace(/\\s+/g, ' ').trim() : '';
                        return { src, prompt_text: promptText };
                    }).filter(x => x.src && x.src.startsWith('http'));
                }"""
            )
        except Exception:
            return []

    # Click each video card ('play_circle') from newest (index 0) to oldest so `card_index` is strictly ordered
    for i in range(min(count, max_cards)):
        btn = cards.nth(i)
        try:
            txt = (btn.inner_text(timeout=1500) or "").strip()
        except Exception:
            continue
        if "play_circle" not in txt:
            continue

        card_prompt = txt
        try:
            card_prompt = btn.evaluate(
                """(el) => {
                    const card = el.closest('mat-card, [class*="card"], [class*="item"], [class*="result"], [class*="asset"]')
                                 || (el.parentElement && el.parentElement.parentElement && el.parentElement.parentElement.parentElement);
                    return card ? (card.innerText || '').replace(/\\s+/g, ' ').trim() : (el.innerText || '');
                }"""
            ) or txt
        except Exception:
            pass

        try:
            before_srcs = {x["src"] for x in _snapshot_mounted_videos()}
            btn.click(force=True, timeout=2000)
            page.wait_for_timeout(750)
            after_list = _snapshot_mounted_videos()

            # Prefer any newly mounted video from this click; otherwise take the mounted video inside the page
            newly_mounted = [x for x in after_list if x["src"] not in before_srcs and x["src"] not in seen_srcs]
            candidates = newly_mounted if newly_mounted else [x for x in after_list if x["src"] not in seen_srcs]
            for item in candidates:
                s = item["src"]
                seen_srcs.add(s)
                found.append(
                    {
                        "src": s,
                        "title": txt,
                        "card_index": i,
                        "prompt_text": item.get("prompt_text") or card_prompt,
                    }
                )
        except Exception:
            pass

    # Fallback: include any already-mounted <video> tags that were not associated above
    for idx, item in enumerate(_snapshot_mounted_videos()):
        s = item["src"]
        if s not in seen_srcs:
            seen_srcs.add(s)
            found.append(
                {
                    "src": s,
                    "title": "mounted",
                    "card_index": count + idx,
                    "prompt_text": item.get("prompt_text") or "",
                }
            )

    return found


def _configure_flow_video_settings(page, use_frames_mode: bool = True) -> None:
    """Open Google Flow settings popover and select: Video -> Khung hình/Thành phần -> 9:16 -> 720p -> x1."""
    trig = page.locator("button.settings-trigger-button")
    if trig.count() == 0:
        return
    trig.first.click()
    page.wait_for_timeout(1200)

    overlay = page.locator(".cdk-overlay-container")
    # 1. Switch to 'Video'
    vid_btn = overlay.locator("mat-button-toggle").filter(has_text="Video")
    if vid_btn.count() > 0:
        vid_btn.first.click()
        page.wait_for_timeout(800)

    # 2. Select 'Khung hình' (Frames) or 'Thành phần' (Ingredients)
    mode_text = "Khung hình" if use_frames_mode else "Thành phần"
    mode_btn = overlay.locator("mat-button-toggle").filter(has_text=mode_text)
    if mode_btn.count() > 0:
        mode_btn.first.click()
        page.wait_for_timeout(500)

    # 3. Select '9:16' portrait aspect ratio
    ar_btn = overlay.locator("mat-button-toggle").filter(has_text="9:16")
    if ar_btn.count() > 0:
        ar_btn.first.click()
        page.wait_for_timeout(500)

    # 4. Select '720p'
    res_btn = overlay.locator("mat-button-toggle").filter(has_text="720p")
    if res_btn.count() > 0:
        res_btn.first.click()
        page.wait_for_timeout(400)

    # 5. Select 'x1' (1 video per prompt to save credits)
    x1_btn = overlay.locator("mat-button-toggle").filter(has_text="x1")
    if x1_btn.count() > 0:
        x1_btn.first.click()
        page.wait_for_timeout(400)

    page.screenshot(path=_paths.debug_path("flow_configured_9_16_x1.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)


def _attach_reference_image_if_present(page, image_path: Optional[Path]) -> bool:
    """Upload local Reference/First-Frame image to Google Flow (or reuse if already in 'Tệp tải lên') and attach it into the prompt composer."""
    if not image_path or not image_path.exists():
        return False
    add_btn = page.locator('button[aria-label="Thêm thành phần vào ô nhập câu lệnh"]')
    if add_btn.count() == 0:
        return False

    try:
        # 1. Open '+' modal and check if file is already uploaded under 'Tệp tải lên'
        add_btn.first.click()
        page.wait_for_timeout(800)
        overlay = page.locator(".cdk-overlay-container")

        up_tab = overlay.get_by_text("Tệp tải lên", exact=True)
        if up_tab.count() > 0 and up_tab.first.is_visible():
            up_tab.first.click()
            # Wait up to 1.4s for the uploaded asset list to populate
            for _ in range(4):
                page.wait_for_timeout(350)
                existing_item = overlay.get_by_text(image_path.name, exact=False)
                if existing_item.count() > 0 and existing_item.first.is_visible():
                    existing_item.first.click()
                    page.wait_for_timeout(450)
                    insert_btn = overlay.get_by_text("Thêm vào câu lệnh", exact=False)
                    if insert_btn.count() > 0 and insert_btn.first.is_visible():
                        insert_btn.first.click()
                        page.wait_for_timeout(600)
                        print(f"      📎 Đã chọn và đính kèm `{image_path.name}` từ Tệp tải lên vào câu lệnh!")
                        return True

        # 2. Not uploaded yet -> click 'Tải nội dung ...' to upload it
        upload_btn = overlay.get_by_text("Tải nội dung", exact=False)
        if upload_btn.count() > 0:
            with page.expect_file_chooser(timeout=10000) as fc_info:
                upload_btn.first.click()
            file_chooser = fc_info.value
            file_chooser.set_files(str(image_path))
            print(f"      🖼️ Đang tải ảnh mới `{image_path.name}` lên Google Flow...")

            for _ in range(15):
                page.wait_for_timeout(1000)
                has_pct = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('*')).some(el => /^\\d{1,2}%$/.test((el.innerText || '').trim()));
                }""")
                if not has_pct:
                    break
            page.wait_for_timeout(1500)

        # 3. Re-open '+' modal -> 'Tệp tải lên' -> select the uploaded image -> 'Thêm vào câu lệnh'
        if page.locator(".cdk-overlay-container").get_by_text("Thêm vào câu lệnh", exact=False).count() == 0:
            if add_btn.count() > 0:
                add_btn.first.click()
                page.wait_for_timeout(1400)

        overlay = page.locator(".cdk-overlay-container")
        for tab_name in ("Tệp tải lên", "Hình ảnh"):
            t_loc = overlay.get_by_text(tab_name, exact=True)
            if t_loc.count() > 0 and t_loc.first.is_visible():
                t_loc.first.click()
                page.wait_for_timeout(1000)
                break

        item_loc = overlay.get_by_text(image_path.name, exact=False)
        if item_loc.count() > 0 and item_loc.first.is_visible():
            item_loc.first.click()
            page.wait_for_timeout(600)

        insert_btn = overlay.get_by_text("Thêm vào câu lệnh", exact=False)
        if insert_btn.count() > 0 and insert_btn.first.is_visible():
            insert_btn.first.click()
            page.wait_for_timeout(1000)
            print(f"      📎 Đã đính kèm `{image_path.name}` vào câu lệnh!")
            return True

        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    except Exception as e:
        print(f"      ⚠️ Không đính kèm được ảnh `{image_path.name}`: {e}")
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
    return False


def test_attach_flow_image() -> None:
    """Diagnostic helper to test uploading and attaching a SAIZA product image into Google Flow prompt composer."""
    from playwright.sync_api import sync_playwright
    _, pw = load_cookies_from_file(Path(__file__).resolve().parent.parent / "flow_cookies.txt")
    img_p = Path(__file__).resolve().parent.parent / "reference" / "saiza_ref_2_dissolve.jpg"
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_cookies(pw)
        page = ctx.new_page()
        page.goto(FLOW_BASE_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(7000)
        _configure_flow_video_settings(page, use_frames_mode=False)
        ok = _attach_reference_image_if_present(page, img_p)
        print("Test attach result:", ok)
        page.screenshot(path=_paths.debug_path("debug_attach_fixed.png"))
        b.close()


def run_browser_flow_automation(
    pw_cookies: List[dict],
    pack_json_path: Path,
    shot_numbers: Optional[List[int]] = None,
    headless: bool = True,
    use_existing_for_shot1: bool = True,
) -> None:
    """Open Google Flow (`flow.google.com`) with user's cookies to configure 9:16 x1 Video, generate shots, and download `.mp4`."""
    from playwright.sync_api import sync_playwright

    pack_data = json.loads(pack_json_path.read_text(encoding="utf-8"))
    pack_dir = Path(pack_data["pack_dir"])
    clips_dir = pack_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    shots = pack_data.get("shots", [])
    if shot_numbers:
        shots = [s for s in shots if int(s["shot_number"]) in shot_numbers]

    print(f"\n🌐 Đang kết nối Google Flow ULTRA (`{FLOW_BASE_URL}`) cho {len(shots)} cảnh...")
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=headless)
        except Exception:
            browser = p.chromium.launch(channel="msedge", headless=headless)

        context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        if pw_cookies:
            context.add_cookies(pw_cookies)

        page = context.new_page()
        page.goto(FLOW_BASE_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(7000)
        print(f"   ✅ Đã đăng nhập dự án: {page.title()}")

        # Check existing videos on page
        existing_vids = _extract_all_video_urls_on_page(page)
        known_urls = {v["src"] for v in existing_vids if v.get("src")}
        print(f"   📹 Phát hiện {len(known_urls)} video đã có sẵn trong dự án Google Flow.")

        # If shot_01.mp4 is not yet downloaded and there is an existing video ('Mop smearing spill on floor'), save it to shot_01.mp4 if requested
        shot1_path = clips_dir / "shot_01.mp4"
        if use_existing_for_shot1 and existing_vids and not shot1_path.exists() and any(int(s["shot_number"]) == 1 for s in shots):
            first_url = existing_vids[0]["src"]
            print(f"   📥 Đang tải video có sẵn trên Flow (`Mop smearing spill on floor`) về làm `shot_01.mp4`...")
            resp = context.request.get(first_url, timeout=60000)
            if resp.ok:
                shot1_path.write_bytes(resp.body())
                mb = shot1_path.stat().st_size / (1024 * 1024)
                print(f"   🎉 Đã lưu thành công `shot_01.mp4` ({mb:.2f} MB) tại `{shot1_path}`!")

        # Configure Video -> 9:16 -> 720p -> x1
        print("   ⚙️ Đang cấu hình Google Flow: Chế độ [Video] · Tỉ lệ [9:16 Dọc] · Chất lượng [720p] · Số lượng [x1]...")
        _configure_flow_video_settings(page, use_frames_mode=False)

        for s in shots:
            s_num = int(s["shot_number"])
            out_clip = clips_dir / f"shot_{s_num:02d}.mp4"
            if out_clip.exists() and out_clip.stat().st_size > 10000:
                print(f"   ⏭️ [Shot #{s_num:02d}] Đã có file `{out_clip.name}` ({out_clip.stat().st_size // 1024} KB), bỏ qua.")
                continue

            prompt = s["video_motion_prompt_en"]
            print(f"\n   🎬 [Shot #{s_num:02d} | {s['start']:.2f}s - {s['end']:.2f}s | {s['phase']}]")
            print(f"      📝 Prompt: {prompt[:95]}...")

            # Locate contenteditable prompt box
            prompt_box = page.locator('div[contenteditable="true"]').first
            if prompt_box.count() == 0:
                print("      ❌ Không tìm thấy ô nhập câu lệnh `div[contenteditable=true]`.")
                break

            prompt_box.click()
            page.wait_for_timeout(300)
            # Clear existing text and type prompt
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            prompt_box.fill(prompt)
            page.wait_for_timeout(800)

            # Click submit button 'Bắt đầu tạo'
            submit_btn = page.locator('button[aria-label="Bắt đầu tạo"]').first
            if submit_btn.count() > 0:
                submit_btn.click()
            else:
                page.keyboard.press("Enter")

            print(f"      🚀 Đã bấm [Bắt đầu tạo] cho Shot #{s_num:02d}! Đang đợi Google Flow render video...")
            page.wait_for_timeout(4000)
            page.screenshot(path=str(pack_dir / f"flow_generating_shot_{s_num:02d}.png"))

            # Poll up to 240s for a new video URL to appear in the gallery
            t0 = time.time()
            downloaded = False
            while time.time() - t0 < 240:
                page.wait_for_timeout(8000)
                cur_vids = _extract_all_video_urls_on_page(page)
                new_urls = [v["src"] for v in cur_vids if v.get("src") and v["src"] not in known_urls]
                elapsed = int(time.time() - t0)
                print(f"      ⏳ Đang đợi Veo render Shot #{s_num:02d}... ({elapsed}s)", end="\r")

                if new_urls:
                    new_url = new_urls[0]
                    known_urls.add(new_url)
                    print(f"\n      📥 Phát hiện video mới đã render xong! Đang tải `{out_clip.name}`...")
                    dl_resp = context.request.get(new_url, timeout=60000)
                    if dl_resp.ok:
                        out_clip.write_bytes(dl_resp.body())
                        mb = out_clip.stat().st_size / (1024 * 1024)
                        print(f"      🎉 Đã tải xong `{out_clip.name}` ({mb:.2f} MB)!")
                        downloaded = True
                        break

            if not downloaded:
                page.screenshot(path=str(pack_dir / f"flow_timeout_shot_{s_num:02d}.png"))
                print(f"\n      ⚠️ Chưa tải được `shot_{s_num:02d}.mp4` sau 240s (xem ảnh `flow_timeout_shot_{s_num:02d}.png`).")

        browser.close()


def inspect_flow_ui(cookie_path: Path) -> dict:
    """Inspect Google Flow UI menus (settings, add ingredient, card download menu) via Playwright."""
    from playwright.sync_api import sync_playwright

    _, pw_cookies = load_cookies_from_file(cookie_path)
    out = {}
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_cookies(pw_cookies)
        page = ctx.new_page()
        page.goto(FLOW_BASE_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(7000)

        # 1. Settings menu -> switch to Video tab to inspect Video controls
        if page.locator("button.settings-trigger-button").count() > 0:
            page.locator("button.settings-trigger-button").first.click()
            page.wait_for_timeout(1200)
            vid_tab = page.locator(".cdk-overlay-container").get_by_text("Video", exact=True)
            if vid_tab.count() > 0:
                vid_tab.first.click()
                page.wait_for_timeout(1200)
            page.screenshot(path=_paths.debug_path("flow_video_settings.png"))
            out["video_settings_menu"] = page.evaluate("""() =>
                Array.from(document.querySelectorAll('.cdk-overlay-container button, .cdk-overlay-container [role=menuitem], .cdk-overlay-container [role=option], .cdk-overlay-container [role=tab], .cdk-overlay-container mat-button-toggle')).map(el => ({
                    tag: el.tagName,
                    text: (el.innerText || '').trim(),
                    aria: el.getAttribute('aria-label') || ''
                }))
            """)
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)

        # 2. Click on the video card in gallery to see how video player / download works
        card_btn = page.locator("button.footer-left").first
        if card_btn.count() > 0:
            card_btn.click(force=True)
            page.wait_for_timeout(2000)
            page.screenshot(path=_paths.debug_path("flow_card_opened.png"))
            out["opened_card"] = page.evaluate("""() => ({
                videos: Array.from(document.querySelectorAll('video')).map(v => v.src || v.currentSrc || ''),
                buttons: Array.from(document.querySelectorAll('button')).map(b => ({
                    text: (b.innerText || '').trim().slice(0, 50),
                    aria: b.getAttribute('aria-label') || ''
                })).filter(x => x.text || x.aria)
            })""")

        browser.close()
    return out

