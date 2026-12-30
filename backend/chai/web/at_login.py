"""One file that lets the system start chai when this person logs in."""

import fcntl
import os
import plistlib
import re
import shlex
import shutil
import stat
import sys
import tempfile
from ipaddress import ip_network
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import unescape

from ..assistant.browser import BROWSER_SETTINGS
from ..assistant.detection import HOME_VARIABLES
from ..home import chai_home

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


def place():
    """The file that the system reads at login."""
    if sys.platform == "darwin":
        return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "autostart/chai.desktop"


def search_path():
    """PATH without the links that a logout deletes. fnm makes one for each terminal."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    path = os.environ.get("PATH", os.defpath)
    validate("PATH", path)
    return os.pathsep.join(
        dict.fromkeys(
            os.path.realpath(folder)
            if "/fnm_multishells/" in folder or (runtime and Path(folder).is_relative_to(runtime))
            else folder
            for folder in path.split(os.pathsep)
            if os.path.isabs(folder)
        )
    )


def entry(uv, folder, log, settings):
    """Render the complete file, also used to recognize an unmodified old entry."""
    kept = [f"{name}={value}" for name, value in settings.items()]
    uv = shlex.quote(uv)
    command = "; ".join(
        (
            f"exec >{shlex.quote(str(log))} 2>&1",
            f"export {shlex.join(kept)}",
            f"cd {shlex.quote(str(folder))} || exit",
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


class Blocked(Exception):
    """The existing file cannot be changed by this copy of chai."""


class Invalid(Blocked):
    """The current settings cannot be used at login."""


def validate(name, value, *, saved=False):
    """Only plain origins may hold a URL. Never echo the rejected value."""
    bad = (
        Blocked(f"Check {name} in the existing login file.")
        if saved
        else Invalid(f"Check {name}. Leave out passwords and keys.")
    )
    if any(ord(c) < 32 for c in value) or "?" in value or "#" in value:
        raise bad
    if name in {"CHAI_URL", "CHAI_PUBLIC_URL"}:
        try:
            url = urlsplit(value)
            port = url.port
        except ValueError:
            raise bad from None
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or not re.fullmatch(r"[a-zA-Z0-9.:-]+", url.hostname)
            or url.username is not None
            or url.path not in ("", "/")
            or port == 0
        ):
            raise bad
    elif name == "CHAI_TRUSTED_PROXIES":
        try:
            for proxy in value.split(","):
                if proxy.strip():
                    ip_network(proxy.strip(), strict=False)
        except ValueError:
            raise bad from None
    elif name in {
        "CHAI_BACKUP_KEEP",
        "CHAI_COMPACT_MIN_MB",
        "CHAI_MAX_RESTORE_MB",
        "CHAI_RETENTION_DAYS",
    }:
        if not value.strip().isdecimal():
            raise bad
    elif name == "CHAI_AI_HELPER":
        if value not in ("on", "off"):
            raise bad
    elif "://" in value or re.search(r"(?:/|:)/[^/]*@", value):
        raise bad


def prepare(*, database=None, url=None):
    """Use the running service's actual paths or the terminal's own settings."""
    desktop = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    if sys.platform != "darwin" and not (sys.platform == "linux" and desktop):
        raise Invalid("Chai can start at login only on macOS and on a Linux desktop.")
    settings = {"PATH": search_path()}
    settings.update({name: os.environ[name] for name in KEPT if os.environ.get(name)})
    for name, value in settings.items():
        validate(name, value)
    if database is not None:
        settings["CHAI_DATABASE"] = str(database)
    if url is not None:
        validate("CHAI_URL", url)
        settings["CHAI_URL"] = url
    home = chai_home(create=False)
    if home.exists() and home.stat().st_mode & 0o077:
        raise Invalid("Make CHAI_HOME private (0700) or choose another folder.")
    if not (FOLDER / "pyproject.toml").is_file():
        raise Invalid("Restore the chai folder before setting up login.")
    if "CHAI_HOME" in settings or database is not None:
        settings["CHAI_HOME"] = str(home)
    if "CHAI_DATABASE" in settings:
        settings["CHAI_DATABASE"] = str(Path(settings["CHAI_DATABASE"]).resolve())
    # uv run names itself in UV, but an update of uv can move that file.
    uv = "uv" if shutil.which("uv", path=settings["PATH"]) else os.environ.get("UV")
    if not uv or (uv != "uv" and not (os.path.isabs(uv) and os.access(uv, os.X_OK))):
        raise Invalid("Run this with uv: uv run chai at-login on")
    validate("UV", uv)
    for name in ("CHAI_DATABASE", "CHAI_HOME"):
        if name in settings:
            validate(name, settings[name])
    text = entry(uv, FOLDER, home / "login.log", settings)
    if len(text.encode()) > MAX_ENTRY:
        raise Invalid("Shorten PATH and try again.")
    return text


MAX_ENTRY = 65536
FOREIGN = "This login file is not from chai. Move it before trying again."


def unpack(text):
    """Read both existing formats as data. Accept only an exact round trip."""
    try:
        if sys.platform == "darwin":
            command = unescape(
                text.split("<string>-c</string>", 1)[1]
                .split("<string>", 1)[1]
                .split("</string>", 1)[0]
            )
        else:
            quoted = text.split('Exec=/bin/sh -c "', 1)[1].removesuffix('"\n')
            command = re.sub(r'\\([\\"`$])', r"\1", quoted.replace("\\\\", "\\")).replace("%%", "%")
        words = shlex.split(command)
        cd = words.index("cd", 4)
        exports = words[4:cd]
        exports[-1] = exports[-1].removesuffix(";")
        settings = dict(pair.split("=", 1) for pair in exports)
        folder, uv, log = Path(words[cd + 1]), words[cd + 4], Path(words[1][1:])
        if uv != "uv" and not os.path.isabs(uv):
            raise Blocked(FOREIGN)
        validate("UV", uv, saved=True)
        if not settings.keys() <= {"PATH", *KEPT} or "PATH" not in settings:
            raise Blocked(FOREIGN)
        if entry(uv, folder, log, settings) != text:
            raise Blocked(FOREIGN)
    except ValueError, IndexError:
        raise Blocked(FOREIGN) from None
    return folder, log, settings


def read(*, database=None):
    """Return the exact entry for this copy and workspace or None if absent."""
    path = place()
    if path.parent.is_symlink():
        raise Blocked(FOREIGN)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise Blocked(FOREIGN)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as file:
        if not os.path.samestat(info, os.fstat(fd)):
            raise Blocked(FOREIGN)
        data = file.read(MAX_ENTRY + 1)
    if len(data) > MAX_ENTRY:
        raise Blocked(FOREIGN)
    try:
        folder, log, settings = unpack(data.decode())
    except UnicodeError:
        raise Blocked(FOREIGN) from None
    for name, value in settings.items():
        validate(name, value, saved=True)
    if not (folder / "pyproject.toml").is_file():
        raise Blocked("The old chai folder is missing. Remove its login item.")
    home = chai_home(create=False)
    try:
        saved_home = Path(settings.get("CHAI_HOME", home)).expanduser()
    except RuntimeError:
        raise Blocked(FOREIGN) from None
    saved = Path(settings.get("CHAI_DATABASE", log.parent / "chai.sqlite"))
    current = database or os.environ.get("CHAI_DATABASE") or home / "chai.sqlite"
    if (
        folder != FOLDER
        or log != home / "login.log"
        or (folder / saved_home).resolve() != home
        or (folder / saved).resolve() != Path(current).resolve()
    ):
        raise Blocked("Another copy or workspace uses this login item. Turn it off there first.")
    return data


def change(on, *, database=None, url=None):
    """Serialize changes from different processes without leaving a lock file."""
    path = place()
    before = read(database=database)
    if on:
        text = prepare(database=database, url=url)
        chai_home()
        path.parent.mkdir(parents=True, exist_ok=True)
    elif before is None:
        return

    def recheck():
        """A person or a different copy may have changed the file meanwhile."""
        if before != read(database=database):
            raise Blocked("The login item changed. Check it and try again.")

    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not on:
            recheck()
            path.unlink()
            return
        with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temp:
            temp.write(text.encode())
            temp.close()
            recheck()
            if before is None:
                os.link(temp.name, path)
            else:
                os.replace(temp.name, path)
    finally:
        os.close(directory)
