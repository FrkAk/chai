"""Start, reopen and stop the personal dashboard on this machine."""

import errno
import os
import shlex
import socket
import subprocess
import sys
import time
from contextlib import chdir, nullcontext, suppress
from pathlib import Path

from .. import __version__
from ..common import frontend_dir
from ..home import chai_home
from ..web.build import prepare, starting
from .client import UNREACHABLE, USAGE, Client, Failure, MissingHome
from .dashboard import database_path, private_home


def add_parser(subparsers):
    """Register both ends of a local background run."""
    subparsers.add_parser("stop", help="stop the background chai").set_defaults(run=run, stop=True)
    parser = subparsers.add_parser("start", help="start chai and open the browser (default)")
    parser.set_defaults(stop=False)
    parser.add_argument("--database", help="the workspace file to start")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return parser


def control_path(address):
    """Name a private socket by the listener it belongs to."""
    if (
        address.scheme != "http"
        or address.host not in ("localhost", "127.0.0.1", "::1")
        or address.raw_path != b"/"
        or address.fragment
    ):
        return None
    host = "v6" if address.host == "::1" else "v4"
    return chai_home(create=False) / f"{host}-{address.port or 80}.sock"


def is_background_chai(address, pid):
    """Check the local launch command before suggesting a PID from unauthenticated HTTP."""
    path = control_path(address)
    if path is None or type(pid) is not int or not 1 < pid < 2**31:
        return False
    try:
        process = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(pid), "-o", "args="],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=1,
        )
    except OSError, subprocess.TimeoutExpired:
        return False
    prefix = os.fsencode(f"{sys.executable} -P -m chai.web.background {path} ")
    return process.returncode == 0 and process.stdout.startswith(prefix)


def command(path, action, *, deadline=None):
    """Request a clean stop, start time or one-use path from a live local server."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(max(0.001, deadline - time.monotonic()) if deadline else 3)
        try:
            with chdir(path.parent):
                sock.connect(path.name)
        except FileNotFoundError, ConnectionRefusedError:
            return None
        sock.sendall(action.encode() + b"\n")
        if deadline:
            sock.settimeout(max(0.001, deadline - time.monotonic()))
        with sock.makefile() as response:
            line = response.readline(65536)
        if deadline and not line.endswith("\n"):
            raise TimeoutError
        return line.rstrip("\n") if line else None


def elsewhere(path):
    """Where another chai of this folder answers and how to stop it, or nothing."""
    for other in path.parent.glob("v?-*.sock"):
        with suppress(OSError):
            if other != path and command(other, "status"):
                family, port = other.stem.split("-")
                url = f"http://{'[::1]' if family == 'v6' else '127.0.0.1'}:{port}"
                return (
                    f"\nAnother chai runs at {url}. Stop it with:\nCHAI_URL={url} uv run chai stop"
                )
    return ""


def running(client):
    """Return chai's health, or None if nothing listens there."""
    try:
        health = client.health()
    except MissingHome:
        raise
    except Failure:
        health = {}
    if health is None:
        return None
    if (
        isinstance(health, dict)
        and {"version", "worker", "backup", "demo", "status"} <= health.keys()
    ):
        return health
    raise Failure(
        f"The port at {client.url} is in use. Chai may still be starting, try again in a moment. "
        "If another program uses this port, choose another CHAI_URL.",
        UNREACHABLE,
    )


def launch(client, path, database, **options):
    """Reserve the port before touching the workspace and wait for both listeners."""
    return wait_for_start(spawn(client, path, database, **options), client, path)


def spawn(client, path, database, *, env=None, cwd=None):
    """Keep the process handle so an update can distinguish an exit from a slow start."""
    if not (frontend_dir() / "index.html").is_file():
        raise Failure("Build the dashboard with npm --prefix frontend run build.", USAGE)
    host = client.address.host
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    with socket.create_server((host, client.address.port or 80), family=family) as listener:
        fd = listener.fileno()
        return subprocess.Popen(
            # -P: load no module from the folder the command was typed in.
            [sys.executable, "-P", "-m", "chai.web.background", path, str(fd), database],
            env=env,
            cwd=cwd,
            pass_fds=(fd,),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            umask=0o077,
        )


def wait_for_start(child, client, path):
    """Wait for both listeners without interrupting an upgrade that takes longer."""
    deadline = time.monotonic() + 30
    while child.poll() is None and time.monotonic() < deadline:
        reply = command(path, "start")
        if reply is not None and running(client):
            return reply
        time.sleep(0.1)
    if child.poll() is None:
        raise Failure(
            "Chai has not answered after 30 seconds. It is still running and may be upgrading "
            f"the workspace. Check uv run chai status and {path.with_suffix('.log')}."
        )
    log = path.with_suffix(".log")
    lines = log.read_text(errors="replace").splitlines()[-10:] if log.exists() else []
    raise Failure(
        f"Chai failed to start. Last lines of {log}:\n" + "\n".join(lines) + elsewhere(path)
    )


