"""The owner's choice and the last check for a stable release of chai."""

import json
import math
import re
import threading
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic, time

import httpx

from . import __version__
from .errors import DomainError, conflict

DAY = 24 * 60 * 60
RELEASE_URL = "https://github.com/FrkAk/chai/releases/tag/v"


def _number(version):
    """Compare stable versions by their three numbers."""
    return tuple(map(int, version.split(".")))


def _choice(ws):
    """Keep the demo offline even when the switch defaults to on."""
    if ws.demo:
        raise DomainError(409, "demo", "The demo does not check for new versions of chai.")
    return ws.get_settings("updates", {"daily": True})


def _last(ws, stamp):
    """A clock correction can put both the last look and its due time in the future."""
    check = ws.get_settings("update_check")["data"]
    if max(check.get("attempt", 0), check.get("checked", 0)) > stamp:
        return {"dismissed": check.get("dismissed"), "seen": check.get("seen")}
    return check


def read(ws, *, manual=False):
    """Only a successful check today can say the installed version is current."""
    choice = _choice(ws)
    stamp = time()
    check = _last(ws, stamp)
    latest = check.get("latest")
    available = latest if latest and _number(latest) > _number(__version__) else None
    checked = check.get("checked")
    current = (
        not available
        and checked is not None
        and check.get("failed") is False
        and datetime.fromtimestamp(checked).date() == datetime.fromtimestamp(stamp).date()
    )
    return {
        "running": __version__,
        "updated": not check.get("seen") or _number(check["seen"]) < _number(__version__),
        "daily": choice["data"]["daily"],
        "version": choice["version"],
        "checked_at": datetime.fromtimestamp(checked, UTC).isoformat() if checked else None,
        "failed": check.get("failed", False) is not False if manual else bool(check.get("failed")),
        "current": current,
        "available": available,
        "notice": bool(available and available != check.get("dismissed")),
        "release_url": RELEASE_URL + available if available else None,
        "guide_url": "https://github.com/FrkAk/chai/blob/stable/docs/your-data.md#get-a-new-version",
    }


def choose(ws, daily, expected_version):
    """Keep the choice separate so a background check cannot invalidate the owner's edit."""
    with ws.db.lock:
        _choice(ws)
        ws.set_settings("updates", {"daily": daily}, expected_version)
        return read(ws)


def dismiss(ws, version):
    """Hide only the version the owner saw."""
    with ws.db.lock:
        status = read(ws)
        check = ws.get_settings("update_check")["data"]
        if version == __version__:
            if not status["updated"]:
                return status
            check["seen"] = version
        elif status["available"] == version:
            check["dismissed"] = version
        else:
            conflict("The available version changed. Check Settings again.")
        ws.set_settings("update_check", check)
        return read(ws)


def _retry_at(response):
    """Honor both GitHub's shared quota and a separate wait requested by the server."""
    headers = response.headers
    stamp = time()
    until = 0
    limited = headers.get("x-ratelimit-remaining") == "0" or response.status_code in (403, 429)
    if limited:
        reset = headers.get("x-ratelimit-reset", "")
        if reset.isdecimal() and len(reset) <= 12:
            until = int(reset)
    if value := headers.get("retry-after"):
        if value.isdecimal() and len(value) <= 12:
            until = max(until, stamp + int(value))
        else:
            try:
                until = max(until, parsedate_to_datetime(value).timestamp())
            except ValueError, OverflowError, TypeError:
                pass
    if limited and until <= stamp:
        return stamp + 60
    return min(until, stamp + 7 * DAY)


def _fetch(check):
    """Read one bounded, anonymous response. Keep no remote text except the ETag."""
    headers = {"User-Agent": "chai", "Accept-Encoding": "identity"}
    if check.get("etag"):
        headers["If-None-Match"] = check["etag"]
    url = "https://api.github.com/repos/FrkAk/chai/releases/latest"
    with httpx.stream("GET", url, headers=headers, trust_env=False) as response:
        check["retry_at"] = _retry_at(response)
        if response.status_code == 304:
            return bool(check.get("etag") and check.get("latest"))
        if response.status_code != 200:
            return False
        body = bytearray()
        for chunk in response.iter_raw():
            if len(body) + len(chunk) > 256 * 1024:
                return False
            body.extend(chunk)
        match json.loads(body):
            case {"draft": False, "prerelease": False, "tag_name": str(tag)}:
                part = r"(?:0|[1-9][0-9]{0,8})"
                if not re.fullmatch(rf"v{part}\.{part}\.{part}", tag):
                    return False
            case _:
                return False
        etag = response.headers.get("etag", "")
        check["etag"] = etag if re.fullmatch(r'(?:W/)?"[!#-~]{1,256}"', etag) else None
        check["latest"] = tag[1:]
        return True


def _wait(seconds):
    """Report the same wait on the first refusal and on a repeated press."""
    details = {"retry_after_seconds": math.ceil(seconds)}
    raise DomainError(429, "rate_limited", "GitHub asked chai to wait. Try again later.", details)


def look(ws, *, manual=False, stopping=None):
    """Only the caller owns the database. A blocked resolver can outlive the deadline."""
    if ws.demo and not manual:
        return
    with ws.update_lock:
        with ws.db.lock:
            if ws.db.closed or (stopping and stopping.is_set()):
                return
            daily = _choice(ws)["data"]["daily"]
            if not manual and (not daily or ws.get_settings("recovery")["data"]):
                return
            stamp = time()
            check = _last(ws, stamp)
            due = check.get("due", 0)
            wait = check.get("retry_at", 0) - stamp
            if manual and wait > 0:
                _wait(wait)
            if not manual and (wait > 0 or stamp < due):
                return
            check.update(attempt=stamp, due=stamp + DAY, failed=None)
            ws.set_settings("update_check", check)

        answer = check.copy()

        def request():
            """Keep late results private to the daemon thread."""
            try:
                answer["failed"] = not _fetch(answer)
            except httpx.TransportError, TimeoutError:
                pass
            except httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError:
                answer["failed"] = True

        thread = threading.Thread(target=request, daemon=True)
        deadline = monotonic() + 5
        thread.start()
        while thread.is_alive() and (left := deadline - monotonic()) > 0:
            if stopping and stopping.is_set():
                return
            thread.join(min(left, 0.1))
        if not thread.is_alive():
            check = answer
        received = time()
        wait = check.get("retry_at", 0) - received
        if check["failed"] is False:
            check.update(checked=received, attempt=received, due=received + DAY)
        elif check["failed"] is None and wait <= 0:
            check["due"] = max(stamp + 3600, due)
        with ws.db.lock:
            if ws.db.closed or (stopping and stopping.is_set()):
                return
            saved = ws.get_settings("update_check")["data"]
            check.update(dismissed=saved.get("dismissed"), seen=saved.get("seen"))
            ws.set_settings("update_check", check)
            if manual and wait > 0 and check["failed"] is not False:
                _wait(wait)
            return read(ws, manual=manual)
