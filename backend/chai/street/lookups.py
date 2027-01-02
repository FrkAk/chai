"""One search on the web for an employer, for a job the owner opened or a button they pressed."""

import asyncio
import json
import logging
import sqlite3
from typing import NamedTuple

from ..access import check_owner
from ..ai_runs import choice, held
from ..common import encode, now
from ..errors import DomainError, conflict
from ..jobs.groups import outdated_sql
from ..jobs.job_signals import UNLISTED_SQL
from ..jobs.judging import DAY, after, permission, settings
from ..jobs.search_proposal import digest, generation
from ..store import events
from ..store.operations import SET_SETTING, withdrawal
from . import profiles

MOST = 10  # searches in 24 hours that start by themselves


class Search(NamedTuple):
    """What was pressed, and what must still be so for its answer to count."""

    version: int
    generation: int
    pause: int
    wanted: dict
    key: str | None = None
    clues: dict | None = None
    versions: dict | None = None


def _setting(conn, key):
    """Data and version in this snapshot, including a missing row."""
    row = conn.execute("SELECT data,version FROM settings WHERE key=?", (key,)).fetchone()
    return (json.loads(row[0]), row[1]) if row else ({}, 0)


def _lookups(conn):
    """The switch, the search that waits, and how the last one ended.

    Without the switch this is from an earlier version, where a permission stood for it.
    """
    data, version = _setting(conn, "lookups")
    return data if "on" in data else {"on": "grant" in data}, version


def _versions(conn, key):
    """Track both these lines and deletion across every board and city for the name."""
    return dict(
        conn.execute(
            "SELECT key,version FROM settings WHERE key IN (?,?)", (key, key.rsplit(":", 1)[0])
        )
    )


def _recent(conn):
    """Preserve each release, anchoring future charges on the first clock correction."""
    usage, _ = _setting(conn, "ai_usage")
    stamp = now()
    cutoff = after(stamp, -DAY)
    entries = usage.get("companies", [])
    recent = [(min(at, stamp), key) for at, key in entries if at > cutoff]
    if any(at > stamp for at, _ in entries):
        conn.execute(SET_SETTING, ("ai_usage", encode(usage | {"companies": recent}), stamp))
    return recent


def _due(conn, job_id, recent):
    """Whether opening this job looks its company up: it fits, and nothing that counts is stored."""
    match = profiles.company(conn, job_id, automatic=True)
    if len(recent) >= MOST or not match:
        return False
    fits = conn.execute(
        "SELECT 1 FROM jobs j JOIN job_verdicts v ON v.job_id=j.id WHERE j.id=? "
        # Do not start a search without an explicit agency assessment.
        "AND j.triage!='dismissed' AND v.verdict='fits' AND v.basis->>'$.ad.agency.value' IS NOT NULL "
        f"AND NOT {outdated_sql(conn)} AND {UNLISTED_SQL.format(alias='j')} IS NULL",
        (job_id,),
    ).fetchone()
    stamp, key = now(), match[0]
    if not fits or settings.retry_after([at for at, company in recent if company == key]) > stamp:
        return False
    saved, _ = _setting(conn, key)
    return not saved or saved.get("attempted_at", saved["checked_at"]) <= after(stamp, -90 * DAY)


def _plan_left(ws, conn, report, provider):
    """Whether neither the plan nor the last failure of this harness holds what starts by itself."""
    stamp = now()
    # With another model the refusal of the last one says nothing.
    same = report.get("model") in (None, choice(conn, "web_search", provider)[0])
    if report.get("provider") == provider and report["at"] <= stamp and same:
        settings.learn_report_reset(ws, conn, provider, report, stamp)
        if settings.reported_wait(report, stamp)[0]:
            return False
    return not settings.plan_held(ws, conn, provider)


def _running(ws, conn, key, wanted):
    """Whether this company, another or a chat has the one web search at a time."""
    # Forgetting a company in the search changes its version.
    for company, versions in ws.searching.items():
        if _versions(conn, company) == versions:
            return "company" if company == key else "another"
    if wanted:
        match = profiles.company(conn, wanted["job_id"])
        return "waiting" if match and key == match[0] else "another_waiting"
    return "busy" if ws.helper and "web_search" in ws.helper.running else None


