"""Visible text and aria-labels of the Google Flow page, in every interface language we know of.

Google Flow shows its interface in the language of the Google account, so a selector that only knows the Vietnamese
wording breaks on a machine or an account that uses English. Every label the automation looks for lives here, as a
tuple per concept:

- the Vietnamese wording comes FIRST and is exactly the text the code has always used (it was checked on the real
  Flow page), so with a Vietnamese interface the automation behaves exactly as before;
- the English wordings after it are our best knowledge of the Google Flow / Google Labs interface.
  THEY HAVE NOT BEEN VERIFIED ON THE REAL FLOW PAGE YET. When one turns out to be wrong, fix it here only.

Helpers build the selector each call site needs. `first_present` keeps the old Vietnamese locator untouched and only
tries the next wording when the previous one matches nothing on the page, so the order of attempts, the timeouts and
the fallbacks of every call site stay the same.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, Iterable, Pattern, Tuple, TypeVar

L = TypeVar("L")

LABELS: Dict[str, Tuple[str, ...]] = {
    # --- composer (prompt box) ---
    # aria-label of the "+" button that opens the ingredient / upload picker next to the prompt box
    "add_ingredient_button": ("Thêm thành phần vào ô nhập câu lệnh", "Add ingredients to prompt", "Add ingredient to prompt"),
    # tab of the picker (and of the project page) that lists the files uploaded to the project; exact text
    "uploads_tab": ("Tệp tải lên", "Uploads"),
    # tab with the generated images; exact text in the picker / project page, substring on the settings toggle
    "images_tab": ("Hình ảnh", "Images", "Image"),
    # tab / toggle with the generated videos (same word in both languages)
    "videos_tab": ("Video", "Videos"),
    # button of the picker that inserts the selected item into the prompt; substring, case-insensitive
    "add_to_prompt": ("Thêm vào câu lệnh", "Add to prompt"),
    # button of the picker that opens the file chooser ("Tải nội dung lên..."); substring, case-insensitive.
    # English wordings are multi-word on purpose: a bare "Upload" would also match the "Uploads" tab.
    "upload_content": ("Tải nội dung", "Upload media", "Upload image", "Upload file"),
    # aria-label of the submit button of the composer
    "create_button": ("Bắt đầu tạo", "Create", "Generate"),
    # aria-label fragment of the button that removes an attachment chip from the composer
    "remove_attachment": ("Xoá", "Xóa", "Remove"),
    # --- settings popover ---
    # aria-label of the model menu button
    "model_menu": ("Chọn nhóm mô hình", "Choose model family", "Select model family", "Select model", "Choose model"),
    # video mode toggles: first/last frame vs ingredients (reference images)
    "frames_mode": ("Khung hình", "Frames"),
    "ingredients_mode": ("Thành phần", "Ingredients"),
    # start / end frame slot buttons in `Khung hình` (Frames) composer mode
    "start_frame_slot": ("Bắt đầu", "Start", "First frame"),
    "end_frame_slot": ("Kết thúc", "End", "Last frame"),
    # button in the frame/upload picker modal that confirms selection
    "apply_frame": ("Thêm vào câu lệnh", "Thêm", "Chọn", "Áp dụng", "Đặt", "Add to prompt", "Add", "Select", "Apply"),
    # duration unit suffix on duration toggles ("4 giây", "6 giây" / "4s", "6s")
    "seconds_unit": ("giây", "sec", "seconds", "s"),
    # --- project list ---
    # button of the project list that creates a project (`:has-text`, every wording at once as before)
    "new_project": ("Dự án mới", "New project", "Tạo dự án"),
    # --- media gallery / cleanup ---
    # aria-label of the "⋮" menu of a media card. On the PROJECT LIST the same label opens the menu of a whole project.
    "more_options": ("Tuỳ chọn khác", "More options", "Tùy chọn khác"),
    "all_media_tab": ("Tất cả nội dung nghe nhìn", "All media"),
    "trash_tab": ("Thùng rác", "Trash"),
    # button of the trash view that empties it; `:has-text`, case-insensitive substring
    "empty_trash": ("Dọn sạch", "Xoá tất cả", "Xóa tất cả", "Empty"),
    # lower-case substrings of a card menu item that deletes the card
    "delete_menu_item": ("chuyển vào thùng rác", "xoá vĩnh viễn", "xóa vĩnh viễn", "xoá", "xóa", "delete", "move to trash"),
    # lower-case substrings that disqualify a menu item even when it contains a delete word ("Xem trong thùng rác")
    "delete_menu_item_exclude": ("xem trong", "view in"),
    # lower-case substrings of the button that confirms a delete dialog
    "confirm_delete": ("xoá", "xóa", "delete", "xác nhận", "confirm", "đồng ý"),
    # lower-case substrings of the button that confirms emptying the trash
    "confirm_empty_trash": ("xoá", "xóa", "delete", "xác nhận", "dọn", "empty"),
}

UNVERIFIED_NOTE = "Nhãn tiếng Anh chưa được kiểm chứng trên Google Flow thật."


def labels(key: str) -> Tuple[str, ...]:
    """Every wording of one concept, the Vietnamese one first."""
    return LABELS[key]


def quote(text: str) -> str:
    """A double-quoted CSS / Playwright string: `Bắt đầu tạo` -> `"Bắt đầu tạo"`."""
    return json.dumps(text, ensure_ascii=False)


def text_regex(key: str, exact: bool = False, ignore_case: bool = True) -> Pattern[str]:
    """A regex matching any wording, for `has_text=`, `get_by_text(...)` or `get_by_role(..., name=...)`.

    `exact=True` anchors the whole (trimmed) text, like `get_by_text(exact=True)`."""
    body = "|".join(re.escape(label) for label in labels(key))
    pattern = rf"^\s*(?:{body})\s*$" if exact else f"(?:{body})"
    return re.compile(pattern, re.IGNORECASE if ignore_case else 0)


def css_attr(tag: str, attr: str, key: str, op: str = "=") -> str:
    """`button[aria-label="A"], button[aria-label="B"]`: any element whose attribute equals (`op="="`) or contains
    (`op="*="`) one of the wordings."""
    return ", ".join(f"{tag}[{attr}{op}{quote(label)}]" for label in labels(key))


def css_has_text(tag: str, key: str) -> str:
    """`button:has-text("A"), button:has-text("B")` (case-insensitive substring of the element text)."""
    return ", ".join(f"{tag}:has-text({quote(label)})" for label in labels(key))


def text_selector(label: str) -> str:
    """Playwright `text="..."` selector (whole trimmed text, case-sensitive)."""
    return f"text={quote(label)}"


def contains_any(text: str, key: str) -> bool:
    """True when `text` (compared in lower case) contains one of the wordings."""
    low = (text or "").lower()
    return any(label.lower() in low for label in labels(key))


def first_present(make_locator: Callable[[str], L], key_or_labels) -> L:
    """The locator of the first wording that matches something on the page.

    `make_locator(label)` builds the locator exactly as the call site always did. The Vietnamese wording is tried
    first; the next one is only tried when the previous one matches nothing (`count() == 0`, which never waits).
    When nothing matches, the Vietnamese locator is returned, so `count() == 0` / `.first` behave as before."""
    words: Iterable[str] = labels(key_or_labels) if isinstance(key_or_labels, str) else tuple(key_or_labels)
    first = None
    for label in words:
        loc = make_locator(label)
        if first is None:
            first = loc
        try:
            if loc.count() > 0:
                return loc
        except Exception:
            continue
    return first