def open_browser(url):
    """Use the desktop opener or BROWSER and return a message if neither works."""
    browser = os.environ.get("BROWSER")
    args = ["open" if sys.platform == "darwin" else "xdg-open"]
    try:
        if browser:
            args = [browser] if Path(browser).is_file() else shlex.split(browser)
        elif sys.platform != "darwin" and not (
            os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
        ):
            return "No display."
        if "%s" not in args:
            args.append("%s")
        process = subprocess.Popen(
            [url if arg == "%s" else arg for arg in args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        if process.wait(timeout=3) == 0:
            return
    except subprocess.TimeoutExpired:
        # Some openers stay alive for the life of the browser.
        return
    except OSError, ValueError:
        pass
    return "Could not open a browser."


def stop(client, path):
    """Wait for shutdown confirmation from the private socket within one deadline."""
    # Leave a second of the 12-second command budget for Python startup and exit.
    deadline = time.monotonic() + 11
    reply = command(path, "stop", deadline=deadline)
    if reply is None:
        # Startup can finish while the HTTP listener waits for the database to open.
        try:
            health = running(client)
        except MissingHome:
            raise
        except Failure:
            # Compaction may still own the HTTP port without a control socket.
            until = min(deadline, time.monotonic() + 2)
            while reply is None and time.monotonic() < until:
                time.sleep(0.1)
                reply = command(path, "stop", deadline=deadline)
            if reply is None:
                raise
        else:
            if not health:
                print(f"Background chai is not running at {client.url}.{elsewhere(path)}")
                return
            reply = command(path, "stop", deadline=deadline)
    if reply is None:
        print("No background chai answered. For a foreground chai, press Ctrl+C in its terminal.")
    elif reply == "cv":
        print("Chai stopped. Start the interrupted CV step again next time.")
    elif reply == "searches":
        print("Chai stopped. Ask for the searches again next time.")
    elif reply == "restore":
        print("Chai stopped. Check recovery when you open the workspace again.")
    elif reply == "request":
        print("Chai stopped. Check your last change when you open chai again.")
    else:
        print("Chai stopped. Any interrupted source and job checks resume next time.")


def run(args) -> int:
    """Start by default. A stop never sends a signal to a recorded PID."""
    with nullcontext() if args.stop else starting(), Client(timeout=2) as client:
        path = control_path(client.address)
        if path is None:
            raise Failure("Set CHAI_URL to an http:// address on this machine.", USAGE)
        try:
            health = None if args.stop else running(client)
            if not (args.stop or health):
                private_home(create=False)
                if prepare():
                    # Another start can have been faster while this one built or waited.
                    health = running(client)
            database = None if args.stop or health else database_path(args.database)
            private_home(create=not (args.stop or health))
            if args.stop:
                stop(client, path)
                return 0
            if health:
                if args.database:
                    print(
                        "--database is ignored: the running chai keeps its workspace.",
                        file=sys.stderr,
                    )
                link = command(path, "start")
                if health["version"] != __version__:
                    print(
                        f"Running chai {health['version']!a} differs from this checkout ({__version__}). "
                        "Stop it with uv run chai stop (Ctrl+C in the foreground), "
                        "then run uv run chai start.",
                        file=sys.stderr,
                    )
            else:
                link = launch(client, path, database)
        except OSError as error:
            if args.stop and isinstance(error, TimeoutError):
                raise Failure(
                    "Chai did not confirm the stop. Check uv run chai status.", UNREACHABLE
                ) from None
            if error.errno == errno.EADDRINUSE:
                raise Failure(
                    "Chai may still be starting, try again in a moment.", UNREACHABLE
                ) from None
            raise Failure(f"Cannot manage chai at {client.url}: {error}") from None
        page = client.page()
        print(f"Chai is running at {page}")
        if args.no_browser:
            return 0
        if link is not None:
            print("Stop it with uv run chai stop.")
        url = page + (link or "")
        problem = open_browser(url)
        if problem:
            print(problem)
        if problem or (link and sys.stdout.isatty()):
            print(f"{'Open' if problem else 'If no browser opens, open'} this address:\n{url}")
            if link:
                print("It works once, for two minutes. Run uv run chai again for a fresh link.")
        return 0
