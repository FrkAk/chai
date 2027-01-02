"""One owner's live text answer. The caller owns permission and keeps the answer for replay."""

import asyncio
import fcntl
import json
import sqlite3
import time
from contextlib import contextmanager

from ..access import check_owner
from ..ai_runs import AiRun, held
from ..common import new_id
from ..errors import DomainError
from ..home import chai_home, run_folder
from ..jobs.judging import login_id, login_version, permission
from . import detection
from .adapters import SERVICES, service
from .cv_run import TIMEOUT, exchange, known_code, require_local
from .helper import run_child

MESSAGES = {
    "busy": "Chai is busy with another request. Try again in a moment.",
    "unavailable": "Chai cannot ask here right now. Check that you are using the local dashboard and that automation can run.",
    "not_installed": "Install the harness and try again.",
    "signed_out": "Sign in with your subscription and try again.",
    "account_changed": "The account changed. Check the sign-in again.",
    "login_check_failed": "Chai could not check your sign-in. Check your connection and try again.",
    "update_required": "Update the harness and try again.",
    "pending_quota": "Check your plan limit and try again later.",
    "model_unavailable": "Choose another model in Settings under AI and try again.",
    "timeout": "The agent took too long. Try again.",
    "unusable_answer": "The agent returned no usable answer. Try again.",
    "automation_paused": "Resume automation before asking again.",
    "session_gone": "The harness does not have this talk any more. Try again.",
}


ANSWER_CODES = MESSAGES.keys() | {code for item in SERVICES.values() for code in item.MESSAGES}


def failure(program, code):
    """The same safe explanation for a live or stored answer."""
    messages = MESSAGES | service(program).MESSAGES if program else MESSAGES
    return messages.get(code, "Check your sign-in and what you allowed before asking again.")


