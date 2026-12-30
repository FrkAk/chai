"""Update a running background chai from the stable release of its own checkout."""

import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import ExitStack
from pathlib import Path

from .. import __version__
from ..web import build, installation
from ..web.installation import BUSY, DIRTY
from . import start
from .client import UNAUTHORIZED, Client, Failure
from .dashboard import private_home

ROOT = Path(__file__).resolve().parents[3]
REPOSITORY = "https://github.com/FrkAk/chai.git"


def add_parser(subparsers):
    """Describe the update command at the terminal."""
    return subparsers.add_parser(
        "update",
        help="back up and restart the background chai with the newest stable release",
        description="Get chai from GitHub and packages from npm and PyPI. Back up the workspace "
        "and restart the background chai at the same address without opening another window.",
    )


def tool(*args, folder=None, timeout=30, data=""):
    """Run fixed tools without a prompt or shell. Keep their output off the terminal."""
    folder = folder or ROOT
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", UV_PROJECT_ENVIRONMENT=str(folder / ".venv"))
    if args[0] == "uv":
        args = (*args, "--directory", folder, "--project", folder)
    try:
        result = subprocess.run(
            args,
            cwd=folder,
            env=env,
            input=data.encode(),
            capture_output=True,
            check=True,
            timeout=timeout,
        )
        return result.stdout.decode().rstrip("\n")
    except OSError, UnicodeError, subprocess.SubprocessError:
        raise Failure(f"Could not run {args[0]}. Check the installation and try again.") from None


def checkout():
    """Require the ordinary local installation with no pending Git changes."""
    try:
        return installation.checkout(ROOT)
    except ValueError as error:
        raise Failure(str(error)) from None


def release(folder, old):
    """Take the highest complete version, peeling annotated tags without using tag text as argv."""
    try:
        tool("git", "clone", "--branch", "stable", REPOSITORY, folder, timeout=300)
        refs = tool("git", "show-ref", "--tags", "--dereference", folder=folder)
    except Failure:
        raise Failure(
            "Could not get the release from GitHub. Check your connection and try again."
        ) from None
    tags = {}
    for line in refs.splitlines():
        if match := re.fullmatch(
            r"([0-9a-f]{40}) refs/tags/v([0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9})(?:\^\{\})?", line
        ):
            tags[tuple(map(int, match[2].split(".")))] = match[1]
    new = tool("git", "rev-parse", "--verify", "HEAD", folder=folder)
    if not tags or tags[max(tags)] != new:
        raise Failure("The stable branch and the newest release differ. Try again later.")
    version = ".".join(map(str, max(tags)))
    current = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", __version__)
    if not current or max(tags) <= tuple(map(int, current.groups())) or old == new:
        raise Failure("No newer release is available. Try again later.")
    if tomllib.loads((folder / "pyproject.toml").read_text())["project"]["version"] != version:
        raise Failure("The version in the release differs from its tag. Try again later.")
    tool(
        "git",
        "fetch",
        "--no-tags",
        "--no-write-fetch-head",
        folder,
        "refs/heads/stable",
        timeout=120,
    )
    try:
        tool("git", "merge-base", "--is-ancestor", old, new)
    except Failure:
        raise Failure("This clone has its own history. Use a clean stable clone.") from None
    return new, version


def ready(old, new, folder=None):
    """Also check ignored files that Git would otherwise replace on a fast-forward."""
    if checkout() != old:
        raise Failure(DIRTY)
    added = tool("git", "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", old, new)
    for name in filter(None, added.split("\0")):
        target = ROOT / name
        if os.path.lexists(target) or any(
            p.is_symlink() or (p.exists() and not p.is_dir()) for p in target.parents
        ):
            raise Failure(DIRTY)
    if folder is not None:
        # A newly visible note would make the checkout too dirty to roll back.
        ignored = tool("git", "ls-files", "-z", "--others", "--ignored", "--exclude-standard")
        # Use the release's .gitignore files with this clone's private exclusions.
        git = ["git", "--git-dir", ROOT / ".git", "--work-tree", folder]
        if ignored and ignored != tool(
            *git, "check-ignore", "--no-index", "-z", "--stdin", folder=folder, data=ignored
        ):
            raise Failure(DIRTY)


