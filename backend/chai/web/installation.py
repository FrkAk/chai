"""Changes to this installation from a browser on the same computer."""

import fcntl
import os
import re
import shutil
import sys
import threading
from contextlib import suppress
from pathlib import Path
from subprocess import DEVNULL, STDOUT, Popen, SubprocessError, run

from .. import __version__, updates
from ..actors import current_actor
from ..errors import DomainError, conflict
from ..local_address import NAME
from . import at_login
from .background import busy

ROOT = Path(__file__).resolve().parents[3]
DIRTY = "This folder has changes. Save them elsewhere or use a clean stable clone."
BUSY = "Chai is busy. Wait for the current work to finish, then try again."


def checkout(root, *, preview=False):
    """Keep the page read-only. The command needs fresh index timestamps for reset --keep."""
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    if preview:
        env["GIT_OPTIONAL_LOCKS"] = "0"

    def git(*args):
        """Use only the checkout containing this installation."""
        result = run(
            ["git", *args],
            cwd=root,
            stdin=DEVNULL,
            capture_output=True,
            check=True,
            env=env,
            timeout=2 if preview else 30,
        )
        return result.stdout.decode().rstrip("\n")

    try:
        if git("branch", "--show-current") != "stable":
            raise ValueError("Use a clone of chai on the stable branch.")
        if git("remote", "get-url", "origin").removesuffix(".git") not in (
            "https://github.com/FrkAk/chai",
            "git@github.com:FrkAk/chai",
            "ssh://git@github.com/FrkAk/chai",
        ):
            raise ValueError("Use a stable clone from https://github.com/FrkAk/chai.")
        if git("status", "--porcelain", "--untracked-files=normal"):
            raise ValueError(DIRTY)
        return git("rev-parse", "--verify", "HEAD")
    except OSError, UnicodeError, SubprocessError:
        raise ValueError("Could not run git. Check the installation and try again.") from None


def local(ws, request):
    """Require the direct browser session even when an owner key accompanies a cookie."""
    headers = request.headers
    server = request.scope.get("server")
    if not server or not request.client or ws.demo or current_actor().kind != "owner":
        return False
    excluded = {
        "authorization",
        "x-operational-token",
        "x-transfer-token",
        "forwarded",
        "via",
        "x-real-ip",
    }
    host = headers.get("host")
    port = "" if server[1] == 80 else f":{server[1]}"
    return (
        request.client.host in ("127.0.0.1", "::1")
        and request.url.scheme == "http"
        and host in {name + port for name in (NAME, "localhost", "127.0.0.1", "[::1]")}
        and (request.method == "GET" or headers.getlist("origin") == [f"http://{host}"])
        and excluded.isdisjoint(headers)
        and not any(name.startswith("x-forwarded-") for name in headers)
        and not os.getenv("CHAI_TRUSTED_PROXIES")
        and not os.getenv("CHAI_PUBLIC_URL")
        and ws.auth.session(request) is not None
    )


def in_container():
    """A container's login folder does not start applications on the desktop."""
    return bool(os.getenv("container")) or any(
        Path(marker).exists()
        for marker in ("/.dockerenv", "/run/.containerenv", "/run/systemd/container")
    )


def login_entry(ws, url, on):
    """Check that the desktop can use this service's settings before offering the switch."""
    if in_container():
        raise DomainError(409, "at_login", "Run chai outside the container.")
    if not getattr(ws, "update_control", None):
        raise DomainError(
            409, "at_login", "Stop the foreground run, then start chai with uv run chai."
        )
    database = ws.db.path
    try:
        # Turning it on already checks the launch settings in change().
        if on is not True:
            at_login.prepare(database=database, url=url)
        if on is not None:
            at_login.change(on, database=database, url=url)
        state = at_login.read()
        if state == "other":
            return {"on": False, "message": at_login.OTHER}
        return {"on": state == "on"}
    except at_login.Invalid as error:
        raise DomainError(409, "at_login", str(error)) from None
    except at_login.Blocked:
        raise DomainError(409, "at_login", "Check your existing login item for chai.") from None
    except OSError:
        action = "check" if on is None else "save"
        raise DomainError(500, "at_login", f"Could not {action}. Check the login item.") from None


