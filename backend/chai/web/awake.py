"""Keep this computer from falling asleep by itself while it has mains power.

The system's own program does it, and only while it runs, so no setting of the system changes.
It ends with chai, also after a crash: ``caffeinate`` watches the process of chai, and
``gnome-session-inhibit`` runs ``cat``, which ends once chai no longer holds the other end of its
input.
"""

import logging
import os
import shutil
import sqlite3
import sys
import threading
from contextlib import suppress
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen, SubprocessError, TimeoutExpired, run

from ..common import encode, now
from ..errors import DomainError
from ..store import events
from ..store.operations import SET_SETTING
from .installation import in_container

LOG = logging.getLogger(__name__)
SUPPLIES = Path("/sys/class/power_supply")
LOOK_SECONDS = 30


def command():
    """The program of a Mac or of GNOME. It leaves a closed laptop alone."""
    if sys.platform == "darwin":
        # Not -s: with it a closed Mac on mains power would not sleep.
        return ["caffeinate", "-i", "-w", str(os.getpid())]
    why = "Chai checks jobs and opens on your phone"
    asked = ["--app-id", "chai", "--reason", why, "--inhibit", "suspend"]
    return ["gnome-session-inhibit", *asked, "cat"]


def plugged():
    """Whether the computer has mains power. OSError or SubprocessError if it does not say."""
    if sys.platform == "darwin":
        said = run(["pmset", "-g", "batt"], capture_output=True, check=True, timeout=2)
        return b"'AC Power'" in said.stdout
    for supply in SUPPLIES.glob("*/uevent"):
        lines = supply.read_bytes().splitlines()
        # The battery of a wireless mouse has this scope.
        own = b"POWER_SUPPLY_SCOPE=Device" not in lines
        if own and b"POWER_SUPPLY_STATUS=Discharging" in lines:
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
            failed = False
            try:
                wanted = wanted and plugged()
            except OSError, SubprocessError:  # it may be on battery, so it sleeps as before
                wanted, failed = False, True
            if self.process and (not wanted or self.process.poll() is not None):
                self._end()
            if wanted and not self.process:
                failed = not self._start()
            if failed and not self.failed:
                LOG.warning("Could not keep this computer awake.")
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
    # Others do not ask this program. A lock of systemd would keep the screen of KDE unlocked.
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
    if sys.platform != "darwin" and "GNOME" not in desktops:
        return "Chai cannot keep this computer awake on this desktop."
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
