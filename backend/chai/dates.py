"""Calendar days for applications and dates as job sources write them."""

import json
import re
from contextvars import ContextVar
from datetime import UTC, datetime, tzinfo
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

day_zone: ContextVar[tzinfo] = ContextVar("chai_day_zone", default=UTC)


def local_day(stamp):
    """The calendar day of a stored instant in the caller's time zone."""
    if not stamp:
        return None
    moment = datetime.fromisoformat(stamp)
    try:
        return moment.astimezone(day_zone.get()).date().isoformat()
    except OverflowError:
        # A UTC instant at the edge of year 1 or 9999 has no local date.
        return moment.date().isoformat()


def day_start(day):
    """When a day begins for the caller, as UTC text that sorts by time."""
    if not day:
        return None
    midnight = datetime.fromisoformat(day)
    try:
        return midnight.replace(tzinfo=day_zone.get()).astimezone(UTC).isoformat()
    except OverflowError:
        # The first day of the calendar begins before UTC can name it.
        return midnight.replace(tzinfo=UTC).isoformat()


def interview_ahead(interview):
    """When a stored interview begins, as UTC text that sorts by time, or None once it is over.

    One with a time is over at that moment, wherever it takes place. A day without a time
    begins at the caller's midnight and is over with the caller's day.
    """
    appointment = json.loads(interview)
    day, current = appointment["day"], datetime.now(UTC)
    if "time" not in appointment:
        ahead = day >= current.astimezone(day_zone.get()).date().isoformat()
        return day_start(day) if ahead else None
    start = datetime.fromisoformat(f"{day}T{appointment['time']}{appointment.get('offset', '')}")
    if start.tzinfo is None:
        start = start.replace(tzinfo=ZoneInfo(appointment["timezone"]))
    return start.astimezone(UTC).isoformat() if start > current else None


def _parse_publication(value, *, iso_only=False) -> tuple[str | None, datetime | None]:
    """Validate the written day and local time before any UTC conversion."""
    try:
        if not iso_only and isinstance(value, (int, float)) and not isinstance(value, bool):
            moment = datetime.fromtimestamp(value / 1000 if value > 100000000000 else value, UTC)
            return moment.date().isoformat(), moment
        if not isinstance(value, str):
            return None, None
        value = value.strip()
        if not iso_only and not re.match(r"\d{4}-", value):
            # RSS: parsedate_to_datetime normalizes impossible offset minutes.
            zone = re.search(r"[:.]\d+\b,?\s*([+-]?\d\S*)", value)
            if zone and not re.fullmatch(r"[+-][0-9]{2}[0-5][0-9]", zone[1]):
                return None, None
            moment = parsedate_to_datetime(value)
            return moment.date().isoformat(), moment
        if not iso_only and value.endswith("UTC"):
            # Recruitee writes "2026-10-27 12:11:34 UTC".
            value = value[:-3].rstrip() + "Z"
        # fromisoformat normalizes invalid offset minutes and truncates fractions.
        match = re.fullmatch(
            r"\d{4}-\d{2}-\d{2}"
            r"(?:[T ](?P<hour>\d{2}):\d{2}(?::\d{2}(?:[.,](?P<fraction>\d+))?)?"
            r"(?:Z|[+-]\d{2}(?::?[0-5]\d)?)?)?",
            value,
            re.ASCII,
        )
        if not match:
            return None, None
        day = value[:10]
        if match["hour"] == "24":
            # At 24:00 Python can roll even day 00 forward.
            datetime.fromisoformat(day)
            if (match["fraction"] or "").strip("0"):
                return None, None
        return day, datetime.fromisoformat(value)
    except ValueError, OverflowError, OSError:
        return None, None


def published(value) -> datetime | None:
    """The source's publication time, aware only when it gives a zone."""
    return _parse_publication(value)[1]


def deadline_day(value) -> str | None:
    """Keep the employer's written calendar day, excluding epochs and RSS dates."""
    if not isinstance(value, str) or not re.match(r"\d{4}-", value.strip()):
        return None
    return _parse_publication(value)[0]


def publication(value, *, iso_only=False) -> tuple[str | None, str | None]:
    """The written day and its UTC moment if the source gives a time and zone."""
    day, moment = _parse_publication(value, iso_only=iso_only)
    if moment and moment.tzinfo:
        try:
            return day, moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        except OverflowError:
            pass  # Past year 9999 or before year 1 in UTC: only the day is kept.
    return day, None


def publication_day(value):
    """The UTC day of a written ISO date or moment, None when it is not a real one."""
    day, moment = publication(value, iso_only=True)
    return moment[:10] if moment else day