def prepare(folder, old, target=None):
    """Warm uv's cache and finish the dashboard without using the live environment or dist."""
    try:
        node = tool("node", "--version")
        npm = tool("npm", "--version")
        if (
            not re.match(r"^v\d+\.", node)
            or int(node[1:].split(".")[0]) < build.NODE
            or int(npm.split(".")[0]) < 11
        ):
            raise ValueError
    except Failure, ValueError:
        raise Failure(
            f"Install Node {build.NODE} or newer with npm 11 or newer and try again."
        ) from None
    print("Getting the release from GitHub and packages from npm and PyPI.", flush=True)
    new, version = release(folder, old)
    if target and version != target:
        raise Failure("The available version changed. Check Settings again.")
    ready(old, new, folder)
    try:
        build.build_dashboard("npm", folder / "frontend")
        if not (folder / "frontend/dist/index.html").is_file():
            raise FileNotFoundError
        tool("uv", "sync", "--locked", folder=folder, timeout=600)
    except Failure:
        raise Failure(
            "Could not prepare Python packages. Check your uv version, connection and free space."
        ) from None
    except OSError:
        raise Failure(
            "Could not prepare the dashboard. Check your connection and free space, then try again."
        ) from None
    return new, version


def request(path, action, timeout=5):
    """Use only the original local control socket, even for an explicit --database start."""
    try:
        reply = start.command(path, action, deadline=time.monotonic() + timeout)
    except OSError:
        if not action.startswith("update-stop "):
            raise Failure("Chai did not answer. Check uv run chai status and try again.") from None
        reply = None
    if reply == "busy":
        raise Failure(BUSY)
    if action.startswith("update-stop ") and reply != "stopped":
        raise Failure("Chai did not confirm the stop.")
    if not reply:
        raise Failure("Start chai in the background with uv run chai start, then try again.")
    return reply


def fingerprint(database):
    """Detect writes or replacements after shutdown, including SQLite's uncheckpointed data."""
    result = []
    for suffix in ("", "-wal", "-journal"):
        try:
            with open(str(database) + suffix, "rb") as file:
                result.append(hashlib.file_digest(file, "sha256").digest())
        except FileNotFoundError:
            if not suffix:
                raise
            result.append(None)
    return result


def switch(client, path, database, folder, old, new, version, cwd, env):
    """Keep the original packages at rest until the new service answers or has exited."""
    dist, environment = ROOT / "frontend/dist", ROOT / ".venv"
    previous = folder.parent

    def restore():
        """Put back each original, including when another uv created a fresh environment."""
        for item in (environment, dist):
            saved = previous / item.name
            if saved.exists():
                if item.exists():
                    item.rename(previous / ("failed-" + item.name))
                saved.rename(item)

    child = None
    before = fingerprint(database)
    try:
        if build.served(dist):
            raise Failure("Another chai uses the dashboard. Stop it and try again.")
        ready(old, new)
        # A second uv run syncs before Python can check the lock. Hide the old
        # environment before the new lock file is visible.
        environment.rename(previous / ".venv")
        dist.rename(previous / "dist")
        options = ["--ff-only", "--no-squash", "--no-autostash", "--no-overwrite-ignore"]
        tool("git", "merge", *options, new)
        if checkout() != new:
            raise Failure("Git did not switch to the checked release.")
        (folder / "frontend/dist").rename(dist)
        tool("uv", "sync", "--locked", "--offline", timeout=180)
        # An immediate rollback can give equal-sized Python files the same timestamp.
        child = start.spawn(
            client, path, database, cwd=cwd, env=dict(env, PYTHONDONTWRITEBYTECODE="1")
        )
        start.wait_for_start(child, client, path)
        if (start.running(client) or {}).get("version") != version:
            raise Failure("The running version differs from the release.")
    except (Failure, OSError) as error:
        if child and child.poll() is None:
            raise
        if fingerprint(database) != before:
            raise Failure(
                "The workspace changed. Keep the new version. Check the log at "
                f"{path.with_suffix('.log')} and start chai again with the same database."
            ) from None
        try:
            current = checkout()
            if current == new:
                ready(new, old)
            elif current != old:
                raise Failure(DIRTY) from None
        except Failure, OSError:
            restore()
            raise
        if current == new:
            tool("git", "reset", "--keep", old)
        restore()
        if current == new:
            # A competing start can cache the new code before it reaches the lock.
            package = ROOT / "backend/chai"
            if package.resolve() == package:
                for cache in package.rglob("__pycache__"):
                    if cache.is_dir(follow_symlinks=False):
                        for bytecode in cache.glob("*.pyc"):
                            if bytecode.is_file(follow_symlinks=False):
                                bytecode.unlink(missing_ok=True)
        try:
            start.launch(client, path, database, cwd=cwd, env=env)
        except Failure:
            raise Failure(
                f"The previous files are back in {ROOT}, but chai did not confirm the start. "
                f"Check {path.with_suffix('.log')}."
            ) from None
        reason = "The new chai did not start." if child else str(error)
        raise Failure(f"{reason} The previous chai is running again.") from None


