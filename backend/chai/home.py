"""chai's own folder on this computer."""

import contextlib
import os
import shutil
import stat
from pathlib import Path

# Only the detached server owns a control socket in this folder.
background_home: tuple[Path, os.stat_result] | None = None


def home_missing() -> bool:
    """A different folder at the same address does not hold this server's socket."""
    if background_home is None:
        return False
    folder, original = background_home
    try:
        return not os.path.samestat(original, folder.stat())
    except OSError:
        return True


def chai_home(*, create=True) -> Path:
    """Find ``CHAI_HOME``, else ``~/.chai``, optionally creating it for this user only."""
    if background_home is not None:
        if create and home_missing():
            raise FileNotFoundError("Chai cannot find its folder.")
        return background_home[0]
    path = Path(os.environ.get("CHAI_HOME") or Path.home() / ".chai").expanduser().resolve()
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


@contextlib.contextmanager
def run_folder(name="match"):
    """Under the corresponding lock, replace only the last run, even after an abrupt stop.

    Not in /tmp: other programs put a .git there at times, which ``harness.run`` refuses.
    """
    runs = chai_home() / "runs"
    runs.mkdir(mode=0o700, exist_ok=True)
    with contextlib.ExitStack() as cleanup:
        parent = os.open(runs, os.O_DIRECTORY | os.O_NOFOLLOW)
        cleanup.callback(os.close, parent)
        with contextlib.suppress(FileNotFoundError):
            if stat.S_ISLNK(os.lstat(name, dir_fd=parent).st_mode):
                os.unlink(name, dir_fd=parent)
            else:
                shutil.rmtree(name, dir_fd=parent)
        os.mkdir(name, mode=0o700, dir_fd=parent)
        # The next run needs an empty folder and reports what is in its way.
        cleanup.callback(shutil.rmtree, name, ignore_errors=True, dir_fd=parent)
        yield runs / name
