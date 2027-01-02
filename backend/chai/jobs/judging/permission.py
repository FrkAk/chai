"""The owner's one yes for a harness and its account, for all that chai asks it."""

import json

from pydantic import Field, model_validator

from ...access import GENERATION, check_owner
from ...common import encode, new_id, now
from ...errors import DomainError
from ...models import Harness, Input
from ...store import events
from ...store.operations import SET_SETTING, withdrawal
from . import account_key, cancel_handouts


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


def _generation(conn):
    """The number that every restore raises."""
    return conn.execute(f"SELECT {GENERATION}").fetchone()[0]


def _saved(conn, provider):
    """The yes for this harness, whoever is signed in now.

    An older yes to job checks counts as well, since the same kind of text goes. One to company
    searches does not: it names far less.
    """
    if yes := _setting(conn, "harnesses").get(provider):
        return yes
    checks = _setting(conn, "matching").get("allowed", {})
    if (
        checks.get("provider") != provider
        or not checks.get("account")
        or checks.get("generation") != _generation(conn)
    ):
        return None
    yes = {"account": checks["account"], "at": checks["at"]}
    # Older job checks did not always know the workspace.
    place = _workspace(provider, checks)
    return yes | {"workspace": place} if place else yes


def read(conn, provider, login):
    """The yes for this harness, and whether it covers who is signed in now."""
    yes = _saved(conn, provider)
    if not yes:
        return None
    now_in = login.get("account") or None, _workspace(provider, login)
    covers = (yes["account"], yes.get("workspace", now_in[1])) == now_in
    signed_in = login.get("state") == "signed_in"
    return {"account": yes["account"], "at": yes["at"], "current": signed_in and covers}


def for_checks(conn, old, provider, stamp):
    """What job checks go by: ``old`` while it has the account of the yes, else a new permission.

    A new one ends what the old one handed out. Its ID tells a runner to look at the sign-in again.
    """
    yes = _saved(conn, provider)
    if not yes:
        raise DomainError(409, "permission", "Allow this harness with this account first.")
    if not yes["account"]:
        raise DomainError(
            409,
            "account_unknown",
            "Job checks need to see the account. Update the harness or sign in again.",
        )
    if old.get("provider") not in (None, provider):
        # A yes from before this version stood only here.
        kept = {old["provider"]: _saved(conn, old["provider"])}
        saved = encode(kept | _setting(conn, "harnesses"))
        conn.execute(SET_SETTING, ("harnesses", saved, stamp))
    place = yes.get("workspace")
    mismatch = conn.execute(
        "SELECT json_extract(data,'$.changed_permission')=? FROM settings "
        "WHERE key='matching_runtime'",
        (old.get("id"),),
    ).fetchone()
    if (
        (old.get("provider"), old.get("account")) == (provider, yes["account"])
        and _workspace(provider, old) == place
        and not (mismatch and mismatch[0])
    ):
        return old
    new = {
        "provider": provider,
        "account": yes["account"],
        "generation": _generation(conn),
        "id": new_id(),
        "at": stamp,
    }
    if place:
        new["workspace"] = place
    # A new permission must not be a way round a limit until the next reading.
    key = f"$.{provider}"
    conn.execute(
        "UPDATE settings SET data=json_set(data,?,?),version=version+1,updated_at=? "
        "WHERE key='ai_plan' AND json_extract(data,?)=?",
        (key + ".grant", new["id"], stamp, key + ".account", account_key(new)),
    )
    # What a runner said of a harness belongs to the sign-in it had then.
    conn.execute(
        "UPDATE settings SET data=json_remove(data,'$.reports') WHERE key='matching_runtime'"
    )
    cancel_handouts(conn)
    return new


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
            if _setting(conn, "lookups").get("grant", {}).get("provider") == body.provider:
                conn.execute(SET_SETTING, ("lookups", "{}", stamp))
        conn.execute(SET_SETTING, ("harnesses", encode(saved), stamp))
        checks = _setting(conn, "matching")
        old = checks.get("allowed", {})
        if old.get("provider") == body.provider:
            if not body.allowed:
                # The ticks under Facts about me end with the yes.
                checks = checks | {"allowed": {}, "facts": [], "enabled": False}
                cancel_handouts(conn)
            elif body.account:
                # A permission from before this version holds the ticked lines itself.
                ticked = {"facts": old.get("facts", [])} | checks
                checks = ticked | {"allowed": for_checks(conn, old, body.provider, stamp)}
            if checks["allowed"] != old:
                conn.execute(SET_SETTING, ("matching", encode(checks), stamp))
        kind = "harness_allowed" if body.allowed else "harness_taken_back"
        events.record(conn, kind, ("settings", "harnesses"), {"provider": body.provider})
    if ws.helper:
        ws.helper.retry()
