"""One request to the person's own AI program for searches they might add.

A press starts one run, which goes on when the page is closed. Nothing is repeated by itself:
after a stop, a restart or a failure the person asks again.
"""

import asyncio
import fcntl
import sqlite3

from ..access import check_owner
from ..ai_runs import AiRun, choice, held
from ..common import encode, now
from ..errors import DomainError
from ..home import chai_home
from ..jobs import search_proposal as proposal
from ..jobs.judging.permission import check_yes
from .cv_run import TIMEOUT, exchange, known_code, require_local
from .helper import owned_runs, reserving, run_child

# Reasons a press starts nothing, in the words of the API.
MESSAGES = {
    "automation_paused": "Resume automation before asking for searches.",
    "busy": "Chai is already asking for searches.",
    "changed": "What you look for or your profile changed. Ask again.",
    "search_not_described": "Write what you look for first.",
    "unavailable": "Chai cannot ask for searches here right now.",
}


def _error(code):
    """The refusal of a press or of a run that may not go on."""
    return DomainError(409, code, MESSAGES[code])


def _blocked(ws, conn):
    """Why this service cannot ask now, or None."""
    hold = held(ws, conn)
    return hold and ("automation_paused" if hold == "automation_paused" else "unavailable")


def _running(owned, record):
    """Whether this service still works on the run of ``record``."""
    return record["state"] == "running" and record["id"] in owned


def preview(ws, request):
    """The text that would go, and what keeps the person from sending it."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        check_owner(ws, conn, request, "preview a request for searches")
        shown = proposal.preview(conn)
        blocked = _blocked(ws, conn)
    try:
        require_local(request)
    except DomainError:
        blocked = "unavailable"
    return {key: shown[key] for key in ("sent", "digest")} | {
        "blocked": blocked or shown["blocked"]
    }


def latest(ws):
    """The last proposal, or None before the first."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        record = proposal.load(conn)
        if not record:
            return None
        running = _running(owned_runs(ws.helper), record)
        if record["state"] == "running" and not running:
            # Only the same run still running on a fresh connection was left behind.
            with ws.db.connect() as fresh:
                current = proposal.load(fresh)
            running = not current or current["id"] != record["id"] or current["state"] != "running"
        return proposal.view(conn, record, running)


def _reserve(ws, request, body, lock, run_id):
    """Store the run the person started, unless this very press already started one."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "ask for searches")
        before = proposal.load(conn)
        if before and before["press"] == body.digest:
            return proposal.view(conn, before, _running(owned_runs(ws.helper), before)), None
        if blocked := _blocked(ws, conn):
            raise _error(blocked)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise _error("busy") from None
        shown = proposal.preview(conn)
        if shown["digest"] != body.digest:
            raise _error("changed")
        if shown["blocked"]:
            raise _error(shown["blocked"])
        check_yes(conn, ws, body)
        chosen = choice(conn, "propose_searches", body.provider)
        # The searches and titles of an earlier run stay until a new answer replaces them.
        earlier = before or {"searches": [], "searches_from": None}
        record = {
            "id": run_id,
            "press": body.digest,
            "basis": shown["basis"],
            "provider": body.provider,
            "state": "running",
            "started_at": now(),
            "ended_at": None,
            "code": None,
            "reset": None,
            "searches": earlier["searches"],
            "searches_from": earlier["searches_from"],
            "near_titles": earlier.get("near_titles", []),
        }
        proposal.begin(conn, record)
        work = shown["sent"], proposal.generation(conn), chosen
        return proposal.view(conn, record, True), work


async def start(ws, request, body):
    """Hand the run to the service before responding, so closing the page does not end it."""
    require_local(request)
    lock = (chai_home() / "propose.lock").open("a")
    try:
        with reserving(ws.helper) as run_id:
            shown, work = await asyncio.to_thread(_reserve, ws, request, body, lock, run_id)
            if work:
                task = asyncio.create_task(_run(ws, shown["id"], body, work, lock))
                ws.helper.proposing = (shown["id"], task)
                lock = None
            return shown
    finally:
        if lock:
            lock.close()


def _current(conn, run_id, generation):
    """The record of a run nobody stopped, or None, also after a restore."""
    record = proposal.load(conn)
    if (
        record
        and (record["id"], record["state"]) == (run_id, "running")
        and proposal.generation(conn) == generation
    ):
        return record


def _check(ws, run_id, generation, ready, body):
    """Raise when the run may not go on, or when its text changed before it was sent."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        record = _current(conn, run_id, generation)
        if blocked := _blocked(ws, conn) or (not record and "unavailable"):
            raise _error(blocked)
        if ready and record["basis"] != proposal.preview(conn)["basis"]:
            raise _error("changed")
        if ready:
            check_yes(conn, ws, body)


async def _run(ws, run_id, body, work, lock):
    """Own the child until it answered, and keep a checked answer or the reason for none."""
    sent, generation, (model, effort) = work
    data = {
        "provider": body.provider,
        "account": body.login_version,
        "permission": body.provider,
        "exact_login": True,
        "model": model,
        "effort": effort,
        "sent": sent,
    }
    result = None
    try:
        async with (
            asyncio.timeout(TIMEOUT),
            run_child(body.provider, encode(data).encode(), "propose") as child,
        ):
            reply = await exchange(
                child,
                lambda ready: asyncio.to_thread(_check, ws, run_id, generation, ready, body),
                ws.helper,
                AiRun(
                    purpose="propose_searches", program=body.provider, model=model, effort=effort
                ),
            )
        if "code" in reply:
            result = {"code": known_code(reply["code"]), "reset": reply.get("reset")}
        else:
            searches, problems = proposal.check(reply["proposal"])
            if searches:
                result = {
                    "state": "ready",
                    "searches": searches,
                    "near_titles": proposal.near_titles(reply["proposal"]),
                }
            else:
                result = {"code": "unusable_answer" if problems else "no_searches"}
    except DomainError as error:
        result = {"code": error.code}
    except TimeoutError:
        result = {"code": "timeout"}
    except ValueError, RecursionError, KeyError:
        result = {"code": "unusable_answer"}
    except OSError, sqlite3.Error:
        result = {"code": "unavailable"}
    finally:
        try:
            if result:
                await asyncio.to_thread(_finish, ws, run_id, generation, result)
        finally:
            ws.helper.proposing = None
            lock.close()


def _finish(ws, run_id, generation, result):
    """Store how the run ended, never over a stopped run or a restored workspace."""
    with ws.db.transaction() as conn:
        record = _current(conn, run_id, generation)
        if not record:
            return
        if ws.helper.stopping.is_set() and "state" not in result:
            result = {"state": "stopped", "code": "restarted"}
        record |= {"state": "failed", "ended_at": now()} | result
        if record["state"] == "ready":
            record["searches_from"] = record["basis"]
        proposal.save(conn, record)


def stop(ws, request, body):
    """Stop the named run. Its id keeps an old page from stopping a later one."""
    return _end(ws, request, body, "stop asking for searches", "stopped")


def close(ws, request, body):
    """Forget the searches once the person decided about them."""
    return _end(ws, request, body, "close a proposal", "closed")


def _end(ws, request, body, action, state):
    """Move the named proposal on, if it is still the last one and in the right state."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, action)
        record = proposal.load(conn)
        if (
            not record
            or record["id"] != body.proposal_id
            or (state == "stopped") != _running(owned_runs(ws.helper), record)
        ):
            raise _error("changed")
        record |= {"state": state, "ended_at": now()}
        if state == "closed":
            record["searches"] = []
        proposal.save(conn, record)
        return proposal.view(conn, record, False)
