"""Back up, then DELETE every image, video and uploaded file of ONE Google Flow project and empty its trash.

DESTRUCTIVE and irreversible. Two entry points share one implementation:
- `run_cli_cleanup()`: `vf flow-cleanup --yes`; returns a result with `ok` / `summary` / `backup_dir`.
- `run_cleanup_flow_cloud_worker(user_id)`: the Web Studio button; reports through the user's job tracker.

It drives the account's persistent Chrome profile under the cross-process `FlowBrowserLock` (never next to a render or
the cookie keep-alive), uses the default account (lowest id) unless an account is given, and backs every visible media
file up into `<workspace>/SAVED_GOOGLE_FLOW_MEDIA/Tat_Ca_Tu_Google_Flow_Cloud/<time>/` before deleting it.

Safety: it only ever runs INSIDE one specific Flow project (`.../project/<id>`). On the project LIST the same
"More options" menu deletes whole projects, so when the configured URL is not a project, or Flow lands anywhere else,
it stops without clicking anything.

Replaces the former `cleanup_tool.py` (async, cookie-only browser, no lock, newest account) and `cloud_cleanup.py`.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from vforge.core import database as core_db
from vforge.flow import accounts as flow_accounts
from vforge.flow import campaign_project as flow_campaign_project
from vforge.flow import chrome as flow_chrome
from vforge.flow import lock as flow_lock
from vforge.flow import tracker as flow_tracker
from vforge.flow import ui_labels
from vforge.flow.common import parse_cookies_any_format

BACKUP_FOLDER = "SAVED_GOOGLE_FLOW_MEDIA"
CLOUD_SUBFOLDER = "Tat_Ca_Tu_Google_Flow_Cloud"
TITLE = "Sao lưu & Xóa toàn bộ Ảnh/Video/Tệp tải lên trên Google Flow"

# Result codes (`reason`) the CLI turns into exit codes: these are the user's to fix, the others are runtime failures.
INPUT_REASONS = {"no_account", "no_cookies", "not_a_project"}

_MEDIA_JS = """() => {
    const out = [];
    document.querySelectorAll('video').forEach(v => {
        const s = v.currentSrc || v.src || (v.querySelector('source') && v.querySelector('source').src);
        if (s && !s.startsWith('blob:')) out.push({type: 'video', url: s});
    });
    document.querySelectorAll('img').forEach(i => {
        const s = i.currentSrc || i.src;
        if (s && !s.includes('googleusercontent.com/a/')
              && (s.includes('/asb/') || s.includes('fife') || s.includes('googleusercontent'))) {
            out.push({type: 'image', url: s});
        }
    });
    return out;
}"""


class NotInProject(RuntimeError):
    """The page is not (or no longer) a single Flow project: deleting there could delete whole projects."""


def backup_root() -> Path:
    """`<workspace>/SAVED_GOOGLE_FLOW_MEDIA`, resolved when called (the workspace is chosen at run time)."""
    return Path(core_db.PROJECT_ROOT) / BACKUP_FOLDER


def new_backup_dir() -> Path:
    """A fresh folder for this run, so a later run never skips (and then deletes) a file because an older backup
    happens to have the same name."""
    return backup_root() / CLOUD_SUBFOLDER / time.strftime("%Y%m%d-%H%M%S")


def default_account(account_id: Optional[int] = None, user_id: int = 1) -> Optional[dict]:
    """The requested account, else the default account (lowest id, the one `flow_cookies.txt` belongs to)."""
    aid = account_id or flow_accounts.default_account_id()
    if not aid:
        return None
    return flow_accounts.get_active_flow_account_for_user(user_id, int(aid))


def _result(ok: bool, reason: str, summary: str, **extra) -> dict:
    return {"ok": ok, "reason": reason, "summary": summary, **extra}


def _ensure_in_project(page) -> None:
    if not flow_campaign_project.is_project_url(page.url):
        raise NotInProject(page.url)


def _scroll_through(page) -> None:
    """Scroll down a few screens so lazily mounted cards load, then back to the top."""
    for _ in range(4):
        page.mouse.wheel(0, 1200)
        page.wait_for_timeout(800)
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(1000)


def backup_visible_media(page, context, out_dir: Path, prefix: str, log: Callable[[str], None]) -> Dict[str, int]:
    """Download every visible generated image / video (`/asb/`, `fife`, `googleusercontent`, never avatars)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        media = page.evaluate(_MEDIA_JS) or []
    except Exception:
        media = []
    seen: set = set()
    saved = failed = 0
    for idx, item in enumerate(media):
        url = item.get("url") or ""
        if not url or url in seen:
            continue
        seen.add(url)
        ext = ".mp4" if item.get("type") == "video" else ".jpg"
        out_file = out_dir / f"{prefix}_{item.get('type')}_{idx + 1:02d}{ext}"
        try:
            resp = context.request.get(url, timeout=30000)
            body = resp.body() if resp.ok else b""
            if len(body) > 1000:
                out_file.write_bytes(body)
                saved += 1
            else:
                failed += 1
        except Exception as exc:
            failed += 1
            log(f"⚠️ Không tải được {url[:60]}...: {exc}")
    return {"saved": saved, "failed": failed}


