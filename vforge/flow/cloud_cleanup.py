"""Backup then delete all media on the Google Flow project (Studio button)."""
from __future__ import annotations

from vforge.flow.common import parse_cookies_any_format
from vforge.core import database as core_db
from vforge.flow import accounts as flow_accounts
from vforge.flow import chrome as flow_chrome
from vforge.flow import lock as flow_lock
from vforge.flow import tracker as flow_tracker


def run_cleanup_flow_cloud_worker(user_id: int) -> None:
    """Backup any remaining media on Google Flow cloud and delete all images, videos,
    uploaded files, and empty Trash on the Google Flow project via the user's cookie."""
    from playwright.sync_api import sync_playwright

    tracker = flow_tracker.get_user_tracker(user_id)
    acc = flow_accounts.get_active_flow_account_for_user(user_id)
    if not acc:
        tracker.start("Dọn sạch & Xóa toàn bộ ảnh/video trên Google Flow", 1)
        tracker.finish(False, "❌ Chưa có Cookie Google Flow.")
        return

    _, pw_cookies = parse_cookies_any_format(acc["cookies_raw"])
    cloud_backup_dir = core_db.PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "Tat_Ca_Tu_Google_Flow_Cloud"
    cloud_backup_dir.mkdir(parents=True, exist_ok=True)

    tracker.start("Sao lưu & Xóa toàn bộ Ảnh/Video/Tệp tải lên trên Google Flow ULTRA", 5)

    def _delete_cards_in_tab(page, tab_name: str) -> int:
        deleted = 0
        for _ in range(80):
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(600)
            more_btns = page.locator('button[aria-label="Tuỳ chọn khác"], button[aria-label="More options"]')
            if more_btns.count() == 0:
                break
            try:
                more_btns.first.click(force=True, timeout=4000)
                page.wait_for_timeout(600)
                menu_items = page.locator('.cdk-overlay-container [role="menuitem"]')
                clicked = False
                for i in range(menu_items.count()):
                    it = menu_items.nth(i)
                    txt = (it.inner_text() or "").strip().lower()
                    if any(k in txt for k in ["chuyển vào thùng rác", "xoá vĩnh viễn", "xóa vĩnh viễn", "xoá", "xóa", "delete", "move to trash"]) and "xem trong" not in txt:
                        it.click(force=True, timeout=3000)
                        clicked = True
                        deleted += 1
                        tracker.log(f"🗑️ [{tab_name}] Đã xóa mục #{deleted} ({txt.replace(chr(10), ' ')})")
                        break
                if not clicked:
                    page.keyboard.press("Escape")
                    break
                page.wait_for_timeout(700)
                # Confirm dialog if present
                c_btns = page.locator('mat-dialog-container button, [role="dialog"] button')
                for i in range(c_btns.count()):
                    cb = c_btns.nth(i)
                    ctxt = (cb.inner_text() or "").strip().lower()
                    if any(k in ctxt for k in ["xoá", "xóa", "delete", "xác nhận", "confirm", "đồng ý"]):
                        cb.click(force=True, timeout=3000)
                        page.wait_for_timeout(700)
                        break
            except Exception:
                page.keyboard.press("Escape")
                page.wait_for_timeout(400)
        return deleted

    browser_lock = flow_lock._acquire_browser_or_finish(tracker, "cleanup-flow-cloud", key=flow_accounts.account_key(acc))
    if browser_lock is None:
        return

    with browser_lock:
        try:
            with sync_playwright() as p:
                headless = bool(acc.get("headless", 1))
                context, page = flow_chrome.open_persistent_flow_context(
                    p,
                    headless=headless,
                    pw_cookies=pw_cookies,
                    cookies_updated_at=float(acc.get("updated_at") or 0.0),
                    profile_dir=flow_accounts.profile_dir_for(acc),
                )

                flow_url = flow_accounts.flow_url_for(acc)
                tracker.log(f"🌐 Đang mở dự án Google Flow: {flow_url}")
                page.goto(flow_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(6500)

                if "/about" in page.url or "accounts.google.com" in page.url:
                    context.close()
                    tracker.finish(False, "❌ Cookie Google Flow đã hết hạn xoay vòng (2 giờ). Hãy chạy `python vf.py flow-login` hoặc dán lại Cookie mới!")
                    return

                flow_chrome.persist_rotated_cookies(context, acc["id"])

                # Step 1: Backup any remaining visible media
                tracker.log("📥 Bước 1/4: Kiểm tra và tải sao lưu mọi ảnh/video còn trên Google Flow về SAVED_GOOGLE_FLOW_MEDIA...")
                media_list = page.evaluate("""() => {
                    const out = [];
                    document.querySelectorAll('video').forEach(v => {
                        const s = v.currentSrc || v.src;
                        if (s && !s.startsWith('blob:')) out.push({type:'video', url:s});
                    });
                    document.querySelectorAll('img').forEach(i => {
                        const s = i.currentSrc || i.src;
                        if (s && (s.includes('/asb/') || s.includes('fife'))) out.push({type:'image', url:s});
                    });
                    return out;
                }""")
                seen = set()
                for idx, m in enumerate(media_list):
                    u = m["url"]
                    if u in seen:
                        continue
                    seen.add(u)
                    ext = ".mp4" if m["type"] == "video" else ".jpg"
                    f_out = cloud_backup_dir / f"cloud_{m['type']}_{idx+1:02d}{ext}"
                    if not f_out.exists():
                        try:
                            r = context.request.get(u, timeout=30000)
                            if r.ok and len(r.body()) > 1000:
                                f_out.write_bytes(r.body())
                        except Exception:
                            pass
                tracker.completed_steps = 1

                # Step 2: Delete all in 'Tất cả nội dung nghe nhìn'
                tracker.log("🗑️ Bước 2/4: Đang xóa toàn bộ Hình ảnh & Video đã tạo trong dự án...")
                n1 = _delete_cards_in_tab(page, "Tất cả nội dung")
                tracker.completed_steps = 2

                # Step 3: Delete all in 'Tệp tải lên' (Uploaded Reference Images)
                tracker.log("🗑️ Bước 3/4: Đang xóa toàn bộ Hình ảnh tham chiếu trong mục [Tệp tải lên]...")
                up_tab = page.locator('text="Tệp tải lên"').first
                if up_tab.count() > 0:
                    up_tab.click(force=True)
                    page.wait_for_timeout(2000)
                    n2 = _delete_cards_in_tab(page, "Tệp tải lên")
                else:
                    n2 = 0
                tracker.completed_steps = 3

                # Step 4: Empty Trash ('Thùng rác')
                tracker.log("🗑️ Bước 4/4: Đang dọn sạch vĩnh viễn mục [Thùng rác]...")
                tr_tab = page.locator('text="Thùng rác"').first
                if tr_tab.count() > 0:
                    tr_tab.click(force=True)
                    page.wait_for_timeout(2000)
                    empty_btn = page.locator('button:has-text("Dọn sạch"), button:has-text("Xoá tất cả"), button:has-text("Xóa tất cả"), button:has-text("Empty")')
                    if empty_btn.count() > 0:
                        empty_btn.first.click(force=True)
                        page.wait_for_timeout(1000)
                        c_btns = page.locator('.cdk-overlay-container button')
                        for i in range(c_btns.count()):
                            cb = c_btns.nth(i)
                            ctxt = (cb.inner_text() or "").strip().lower()
                            if any(k in ctxt for k in ["xoá", "xóa", "delete", "xác nhận", "dọn"]):
                                cb.click(force=True)
                                page.wait_for_timeout(1500)
                                break
                    else:
                        _delete_cards_in_tab(page, "Thùng rác")
                tracker.completed_steps = 5

                shot_path = core_db.PROJECT_ROOT / "SAVED_GOOGLE_FLOW_MEDIA" / "flow_cleaned_verification.png"
                page.screenshot(path=str(shot_path))
                flow_chrome.persist_rotated_cookies(context, acc["id"])
                context.close()
                tracker.finish(True, f"✅ HOÀN TẤT! Đã xóa sạch toàn bộ {n1 + n2} Hình ảnh, Video & Tệp tải lên trên Google Flow và dọn sạch Thùng rác!")
        except Exception as e:
            tracker.finish(False, f"❌ Lỗi khi xóa trên Google Flow: {e}")
