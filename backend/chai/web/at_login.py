"""One file that lets the system start chai when this person logs in."""

import os
import plistlib
import re
import shlex
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from ..assistant.browser import BROWSER_SETTINGS
from ..assistant.detection import HOME_VARIABLES
from ..home import chai_home

FOLDER = Path(__file__).resolve().parents[3]
# Only the settings a login needs. The file stays on disk.
KEPT = (
    "CHAI_HOME",
    "CHAI_URL",
    "CHAI_DATABASE",
    "CHAI_PUBLIC_URL",
    "CHAI_TRUSTED_PROXIES",
    "CHAI_BACKUP_DIR",
    "CHAI_BACKUP_KEEP",
    "CHAI_COMPACT_MIN_MB",
    "CHAI_MAX_RESTORE_MB",
    "CHAI_RETENTION_DAYS",
    "CHAI_FRONTEND",
    "CHAI_EXAMPLES",
    "CHAI_SKILLS",
    "CHAI_AI_HELPER",
    *HOME_VARIABLES.values(),
    *BROWSER_SETTINGS,
)
MARK = "chai wrote this file. To turn it off, run: uv run chai at-login off"
LABEL = "io.github.frkak.chai"
OTHER = "Another copy of chai starts at login."


class Blocked(Exception):
    """The login file is not an ordinary file from chai."""


class Invalid(Blocked):
    """This environment cannot be used at login."""


def place():
    """The file that the system reads at login."""
    if sys.platform == "darwin":
        return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "autostart/chai.desktop"


def search_path():
    """PATH without the links that a logout deletes. fnm makes one for each terminal."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    paths = []
    for folder in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if not os.path.isabs(folder):
            continue
        if "/fnm_multishells/" in folder or (runtime and Path(folder).is_relative_to(runtime)):
            folder = os.path.realpath(folder)
        paths.append(folder)
    return os.pathsep.join(dict.fromkeys(paths))


def desktop_value(command):
    """Quote a command or a part of it for the desktop entry."""
    # The desktop entry specification escapes twice: the argument, then the whole value.
    quoted = re.sub(r'([\\"`$])', r"\\\1", command).replace("%", "%%")
    return quoted.replace("\\", "\\\\").replace("\n", "\\n")


def change_folder():
    """The part of the launch command that identifies this copy."""
    return f"cd {shlex.quote(str(FOLDER))} || exit"


def read():
    """Only the marker and this copy's folder matter, even in a damaged older file."""
    path = place()
    foreign = Blocked("This login item is not from chai or is not a regular file. Check it first.")
    if path.parent.is_symlink():
        raise foreign
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise foreign
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return "off"
    with os.fdopen(fd, encoding="utf-8", errors="replace") as file:
        text = file.read()
    marker = f"<!-- {MARK} -->" if sys.platform == "darwin" else f"# {MARK}"
    if marker not in text.splitlines():
        raise foreign
    quote = escape if sys.platform == "darwin" else desktop_value
    return "on" if quote(change_folder()) in text else "other"


def prepare(*, database=None, url=None):
    """Use the terminal settings or the running service's listener and database."""
    desktop = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    if sys.platform != "darwin" and not (sys.platform == "linux" and desktop):
        raise Invalid("Chai can start at login only on macOS and on a Linux desktop.")
    path = search_path()
    uv = "uv" if shutil.which("uv", path=path) else os.environ.get("UV")
    if not uv:
        raise Invalid("Run this with uv: uv run chai at-login on")
    settings = {name: os.environ[name] for name in KEPT if os.environ.get(name)}
    for name, value in (
        ("CHAI_URL", settings.get("CHAI_URL")),
        ("CHAI_URL", url),
        ("CHAI_PUBLIC_URL", settings.get("CHAI_PUBLIC_URL")),
    ):
        if not value:
            continue
        message = f"Set {name} to an HTTP or HTTPS address with just the host and optional port."
        try:
            address = urlsplit(value)
        except ValueError:
            raise Invalid(message) from None
        if (
            address.scheme not in ("http", "https")
            or not address.hostname
            or address.path not in ("", "/")
            or any(c in value for c in "@?#")
        ):
            raise Invalid(message)
    if url is not None:
        settings["CHAI_URL"] = url
    home = chai_home(create=False)
    if home.exists() and home.stat().st_mode & 0o077:
        raise Invalid("Make CHAI_HOME private (0700) or choose another folder.")
    if "CHAI_HOME" in settings or database is not None:
        settings["CHAI_HOME"] = str(home)
    if database is not None:
        settings["CHAI_DATABASE"] = str(database)
    kept = [f"PATH={path}", *(f"{name}={value}" for name, value in settings.items())]
    uv = shlex.quote(uv)
    command = "; ".join(
        (
            f"exec >{shlex.quote(str(home / 'login.log'))} 2>&1",
            f"export {shlex.join(kept)}",
            change_folder(),
            # Brings what an update of chai needs. Without a network it can fail, and chai
            # then starts with what is there.
            f"{uv} sync --inexact",
            f"exec {uv} run --no-sync chai start --no-browser",
        )
    )
    if sys.platform == "darwin":
        job = {
            "Label": LABEL,
            "ProgramArguments": ["/bin/sh", "-c", command],
            "RunAtLoad": True,
            # chai goes on when the command that started it ends.
            "AbandonProcessGroup": True,
        }
        head, rest = plistlib.dumps(job).decode().split("\n", 1)
        return f"{head}\n<!-- {MARK} -->\n{rest}"
    return f'# {MARK}\n[Desktop Entry]\nType=Application\nName=Chai\nExec=/bin/sh -c "{desktop_value(command)}"\n'


def change(on, *, database=None, url=None):
    """A complete private file replaces any previous entry from chai."""
    path = place()
    if not on:
        if read() != "off":
            path.unlink(missing_ok=True)
        return
    text = prepare(database=database, url=url)
    chai_home()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temp:
        temp.write(text.encode())
        temp.close()
        read()
        os.replace(temp.name, path)