def delete_cards_in_view(page, view_name: str, log: Callable[[str], None], max_rounds: int = 80) -> int:
    """Open the "More options" menu of the first card and choose the delete item, until no card is left."""
    more_selector = ui_labels.css_attr("button", "aria-label", "more_options")
    deleted = 0
    for _ in range(max_rounds):
        _ensure_in_project(page)  # never on the project list: there the same menu deletes a whole project
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(600)
        more_btns = page.locator(more_selector)
        if more_btns.count() == 0:
            break
        try:
            more_btns.first.click(force=True, timeout=4000)
            page.wait_for_timeout(600)
            # Only real menu items: never a snackbar button such as "Xem trong thùng rác".
            menu_items = page.locator('.cdk-overlay-container [role="menuitem"]')
            clicked = False
            for i in range(menu_items.count()):
                item = menu_items.nth(i)
                txt = (item.inner_text() or "").strip().lower()
                if ui_labels.contains_any(txt, "delete_menu_item") and not ui_labels.contains_any(txt, "delete_menu_item_exclude"):
                    item.click(force=True, timeout=3000)
                    clicked = True
                    deleted += 1
                    log(f"🗑️ [{view_name}] Đã xóa mục #{deleted} ({txt.replace(chr(10), ' ')})")
                    break
            if not clicked:
                page.keyboard.press("Escape")
                break
            page.wait_for_timeout(700)
            confirm = page.locator('mat-dialog-container button, [role="dialog"] button')
            for i in range(confirm.count()):
                cb = confirm.nth(i)
                if ui_labels.contains_any((cb.inner_text() or "").strip(), "confirm_delete"):
                    cb.click(force=True, timeout=3000)
                    page.wait_for_timeout(700)
                    break
        except NotInProject:
            raise
        except Exception:
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
    return deleted


def _open_tab(page, key: str, wait_ms: int = 2000) -> bool:
    tab = ui_labels.first_present(lambda label: page.locator(ui_labels.text_selector(label)).first, key)
    if tab.count() == 0:
        return False
    tab.click(force=True)
    page.wait_for_timeout(wait_ms)
    _ensure_in_project(page)
    return True


def _empty_trash(page, log: Callable[[str], None]) -> int:
    empty_btn = page.locator(ui_labels.css_has_text("button", "empty_trash"))
    if empty_btn.count() == 0:
        return delete_cards_in_view(page, "Thùng rác", log)
    empty_btn.first.click(force=True)
    page.wait_for_timeout(1000)
    confirm = page.locator(".cdk-overlay-container button")
    for i in range(confirm.count()):
        cb = confirm.nth(i)
        if ui_labels.contains_any((cb.inner_text() or "").strip(), "confirm_empty_trash"):
            cb.click(force=True)
            page.wait_for_timeout(1500)
            break
    return 0


