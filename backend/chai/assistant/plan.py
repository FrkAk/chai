"""Ask a local subscription about its limits, without starting a model turn."""

import fcntl
import math
import sqlite3
import time
from datetime import datetime, timedelta

from ..common import now
from ..home import chai_home, run_folder
from ..jobs.judging import settings
from ..jobs.judging.settings import Plan, Window
from ..models import Harness
from . import detection
from .adapters import service

# Leave time for the matching command's 20-second HTTP timeout.
TIMEOUT = 10
# A program can fail to start or return malformed, deeply nested or out-of-range data.
READ_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def _windows(program, answer, stamp) -> Plan | None:
    """Keep only account windows. Each can be absent or malformed independently."""
    adapter = service(program)
    windows, unreadable = [], set()
    for minutes, item in adapter.windows(answer):
        if item is None:
            continue
        if type(minutes) is not int or minutes <= 0:
            unreadable.update(("short", "long"))
            continue
        if minutes > settings.MAX_MONTH:
            continue
        try:
            used, reset = adapter.usage(item)
            if type(used) not in (int, float) or not math.isfinite(used):
                raise ValueError
            window = Window(minutes=minutes, used_percent=min(used, 100), resets_at=reset)
            if reset is None or stamp < reset <= stamp + timedelta(minutes=minutes + 5):
                windows.append(window)
                continue
        except KeyError, ValueError, TypeError, OverflowError, OSError:
            pass
        if kind := settings.window_kind(minutes):
            unreadable.add(kind)
    if windows:
        return Plan(state="known", read_at=stamp, windows=windows, unreadable=unreadable)
    return None


def _ask(program, login, folder, deadline, stamp):
    """The limits from the program's own control channel, or why there are none."""
    executable = detection.find_cli(program)
    if not executable:
        return None
    answer, old = service(program).ask_plan(executable, login, folder, deadline)
    if answer is not None:
        if "model" in login:
            login["group"] = answer["name"]
        return _windows(program, answer, stamp)
    return Plan(state="update_required", read_at=stamp, windows=[]) if old else None


def _read(ws, program, permission, deadline):
    """Charge the attempt before starting, even if the program or service dies."""
    stamp = datetime.fromisoformat(now())
    unknown = Plan(state="unknown", read_at=None, windows=[])

    def grant():
        """Check again after each slow call, outside the program's lifetime."""
        with ws.db.transaction() as conn:
            return settings.plan_grant(ws, conn, program, permission)

    # A runner reporting a login change can clear the previous reading between calls.
    with ws.db.lock:
        allowed = grant()
        if not allowed:
            return unknown
        data = ws.get_settings("ai_plan")["data"]
        saved = data.get(program)
        if saved and saved.get("model") != allowed.get("model"):
            saved = None
        attempted = datetime.fromisoformat(saved["attempt"]) if saved else None
        if attempted and stamp - timedelta(minutes=15) < attempted <= stamp:
            if saved["grant"] != allowed["id"]:
                return unknown
            if saved["state"] == "known":
                return Plan.model_validate(saved["last"]).current(stamp)
            return Plan(state=saved["state"], read_at=saved["attempt"], windows=[])

        missed = Plan(state="unknown", read_at=stamp, windows=[])
        entry = {
            "grant": allowed["id"],
            "account": settings.account_key(allowed),
            "attempt": stamp.isoformat(),
            "state": "unknown",
        }
        if "model" in allowed:
            entry["model"] = allowed["model"]
        # A failed refresh must not erase a limit whose reset is still ahead.
        if attempted and attempted <= stamp and saved["grant"] == allowed["id"] and "last" in saved:
            entry["last"] = saved["last"]
            if "group" in saved:
                entry["group"] = saved["group"]
        data[program] = entry
        ws.set_settings("ai_plan", data)
    with run_folder("plan") as folder:
        if any(folder.iterdir()) or any(
            (path / ".git").exists() for path in (folder, *folder.parents)
        ):
            return missed
        login = detection.probe(
            program, account=settings.login_of(allowed), timeout=min(5, deadline - time.monotonic())
        )
        if grant() != allowed:
            return unknown
        if login["state"] == "account_changed":
            entry.pop("last", None)
            result = missed
        elif login["state"] == "update_required":
            result = Plan(state="update_required", read_at=stamp, windows=[])
        elif login["state"] == "signed_in" and time.monotonic() < deadline:
            try:
                if "model" in allowed:
                    login.update(model=allowed["model"], workspace=allowed.get("workspace"))
                result = _ask(program, login, folder, deadline, stamp)
                if program == "antigravity" and result and result.state == "known":
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return missed
                    fresh = detection.probe(
                        program, account=settings.login_of(allowed), timeout=min(5, left)
                    )
                    if fresh["state"] != "signed_in":
                        return missed
            except READ_ERRORS:
                return missed
        else:
            return missed
    with ws.db.lock:
        if grant() != allowed:
            return unknown
        if result:
            if "group" in login and entry.get("group") != login["group"]:
                entry.pop("last", None)
                entry["group"] = login["group"]
            entry["state"] = result.state
            if result.state == "known":
                if "last" in entry:
                    # A limit this answer names without a value may be full all the same.
                    result.keep(Plan.model_validate(entry["last"]), stamp)
                entry["last"] = result.saved()
            ws.set_settings("ai_plan", data)
            settings.end_answers(ws, program)
    return result or missed


def read(ws, program: Harness, *, permission=None) -> Plan:
    """The service handles both the owner's request and the runner's before a handout."""
    deadline = time.monotonic() + TIMEOUT
    if ws.demo or ws.maintenance:
        return Plan(state="unknown", read_at=None, windows=[])
    try:
        with (chai_home() / "plan.lock").open("a") as lock:
            while time.monotonic() < deadline:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    time.sleep(0.05)
                    continue
                return _read(ws, program, permission, deadline)
    except (sqlite3.Error, *READ_ERRORS):
        pass
    return Plan(state="unknown", read_at=None, windows=[])
