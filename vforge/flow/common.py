"""Helpers shared by the Google Flow automation: cookie parsing and the few DOM probes the worker relies on.

Extracted unchanged from the old `viral_cloner/flow_generator.py` (the CLI/API part of that module was dead code)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from vforge.flow import ui_labels

FLOW_BASE_URL = "https://flow.google.com/u/0/project/YOUR_PROJECT_ID"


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


def _find_uploaded_item(overlay, name: str):
    """The visible tile of an uploaded file called `name`, or None.

    Exact name first. Only when no tile has exactly that text do we take a tile that merely CONTAINS it, and then the
    one with the shortest text: `pouch_front.png` must never resolve to `product_b_pouch_front.png` (that is how another
    product's picture got attached)."""
    exact = overlay.get_by_text(name, exact=True)
    for i in range(min(exact.count(), 20)):
        if exact.nth(i).is_visible():
            return exact.nth(i)
    loose = overlay.get_by_text(name, exact=False)
    best, best_len = None, 10**9
    for i in range(min(loose.count(), 20)):
        el = loose.nth(i)
        if not el.is_visible():
            continue
        try:
            n = len((el.inner_text() or "").strip())
        except Exception:
            continue
        if n < best_len:
            best, best_len = el, n
    return best


def _attach_reference_image_if_present(page, image_path: Optional[Path]) -> bool:
    """Upload local Reference/First-Frame image to Google Flow (or reuse if already in 'Tệp tải lên') and attach it into the prompt composer."""
    if not image_path or not image_path.exists():
        return False
    add_btn = ui_labels.first_present(
        lambda label: page.locator(f"button[aria-label={ui_labels.quote(label)}]"), "add_ingredient_button"
    )
    if add_btn.count() == 0:
        return False

    try:
        # 1. Open '+' modal and check if file is already uploaded under 'Tệp tải lên'
        add_btn.first.click()
        page.wait_for_timeout(800)
        overlay = page.locator(".cdk-overlay-container")

        up_tab = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=True), "uploads_tab")
        if up_tab.count() > 0 and up_tab.first.is_visible():
            up_tab.first.click()
            # Wait up to 1.4s for the uploaded asset list to populate
            for _ in range(4):
                page.wait_for_timeout(350)
                existing_item = _find_uploaded_item(overlay, image_path.name)
                if existing_item is not None:
                    existing_item.click()
                    page.wait_for_timeout(450)
                    insert_btn = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=False), "add_to_prompt")
                    if insert_btn.count() > 0 and insert_btn.first.is_visible():
                        insert_btn.first.click()
                        page.wait_for_timeout(600)
                        print(f"      📎 Đã chọn và đính kèm `{image_path.name}` từ Tệp tải lên vào câu lệnh!")
                        return True

        # 2. Not uploaded yet -> click 'Tải nội dung ...' to upload it
        upload_btn = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=False), "upload_content")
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
        overlay = page.locator(".cdk-overlay-container")
        if ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=False), "add_to_prompt").count() == 0:
            if add_btn.count() > 0:
                add_btn.first.click()
                page.wait_for_timeout(1400)

        overlay = page.locator(".cdk-overlay-container")
        for tab_name in ui_labels.labels("uploads_tab") + ui_labels.labels("images_tab"):
            t_loc = overlay.get_by_text(tab_name, exact=True)
            if t_loc.count() > 0 and t_loc.first.is_visible():
                t_loc.first.click()
                page.wait_for_timeout(1000)
                break

        item_loc = _find_uploaded_item(overlay, image_path.name)
        if item_loc is not None:
            item_loc.click()
            page.wait_for_timeout(600)

        insert_btn = ui_labels.first_present(lambda label: overlay.get_by_text(label, exact=False), "add_to_prompt")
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