def login(ws, request, on=None):
    """Use only the actual local listener, never a URL supplied by the page."""
    if not local(ws, request):
        raise DomainError(403, "at_login", "Open chai directly on the computer running it.")
    host, port = request.scope["server"]
    address = "[::1]" if host == "::1" else "127.0.0.1"
    return login_entry(ws, f"http://{address}:{port}", on)


def native(root):
    """Both entry points require the clone's own environment and dashboard."""
    return (
        "CHAI_FRONTEND" not in os.environ
        and Path(sys.prefix) == root / ".venv"
        and (root / ".git").is_dir()
    )


def separate(root, database, control):
    """The switch must never move the database or control socket."""
    return all(
        folder.resolve() == folder
        and not database.is_relative_to(folder)
        and not control.is_relative_to(folder)
        for folder in (root / ".venv", root / "frontend/dist")
    )


def available(ws):
    """Only the native background server of a regular stable clone can switch."""
    if (
        not getattr(ws, "update_control", None)
        or not native(ROOT)
        or not separate(ROOT, ws.db.path, ws.update_control)
        or not all(shutil.which(name) for name in ("uv", "node", "npm"))
    ):
        return False
    try:
        checkout(ROOT, preview=True)
        return True
    except ValueError:
        return False


def private(path, flags):
    """Keep the marker and log beside the private socket, without following a link."""
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)


def status(ws, request, data):
    """Only a private phase and a version reach the page, never the command's output."""
    data["running"] = __version__
    control = getattr(ws, "update_control", None)
    if not control or not local(ws, request):
        return data
    try:
        with ws.db.lock, open(control.with_suffix(".update"), "rb", opener=private) as file:
            state = file.read(40)
            try:
                fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                # The daily check can find a later release while this one is being prepared.
                if not re.fullmatch(rb"[PBR]\d{1,9}\.\d{1,9}\.\d{1,9}", state):
                    return data
                data["available"] = state[1:].decode("ascii")
                data["release_url"] = updates.RELEASE_URL + data["available"]
                data["current"] = False
                data["installation"] = {b"B": "backup", b"R": "restarting"}.get(
                    state[:1], "preparing"
                )
                return data
    except FileNotFoundError:
        state = b""
    except OSError:
        return data
    if data["available"] and available(ws):
        data["installation"] = "failed" if state[1:] == data["available"].encode() else "ready"
    return data


def install(ws, request, version):
    """Pass the lock to the detached command so competing presses cannot start another."""
    with ws.db.lock:
        if not local(ws, request):
            raise DomainError(403, "forbidden", "Open chai on this computer and sign in to update.")
        data = updates.read(ws)
        if data["available"] != version:
            conflict("The available version changed. Check Settings again.")
        if not available(ws):
            conflict("This copy cannot update here. Follow How to update.")
        if busy(ws):
            conflict(BUSY)
        control = ws.update_control
        try:
            fd = private(control.with_suffix(".update"), os.O_CREAT | os.O_RDWR)
            with os.fdopen(fd, "r+b", buffering=0) as state:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return status(ws, request, data)
                state.write(b"P" + version.encode())
                state.truncate()
                env = os.environ.copy()
                env.pop("CHAI_PASSWORD", None)
                env.pop("CHAI_TOKEN", None)
                with open(control.with_suffix(".update.log"), "wb", opener=private) as log:
                    child = Popen(
                        [
                            sys.executable,
                            "-P",
                            "-c",
                            "from chai.cli.update import detached; detached()",
                            str(fd),
                        ],
                        pass_fds=(fd,),
                        start_new_session=True,
                        env=env,
                        stdin=DEVNULL,
                        stdout=log,
                        stderr=STDOUT,
                        umask=0o077,
                    )

                def reap():
                    """Collect an early exit. The command owns its timeouts after the stop."""
                    with suppress(SubprocessError):
                        child.wait(timeout=7200)

                threading.Thread(target=reap, daemon=True).start()
        except OSError:
            raise DomainError(
                500, "update_start", "Could not start the update. Try again."
            ) from None
        return status(ws, request, data)
