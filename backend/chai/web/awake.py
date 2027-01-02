"""Keep this computer from falling asleep by itself while it has mains power.

The system's own program does it, and only while it runs, so no setting of the system changes.
It ends with chai, also after a crash: ``caffeinate`` watches the process of chai, and the two
of Linux run ``cat``, which ends once chai no longer holds the other end of its input.
"""

import logging
import os
import shutil
import sqlite3
import sys
import threading
from contextlib import suppress
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired

from ..common import encode, now
from ..errors import DomainError
from ..store import events
from ..store.operations import SET_SETTING
from .installation import in_container

LOG = logging.getLogger(__name__)
SUPPLIES = Path("/sys/class/power_supply")
LOOK_SECONDS = 30


def command():
    """The program of this system. Each leaves a closed laptop alone and asks for no password."""
    if sys.platform == "darwin":
        # The system itself counts -s only on mains power.
        return ["caffeinate", "-s", "-w", str(os.getpid())]
    why = "Chai checks jobs and opens on your phone"
    if "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
        # GNOME decides itself when to sleep and does not look at the locks of systemd.
        asked = ["--app-id", "chai", "--reason", why, "--inhibit", "suspend"]
        return ["gnome-session-inhibit", *asked, "cat"]
    # A lock on "sleep" would also refuse the person and, in KDE, a closed lid.
    return ["systemd-inhibit", "--what=idle", "--who=Chai", f"--why={why}", "cat"]


def plugged():
    """Whether no battery of this computer is in use. A Mac has no such files and needs none."""
    for supply in SUPPLIES.glob("*/uevent"):
        with suppress(OSError):  # it has just been taken out
            lines = supply.read_text().splitlines()
            # The battery of a wireless mouse has this scope.
            own = "POWER_SUPPLY_SCOPE=Device" not in lines
            if own and "POWER_SUPPLY_STATUS=Discharging" in lines:
                return False
    return True


class Awake:
    """Runs the program while the switch is on and the computer has mains power."""

    def __init__(self, workspace):
        """Start to look."""
        self.workspace, self.process, self.failed = workspace, None, False
        self.lock, self.over = threading.Lock(), threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        """Look again and again: nobody tells chai that the plug was pulled."""
        while not self.over.is_set():
            with suppress(sqlite3.Error):  # the next look reads the switch again
                self.look()
            self.over.wait(LOOK_SECONDS)

    def stop(self):
        """End the program for good."""
        self.over.set()
        self.look()

    def look(self):
        """Start or end the program, as the switch and the power are now."""
        with self.lock:
            wanted = not (self.over.is_set() or unavailable()) and chosen(self.workspace)
            wanted = wanted and plugged()
            if self.process and (not wanted or self.process.poll() is not None):
                self._end()
            failed = wanted and not self.process and not self._start()
            if failed and not self.failed:
                LOG.warning("The system did not let chai keep this computer awake.")
            self.failed = failed

    def _start(self):
        """Start the program. Return whether it runs: one that is refused ends at once."""
        try:
            self.process = Popen(
                command(),
                stdin=PIPE,
                stdout=DEVNULL,
                stderr=DEVNULL,
                # A Ctrl+C in the terminal of chai must not look like a refusal.
                start_new_session=True,
            )
            self.process.wait(1)
        except TimeoutExpired:
            return True
        except OSError:
            pass
        return False

    def _end(self):
        """End the program, also one that has ended by itself."""
        process, self.process = self.process, None
        process.stdin.close()
        process.terminate()
        try:
            process.wait(5)
        except TimeoutExpired:
            process.kill()
            process.wait()


def chosen(ws):
    """Whether the switch is on."""
    return ws.get_settings("awake")["data"].get("on", False)


def unavailable():
    """Why this chai cannot keep the computer awake, or None."""
    if in_container():
        return "Chai runs in a container, so it cannot keep this computer awake."
    if not shutil.which(program := command()[0]):
        return f"Chai cannot keep this computer awake, because {program} is not installed."


def status(ws):
    """The switch, and what is wrong while it is on."""
    if sentence := unavailable():
        raise DomainError(409, "awake", sentence)
    if not ws.awake:
        raise DomainError(409, "awake", "The demo does not keep this computer awake.")
    problem = "Chai could not keep this computer awake. It tries again."
    return {"on": chosen(ws), "problem": problem if ws.awake.failed else None}


def choose(ws, on):
    """Keep what the person chose, and do it at once."""
    status(ws)
    with ws.db.transaction() as conn:
        conn.execute(SET_SETTING, ("awake", encode({"on": on}), now()))
        events.record(conn, "awake_on" if on else "awake_off", ("settings", "awake"))
    ws.awake.look()
    return status(ws)
