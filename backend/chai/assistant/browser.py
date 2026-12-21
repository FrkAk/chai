"""Filesystem checks shared by the permission screen and offline PDF process."""

import os
import sys
from pathlib import Path

from ..home import chai_home

BROWSER_SETTINGS = ("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", "PLAYWRIGHT_BROWSERS_PATH")
INSTALLED = {
    "linux": [
        f"/usr/bin/{name}"
        for name in (
            "brave-browser",
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
            "microsoft-edge",
        )
    ],
    "darwin": [
        f"/Applications/{name}.app/Contents/MacOS/{name}"
        for name in ("Brave Browser", "Google Chrome", "Microsoft Edge", "Chromium")
    ],
}


def executable(path):
    """Only a runnable file is a browser candidate."""
    return Path(path).is_file() and os.access(path, os.X_OK)


def browser_path():
    """Honor explicit paths, then prefer chai's browser over a confined system launcher."""
    binary, cache = BROWSER_SETTINGS
    if path := os.environ.get(binary):
        # Some launchers dispatch on the symlink's name.
        return str(Path(path).absolute()) if executable(path) else None
    configured = os.environ.get(cache)
    folder = Path(configured) if configured else chai_home(create=False) / "browsers"
    for path in folder.glob("chromium_headless_shell-*/*/*"):
        if path.name in ("chrome-headless-shell", "headless_shell") and executable(path):
            return str(path.absolute())
    if not configured:
        for installed in INSTALLED.get(sys.platform, ()):
            if executable(installed):
                return installed
    return None


def blocked():
    """Check rendering prerequisites without launching any program."""
    return None if browser_path() else "browser_missing"