def _preview(ws, conn, job_id):
    """The switch, and for a job the exact question and whether opening it asks that."""
    data, _ = _lookups(conn)
    recent = _recent(conn)
    shown = {"on": data["on"], "remaining": max(0, MOST - len(recent))}
    match = profiles.company(conn, job_id) if job_id else None
    if not match:
        return shown
    key, clues = match
    sent = profiles.QUESTION.format(data=encode([clues]))
    running = _running(ws, conn, key, data.get("wanted"))
    return shown | {
        "sent": sent,
        "digest": digest(generation(conn), job_id, sent, _versions(conn, key)),
        "due": data["on"] and not running and not held(ws, conn) and _due(conn, job_id, recent),
        "running": running,
        "code": "demo" if ws.demo else data.get("code") if data.get("searched") == key else None,
    }


def preview(ws, request, job_id):
    """Show the switch and one company, without another look at the sign-in."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "read company search settings")
        return _preview(ws, conn, job_id)


def change(ws, request, body):
    """Turn the switch, ask for one company or forget it."""
    if body.action in ("open", "check"):
        ws.ai.read(False, ws.demo)
    with withdrawal(ws.db), ws.db.transaction() as conn:
        check_owner(ws, conn, request, "change company searches")
        data, _ = _lookups(conn)
        before = data.copy()
        if not body.job_id:
            data["on"] = body.action == "on"
            # What waits or runs ends with the change of this record.
            data.pop("wanted", None)
        else:
            shown = _preview(ws, conn, body.job_id)
            key, _ = profiles.company(conn, body.job_id) or (None, None)
            if body.digest != shown.get("digest") or (
                body.expected_version is not None
                and body.expected_version != _setting(conn, key)[1]
            ):
                conflict("Read the company search again.")
            name = key.rsplit(":", 1)[0]
            if body.action == "delete":
                profiles.forget(conn, key)
                if data.get("wanted", {}).get("name") == name:
                    del data["wanted"]
            else:
                _ask(ws, conn, data, body, shown, name)
        if data != before:
            conn.execute(SET_SETTING, ("lookups", encode(data), now()))
        events.record(conn, "company_" + body.action, ("settings", "lookups"))


def _ask(ws, conn, data, body, shown, name):
    """Queue the one search. An opened job also needs the switch and plan left."""
    if held(ws, conn):
        raise DomainError(409, "unavailable", "Resume chai on this computer first.")
    if shown["running"]:
        conflict("Chai is searching the web already. Try again in a moment.")
    permission.check_yes(conn, ws, body)
    automatic = body.action == "open"
    if automatic and not (
        shown["due"] and _plan_left(ws, conn, data.get("report", {}), body.provider)
    ):
        conflict("No search starts by itself for this job now.")
    data.pop("code", None)
    data.pop("report", None)
    data["wanted"] = {
        "job_id": body.job_id,
        "name": name,
        "automatic": automatic,
        "provider": body.provider,
        "login_version": body.login_version,
        "allowed_at": permission.read(conn, body.provider, {})["at"],
    }


def _next(ws):
    """What was asked for, with the grant for the child, or without one if it cannot go any more."""
    with ws.db.transaction() as conn:
        data, version = _lookups(conn)
        if not (wanted := data.get("wanted")) or held(ws, conn):
            return None
        search = Search(version, generation(conn), _setting(conn, "automation")[1], wanted)
        job = conn.execute("SELECT 1 FROM jobs WHERE id=?", (wanted["job_id"],)).fetchone()
        match = job and profiles.company(conn, wanted["job_id"])
        if not match or not _allowed(conn, wanted):
            return search, None
        key, clues = match
        provider = wanted["provider"]
        model, effort = choice(conn, "web_search", provider)
        grant = {
            "provider": provider,
            "model": model,
            "effort": effort,
            "account": wanted["login_version"],
            "permission": provider,
            "exact_login": True,
        }
        return search._replace(key=key, clues=clues, versions=_versions(conn, key)), grant


def _allowed(conn, wanted):
    """Whether the yes from the press still stands. The child compares the sign-in itself."""
    yes = permission.read(conn, wanted["provider"], {})
    return bool(yes) and yes["at"] == wanted["allowed_at"]


def _current(ws, conn, search):
    """Whether nothing was withdrawn since: the yes, the switch, the company or the workspace."""
    return (
        _allowed(conn, search.wanted)
        and not held(ws, conn)
        and (search.version, search.generation, search.pause)
        == (_lookups(conn)[1], generation(conn), _setting(conn, "automation")[1])
        and _versions(conn, search.key) == search.versions
    )


def _check(ws, search, ready):
    """Charge when the child is released and stop on any intervening withdrawal."""
    with ws.db.transaction() if ready else ws.db.connect() as conn:
        if not _current(ws, conn, search):
            conflict()
        if not ready:
            return
        job_id, automatic = search.wanted["job_id"], search.wanted["automatic"]
        recent = _recent(conn)
        if profiles.company(conn, job_id) != (search.key, search.clues) or (
            automatic
            and not (
                _due(conn, job_id, recent) and _plan_left(ws, conn, {}, search.wanted["provider"])
            )
        ):
            conflict()
        # Without a new version, which would end this search.
        conn.execute("UPDATE settings SET data=json_remove(data,'$.wanted') WHERE key='lookups'")
        if automatic:
            usage, _ = _setting(conn, "ai_usage")
            usage["companies"] = [*recent, (now(), search.key)]
            conn.execute(SET_SETTING, ("ai_usage", encode(usage), now()))
        ws.searching = {search.key: search.versions}
        events.record(conn, "companies_asked", ("settings", "lookups"), {"count": 1})


def _finish(ws, search, found, code):
    """Never revive a deletion, replace good lines with nothing or cross a restore."""
    with ws.db.transaction() as conn:
        ws.searching = {}
        data, version = _lookups(conn)
        if (version, generation(conn)) != (search.version, search.generation):
            return
        provider, job_id = search.wanted["provider"], search.wanted["job_id"]
        if search.key and not _current(ws, conn, search):
            forgotten = _versions(conn, search.key) != search.versions
            found, code = None, None if forgotten else "interrupted"
        job = conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone()
        if found and job and profiles.company(conn, job_id) == (search.key, search.clues):
            lines, dropped = found
            profiles.save(conn, search.key, provider, lines, dropped_lines=dropped)
        stamp = now()
        data = {"on": data["on"], "code": code, "searched": search.key}
        # A report of a missing sign-in never ends. Each search looks at the sign-in anyway.
        if code and code != "pending_login":
            model = choice(conn, "web_search", provider)[0] if code == "model_unavailable" else None
            data["report"] = {"state": code, "at": stamp, "provider": provider, "model": model}
            settings.learn_report_reset(ws, conn, provider, data["report"], stamp)
        conn.execute(SET_SETTING, ("lookups", encode(data), stamp))


async def run(ws, search):
    """Run what was asked for. Keep diagnostics and outside text out of the stored error."""
    if not (work := await asyncio.to_thread(_next, ws)):
        return
    wanted, grant = work
    if not grant:
        return await asyncio.to_thread(_finish, ws, wanted, None, None)

    found = code = None
    try:
        try:
            grant["notice"] = await asyncio.to_thread(ws.ai.web_notice, grant["provider"])
        except OSError:
            raise DomainError(409, "notice_unavailable", "") from None
        reply = await search(
            ws.helper,
            grant,
            profiles.QUESTION.format(data=encode([wanted.clues])),
            profiles.Answer.model_json_schema(),
            lambda ready: asyncio.to_thread(_check, ws, wanted, ready),
        )
        code = reply.get("code")
        if not code:
            found = profiles.checked(reply, wanted.clues)
        if code == "schema_rejected" or not (code or found):
            code = "unusable_answer"
    except DomainError as error:
        if error.code == "web_busy":
            return  # A chat is searching. This one stays queued.
        code = error.code
    except TimeoutError:
        code = "timeout"
    except OSError, ValueError, TypeError, KeyError, RecursionError:
        code = "unusable_answer"
    await asyncio.to_thread(_finish, ws, wanted, found, code)


async def watch(ws, search):
    """Wake on a press. Once a minute look for one that had to wait for a chat or a pause."""
    while True:
        ws.lookup_wake.clear()
        if ws.helper:
            try:
                await run(ws, search)
            except sqlite3.Error, DomainError:
                logging.getLogger(__name__).warning("Could not look up a company.")
        try:
            await asyncio.wait_for(ws.lookup_wake.wait(), 60)
        except TimeoutError:
            pass