def _clean_open_project(page, context, out_dir: Path, tracker) -> dict:
    """Everything after the project page is open and verified: back up, delete per view, empty the trash."""
    log = tracker.log
    backups: List[Dict[str, int]] = []
    deleted: Dict[str, int] = {}

    tracker.log("📥 Bước 1/5: Sao lưu mọi ảnh/video còn trên dự án Google Flow...")
    _scroll_through(page)
    backups.append(backup_visible_media(page, context, out_dir, "all_media", log))
    tracker.completed_steps = 1

    tracker.log("🗑️ Bước 2/5: Xóa toàn bộ hình ảnh & video đã tạo trong dự án...")
    deleted["all_media"] = delete_cards_in_view(page, "Tất cả nội dung", log)
    tracker.completed_steps = 2

    tracker.log("🗑️ Bước 3/5: Sao lưu rồi xóa ảnh tham chiếu trong mục [Tệp tải lên]...")
    if _open_tab(page, "uploads_tab", wait_ms=2500):
        backups.append(backup_visible_media(page, context, out_dir, "uploaded_ref", log))
        deleted["uploads"] = delete_cards_in_view(page, "Tệp tải lên", log)
    tracker.completed_steps = 3

    tracker.log("🗑️ Bước 4/5: Kiểm tra thêm các tab [Hình ảnh] và [Video]...")
    for key, name in (("images_tab", "Hình ảnh"), ("videos_tab", "Video")):
        if _open_tab(page, key):
            backups.append(backup_visible_media(page, context, out_dir, key.split("_")[0], log))
            deleted[key.split("_")[0]] = delete_cards_in_view(page, name, log)
    tracker.completed_steps = 4

    tracker.log("🗑️ Bước 5/5: Dọn sạch vĩnh viễn mục [Thùng rác]...")
    if _open_tab(page, "trash_tab", wait_ms=2500):
        deleted["trash"] = _empty_trash(page, log)
    tracker.completed_steps = 5

    try:
        _open_tab(page, "all_media_tab")
        root = backup_root()
        root.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(root / "flow_cleaned_verification.png"))
    except Exception:
        pass
    return {
        "backed_up": sum(b["saved"] for b in backups),
        "backup_failed": sum(b["failed"] for b in backups),
        "deleted": deleted,
    }