def update(client, path, folder, progress=None):
    """Tie both checks, the verified copy and the stop to the same background run."""
    old = checkout()
    health = start.running(client)
    if not health:
        raise Failure("Start chai with uv run chai start, then try again.")
    if not path.is_socket():
        raise Failure("For a foreground chai, press Ctrl+C, then run uv run chai start first.")
    if health["version"] != __version__:
        raise Failure("This folder and the running chai differ. Restart chai before updating.")
    since, root, database, cwd, settings = json.loads(request(path, "update-check"))
    if Path(root) != ROOT:
        raise Failure("Run uv run chai update in the folder that started chai.")
    if not installation.separate(ROOT, Path(database), path):
        raise Failure(
            "Keep the workspace outside the dashboard and Python folders before updating."
        )
    env = {key: value for key, value in os.environ.items() if not key.startswith("CHAI_")}
    env.update({key: value for key, value in settings.items() if key.startswith("CHAI_")})
    if progress is None:
        new, version = prepare(folder, old)
    else:
        new, version = prepare(folder, old, os.pread(progress, 40, 1).decode())
        os.pwrite(progress, b"B", 0)
    print("Saving a backup.", flush=True)
    reply = request(path, f"update-backup {since}", 300)
    if reply == "failed":
        raise Failure("Could not save the backup. Check free space and try again.")
    backup = json.loads(reply)
    ready(old, new, folder)
    if progress is not None:
        os.pwrite(progress, b"R", 0)
    print(f"Backup saved at {backup}. Restarting chai.", flush=True)
    with ExitStack() as stack:
        # A terminal interrupt between stopping and starting would leave chai down.
        for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
            stack.callback(signal.signal, sig, signal.signal(sig, lambda *_: None))
        try:
            request(path, f"update-stop {since}", 20)
            switch(client, path, database, folder, old, new, version, cwd, env)
        except (OSError, Failure) as error:
            saved = folder.parent
            kept = f" The previous files are in {saved}." if displaced(saved) else ""
            raise Failure(
                f"{error} The backup is at {backup}.{kept} Check uv run chai status. "
                f"If chai is down, run uv run chai start --database {shlex.quote(database)}"
            ) from None
    print(f"Chai {version} is running at {client.page()}.")
    return 0


def displaced(folder):
    """Whether an original folder is still waiting to go back into the checkout."""
    return (folder / ".venv").exists() or (folder / "dist").exists()


def run(args, *, progress=None) -> int:
    """Allow one local update of this clone at a time."""
    if os.environ.get("CHAI_TOKEN"):
        raise Failure("Run chai update locally without CHAI_TOKEN.", UNAUTHORIZED)
    if not installation.native(ROOT):
        raise Failure("Run uv run chai update in a stable clone with its own dashboard.")
    with Client(timeout=2) as client, ExitStack() as stack:
        path = start.control_path(client.address)
        if not path:
            raise Failure("Set CHAI_URL to the local background chai address.")
        private_home(create=False)
        try:
            lock = os.open(ROOT / ".git", os.O_RDONLY)
            stack.callback(os.close, lock)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            work = Path(tempfile.mkdtemp(dir=ROOT / ".git"))
            complete = False
            try:
                result = update(client, path, work / "release", progress)
                complete = True
                return result
            finally:
                if complete or not displaced(work):
                    shutil.rmtree(work)
        except BlockingIOError:
            raise Failure(
                "Wait for the other start or update to finish, or stop the foreground chai with Ctrl+C."
            ) from None
        except (OSError, ValueError, KeyError) as error:
            raise Failure(f"Could not update chai. Check uv run chai status. {error}") from None


def detached():
    """The browser start inherits a locked progress file until this command exits."""
    try:
        run(None, progress=int(sys.argv[1]))
    except Failure as error:
        raise SystemExit(str(error)) from None
