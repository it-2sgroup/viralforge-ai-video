"""
Backup any remaining media from Google Flow project and delete all images, videos,
and uploaded files from the project + empty trash using the saved cookies.
"""
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path
from playwright.async_api import async_playwright

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
from flow_studio_app.database import load_dotenv_file
load_dotenv_file()

PROJECT_URL = os.environ.get("FLOW_PROJECT_URL") or "https://flow.google.com/u/0/project/YOUR_PROJECT_ID"
if "YOUR_PROJECT_ID" in PROJECT_URL:
    PROJECT_URL = "https://flow.google.com/"
CLOUD_BACKUP_DIR = PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "Tat_Ca_Tu_Google_Flow_Cloud"
CLOUD_BACKUP_DIR.mkdir(parents=True, exist_ok=True)


from viral_cloner.flow_generator import parse_cookies_any_format


def load_cookies():
    cookie_txt = Path(__file__).resolve().parent / "flow_cookies.txt"
    db_path = Path(__file__).resolve().parent / "flow_studio.db"
    raw = ""
    if cookie_txt.exists():
        raw = cookie_txt.read_text(encoding="utf-8", errors="ignore").strip()
    if raw and db_path.exists():
        try:
            _, pw = parse_cookies_any_format(raw)
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                "UPDATE flow_accounts SET cookies_raw = ?, cookie_count = ?, updated_at = ? WHERE id = 1",
                (raw, len(pw), cookie_txt.stat().st_mtime),
            )
            conn.commit()
            conn.close()
        except Exception:
            pass
    elif not raw and db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path))
            row = conn.execute("SELECT cookies_raw FROM flow_accounts ORDER BY id DESC LIMIT 1").fetchone()
            conn.close()
            if row and row[0]:
                raw = row[0]
        except Exception:
            pass

    if not raw:
        return []

    _, pw_cookies = parse_cookies_any_format(raw)
    return pw_cookies


async def download_all_visible_media(page, prefix="cloud"):
    """Download all visible /asb/ or fife images and videos on the current tab."""
    media_urls = await page.evaluate("""() => {
        const results = [];
        document.querySelectorAll('video').forEach(v => {
            const src = v.currentSrc || v.src || (v.querySelector('source') && v.querySelector('source').src);
            if (src && !src.startsWith('blob:')) results.push({type: 'video', url: src});
        });
        document.querySelectorAll('img').forEach(img => {
            const src = img.currentSrc || img.src;
            if (src && (src.includes('/asb/') || src.includes('fife') || src.includes('googleusercontent'))) {
                results.push({type: 'image', url: src});
            }
        });
        return results;
    }""")
    seen = set()
    saved = 0
    for idx, item in enumerate(media_urls):
        url = item["url"]
        if url in seen:
            continue
        seen.add(url)
        ext = ".mp4" if item["type"] == "video" else ".jpg"
        out_file = CLOUD_BACKUP_DIR / f"{prefix}_{item['type']}_{idx+1:02d}{ext}"
        if out_file.exists() and out_file.stat().st_size > 1000:
            saved += 1
            continue
        try:
            resp = await page.request.get(url, timeout=30000)
            if resp.ok:
                body = await resp.body()
                if len(body) > 1000:
                    out_file.write_bytes(body)
                    saved += 1
                    print(f"  [SAVED CLOUD] {out_file.name} ({len(body)//1024} KB)")
        except Exception as e:
            print(f"  [WARN] Could not download {url[:60]}: {e}")
    return saved


async def delete_all_cards_in_current_view(page, view_name="main"):
    """Click 'Tuỳ chọn khác' on every card and select Delete ('Xoá' / 'Xóa' / 'Delete')."""
    deleted_count = 0
    for round_idx in range(60):
        # Scroll to top first
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(800)

        more_btns = page.locator('button[aria-label="Tuỳ chọn khác"], button[aria-label="More options"]')
        count = await more_btns.count()
        print(f"[{view_name}] Round {round_idx+1}: Found {count} 'Tuỳ chọn khác' buttons")
        if count == 0:
            break

        try:
            btn = more_btns.first
            # Dispatch click directly via JS or force=True so hidden hover hotbar button triggers
            await btn.click(force=True, timeout=5000)
            await page.wait_for_timeout(700)

            # Inspect overlay menu items (only [role="menuitem"], never snackbar buttons like 'Xem trong thùng rác')
            menu_items = page.locator('.cdk-overlay-container [role="menuitem"]')
            m_count = await menu_items.count()
            if round_idx == 0:
                texts = []
                for i in range(m_count):
                    t = (await menu_items.nth(i).inner_text()).strip().replace("\n", " ")
                    texts.append(t)
                print(f"  Menu options opened: {texts}")

            clicked_delete = False
            for i in range(m_count):
                item = menu_items.nth(i)
                txt = (await item.inner_text()).strip().lower()
                if any(k in txt for k in ["chuyển vào thùng rác", "xoá vĩnh viễn", "xóa vĩnh viễn", "xoá", "xóa", "delete", "move to trash"]) and "xem trong" not in txt:
                    await item.click(force=True, timeout=4000)
                    clicked_delete = True
                    deleted_count += 1
                    print(f"  -> Clicked delete option ({txt.replace(chr(10), ' ')}) [#{deleted_count}]")
                    break

            if not clicked_delete:
                print("  [WARN] No delete option found in menu, closing overlay...")
                await page.keyboard.press("Escape")
                break

            await page.wait_for_timeout(700)

            # Check if a confirmation dialog appeared (only inside mat-dialog-container / role="dialog", NOT snackbars)
            confirm_btns = page.locator('mat-dialog-container button, [role="dialog"] button')
            c_count = await confirm_btns.count()
            for i in range(c_count):
                cb = confirm_btns.nth(i)
                ctxt = (await cb.inner_text()).strip().lower()
                if any(k in ctxt for k in ["xoá", "xóa", "delete", "xác nhận", "confirm", "đồng ý"]):
                    await cb.click(force=True, timeout=3000)
                    print(f"  -> Confirmed dialog ({ctxt})")
                    await page.wait_for_timeout(700)
                    break

        except Exception as e:
            print(f"  [ERROR in delete loop]: {e}")
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(500)

    return deleted_count


