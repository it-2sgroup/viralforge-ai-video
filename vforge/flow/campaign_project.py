"""One Google Flow project per campaign (and per Flow account).

Why: every image and clip a campaign makes lands in the Flow project that is open. When two products share one
project, their uploads sit side by side in "Tệp tải lên" and the composer can attach (or the model can borrow from)
the other product's pictures, so a SAIZA video ends up with a ZENSIP pouch in it. A campaign is one product / ad push,
so each campaign gets its own Flow project; the project of another campaign is never opened for rendering.

A Flow project belongs to one Google account, so the mapping is keyed by (campaign, Flow account). The project is
created automatically the first time the campaign renders on that account; `vf campaign flow-project` can show it,
bind an existing project or forget the binding.
"""
from __future__ import annotations

import re
import time
from typing import Callable, List, Optional

from vforge.core import database as core_db

_ROOT_RE = re.compile(r"^(https://flow\.google\.com/u/\d+/)")
_PROJECT_RE = re.compile(r"^https://flow\.google\.com/(?:u/\d+/)?project/[0-9A-Za-z_-]+")
TITLE_PREFIX = "VF · "


class FlowProjectError(RuntimeError):
    """Could not open or create the campaign's Flow project. `code`: `login` (session expired) | `create` | `open`."""

    def __init__(self, message: str, code: str = "open") -> None:
        super().__init__(message)
        self.code = code


def dashboard_url(acc: Optional[dict]) -> str:
    """The Flow project list of the account (`https://flow.google.com/u/0/`; `https://flow.google.com/` without a saved URL)."""
    m = _ROOT_RE.match(((acc or {}).get("project_url") or "").strip())
    return "https://flow.google.com/u/0/" if m else "https://flow.google.com/"  # a dedicated profile is always account index 0


def is_project_url(url: str) -> bool:
    return bool(_PROJECT_RE.match((url or "").strip()))


def clean_project_url(url: str) -> str:
    """`https://flow.google.com/u/3/project/<id>` without query string or fragment."""
    m = _PROJECT_RE.match((url or "").strip())
    return m.group(0) if m else ""


def project_title(campaign: dict) -> str:
    return (TITLE_PREFIX + (campaign.get("title") or campaign.get("slug") or f"Chiến dịch {campaign.get('id')}")).strip()[:70]


# --- storage ---
def get(conn, campaign_id: int, account_id: int) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM campaign_flow_projects WHERE campaign_id = ? AND account_id = ?", (int(campaign_id), int(account_id))
    ).fetchone()
    return dict(row) if row else None


def list_for_campaign(conn, campaign_id: int) -> List[dict]:
    rows = conn.execute(
        """SELECT f.*, a.label AS account_label FROM campaign_flow_projects f
           LEFT JOIN flow_accounts a ON a.id = f.account_id WHERE f.campaign_id = ? ORDER BY f.account_id""",
        (int(campaign_id),),
    ).fetchall()
    return [dict(r) for r in rows]


def save(conn, campaign_id: int, account_id: int, url: str, title: str = "") -> dict:
    clean = clean_project_url(url)
    if not clean:
        raise ValueError(f"Không phải đường dẫn dự án Google Flow: {url!r} (dạng https://flow.google.com/u/<n>/project/<id>)")
    now = time.time()
    conn.execute(
        """INSERT INTO campaign_flow_projects (campaign_id, account_id, project_url, project_title, created_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(campaign_id, account_id) DO UPDATE SET project_url = excluded.project_url, project_title = excluded.project_title""",
        (int(campaign_id), int(account_id), clean, title, now),
    )
    conn.commit()
    return get(conn, campaign_id, account_id) or {}


def forget(conn, campaign_id: int, account_id: Optional[int] = None) -> int:
    if account_id:
        cur = conn.execute("DELETE FROM campaign_flow_projects WHERE campaign_id = ? AND account_id = ?", (int(campaign_id), int(account_id)))
    else:
        cur = conn.execute("DELETE FROM campaign_flow_projects WHERE campaign_id = ?", (int(campaign_id),))
    conn.commit()
    return cur.rowcount


