"""The owner's one yes for a harness and its account, for all that chai asks it."""

import json

from pydantic import Field, model_validator

from ...access import GENERATION, check_owner
from ...common import encode, now
from ...errors import DomainError
from ...models import Harness, Input
from ...store import events
from ...store.operations import SET_SETTING, withdrawal
from . import cancel_handouts


class HarnessPermission(Input):
    """A yes names the sign-in that stood in the question."""

    provider: Harness
    allowed: bool = Field(strict=True)
    account: str | None = Field(default=None, pattern=r"\S", max_length=500)
    login_version: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_fields(self):
        """An account left out is a mistake. Explicit null says that none was shown."""
        if self.allowed and not {"account", "login_version"} <= self.model_fields_set:
            raise ValueError("Send the account and login_version shown in the question.")
        return self


def _setting(conn, key):
    """The saved data, or nothing."""
    row = conn.execute("SELECT data FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else {}


def _workspace(provider, login):
    """A Codex workspace is an account. For Antigravity the field names what starts with it."""
    return None if provider == "antigravity" else login.get("workspace")


def read(conn, provider, login):
    """The yes for this harness, and whether it covers who is signed in now.

    A yes to job checks counts as well, since the same kind of text goes. One to company searches
    does not: it names far less.
    """
    signed_in = login.get("state") == "signed_in"
    now_in = login.get("account") or None, _workspace(provider, login)
    yes = _setting(conn, "harnesses").get(provider)
    if not yes:
        checks = _setting(conn, "matching").get("allowed", {})
        generation = conn.execute(f"SELECT {GENERATION}").fetchone()[0]
        if (
            checks.get("provider") == provider
            and checks.get("account")
            and checks.get("generation") == generation
        ):
            # Older job checks did not always know the workspace.
            place = _workspace(provider, checks) or now_in[1]
            yes = {"account": checks["account"], "workspace": place, "at": checks["at"]}
    if not yes:
        return None
    covers = signed_in and (yes["account"], yes["workspace"]) == now_in
    return {"account": yes["account"], "at": yes["at"], "current": covers}


def not_allowed():
    """The same refusal for each run and chat, before its start and before its text goes."""
    return DomainError(409, "permission", "Allow this harness with this account first.")


def check_yes(conn, ws, body):
    """Refuse a run if the sign-in changed or the owner's one yes does not cover it."""
    yes = read(conn, body.provider, ws.ai.check_login(body))
    if not yes or not yes["current"]:
        raise not_allowed()


def update(ws, request, body):
    """Save the yes for the account in the question, or take it back with all that rests on it."""
    if body.allowed:
        ws.ai.read(False, ws.demo)
    with withdrawal(ws.db), ws.db.transaction() as conn:
        check_owner(ws, conn, request, "allow a harness")
        stamp, saved = now(), _setting(conn, "harnesses")
        if body.allowed:
            if hold := ws.discovery.providers.hold(connection=conn):
                raise DomainError(
                    409, hold, "You cannot allow a harness in a demo, during recovery or a pause."
                )
            login = ws.ai.check_login(body)
            if login["account_unanswered"]:
                raise DomainError(
                    409, "login_check_failed", "Chai could not check your sign-in. Try again."
                )
            place = _workspace(body.provider, login)
            saved[body.provider] = {"account": body.account, "workspace": place, "at": stamp}
        else:
            saved.pop(body.provider, None)
            checks = _setting(conn, "matching")
            if checks.get("allowed", {}).get("provider") == body.provider:
                del checks["allowed"]
                checks["enabled"] = False
                conn.execute(SET_SETTING, ("matching", encode(checks), stamp))
                cancel_handouts(conn)
            if _setting(conn, "lookups").get("grant", {}).get("provider") == body.provider:
                conn.execute(SET_SETTING, ("lookups", "{}", stamp))
        conn.execute(SET_SETTING, ("harnesses", encode(saved), stamp))
        kind = "harness_allowed" if body.allowed else "harness_taken_back"
        events.record(conn, kind, ("settings", "harnesses"), {"provider": body.provider})
    if ws.helper and not body.allowed:
        ws.helper.retry()
