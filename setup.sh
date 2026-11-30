#!/usr/bin/env bash
# Install (or update) the ViralForge Core at a fixed, read-only location, and optionally create a workspace.
# macOS / Linux counterpart of setup.ps1; idempotent (run it again to update or repair).
#
#   ./setup.sh [--core-home DIR] [--source GIT_URL_OR_PATH] [--ref TAG|BRANCH|COMMIT] [--venv DIR]
#              [--workspace DIR] [--with-example] [--set-default] [--skip-deps]
#
# 1. checks python3 >= 3.10 and git (required), ffmpeg/ffprobe and Chrome/Edge/Chromium (warnings);
# 2. clones the Core into --core-home (default $VF_HOME, else ~/.viralforge/core) or updates it, at --ref;
# 3. creates a venv OUTSIDE the Core (default ~/.viralforge/venv) and installs requirements.txt;
# 4. seals the Core (.vf-install.json) and makes it read-only (chmod -R a-w);
# 5. with --workspace: creates it, or refreshes its launchers (`vf workspace upgrade`);
# 6. runs `vf verify` (or `vf check-clean` without a workspace).
# Nothing is downloaded except the git clone/fetch and the pip packages. No system setting is changed.
set -euo pipefail

CORE_HOME="${VF_HOME:-$HOME/.viralforge/core}"
SOURCE=""
REF=""
VENV="$HOME/.viralforge/venv"
WORKSPACE=""
WITH_EXAMPLE=0
SET_DEFAULT=0
SKIP_DEPS=0

while [ $# -gt 0 ]; do
  case "$1" in
    --core-home) CORE_HOME="$2"; shift 2 ;;
    --source) SOURCE="$2"; shift 2 ;;
    --ref) REF="$2"; shift 2 ;;
    --venv) VENV="$2"; shift 2 ;;
    --workspace) WORKSPACE="$2"; shift 2 ;;
    --with-example) WITH_EXAMPLE=1; shift ;;
    --set-default) SET_DEFAULT=1; shift ;;
    --skip-deps) SKIP_DEPS=1; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "Tham so khong hop le: $1" >&2; exit 1 ;;
  esac
done