async def main():
    cookies = load_cookies()
    print(f"Loaded {len(cookies)} cookies.")
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            channel="chrome",
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--mute-audio"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        await context.add_cookies(cookies)
        page = await context.new_page()

        print(f"Navigating to {PROJECT_URL} ...")
        await page.goto(PROJECT_URL, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(7000)
        print(f"Current URL: {page.url}")

        if "accounts.google.com" in page.url or "/about" in page.url:
            print("SESSION_EXPIRED: Google Flow redirected to login/about page.")
            await page.screenshot(path=str(CLOUD_BACKUP_DIR.parent / "flow_session_status.png"))
            await browser.close()
            return

        # 1. Scroll & backup all visible media in main tab ('Tất cả nội dung nghe nhìn')
        print("Step 1: Backing up any remaining media on Google Flow cloud...")
        for _ in range(4):
            await page.mouse.wheel(0, 1200)
            await page.wait_for_timeout(800)
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(1000)
        saved_main = await download_all_visible_media(page, prefix="all_media")
        print(f"Backed up {saved_main} media items from main gallery.")

        # 2. Delete all cards in main tab ('Tất cả nội dung nghe nhìn')
        print("Step 2: Deleting all generated images & videos from 'Tất cả nội dung nghe nhìn'...")
        del_main = await delete_all_cards_in_current_view(page, view_name="Tat_ca_noi_dung")

        # 3. Switch to 'Tệp tải lên' (Uploaded files) and delete all uploaded references
        print("Step 3: Checking 'Tệp tải lên' (Uploaded files)...")
        upload_tab = page.locator('text="Tệp tải lên"').first
        if await upload_tab.count() > 0:
            await upload_tab.click(force=True)
            await page.wait_for_timeout(2500)
            await download_all_visible_media(page, prefix="uploaded_ref")
            del_uploads = await delete_all_cards_in_current_view(page, view_name="Tep_tai_len")
            print(f"Deleted {del_uploads} items from 'Tệp tải lên'.")

        # 4. Check 'Hình ảnh' and 'Video' tabs just in case
        for tab_label in ["Hình ảnh", "Video"]:
            tab_loc = page.locator(f'text="{tab_label}"').first
            if await tab_loc.count() > 0:
                await tab_loc.click(force=True)
                await page.wait_for_timeout(2000)
                await delete_all_cards_in_current_view(page, view_name=tab_label)

        # 5. Open 'Thùng rác' (Trash) and permanently delete everything inside
        print("Step 5: Checking 'Thùng rác' (Trash)...")
        trash_tab = page.locator('text="Thùng rác"').first
        if await trash_tab.count() > 0:
            await trash_tab.click(force=True)
            await page.wait_for_timeout(2500)
            # Check for "Dọn sạch thùng rác" / "Empty trash" or per-card permanent delete
            empty_btn = page.locator('button:has-text("Dọn sạch"), button:has-text("Xoá tất cả"), button:has-text("Xóa tất cả"), button:has-text("Empty")')
            if await empty_btn.count() > 0:
                await empty_btn.first.click(force=True)
                await page.wait_for_timeout(1000)
                # Confirm dialog if any
                confirm_btns = page.locator('.cdk-overlay-container button')
                for i in range(await confirm_btns.count()):
                    cb = confirm_btns.nth(i)
                    ctxt = (await cb.inner_text()).strip().lower()
                    if any(k in ctxt for k in ["xoá", "xóa", "delete", "xác nhận", "dọn"]):
                        await cb.click(force=True)
                        await page.wait_for_timeout(1500)
                        break
            else:
                await delete_all_cards_in_current_view(page, view_name="Thung_rac")

        # Return to 'Tất cả nội dung nghe nhìn' and take verification screenshot
        all_tab = page.locator('text="Tất cả nội dung nghe nhìn"').first
        if await all_tab.count() > 0:
            await all_tab.click(force=True)
            await page.wait_for_timeout(2000)

        shot_path = CLOUD_BACKUP_DIR.parent / "flow_cleaned_verification.png"
        await page.screenshot(path=str(shot_path))
        print(f"Saved verification screenshot to {shot_path}")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
