"""``chai at-login``: one file that lets the system start chai when this person logs in."""

import os
import plistlib
import re
import shlex
import shutil
import sys
from pathlib import Path

from ..assistant.browser import BROWSER_SETTINGS
from ..assistant.detection import HOME_VARIABLES
from ..home import chai_home
from .client import FAILED, USAGE, Failure, base_url
from .dashboard import private_home
from .start import control_path

FOLDER = Path(__file__).resolve().parents[3]
# A login knows few variables, and these change what chai does or finds. Never add one that can
# hold a password or a key: the file stays on the disk.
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


def add_parser(subparsers):
    """Add ``chai at-login`` and its choice."""
    parser = subparsers.add_parser(
        "at-login",
        help="let chai start when you log in, or not",
        description="Write or delete the one file that starts chai at login, on macOS and on a "
        "Linux desktop. No browser opens then. It takes PATH and the settings of chai from this "
        "terminal, but no password or key.",
    )
    parser.add_argument("state", choices=("on", "off"))
    return parser


def place():
    """The file that the system reads at login."""
    if sys.platform == "darwin":
        return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "autostart/chai.desktop"


def is_on():
    """Whether the file is there and from chai."""
    try:
        return MARK in place().read_text(errors="replace")
    except FileNotFoundError:
        return False


def log():
    """Where the last start at login wrote what a terminal would show."""
    return chai_home(create=False) / "login.log"


def state():
    """One line for ``chai status``."""
    return f"Start at login: on. Log: {log()}" if is_on() else "Start at login: off"


def search_path():
    """PATH without the links that a logout deletes. fnm makes one for each terminal."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return os.pathsep.join(
        os.path.realpath(folder)
        if "/fnm_multishells/" in folder or (runtime and Path(folder).is_relative_to(runtime))
        else folder
        for folder in os.environ.get("PATH", os.defpath).split(os.pathsep)
    )


def entry(uv):
    """The file for this system."""
    kept = [f"{name}={os.environ[name]}" for name in KEPT if os.environ.get(name)]
    uv = shlex.quote(uv)
    command = "; ".join(
        (
            f"exec >{shlex.quote(str(log()))} 2>&1",
            f"export {shlex.join([f'PATH={search_path()}', *kept])}",
            f"cd {shlex.quote(str(FOLDER))} || exit",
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
    # The desktop entry specification escapes twice: the argument, then the whole value.
    quoted = re.sub(r'([\\"`$])', r"\\\1", command).replace("%", "%%")
    value = quoted.replace("\\", "\\\\").replace("\n", "\\n")
    return f'# {MARK}\n[Desktop Entry]\nType=Application\nName=Chai\nExec=/bin/sh -c "{value}"\n'


def run(args) -> int:
    """Write or delete the file, and leave alone what chai did not write."""
    path = place()
    try:
        if not is_on() and os.path.lexists(path):
            raise Failure(f"{path} is not from chai, so chai leaves it as it is.", FAILED)
        if args.state == "off":
            path.unlink(missing_ok=True)
            print("Chai does not start at login.")
            return 0
        desktop = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        if sys.platform != "darwin" and not (sys.platform == "linux" and desktop):
            raise Failure(
                "Chai can start at login only on macOS and on a Linux desktop. Nothing was changed.",
                USAGE,
            )
        if control_path(base_url()) is None:
            raise Failure("Set CHAI_URL to an http:// address on this machine.", USAGE)
        # `uv run` names itself in UV, but an update of uv can move that file.
        uv = "uv" if shutil.which("uv") else os.environ.get("UV")
        if uv is None:
            raise Failure("Run this with uv: uv run chai at-login on", USAGE)
        private_home()
        text = entry(uv)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    except OSError as error:
        raise Failure(f"Cannot change the start at login: {error}") from None
    print(
        f"Chai starts at your next login, without opening a browser. The file for it is {path}.\n"
        "Run this again after you move the chai folder or update Node. To turn it off, run:\n"
        "uv run chai at-login off"
    )
    return 0