@contextmanager
def _folder():
    """Only one child may use the disposable answer directory at a time."""
    with (chai_home() / "answer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DomainError(409, "busy", MESSAGES["busy"]) from None
        with run_folder("answer"):
            yield


def _allowed(ws, request, check=None, ready=False):
    """Recheck the owner, holds and any permission covering this exact text."""
    # The final permission check can also record the release, atomically with Stop.
    with ws.db.transaction() if ready else ws.db.connect() as conn:
        if not ready:
            conn.execute("BEGIN")
        check_owner(ws, conn, request, "ask for an answer")
        if hold := held(ws, conn):
            code = "automation_paused" if hold == "automation_paused" else "unavailable"
            raise DomainError(409, code, MESSAGES[code])
        if check is not None:
            check(conn, ready)


def local(request):
    """Give the same refusal for an account preview and a send from another computer."""
    try:
        require_local(request)
    except DomainError:
        raise DomainError(409, "unavailable", MESSAGES["unavailable"]) from None


async def preview(ws, request, program):
    """Show the account that will be bound to this chat permission."""
    if custom := getattr(service(program), "preview", None):
        return await custom(ws, request)
    await asyncio.to_thread(_allowed, ws, request)
    login = await asyncio.to_thread(detection.probe, program, details=True)
    if login["state"] == "signed_in" and login.get("account"):
        if program == "antigravity":
            return {
                "email": login["account"],
                "workspace_digest": login["workspace"],
                "login_version": login_version(program, login),
            }
        return login["account"]
    code = known_code(login["state"])
    if code == "unusable_answer":
        code = "login_check_failed"
    raise DomainError(409, code, failure(program, code))


async def check_workspace(ws, request, program, account):
    """Recheck the workspace just before releasing a public question."""
    if service(program).EXACT_WORKSPACE and await preview(ws, request, program) != account:
        raise DomainError(409, "account_changed", "Check the account and try again.")


def _login(account):
    """The account of a chat preview in the form that a sign-in check has."""
    login = account if isinstance(account, dict) else {"email": account}
    return {"account": login["email"], "workspace": login.get("workspace_digest")}


def identity(program, account):
    """Who a chat preview named, as the owner's yes does. New tools at the start change nothing."""
    login = _login(account)
    return [program, login["account"], permission.workspace(program, login)]


def allowed(conn, program, account):
    """Whether the owner's one yes covers the account of a chat preview."""
    yes = permission.read(conn, program, _login(account) | {"state": "signed_in"})
    return bool(yes and yes["current"])


def web_login(account):
    """Bind web searches to the same identity as the chat preview."""
    if isinstance(account, dict):
        return login_id(account["email"], account["workspace_digest"])
    return account


class Answer:
    """One run in the service event loop. Even a complete answer still needs checking."""

    def __init__(self):
        """Keep only the latest snapshot. Its number increases even on a stop with no text."""
        self.id = new_id()
        self._changed = asyncio.Event()
        self._stop = False
        self._program = None
        self._number = 0
        self._text = ""
        self._state = "waiting"
        self._code = None

    @property
    def problem(self):
        """A safe explanation when a private check has no usable result."""
        if self._state == "stopped":
            return "The check stopped."
        return failure(self._program, self._code) if self._code else None

    @property
    def outcome(self):
        """The final state and safe error code of a private structured answer."""
        return self._state, self._code

    def stop(self):
        """Ask the supervisor to end this answer at the next permission check."""
        self._stop = True

    def _publish(self, state, code=None):
        """Wake readers without letting a slow reader hold up the child."""
        self._number += 1
        self._state, self._code = state, code
        self._changed.set()
        self._changed = asyncio.Event()

    def _append(self, text):
        """Show the draft up to this point."""
        self._text += text
        self._publish("writing")

    async def events(self, after=0):
        """Yield JSON lines for this run. Replace the displayed text on each newer number."""
        while True:
            if self._number > after:
                after = self._number
                snapshot = {
                    "id": self.id,
                    "number": after,
                    "state": self._state,
                    "text": self._text,
                    "code": self._code,
                }
                if self._code:
                    snapshot["message"] = failure(self._program, self._code)
                yield json.dumps(snapshot).encode() + b"\n"
                continue
            if self._state not in ("waiting", "writing"):
                return
            await self._changed.wait()

    async def run(
        self,
        ws,
        request,
        run: AiRun,
        *,
        account,
        sent,
        check,
        background=False,
        checking=False,
        profile=False,
        on_sent=None,
        talk=None,
        on_talk=None,
    ):
        """Send an approved prompt once. The request body must already have been read.

        For Codex, account is the exact workspace preview the person agreed to.
        The caller supplies its AiRun and rechecks permission in check(conn, ready).
        A second look returns its structured proposal privately, without publishing it.
        A background run belongs to the service and survives a page reload.
        A talk names its database and, to go on, its id and used. on_talk gets both again.
        Only the release check needs to compare the preview with the current text.
        """
        if self._number:
            raise RuntimeError("This answer already started.")
        if not callable(check):
            raise TypeError("An answer requires a permission check.")
        self._program = run.program
        self._publish("waiting")
        disconnected = None if background else asyncio.create_task(request.receive())
        checked = 0
        helper = ws.helper

        def stopped():
            """A shutdown is a stop even if it also prevents the next permission check."""
            return (
                self._stop
                or (disconnected and disconnected.done())
                or (helper and helper.stopping.is_set())
            )

        async def watch(ready):
            """Check Stop on each fragment, without opening a database for each word."""
            nonlocal checked
            if ready or time.monotonic() >= checked:
                await asyncio.to_thread(_allowed, ws, request, check, ready)
                checked = time.monotonic() + 0.1
            if stopped():
                raise InterruptedError

        try:
            local(request)
            with _folder():
                await watch(False)
                data = {
                    "provider": run.program,
                    "account": account,
                    "model": run.model,
                    "effort": run.effort,
                    "sent": sent,
                    "checking": checking,
                }
                if profile:
                    data["profile_chat"] = True
                if talk:
                    data["talk"] = talk
                if run.program == "antigravity":
                    if not isinstance(account, dict) or not account.get("login_version"):
                        raise DomainError(
                            409, "account_changed", failure(run.program, "account_changed")
                        )
                    data.update(
                        permission=run.program, account=account["login_version"], exact_login=True
                    )
                elif talk and isinstance(account, dict):
                    # The run itself checks the address and the workspace just before it sends.
                    login = login_version(run.program, _login(account))
                    data.update(permission=run.program, account=login, exact_login=True)
                async with (
                    asyncio.timeout(60 if checking else TIMEOUT),
                    run_child(run.program, json.dumps(data).encode(), "answer") as child,
                ):
                    reply = await exchange(
                        child,
                        watch,
                        helper,
                        run,
                        on_text=self._append,
                        on_sent=on_sent,
                        on_talk=on_talk,
                    )
                await asyncio.to_thread(_allowed, ws, request, check)
                if stopped():
                    raise InterruptedError
                if "code" in reply:
                    code = reply["code"]
                    self._publish("failed", code if code in ANSWER_CODES else known_code(code))
                elif checking or profile:
                    proposal = reply["proposal"]
                    self._publish("complete")
                    return proposal
                else:
                    self._text = reply["proposal"]["text"]
                    self._publish("complete")
        except asyncio.CancelledError:
            self._publish("stopped")
            raise
        except InterruptedError:
            self._publish("stopped")
        except TimeoutError:
            self._publish("failed", "timeout")
        except DomainError as error:
            if stopped():
                self._publish("stopped")
            else:
                self._publish("failed", error.code)
        except OSError, sqlite3.Error, ValueError, KeyError, TypeError, RecursionError:
            self._publish("failed", "unusable_answer")
        finally:
            if disconnected:
                disconnected.cancel()
                await asyncio.gather(disconnected, return_exceptions=True)
