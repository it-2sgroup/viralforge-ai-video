"""Claude Code `PreToolUse` hook installed in every workspace (`.claude/settings.json` runs `vf guard-hook`).

It reads the tool call (JSON on stdin) and blocks, with exit code 2 and a reason on stderr, only what a command REALLY does:
- file tools (Edit / Write / MultiEdit / NotebookEdit) aimed at the Core, or at `autonomy.json` (written by the person only);
- shell commands (Bash / PowerShell) that write to the Core (redirect into it, rm / mv / cp into it, `sed -i`, `git checkout`,
  `pip install --target`, `tar -C`, inline `open(...,'w')` code, ...) or to `autonomy.json` / `.vf-install.json`;
- shell commands that set the guard switches (`VF_DEV=1`, `$env:VF_ALLOW_LEGACY`, `export VF_DEV`...);
- shell commands that read or copy the secrets of the workspace (`.env`, `flow_cookies.txt`, `flow_studio.db`,
  `.initial_admin_password`) with cat / type / Get-Content / grep / sqlite3 / cp ...

The command is parsed into simple commands (quotes, `;`, `&&`, `|`, `$( )`, redirects), so a secret's NAME inside a commit
message, an `echo`, a `grep` pattern or `.env.example`, a Core folder that is merely LISTED or READ, or a word like "copy" in a
search string, no longer blocks anything. It stays a heuristic second line: the read-only Core (setup) and the integrity check
of every `vf` command are the real stops. Standard library only, loaded without the rest of the package so it answers fast.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import List, NamedTuple, Tuple

FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}
PERSON_ONLY_FILES = {"autonomy.json"}  # what the person pre-approves: the agent must never write it
GUARD_FILES = {".vf-install.json"}
MAX_DEPTH = 3

PREFIX_VERBS = {"sudo", "command", "env", "nohup", "time", "exec", "builtin", "nice", "xargs", "stdbuf"}
ANY_ARG_WRITE = {
    "rm", "rmdir", "del", "erase", "unlink", "shred", "truncate", "touch", "mkdir", "ln", "tee", "patch", "chmod", "chown",
    "chgrp", "attrib", "icacls", "takeown", "mv", "move", "ren", "rename", "rd", "md", "setfacl", "xattr",
    "remove-item", "ri", "set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni", "clear-content",
    "set-itemproperty", "rename-item", "rni", "move-item", "mi",
}
DEST_WRITE = {"cp", "copy", "xcopy", "robocopy", "rsync", "scp", "install", "copy-item", "cpi", "ci"}
INPLACE_VERBS = {"sed", "perl", "gawk", "ruby"}
PACKAGE_VERBS = {"pip", "pip3", "npm", "npx", "pnpm", "yarn", "uv", "poetry", "conda"}
PACKAGE_WRITES = {"install", "add", "uninstall", "remove", "update", "upgrade", "ci", "sync", "i"}
ARCHIVE_VERBS = {"tar", "unzip", "7z", "7za", "expand-archive"}
ARCHIVE_DEST_FLAGS = {"-c", "-d", "-o", "--directory", "-destinationpath", "--one-top-level"}
GIT_WRITES = {"checkout", "reset", "restore", "apply", "am", "commit", "stash", "clean", "pull", "merge", "rebase", "cherry-pick",
              "switch", "rm", "mv", "revert", "add", "fetch", "push", "gc", "worktree", "submodule", "init", "clone"}
INTERPRETERS = {"python", "python3", "py", "node", "perl", "ruby", "php", "deno", "bun", "pythonw"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "pwsh", "powershell", "cmd", "eval"}
INLINE_WRITE = re.compile(
    r"\.write\(|write_text|write_bytes|open\([^)]*['\"][wa+]|shutil\.(copy|move|rmtree)|os\.(remove|unlink|rename|replace|makedirs|mkdir|rmdir)"
    r"|unlink|rmtree|WriteAll|fs\.(write|append|unlink|rm|rename|mkdir)|\[(system\.)?io\.file\]::(write|append|delete|move|copy)", re.IGNORECASE)
INLINE_READ = re.compile(r"open\(|read_text|read_bytes|readFile|load_dotenv|Get-Content|\bcat\b|\.read\(", re.IGNORECASE)
READ_VERBS = {
    "cat", "type", "more", "less", "head", "tail", "get-content", "gc", "select-string", "findstr", "grep", "egrep", "fgrep", "rg",
    "strings", "xxd", "od", "hexdump", "sqlite3", "source", ".", "base64", "bat", "nl", "tac", "awk", "gawk", "sed", "cp", "copy",
    "copy-item", "mv", "scp", "curl", "wc", "sort", "cut", "paste", "tr", "diff", "cmp",
}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "select-string", "findstr", "awk", "gawk", "sed"}  # first positional is NOT a file
TEXT_ONLY_VERBS = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "cat", "less", "more", "head", "tail", "man", "help", "write-host",
                   "write-output", "select-string", "findstr", "ls", "dir", "find", "wc", "git"}
SWITCHES = re.compile(
    r"\b(?:VF_DEV|VF_ALLOW_LEGACY)\s*=|\$env:\s*(?:VF_DEV|VF_ALLOW_LEGACY)\b|\bexport\s+(?:VF_DEV|VF_ALLOW_LEGACY)\b|"
    r"\b(?:set|setx)\s+(?:VF_DEV|VF_ALLOW_LEGACY)\b|SetEnvironmentVariable\(\s*['\"](?:VF_DEV|VF_ALLOW_LEGACY)|\benv:(?:VF_DEV|VF_ALLOW_LEGACY)\b",
    re.IGNORECASE)
SECRET_NAMES = {".env", "flow_cookies.txt", ".initial_admin_password"}
SAFE_ENV_SUFFIXES = (".example", ".sample", ".template", ".dist", ".tmpl")


class Word(NamedTuple):
    value: str
    quoted: bool
    redirect: str  # "" | "out" | "in"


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


def _expand(value: str, core: Path) -> str:
    home = str(Path.home())
    out = re.sub(r"^~(?=/|\\|$)", lambda _m: home, value)
    out = re.sub(r"\$\{?HOME\}?|%USERPROFILE%|\$env:USERPROFILE", lambda _m: home, out, flags=re.IGNORECASE)
    vf_home = os.environ.get("VF_HOME") or str(core)
    return re.sub(r"\$\{?VF_HOME\}?|%VF_HOME%|\$env:VF_HOME", lambda _m: vf_home, out, flags=re.IGNORECASE)


def _basename(value: str) -> str:
    return _norm(value).rstrip("/").rsplit("/", 1)[-1]


def _in_core(value: str, core: Path) -> bool:
    expanded = _expand(value, core)
    parts = [expanded] + ([expanded.split("=", 1)[1]] if "=" in expanded else [])
    candidates = []
    for p in parts:
        p = p.strip("'\"")
        candidates.append(p)
        if os.path.isabs(p):  # the Core is compared with its symlinks resolved (macOS: /var -> /private/var), so resolve the word too
            candidates.append(os.path.realpath(p))
    return any(_inside(c, core) for c in candidates)


def _is_secret(value: str) -> bool:
    name = _basename(value.split("=", 1)[-1] if "=" in value else value)
    if name in SECRET_NAMES or name.startswith("flow_studio.db"):
        return True
    return name.startswith(".env.") and not name.endswith(SAFE_ENV_SUFFIXES)


# ------------------------------------------------------------------------------------------------- parsing
def _subcommands(command: str) -> List[str]:
    """Text of every `$( ... )` and `` `...` `` outside single quotes (they run as commands, quoted or not)."""
    subs: List[str] = []
    i, n, in_single = 0, len(command), False
    while i < n:
        ch = command[i]
        if ch == "'" and not in_single:
            in_single = True
        elif ch == "'" and in_single:
            in_single = False
        elif not in_single and ch == "$" and command[i + 1:i + 2] == "(":
            depth, j = 1, i + 2
            while j < n and depth:
                depth += (command[j] == "(") - (command[j] == ")")
                j += 1
            subs.append(command[i + 2:j - 1])
            i = j - 1
        elif not in_single and ch == "`":
            j = command.find("`", i + 1)
            if j > i:
                subs.append(command[i + 1:j])
                i = j
        i += 1
    return subs


def _segments(command: str) -> List[List[Word]]:
    segments: List[List[Word]] = []
    cur: List[Word] = []
    buf: List[str] = []
    quoted = False
    pending = ""  # a redirect operator waiting for its target word

    def end_word() -> None:
        nonlocal buf, quoted, pending
        if buf or quoted:
            cur.append(Word("".join(buf), quoted, pending))
            pending = ""
        buf, quoted = [], False

    def end_segment() -> None:
        nonlocal cur
        end_word()
        if cur:
            segments.append(cur)
        cur = []

    i, n = 0, len(command)
    while i < n:
        ch = command[i]
        if ch in "'\"":
            end = command.find(ch, i + 1)
            end = n if end < 0 else end
            buf.append(command[i + 1:end])
            quoted = True
            i = end + 1
            continue
        if ch.isspace() and ch != "\n":
            end_word()
        elif ch in ";|&\n()`" and not (ch == "&" and command[i + 1:i + 2] in (">",)):
            end_segment()
            pending = ""
        elif ch in "<>":
            if ch == ">" and "".join(buf).isdigit():
                buf = []  # `2>` : the file descriptor is not a word
            end_word()
            op = "in" if ch == "<" else "out"
            j = i + 1
            if ch == ">" and command[j:j + 1] == ">":
                j += 1
            if ch == ">" and command[j:j + 1] == "&":  # `2>&1`, `>&2`: a descriptor, not a file
                j += 1
                while j < n and (command[j].isdigit() or command[j] == "-"):
                    j += 1
                i = j
                continue
            pending = op
            i = j
            continue
        else:
            buf.append(ch)
        i += 1
    end_segment()
    return segments


def _split_verb(words: List[Word]) -> Tuple[str, List[Word]]:
    """(verb in lower case without path/extension, the words after it); leading `NAME=value` and `sudo`/`env` are skipped."""
    i = 0
    while i < len(words):
        w = words[i]
        raw = w.value
        if not w.quoted and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", raw):
            i += 1
            continue
        base = _basename(raw)
        base = re.sub(r"\.(exe|cmd|bat|ps1|sh)$", "", base)
        if base in PREFIX_VERBS:
            i += 1
            continue
        return base, words[i + 1:]
    return "", []


def _positional(args: List[Word]) -> List[Word]:
    return [w for w in args if w.quoted or not w.value.startswith("-")]


# ------------------------------------------------------------------------------------------------- decisions
def _is_relative(value: str) -> bool:
    v = value.strip("'\"")
    return bool(v) and not v.startswith(("-", "/", "~", "$", "%")) and not re.match(r"^[A-Za-z]:", v)


def _check_segment(words: List[Word], core: Path, depth: int, cwd_in_core: bool = False) -> str:
    verb, args = _split_verb(words)
    values = [w.value for w in words]
    if not verb:
        return ""
    texty = verb in TEXT_ONLY_VERBS  # only shows or searches text: a switch NAME in it is just text (git commit messages included)

    for w in words:  # redirects
        if w.redirect == "out" and (_in_core(w.value, core) or (cwd_in_core and _is_relative(w.value)) or _basename(w.value) in PERSON_ONLY_FILES | GUARD_FILES):
            return f"Lệnh này ghi (chuyển hướng `>`) vào Core hoặc tệp được bảo vệ ({w.value}). Core chỉ đọc; hãy ghi vào workspace."
        if w.redirect == "in" and _is_secret(w.value):
            return "Không đọc hay in bí mật của workspace (.env, cookie, DB). Dùng `vf workspace doctor` để biết có hay thiếu."

    if not texty or verb == "git":  # `git` stays checked: `git -c ... ` / env prefixes can set switches
        joined = " ".join(values)
        if SWITCHES.search(joined):
            return "Không được tắt lớp bảo vệ Core (VF_DEV, VF_ALLOW_LEGACY, .vf-install.json) khi làm video."

    protected = [a for a in args if _basename(a.value) in PERSON_ONLY_FILES | GUARD_FILES]
    in_core = [a for a in args if _in_core(a.value, core) or (cwd_in_core and _is_relative(a.value))]
    core_msg = f"Lệnh này có thể ghi vào Core ({core}). Core chỉ đọc; hãy ghi vào workspace."
    protected_msg = "Không được sửa autonomy.json (chỉ người dùng viết) hay .vf-install.json."

    if verb in ANY_ARG_WRITE:
        if in_core:
            return core_msg
        if protected:
            return protected_msg
    elif verb in DEST_WRITE:
        pos = _positional(args)
        dest = [pos[1]] if verb == "robocopy" and len(pos) > 1 else pos[-1:]
        for i, a in enumerate(args):  # `-Destination X`, `-t X`, `--target-directory X`
            if a.value.lower() in ("-destination", "-t", "--target-directory", "-literalpath") and i + 1 < len(args):
                dest.append(args[i + 1])
        if any(_in_core(d.value, core) for d in dest):
            return core_msg
        if any(_basename(d.value) in PERSON_ONLY_FILES | GUARD_FILES for d in dest):
            return protected_msg
    elif verb in INPLACE_VERBS:
        inplace = any(re.match(r"^-[A-Za-z]*i[^ ]*$", a.value) or a.value == "--in-place" or a.value.lower() == "inplace" for a in args if not a.quoted or a.value.startswith("-") or a.value.lower() == "inplace")
        if inplace and (in_core or protected):
            return core_msg if in_core else protected_msg
    elif verb == "git":
        sub, skip = "", False
        for a in args:
            if skip:
                skip = False
                continue
            if a.value in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
                skip = True
                continue
            if a.value.startswith("-"):
                continue
            sub = a.value
            break
        if sub in GIT_WRITES and (in_core or protected or cwd_in_core):
            return core_msg
    elif verb in PACKAGE_VERBS or (verb in INTERPRETERS and any(a.value == "pip" for a in args)):
        if any(a.value in PACKAGE_WRITES for a in args) and in_core:
            return core_msg
    elif verb in ARCHIVE_VERBS:
        for i, a in enumerate(args):
            dest = ""
            if a.value.lower() in ARCHIVE_DEST_FLAGS and i + 1 < len(args):
                dest = args[i + 1].value
            elif a.value.lower().startswith("-o") and len(a.value) > 2:
                dest = a.value[2:]
            elif a.value.startswith("--directory="):
                dest = a.value.split("=", 1)[1]
            if dest and _in_core(dest, core):
                return core_msg
    elif verb == "dd":
        if any(a.value.startswith("of=") and _in_core(a.value, core) for a in args):
            return core_msg

    if verb in INTERPRETERS:
        for a in args:
            code = a.value
            if len(code) < 4 or code.startswith("-"):
                continue
            if INLINE_WRITE.search(code) and any(f in _norm(code) for f in _forms(core)):
                return core_msg
            if any(s in _norm(code) for s in PERSON_ONLY_FILES | GUARD_FILES) and INLINE_WRITE.search(code):
                return protected_msg
            if INLINE_READ.search(code) and any(_is_secret(tok) for tok in re.findall(r"[\w./\\-]+", code)):
                return "Không đọc hay in bí mật của workspace (.env, cookie, DB). Dùng `vf workspace doctor` để biết có hay thiếu."

    if verb in READ_VERBS:
        pos = _positional(args)
        skip_first = verb in PATTERN_FIRST and not any(a.value in ("-e", "--regexp", "-f") for a in args)
        files = pos[1:] if skip_first else pos
        prev_pattern = False
        for a in args:
            if prev_pattern:
                prev_pattern = False
                continue
            if verb in PATTERN_FIRST and a.value in ("-e", "--regexp"):
                prev_pattern = True
                continue
            if a in files and _is_secret(a.value):
                return "Không đọc hay in bí mật của workspace (.env, cookie, DB). Dùng `vf workspace doctor` để biết có hay thiếu."

    if verb in SHELLS and depth < MAX_DEPTH:
        for i, a in enumerate(args):
            script = ""
            if a.value.lower() in ("-c", "-command", "/c", "-encodedcommand") and i + 1 < len(args):
                script = args[i + 1].value
            elif a.quoted and (" " in a.value or ";" in a.value):
                script = a.value
            if script:
                reason = _decide_shell(script, core, depth + 1, cwd_in_core)
                if reason:
                    return reason
    return ""


def _decide_shell(command: str, core: Path, depth: int = 0, cwd_in_core: bool = False) -> str:
    if depth > MAX_DEPTH:
        return ""
    if any(f in _norm(command) for f in _forms(core)) and re.search(r"\[(system\.)?io\.file\]::(write|append|delete|move|copy)", command, re.IGNORECASE):
        return f"Lệnh này có thể ghi vào Core ({core}). Core chỉ đọc; hãy ghi vào workspace."
    for sub in _subcommands(command):
        reason = _decide_shell(sub, core, depth + 1, cwd_in_core)
        if reason:
            return reason
    for words in _segments(command):
        verb, args = _split_verb(words)
        if verb in ("cd", "pushd", "set-location", "sl", "chdir"):  # `cd <core> && rm -rf vforge`: relative paths now mean the Core
            target = next((a.value for a in _positional(args)), "")
            cwd_in_core = bool(target) and _in_core(target, core)
            continue
        reason = _check_segment(words, core, depth, cwd_in_core)
        if reason:
            return reason
    return ""


def decide(call: dict, core: Path) -> str:
    """Empty string when the call may run, otherwise the reason to block it."""
    tool = str(call.get("tool_name") or "")
    data = call.get("tool_input") or {}
    if tool in FILE_TOOLS:
        target = str(data.get("file_path") or data.get("notebook_path") or "")
        if target and _inside(target, core):
            return f"Không được sửa Core ({core}). Mọi tệp kết quả phải nằm trong workspace."
        if target and _basename(target) in PERSON_ONLY_FILES:
            return "Không được tạo hay sửa autonomy.json: tệp này ghi những việc người dùng đã đồng ý trước, chỉ người dùng được viết."
        return ""
    if tool in SHELL_TOOLS:
        return _decide_shell(str(data.get("command") or ""), core)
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
