"""Claude Code `PreToolUse` hook installed in every workspace (`.claude/settings.json` runs `vf guard-hook`).

It reads the tool call (JSON on stdin) and blocks, with exit code 2 and a reason on stderr:
- file tools (Edit / Write / MultiEdit / NotebookEdit) whose target lies inside the Core;
- shell commands (Bash / PowerShell) that name the Core folder together with a writing verb (redirect, delete, move,
  copy, sed -i, git checkout/reset/commit..., attrib/icacls/chmod, pip install...);
- shell commands that switch off the guards (VF_DEV, VF_ALLOW_LEGACY) or print the secrets of the workspace.

It is a heuristic second line: the read-only Core (setup) and the integrity check of every `vf` command are the real
stops. Standard library only, and loaded without the rest of the package so that it answers fast.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}
WRITE_PATTERNS = [
    r"(?<![0-9&=-])>{1,2}(?!&)\s*(?!/dev/null|\$null\b|nul\b)", r"\brm\b", r"\brmdir\b", r"\bdel\b", r"\berase\b", r"\bmv\b", r"\bmove\b", r"\bcp\b", r"\bcopy\b", r"\bxcopy\b",
    r"\brobocopy\b", r"\bren(ame)?\b", r"\btee\b", r"\btruncate\b", r"\btouch\b", r"\bmkdir\b", r"\bln\b",
    r"\bsed\s+(-[a-z]*i|--in-place)", r"\bperl\s+-[a-z]*i", r"\bpatch\b",
    r"\bgit\b.*\b(checkout|reset|restore|apply|am|commit|stash|clean|pull|merge|rebase|cherry-pick|switch|rm|mv)\b",
    r"\battrib\b", r"\bicacls\b", r"\bchmod\b", r"\bchown\b", r"\btakeown\b",
    r"\bpip\b.*\binstall\b", r"\bnpm\b", r"\bunzip\b", r"\btar\b",
    r"Set-Content", r"Add-Content", r"Out-File", r"New-Item", r"Remove-Item", r"Move-Item", r"Copy-Item",
    r"Rename-Item", r"Set-ItemProperty", r"Clear-Content", r"WriteAll", r"\.write\(", r"open\([^)]*['\"][wa]",
]
GUARD_SWITCHES = [r"\bVF_DEV\b", r"\bVF_ALLOW_LEGACY\b", r"\.vf-install\.json"]
SECRET_READS = [
    r"\b(cat|type|more|less|head|tail|Get-Content|gc|Select-String|findstr|grep|rg|strings|xxd|od)\b[^|;&]*(\.env\b|flow_cookies|flow_studio\.db|\.initial_admin_password)",
]


def _norm(text: str) -> str:
    """Lower case, forward slashes, and Windows drive letters written both ways (`d:/x` and `/d/x`)."""
    return text.replace("\\", "/").lower()


def _forms(core: Path) -> list:
    text = _norm(str(core.resolve())).rstrip("/")
    forms = {text}
    if len(text) > 1 and text[1] == ":":
        forms.add("/" + text[0] + text[2:])  # Git Bash
        forms.add("/mnt/" + text[0] + text[2:])  # WSL
    return sorted(forms)


def _inside(path_text: str, core: Path) -> bool:
    p = _norm(path_text).rstrip("/")
    return any(p == f or p.startswith(f + "/") for f in _forms(core))


def decide(call: dict, core: Path) -> str:
    """Empty string when the call may run, otherwise the reason to block it."""
    tool = str(call.get("tool_name") or "")
    data = call.get("tool_input") or {}
    if tool in FILE_TOOLS:
        target = str(data.get("file_path") or data.get("notebook_path") or "")
        if target and _inside(target, core):
            return f"Không được sửa Core ({core}). Mọi tệp kết quả phải nằm trong workspace."
        return ""
    if tool in SHELL_TOOLS:
        command = str(data.get("command") or "")
        low = _norm(command)
        for pattern in GUARD_SWITCHES:
            if re.search(pattern, command, re.IGNORECASE):
                return "Không được tắt lớp bảo vệ Core (VF_DEV, VF_ALLOW_LEGACY, .vf-install.json) khi làm video."
        for pattern in SECRET_READS:
            if re.search(pattern, command, re.IGNORECASE):
                return "Không đọc hay in bí mật của workspace (.env, cookie, DB). Dùng `vf workspace doctor` để biết có hay thiếu."
        if any(form in low for form in _forms(core)):
            for pattern in WRITE_PATTERNS:
                if re.search(pattern, command, re.IGNORECASE):
                    return f"Lệnh này có thể ghi vào Core ({core}). Core chỉ đọc; hãy ghi vào workspace."
    return ""


def main(core: Path) -> int:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace").lstrip("﻿")
        call = json.loads(raw or "{}")
    except (ValueError, OSError):
        return 0  # not a tool call: never block on our own parsing problem
    reason = decide(call, core)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0
