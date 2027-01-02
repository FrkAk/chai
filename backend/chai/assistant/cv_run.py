"""Release one CV to one local subscription for the lifetime of the owner's request."""

import asyncio
import fcntl
import json
import sqlite3
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from .. import ai_runs
from ..access import check_owner
from ..actors import current_actor
from ..common import encode
from ..errors import DomainError
from ..home import chai_home
from ..local_address import NAME
from ..models import Harness, Input
from .cv_contacts import CVSource, approved
from .helper import run_child

TIMEOUT = 300
CV_TIMEOUT = 900
MESSAGES = {
    "login_check_failed": "Chai could not check your sign-in. Your CV was not sent.",
    "automation_paused": "Chai is paused. Resume it before reading your CV.",
    "signed_out": "Sign in with your subscription first.",
    "account_changed": "The account changed. Check the sign-in again.",
    "not_installed": "Install this harness first.",
    "update_required": "Update this harness first.",
    "pending_quota": "You reached your plan limit.",
    "codex_warning": "Codex reported a warning. Check your Codex settings before trying again.",
    "model_unavailable": "Your account does not have this model. Choose another in Settings.",
    "unusable_answer": "The AI returned no usable answer.",
    "timeout": "Reading the CV took too long.",
    "interrupted": "Reading your CV was interrupted. Start the read again when you reopen chai.",
    "already_reading": "Chai is already reading a CV.",
    "unavailable": "Chai cannot read a CV here right now.",
}


class RunLogin(Input):
    """The sign-in that the page names for a run."""

    provider: Harness
    account: str | None = Field(
        pattern=r"\S",
        max_length=500,
        description="Account shown before this run. Explicit null states that none was shown.",
    )
    login_version: str | None = Field(
        pattern="^[0-9a-f]{64}$",
        description="The login_version shown with the account, or null if none was shown.",
    )


class CVRead(RunLogin, CVSource):
    sent: str = Field(min_length=1, max_length=800000)
    model: str | None = Field(
        max_length=60,
        description="Model shown before allowing this run. Use the default from preparation if none was chosen.",
    )
    effort: ai_runs.Effort | None = Field(
        description="Effort shown before allowing this run. Use the default from preparation if none was chosen."
    )
    allow_once: Literal[True]

    @field_validator("allow_once", mode="before")
    @classmethod
    def explicit(cls, value):
        """Refuse the integer 1, which compares equal to True."""
        if value is not True:
            raise ValueError("Allow this run once.")
        return value


def known_code(code):
    """The code a screen has words for, in place of a sign-in detail or a diagnostic."""
    if code in {"pending_login", "unsupported_login", "keyring_unavailable"}:
        return "signed_out"
    return code if code in MESSAGES else "unusable_answer"


def _error(code, details=None):
    """Keep all diagnostics and model text out of HTTP errors."""
    code = known_code(code)
    return DomainError(409, code, MESSAGES[code], details)


def _allowed(ws, request):
    """Recheck the credential and holds without holding a transaction across a run."""
    if ws.helper and ws.helper.stopping.is_set():
        raise _error("interrupted")
    if not ws.helper or ws.maintenance or ws.demo:
        raise _error("unavailable")
    with ws.db.connect() as conn:
        check_owner(ws, conn, request, "read a CV")
        hold = ws.discovery.providers.hold(connection=conn)
        if hold == "automation_paused":
            raise _error(hold)
        if hold:
            raise _error("unavailable")


def _chosen(ws, body):
    """The model and the effort the person allowed for reading this CV."""
    with ws.db.connect() as conn:
        return ai_runs.allowed(conn, "read_cv", body)


