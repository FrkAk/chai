"""Build the dashboard before startup when its sources change."""

import fcntl
import hashlib
import os
import re
import shutil
import sys
from contextlib import contextmanager, suppress
from pathlib import Path

from ..assistant.process import execute
from ..common import frontend_dir

NODE = 26
FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
PACKAGES = ("package.json", "package-lock.json")
# Everything that `npm run build` reads.
SOURCES = (*PACKAGES, "index.html", "public", "src", "tsconfig.json", "vite.config.ts")
MADE_FROM = ".made-from"


@contextmanager
def starting():
    """Share the checkout with other starts but exclude an update through startup."""
    git = FRONTEND.parent / ".git"
    if not git.is_dir():
        yield
        return
    lock = os.open(git, os.O_RDONLY)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Wait for the update to finish before starting chai.") from None
        yield
    finally:
        os.close(lock)


def prepare():
    """Install and build what is missing or old. Return whether anything was.

    With ``CHAI_FRONTEND`` set, or without a checkout, the dashboard comes from somewhere else.
    SystemExit if there is no dashboard to start with, also no old one.
    """
    if "CHAI_FRONTEND" in os.environ or not (FRONTEND / "package.json").is_file():
        return False
    if _current(FRONTEND / "dist", SOURCES) or not (npm := _npm()):
        return False
    lock = os.open(FRONTEND, os.O_RDONLY)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(
                "Another start is already installing and building. Chai waits for it.", flush=True
            )
            # Every step of the other start has a time limit, and its end frees the lock.
            fcntl.flock(lock, fcntl.LOCK_EX)
        if not _current(FRONTEND / "dist", SOURCES):
            _dashboard(npm)
    except KeyboardInterrupt:
        # `python -m chai demo` would print a traceback.
        raise SystemExit(130) from None
    finally:
        os.close(lock)
    return True


@contextmanager
def serving():
    """Mark the dashboard as used while the block runs, so that no start replaces it."""
    try:
        folder = os.open(frontend_dir(), os.O_RDONLY)
    except FileNotFoundError:
        yield
        return
    try:
        fcntl.flock(folder, fcntl.LOCK_SH)
        yield
    finally:
        os.close(folder)


def served(folder):
    """Whether a running chai uses the dashboard in ``folder``."""
    try:
        dashboard = os.open(folder, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(dashboard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(dashboard)
    return False


def _current(result, names):
    """Whether ``result`` was made from the files ``names`` beside it as they are now."""
    try:
        return (result / MADE_FROM).read_text() == _digest(result.parent, names)
    except FileNotFoundError:
        return False


def _digest(folder, names):
    """One hash of the files ``names`` in ``folder``, a folder standing for all files in it."""
    digest = hashlib.sha256()
    for name in names:
        path = folder / name
        for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
            # macOS writes this one whenever somebody looks into the folder.
            if file.is_file() and file.name != ".DS_Store":
                content = file.read_bytes()
                digest.update(f"{file.relative_to(folder)}\0{len(content)}\0".encode() + content)
    return digest.hexdigest()


def _npm():
    """The npm to use, None without it or a Node that is new enough.

    SystemExit in that case if there is no dashboard from before.
    """
    npm = shutil.which("npm")
    try:
        answer = execute(["node", "--version"], os.environ, FRONTEND, "", 30)
    except OSError:
        answer = None
    version = re.match(r"v(\d+)\.\S+", answer[1]) if answer else None
    if npm and version and int(version[1]) >= NODE:
        return npm
    found = f"Node {version[0]}" + ("" if npm else " without npm") if version else "no Node"
    needed = (
        f"Chai needs Node {NODE} or newer, with npm, to install and build its parts. This computer "
        f"has {found}. Get it from https://nodejs.org/"
    )
    if not (FRONTEND / "dist" / "index.html").is_file():
        raise SystemExit(f"{needed} and run the same command again.")
    print(f"{needed}. Until then chai starts with the old parts.", file=sys.stderr)
    return None


def _dashboard(npm):
    """Build the dashboard. SystemExit if that fails and there is none from before."""
    if served(FRONTEND / "dist"):
        print(
            "Another chai runs from this folder, so its dashboard stays as it is. To build the "
            "new one, stop that chai and start again.",
            file=sys.stderr,
        )
        return
    before = (FRONTEND / "dist" / "index.html").is_file()
    print(
        "The dashboard does not match the files of this chai, so chai builds it again. "
        "This can take a few minutes."
        if before
        else "Chai installs its parts and builds its dashboard. This takes a few minutes the "
        "first time.",
        flush=True,
    )
    try:
        build_dashboard(npm, FRONTEND)
    except OSError as error:
        # A package can be missing although npm said it was done. The next start installs again.
        # Another account can own the folder. Then nothing changes there.
        with suppress(OSError):
            (FRONTEND / "node_modules" / MADE_FROM).unlink()
        if not before:
            raise SystemExit(
                "Chai could not build its dashboard. If this computer is offline, connect it. "
                f"Then run the same command again. npm says:\n{error}"
            ) from None
        print(
            "Chai could not build the new dashboard and goes on with the old one. "
            f"The next start tries again. npm says:\n{error}",
            file=sys.stderr,
        )


def build_dashboard(npm, folder):
    """Build in this checkout only, reporting failure even if an old dashboard exists."""
    if not _current(folder / "node_modules", PACKAGES):
        _install(npm, folder)
    with _replacing(folder / "dist", SOURCES) as new:
        options = ["--prefix", str(folder), "--no-global"]
        _run([npm, "run", "build", *options, "--", "--outDir", str(new)], folder, 10)


def _install(npm, folder):
    """Give ``folder`` a new node_modules with exactly the packages its lock file names."""
    with _replacing(folder / "node_modules", PACKAGES) as new:
        for name in PACKAGES:
            shutil.copy(folder / name, new.parent)
        # Settings such as NODE_ENV=production would leave out what the build needs.
        needed = ["--include=dev", "--include=optional"]
        options = [*needed, "--ignore-scripts", "--no-audit", "--no-fund"]
        _run([npm, "ci", "--prefix", str(new.parent), "--no-global", *options], new.parent, 20)


@contextmanager
def _replacing(result, names):
    """The path to make a new ``result`` at, which takes its place if the block succeeds."""
    # Read before the block: a file that changes while it runs makes the result old again.
    digest = _digest(result.parent, names)
    work = result.with_name(result.name + ".tmp")
    new, before = work / result.name, work / "before"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        yield new
        (new / MADE_FROM).write_text(digest)
        if result.exists():
            result.rename(before)
        new.rename(result)
    finally:
        if before.exists() and not result.exists():
            before.rename(result)
        shutil.rmtree(work, ignore_errors=True)


def _run(command, folder, minutes):
    """Run npm in ``folder``. ChildProcessError with its last lines if it fails."""
    result = execute(command, os.environ, folder, "", minutes * 60)
    if result is None:
        raise ChildProcessError(f"npm was not done after {minutes} minutes.")
    code, output, errors = result
    if code:
        raise ChildProcessError("\n".join((output + errors).strip().splitlines()[-10:]))