def cleanup_flow_cloud(acc: Optional[dict], tracker, project_url: str = "", lock_timeout: float = 180.0) -> dict:
    """Back up, then delete everything in ONE Flow project of `acc`. Never raises; returns
    `{ok, reason, summary, backup_dir, project_url, account_id, backed_up, backup_failed, deleted}`."""
    if not acc:
        return _result(False, "no_account", "Chưa có tài khoản Google Flow nào. Chạy `vf flow-login` trước.", backup_dir="")
    url = (project_url or flow_accounts.flow_url_for(acc)).strip()
    base = {"account_id": acc.get("id"), "project_url": url, "backup_dir": ""}
    if not flow_campaign_project.is_project_url(url):
        return _result(
            False, "not_a_project",
            f"Không dọn: `{url}` không phải một dự án Google Flow cụ thể (dạng https://flow.google.com/u/0/project/<id>). "
            "Ở trang danh sách dự án, nút «Tuỳ chọn khác» xoá cả dự án nên lệnh dừng lại. "
            "Đặt đường dẫn dự án cho tài khoản (FLOW_PROJECT_URL hoặc project_url) rồi chạy lại.",
            **base,
        )
    _, pw_cookies = parse_cookies_any_format(acc.get("cookies_raw") or "")
    try:
        profile_dir = flow_accounts.profile_dir_for(acc)
    except ValueError as exc:
        return _result(False, "error", str(exc), **base)
    if not pw_cookies and not profile_dir.exists():
        return _result(False, "no_cookies", "Chưa có Cookie/phiên đăng nhập Google Flow. Chạy `vf flow-login` trước.", **base)

    lock = flow_lock.FlowBrowserLock("flow-cleanup", timeout=lock_timeout, key=flow_accounts.account_key(acc))
    if not lock.acquire():
        return _result(
            False, "busy",
            f"Trình duyệt Google Flow (tài khoản #{lock.key}) đang được {lock.busy_with or 'tiến trình khác'} sử dụng "
            f"(đã chờ {int(lock_timeout)}s). Hãy chờ tác vụ đó xong rồi chạy lại.",
            **base,
        )
    out_dir = new_backup_dir()
    base["backup_dir"] = str(out_dir)
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            context, page = flow_chrome.open_persistent_flow_context(
                p,
                headless=bool(acc.get("headless", 1)),
                pw_cookies=pw_cookies,
                cookies_updated_at=float(acc.get("updated_at") or 0.0),
                profile_dir=profile_dir,
            )
            try:
                tracker.log(f"🌐 Đang mở dự án Google Flow: {url}")
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(6500)
                if "/about" in page.url or "accounts.google.com" in page.url:
                    return _result(
                        False, "session_expired",
                        "Phiên Google Flow đã hết hạn hoặc chưa đăng nhập. Chạy `vf flow-login` (hoặc dán Cookie mới) rồi chạy lại. Chưa xoá gì.",
                        **base,
                    )
                if not flow_campaign_project.is_project_url(page.url):
                    return _result(
                        False, "not_a_project",
                        f"Không dọn: Google Flow mở `{page.url}` thay vì dự án `{url}` (dự án có thể đã bị xoá). Chưa xoá gì.",
                        **base,
                    )
                flow_chrome.persist_rotated_cookies(context, acc.get("id"))
                stats = _clean_open_project(page, context, out_dir, tracker)
                flow_chrome.persist_rotated_cookies(context, acc.get("id"))
            finally:
                try:
                    context.close()
                except Exception:
                    pass
        n = sum(stats["deleted"].values())
        summary = (
            f"Đã sao lưu {stats['backed_up']} tệp vào `{out_dir}` và xóa {n} mục (ảnh, video, tệp tải lên) trên dự án "
            "Google Flow, rồi dọn thùng rác."
        )
        if stats["backup_failed"]:
            summary += f" {stats['backup_failed']} tệp không tải về được trước khi xoá."
        return _result(True, "done", summary, **base, **stats)
    except NotInProject as exc:
        return _result(False, "not_a_project", f"Đã dừng: trang Google Flow rời khỏi dự án (đang ở `{exc}`), không xoá tiếp.", **base)
    except Exception as exc:
        return _result(False, "error", f"Lỗi khi dọn Google Flow: {exc}", **base)
    finally:
        lock.release()


def run_cli_cleanup(account_id: Optional[int] = None, project_url: str = "") -> dict:
    """`vf flow-cleanup --yes`: clean the default account's project (or `account_id`'s); logs go to the console."""
    from vforge.core.console import ensure_utf8_streams

    ensure_utf8_streams()
    core_db.load_dotenv_file()
    tracker = flow_tracker.UserJobTracker()
    tracker.start(TITLE, 5)
    res = cleanup_flow_cloud(default_account(account_id), tracker, project_url=project_url)
    tracker.finish(bool(res.get("ok")), ("✅ " if res.get("ok") else "❌ ") + res["summary"])
    return res


def run_cleanup_flow_cloud_worker(user_id: int, account_id: Optional[int] = None) -> None:
    """Web Studio button: the user's active account (or `account_id`), progress in the user's tracker."""
    tracker = flow_tracker.get_user_tracker(user_id)
    acc = flow_accounts.get_active_flow_account_for_user(user_id, account_id)
    if not acc:
        tracker.start("Dọn sạch & Xóa toàn bộ ảnh/video trên Google Flow", 1)
        tracker.finish(False, "❌ Chưa có Cookie Google Flow.")
        return
    tracker.start(TITLE, 5)
    res = cleanup_flow_cloud(acc, tracker)
    tracker.finish(bool(res.get("ok")), ("✅ HOÀN TẤT! " if res.get("ok") else "❌ ") + res["summary"])
