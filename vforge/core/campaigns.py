"""Campaign helpers shared by the Web Studio and the `vf` CLI (plain sqlite connections, no web / CLI imports).

A campaign groups the final videos made for one product or ad push. A video is a `projects` row (see
`vforge/studio/campaigns.py` for the read-side aggregation). Campaigns have a human `slug` so the CLI can name them
(`vf campaign show cafe-12-12`); the numeric id works everywhere a slug does.
"""
from __future__ import annotations

import re
import time
import unicodedata
from typing import Optional


def slugify(text: str) -> str:
    """`Đợt khuyến mãi — 12.12` -> `dot-khuyen-mai-12-12` (ASCII, [a-z0-9_-], max 60 chars)."""
    s = unicodedata.normalize("NFKD", (text or "").replace("đ", "d").replace("Đ", "D"))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9_-]+", "-", s.lower()).strip("-_")[:60].strip("-_")


def unique_slug(conn, base: str, exclude_id: Optional[int] = None) -> str:
    root = slugify(base) or "campaign"
    slug, n = root, 2
    while conn.execute("SELECT 1 FROM campaigns WHERE slug = ? AND id != ?", (slug, int(exclude_id or 0))).fetchone():
        slug = f"{root}-{n}"
        n += 1
    return slug


def backfill_slugs(conn) -> int:
    """Give every campaign without a slug one (rows made by the DB trigger or by older versions). Returns how many."""
    rows = conn.execute("SELECT id, title FROM campaigns WHERE slug = '' ORDER BY id").fetchall()
    for r in rows:
        conn.execute("UPDATE campaigns SET slug = ? WHERE id = ?", (unique_slug(conn, r["title"], r["id"]), r["id"]))
    if rows:
        conn.commit()
    return len(rows)


def resolve(conn, ref) -> Optional[dict]:
    """A campaign row (as dict) by numeric id or slug, or None."""
    text = str(ref or "").strip()
    if not text:
        return None
    backfill_slugs(conn)
    row = None
    if text.isdigit():
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (int(text),)).fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM campaigns WHERE slug = ?", (slugify(text),)).fetchone()
    return dict(row) if row else None


def create(conn, user_id: int, title: str, topic: str = "", notes: str = "", slug: str = "") -> int:
    now = time.time()
    cur = conn.execute(
        "INSERT INTO campaigns (user_id, title, topic_or_product, notes, slug, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, title, topic, notes, unique_slug(conn, slug or title), now, now),
    )
    return int(cur.lastrowid)


def link_project(conn, project_id: int, campaign_id: int) -> None:
    """Move a video to `campaign_id`. If that empties the campaign it came from AND nobody chose that campaign
    (`auto = 1`: made automatically for the video), it is deleted so moves never leave empty husks behind. A campaign a
    person created or edited (`auto = 0`) is always kept, even when empty."""
    row = conn.execute("SELECT campaign_id, title FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        return
    old_id = row["campaign_id"]
    now = time.time()
    conn.execute("UPDATE projects SET campaign_id = ?, updated_at = ? WHERE id = ?", (campaign_id, now, project_id))
    conn.execute("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, campaign_id))
    if old_id and old_id != campaign_id:
        old = conn.execute("SELECT auto FROM campaigns WHERE id = ?", (old_id,)).fetchone()
        left = conn.execute("SELECT COUNT(*) AS n FROM projects WHERE campaign_id = ?", (old_id,)).fetchone()["n"]
        if old and left == 0 and old["auto"]:
            conn.execute("DELETE FROM campaigns WHERE id = ?", (old_id,))
