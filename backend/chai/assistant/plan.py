"""Ask a local subscription about its limits, without starting a model turn."""

import fcntl
import json
import math
import re
import sqlite3
import time
from datetime import UTC, datetime, timedelta

from ..common import encode, now, unique_keys
from ..home import chai_home, run_folder
from ..jobs.judging import settings
from ..jobs.judging.settings import Plan, Window
from ..models import Harness
from . import detection
from .process import execute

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
    if program == "claude":
        if answer["rate_limits_available"] is not True:
            return None
        limits = answer["rate_limits"]
        keys = ("five_hour", "seven_day")
    else:
        limits = answer["rateLimits"]
        if limits.get("limitId") not in (None, "codex"):
            return None
        keys = ("primary", "secondary")

    windows, unreadable = [], set()
    for key in keys:
        item = limits.get(key)
        if item is None:
            continue
        if program == "claude":
            minutes = 300 if key == "five_hour" else 7 * settings.DAY
        else:
            minutes = item.get("windowDurationMins") if isinstance(item, dict) else None
            if type(minutes) is not int or minutes <= 0:
                # Codex may put either kind first. Without a duration neither is ruled out.
                unreadable.update(("short", "long"))
                continue
            if minutes > settings.MAX_MONTH:
                continue  # such as a year: neither short nor long
        try:
            if program == "claude":
                used, reset = item["utilization"], item["resets_at"]
                if reset is not None:
                    reset = datetime.fromisoformat(reset)
            else:
                used, reset = item["usedPercent"], item["resetsAt"]
                if reset is not None:
                    if type(reset) is not int:
                        raise ValueError
                    reset = datetime.fromtimestamp(reset, UTC)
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
    if program == "claude":
        answer, old = _ask_claude(executable, folder, deadline - time.monotonic())
    elif login["store"] != detection.codex_store():
        return None
    else:
        answer, old = detection.ask_codex(
            executable,
            login["store"],
            folder,
            deadline - time.monotonic(),
            "account/rateLimits/read",
        )
    if answer is not None:
        return _windows(program, answer, stamp)
    return Plan(state="update_required", read_at=stamp, windows=[]) if old else None


def _ask_claude(executable, folder, seconds):
    """The answer and whether Claude Code is too old for it, keeping stdin open until then."""
    env = detection.environment("claude")
    # The broad switch also blocks get_usage, even when set to "0".
    del env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"]
    env.update(
        DISABLE_TELEMETRY="1",
        DISABLE_ERROR_REPORTING="1",
        DISABLE_AUTOUPDATER="1",
        DISABLE_FEEDBACK_COMMAND="1",
    )
    args = [
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--restricted",
        "--safe-mode",
        "--strict-mcp-config",
        "--tools",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]
    first = {
        "type": "control_request",
        "request_id": "plan",
        "request": {"subtype": "get_usage", "skip_behaviors": True},
    }
    answer = None
    old = False

    def reply(line):
        """Ignore everything but the answer to this request."""
        nonlocal answer, old
        try:
            message = json.loads(line.decode(), object_pairs_hook=unique_keys)
        except ValueError, RecursionError:
            return None
        if not isinstance(message, dict) or message.get("type") != "control_response":
            return None
        result = message["response"]
        if result["request_id"] != "plan":
            return None
        if result["subtype"] == "success":
            answer = result["response"]
        elif result["subtype"] == "error":
            error = result["error"].casefold()
            old = "get_usage" in error and bool(
                re.search(r"unknown|unsupported|unrecognized|not supported", error)
            )
        return ""

    result = execute(
        [executable, *args],
        env,
        folder,
        encode(first) + "\n",
        seconds,
        limit=65536,
        reply=reply,
    )
    # The control reply can be complete even when the program exits with an error.
    return answer, old or bool(result and result[0] and detection.unknown_option(result[2]))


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
        # A failed refresh must not erase a limit whose reset is still ahead.
        if attempted and attempted <= stamp and saved["grant"] == allowed["id"] and "last" in saved:
            entry["last"] = saved["last"]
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
                result = _ask(program, login, folder, deadline, stamp)
            except READ_ERRORS:
                return missed
        else:
            return missed
    with ws.db.lock:
        if grant() != allowed:
            return unknown
        if result:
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