step() { printf '==> %s\n' "$*"; }
warn() { printf '    [canh bao] %s\n' "$*"; }
fail() { printf '    [loi] %s\n' "$*" >&2; exit 1; }
abspath() { python3 -c 'import os,sys; print(os.path.abspath(os.path.expanduser(sys.argv[1])))' "$1"; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE_HOME="$(abspath "$CORE_HOME")"
VENV="$(abspath "$VENV")"

# 1. Prerequisites -------------------------------------------------------------------------------------------------
step "Kiem tra Python, git, ffmpeg, trinh duyet"
command -v python3 >/dev/null 2>&1 || fail "Chua co python3 (>= 3.10)."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || fail "Can Python 3.10+ (dang co $(python3 -V))."
command -v git >/dev/null 2>&1 || fail "Chua co git."
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  warn "Chua co ffmpeg/ffprobe (can cho buoc ghep video). macOS: brew install ffmpeg; Debian/Ubuntu: sudo apt install ffmpeg"
fi
if [ ! -d "/Applications/Google Chrome.app" ] && [ ! -d "/Applications/Microsoft Edge.app" ] \
   && ! command -v google-chrome >/dev/null 2>&1 && ! command -v google-chrome-stable >/dev/null 2>&1 \
   && ! command -v microsoft-edge >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1; then
  warn "Khong thay Chrome / Edge / Chromium (can cho Google Flow)."
fi

# 2. Core: clone or update ------------------------------------------------------------------------------------------
if [ -z "$SOURCE" ]; then
  if [ -d "$SCRIPT_DIR/.git" ] && [ "$SCRIPT_DIR" != "$CORE_HOME" ]; then
    SOURCE="$SCRIPT_DIR"
  elif [ -d "$CORE_HOME/.git" ]; then
    SOURCE="$(git -C "$CORE_HOME" remote get-url origin)"
  else
    fail "Khong biet lay Core tu dau: chay setup.sh tu ban clone cua repo, hoac truyen --source <url-git>."
  fi
fi
case "$CORE_HOME/" in "$SCRIPT_DIR"/*) [ "$SCRIPT_DIR" != "$CORE_HOME" ] && [ -f "$SCRIPT_DIR/vf.py" ] && fail "--core-home khong duoc nam trong repo phat trien." ;; esac

if [ -d "$CORE_HOME/.git" ]; then
  step "Cap nhat Core tai $CORE_HOME"
  chmod -R u+w "$CORE_HOME"
  git -C "$CORE_HOME" remote set-url origin "$SOURCE"
  git -C "$CORE_HOME" fetch --tags --force --prune origin
elif [ -e "$CORE_HOME" ] && [ -n "$(ls -A "$CORE_HOME" 2>/dev/null)" ]; then
  fail "$CORE_HOME da ton tai va khong phai Core. Chon --core-home khac."
else
  step "Cai Core vao $CORE_HOME"
  mkdir -p "$(dirname "$CORE_HOME")"
  git clone --no-hardlinks --quiet "$SOURCE" "$CORE_HOME"
fi
TARGET="origin/HEAD"
if [ -n "$REF" ]; then
  if git -C "$CORE_HOME" rev-parse --verify --quiet "origin/$REF" >/dev/null; then TARGET="origin/$REF"; else TARGET="$REF"; fi
fi
git -C "$CORE_HOME" checkout --quiet --force --detach "$TARGET"
git -C "$CORE_HOME" clean -q -f -d -x
COMMIT="$(git -C "$CORE_HOME" rev-parse --short HEAD)"
VERSION="$(tr -d '[:space:]' < "$CORE_HOME/VERSION")"
echo "    Core $VERSION ($COMMIT)"

# 3. Python environment outside the Core -----------------------------------------------------------------------------
VENV_PY="$VENV/bin/python"
if [ "$SKIP_DEPS" -eq 0 ]; then
  if [ ! -x "$VENV_PY" ]; then
    step "Tao moi truong Python tai $VENV"
    python3 -m venv "$VENV"
  fi
  step "Cai thu vien Python (requirements.txt)"
  "$VENV_PY" -m pip install --disable-pip-version-check -q -r "$CORE_HOME/requirements.txt"
elif [ ! -x "$VENV_PY" ]; then
  VENV_PY="$(command -v python3)"
  warn "--skip-deps: dung Python he thong $VENV_PY (chua cai thu vien)."
fi

# 4. Seal and lock ---------------------------------------------------------------------------------------------------
step "Niem phong Core va dat chi doc"
export PYTHONUTF8=1
unset VF_WORKSPACE || true
"$VENV_PY" -B "$CORE_HOME/vf.py" check-clean --seal
chmod -R a-w "$CORE_HOME"

# 5. Workspace ------------------------------------------------------------------------------------------------------
VF="$CORE_HOME/vf.py"
if [ -n "$WORKSPACE" ]; then
  WORKSPACE="$(abspath "$WORKSPACE")"
  if [ -f "$WORKSPACE/workspace.json" ]; then
    step "Lam moi workspace $WORKSPACE"
    "$VENV_PY" "$VF" workspace upgrade "$WORKSPACE"
  else
    step "Tao workspace $WORKSPACE"
    INIT=("$VF" workspace init "$WORKSPACE")
    [ "$WITH_EXAMPLE" -eq 1 ] && INIT+=(--with-example)
    [ "$SET_DEFAULT" -eq 1 ] && INIT+=(--set-default)
    "$VENV_PY" "${INIT[@]}"
  fi
  export VF_WORKSPACE="$WORKSPACE"
fi

# 6. Verify ---------------------------------------------------------------------------------------------------------
set +e
if [ -n "$WORKSPACE" ]; then
  step "Kiem tra cai dat (vf verify)"; "$VENV_PY" "$VF" verify
else
  step "Kiem tra Core (vf check-clean)"; "$VENV_PY" "$VF" check-clean
fi
CODE=$?
set -e
echo
echo "Core     : $CORE_HOME  (chi doc, $VERSION $COMMIT)"
echo "Python   : $VENV_PY"
if [ -n "$WORKSPACE" ]; then echo "Workspace: $WORKSPACE  (mo agent tai day, dung ./vf ...)"; else echo "Tao workspace: '$VENV_PY' '$VF' new-workspace <ten>"; fi
echo "Cap nhat Core sau nay: chay lai setup.sh (co the kem --ref <tag>)."
exit "$CODE"