# --- browser ---
def _logged_out(page) -> bool:
    return "/about" in page.url or "accounts.google.com" in page.url


def create_flow_project(page, title: str, log: Callable[[str], None]) -> str:
    """On the Flow project list: click "Dự án mới", wait for the new project's URL, then try to name it after the
    campaign (naming is cosmetic: failing to rename never blocks rendering)."""
    btn = page.locator("button:has-text('Dự án mới'), button:has-text('New project'), button:has-text('Tạo dự án')").first
    if btn.count() == 0:
        raise FlowProjectError("Không thấy nút «Dự án mới» trên trang danh sách dự án Google Flow (giao diện Flow có thể đã đổi).", "create")
    btn.click(force=True)
    deadline = time.time() + 40
    while time.time() < deadline:
        page.wait_for_timeout(1000)
        if is_project_url(page.url):
            break
    else:
        raise FlowProjectError("Đã bấm «Dự án mới» nhưng Google Flow không mở dự án mới sau 40 giây.", "create")
    page.wait_for_timeout(3000)
    try:
        edit = page.locator("button[aria-label*='tiêu đề'], button[aria-label*='title' i]").first
        if edit.count() > 0:
            edit.click(timeout=3000)
            page.wait_for_timeout(500)
        box = page.locator("input[aria-label*='tiêu đề'], input[aria-label*='title' i], input[type='text']").first
        if box.count() > 0 and box.is_visible():
            box.click(timeout=3000)
            page.keyboard.press("ControlOrMeta+A")
            page.keyboard.type(title, delay=15)
            page.keyboard.press("Enter")
            page.wait_for_timeout(1200)
        else:
            log("   (không tìm thấy ô đổi tên dự án Flow; giữ tên mặc định, không ảnh hưởng việc tạo video)")
    except Exception:
        log("   (không đổi được tên dự án Flow; giữ tên mặc định, không ảnh hưởng việc tạo video)")
    return clean_project_url(page.url)


def open_campaign_project(page, acc: dict, campaign_id: int, log: Callable[[str], None]) -> str:
    """Open the campaign's own Flow project on this account, creating (and remembering) it on first use.

    Never falls back to the account's shared project: a failure raises `FlowProjectError` and the render stops."""
    conn = core_db.get_db()
    try:
        camp = conn.execute("SELECT id, title, slug FROM campaigns WHERE id = ?", (int(campaign_id),)).fetchone()
        if not camp:
            raise FlowProjectError(f"Không tìm thấy chiến dịch #{campaign_id} để chọn dự án Google Flow.", "open")
        camp = dict(camp)
        saved = get(conn, camp["id"], int(acc["id"]))
        if saved:
            page.goto(saved["project_url"], wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6500)
            if _logged_out(page):
                raise FlowProjectError("Phiên Google Flow đã hết hạn hoặc chưa đăng nhập.", "login")
            if is_project_url(page.url) and clean_project_url(page.url).split("/project/")[-1] == saved["project_url"].split("/project/")[-1]:
                log(f"📁 Dự án Flow riêng của chiến dịch `{camp['slug'] or camp['id']}`: {saved['project_title'] or saved['project_url']}")
                return saved["project_url"]
            log("⚠️ Dự án Flow đã lưu của chiến dịch không còn mở được (có thể đã bị xoá); sẽ tạo dự án mới.")
            forget(conn, camp["id"], int(acc["id"]))
        title = project_title(camp)
        page.goto(dashboard_url(acc), wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6500)
        if _logged_out(page):
            raise FlowProjectError("Phiên Google Flow đã hết hạn hoặc chưa đăng nhập.", "login")
        log(f"🆕 Chiến dịch `{camp['slug'] or camp['id']}` chưa có dự án Flow trên tài khoản này: đang tạo dự án «{title}»...")
        url = create_flow_project(page, title, log)
        save(conn, camp["id"], int(acc["id"]), url, title)
        log(f"✅ Đã tạo và ghi nhớ dự án Flow riêng của chiến dịch: {url}")
        return url
    finally:
        conn.close()