async def exchange(child, check, helper, run, *, on_text=None, on_sent=None, on_talk=None):
    """Release ``child`` once it checked the account, and return its answer.

    ``check(ready)`` runs at least every 0.1 seconds and raises when the run may not go on;
    ``ready`` is true just before the release. ``helper`` counts ``run`` once it was released.
    ``on_talk`` gets the ID of a saved talk and the tokens used in it, before the answer.
    """
    answer = asyncio.create_task(child.stdout.readline())
    try:
        # Keep stdin open. Its end stops the child even when the service is killed.
        while True:
            # A pause may precede a line that came during the check. The next check sees it.
            done, _ = await asyncio.wait((answer,), timeout=0.1)
            reply = answer.result() if done else None
            if reply == b"started\n":
                # The prompt has already gone, even if permission ends during this check.
                helper.begin(run)
                if on_sent:
                    await asyncio.to_thread(on_sent)
                answer = asyncio.create_task(child.stdout.readline())
                continue
            needs_permission = reply in (b"ready\n", b"check\n")
            await check(needs_permission)
            if reply is None:
                continue
            if needs_permission:
                # Text runs report the completed write separately, after permission.
                if reply == b"ready\n":
                    helper.begin(run)
                child.stdin.write(b"+")
            elif "used" in (message := json.loads(reply)):
                await asyncio.to_thread(helper.end, run.purpose, message["used"])
            elif on_talk and "talk" in message:
                await asyncio.to_thread(on_talk, message["talk"])
            elif on_text and "delta" in message:
                on_text(message["delta"])
            elif await child.wait():
                raise _error("unusable_answer")
            else:
                return message
            answer = asyncio.create_task(child.stdout.readline())
    finally:
        answer.cancel()
        # The program ends first: the count may have to wait for the database.
        child.stdin.close()
        await asyncio.to_thread(helper.end, run.purpose)
        await asyncio.gather(answer, return_exceptions=True)


async def _read(ws, request, body):
    """Stop promptly on disconnect, revocation, maintenance or cancellation."""
    model, effort = await asyncio.to_thread(_chosen, ws, body)
    disconnected = asyncio.create_task(request.receive())

    async def check(ready):
        """Follow the permission and the connection."""
        await asyncio.to_thread(_allowed, ws, request)
        if disconnected.done():
            raise _error("unavailable")
        if ready:
            ws.ai.check_login(body)

    try:
        await asyncio.to_thread(ws.ai.read, False, ws.demo)
        ws.ai.check_login(body)
        data = {
            "provider": body.provider,
            "account": body.login_version,
            "permission": body.provider,
            "exact_login": True,
            "model": model,
            "effort": effort,
            "text": body.text,
            "sent": body.sent,
        }
        async with run_child(body.provider, encode(data).encode()) as child:
            run = ai_runs.AiRun(
                purpose="read_cv", program=body.provider, model=model, effort=effort
            )
            return await exchange(child, check, ws.helper, run)
    finally:
        disconnected.cancel()
        await asyncio.gather(disconnected, return_exceptions=True)


async def read(ws, request, body):
    """One reader per chai home, independent of job checks and their permissions."""
    require_local(request)
    try:
        async with asyncio.timeout(CV_TIMEOUT):
            await asyncio.to_thread(_allowed, ws, request)
            with (chai_home() / "cv.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise _error("already_reading") from None
                helper = ws.helper
                if not helper:
                    raise _error("unavailable")
                helper.reading = True
                try:
                    values, cited = await asyncio.to_thread(approved, ws, body)
                    reply = await _read(ws, request, body)
                finally:
                    helper.reading = False
    except TimeoutError:
        raise _error("timeout") from None
    except sqlite3.Error:
        raise _error("unavailable") from None
    except OSError, ValueError:
        raise _error("unusable_answer") from None
    if "code" in reply:
        raise _error(reply["code"], {"reset": reply["reset"]} if reply.get("reset") else None)
    reply["profile"]["values"].update(values)
    reply["profile"]["lines"] = sorted(cited.union(reply["profile"]["lines"]))
    return reply


def require_local(request):
    """Permit only requests from this computer to its own loopback address."""
    local = ("127.0.0.1", "::1", "localhost", NAME)
    # A reverse proxy on this computer may replace both the peer and Host.
    origin = request.headers.get("origin") if current_actor().kind == "owner" else None
    if (
        not request.client
        or request.client.host not in ("127.0.0.1", "::1")
        or request.url.hostname not in local
        or (origin and urlsplit(origin).hostname not in local)
    ):
        raise DomainError(409, "unavailable", "Open chai on the computer it runs on to do this.")
