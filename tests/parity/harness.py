"""Run repo code against a throw-away root so the parity suite never touches real data or the repo tree.

At the baseline the code derives every data path from module-level constants (PROJECT_ROOT, DB_PATH, ...), so the
harness patches them. Once a workspace concept exists (phase 2) only this file changes; the golden files do not.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

# Environment that influences emitted manifests; fixed so the golden files do not depend on the developer's .env.
FIXED_ENV = {
    "DEFAULT_ASPECT_RATIO": "9:16",
    "DEFAULT_SPEED_MULTIPLIER": "1.55",
    "FLOW_IMAGE_MODEL": "Nano Banana",
    "FLOW_VIDEO_MODEL": "Omni 1.2 Flash",
    "ELEVENLABS_MODEL_ID": "eleven_v3",
    "ELEVENLABS_VOICE_ID": "pNInz6obpgDQGcFmaJgB",
}


class Sandbox:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.projects = root / "projects"
        self.storage = root / "studio_storage"


def _patch(patches: list, module, name: str, value) -> None:
    # Strict on purpose: a silently skipped patch would let a test write into the real data folder.
    if not hasattr(module, name):
        raise AttributeError(f"{module.__name__} has no attribute {name!r} to redirect into the sandbox")
    patches.append(mock.patch.object(module, name, value))


@contextlib.contextmanager
def sandbox():
    with tempfile.TemporaryDirectory(prefix="vf-parity-") as tmp:
        root = Path(tmp) / "root"
        root.mkdir()
        sb = Sandbox(root)
        sb.projects.mkdir()
        sb.storage.mkdir()

        import vforge.core.database as db
        from vforge.flow import accounts as flow_accounts, lock as flow_lock
        import vforge.studio.server as srv
        from vforge.cli import common as cli_common

        patches: list = [mock.patch.dict(os.environ, FIXED_ENV)]
        _patch(patches, db, "PROJECT_ROOT", root)
        _patch(patches, db, "DB_PATH", root / "flow_studio.db")
        _patch(patches, db, "MEDIA_STORAGE_DIR", sb.storage)
        _patch(patches, flow_accounts, "CHROME_PROFILE_DIR", sb.storage / "chrome_flow_profile")
        _patch(patches, flow_lock, "FLOW_BROWSER_LOCK_FILE", sb.storage / ".flow_browser.lock")
        _patch(patches, srv, "PROJECT_ROOT", root)
        _patch(patches, srv, "MEDIA_STORAGE_DIR", sb.storage)
        _patch(patches, cli_common, "PROJECT_ROOT", root)
        _patch(patches, cli_common, "PROJECTS_DIR", sb.projects)
        _patch(patches, cli_common, "MEDIA_STORAGE_DIR", sb.storage)
        for p in patches:
            p.start()
        try:
            db.init_db()
            yield sb
        finally:
            for p in reversed(patches):
                p.stop()


def extract_json(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    for marker in ("\n{\n", "\n{"):
        idx = text.rfind(marker)
        if idx >= 0:
            try:
                return json.loads(text[idx + 1:])
            except Exception:
                continue
    raise ValueError("no JSON object found in output: " + text[:200])


def run_vf(*argv: str) -> tuple[int, str]:
    from vforge.cli.main import main as vf_main

    buf = io.StringIO()
    code = 0
    with mock.patch.object(sys, "argv", ["vf.py", *argv]), contextlib.redirect_stdout(buf):
        try:
            vf_main()
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


def normalize(obj, root: Path):
    """Replace sandbox paths by <ROOT> and drop volatile values so results are comparable across runs."""
    variants = {str(root), root.as_posix(), str(root).replace("\\", "\\\\")}
    volatile = {"created_at", "updated_at", "expires_at", "started_at", "ended_at", "seconds", "_t0", "at"}  # the last five: `timings` / `research_waiver` of project.json

    def walk(o):
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items() if k not in volatile}
        if isinstance(o, list):
            return [walk(v) for v in o]
        if isinstance(o, str):
            for v in sorted(variants, key=len, reverse=True):
                o = o.replace(v, "<ROOT>")
            return o.replace("\\", "/")
        return o

    return walk(obj)
