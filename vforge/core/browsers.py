"""Find an installed Google Chrome / Microsoft Edge (or Chromium) on Windows, macOS and Linux. Standard library only."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Tuple

# Playwright channel of each kind ("chromium" = Playwright's bundled build when neither Chrome nor Edge exists).
CHANNEL = {"chrome": "chrome", "msedge": "msedge", "chromium": "chromium"}


def _candidates() -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    if sys.platform == "win32":
        for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_key)
            if base:
                out.append(("chrome", str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")))
                out.append(("msedge", str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")))
    elif sys.platform == "darwin":
        for base in ("/Applications", str(Path.home() / "Applications")):
            out.append(("chrome", f"{base}/Google Chrome.app/Contents/MacOS/Google Chrome"))
            out.append(("msedge", f"{base}/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"))
            out.append(("chromium", f"{base}/Chromium.app/Contents/MacOS/Chromium"))
    names = [("chrome", "google-chrome"), ("chrome", "google-chrome-stable"), ("chrome", "chrome"),
             ("msedge", "microsoft-edge"), ("msedge", "microsoft-edge-stable"), ("msedge", "msedge"),
             ("chromium", "chromium"), ("chromium", "chromium-browser")]
    for kind, name in names:
        found = shutil.which(name)
        if found:
            out.append((kind, found))
    return out


def find_chrome_or_edge() -> Optional[Tuple[str, str]]:
    """(kind, executable) of the first browser found, preferring Chrome, then Edge, then Chromium."""
    for kind, path in _candidates():
        if path and Path(path).is_file():
            return kind, path
    return None


def profile_lock_files(profile_dir: Path) -> List[Path]:
    """Files Chrome leaves in a profile while it runs: `lockfile` on Windows, Singleton* on macOS / Linux."""
    return [Path(profile_dir) / name for name in ("lockfile", "SingletonLock", "SingletonSocket", "SingletonCookie")]
