"""Automatic job judging."""

import hashlib
from datetime import datetime, timedelta
from typing import Literal

from ...common import encode

DAY = 24 * 60
MAX_AD_AGE_DAYS = 14
ANSWER_FORM = 1
# How long the CLI may read one job. Shorter than the 10 minutes after which a runner that asks
# for nothing counts as gone (settings.py, assistant/helper.py).
CHECK_SECONDS = 300
# The run folder of each agent. So many read a job at the same time, one job each.
CHECK_FOLDERS = ("match", "match-2", "match-3")

# The exit status of ``chai match`` while another one runs on this computer.
BUSY = 5
OUTDATED = (
    "chai match and the running chai are of different versions. Restart chai after an update, "
    "then start chai match again."
)
Refusal = Literal[
    "schema_rejected",
    "tool_violation",
    "validation",
    "verdict_rows",
    "verdict_reason",
    "reason_too_long",
    "posting_incomplete",
    "quote_not_found",
]
ReportState = Literal[
    "ready",
    "account_changed",
    "pending_login",
    "codex_warning",
    "pending_quota",
    "model_unavailable",
    "cli_missing",
    "failed",
    "unsent",
]


def after(stamp, minutes):
    """Shift a UTC timestamp without dropping its fractional digits."""
    return (datetime.fromisoformat(stamp) + timedelta(minutes=minutes)).isoformat(
        timespec="microseconds"
    )


def account_digest(permission: str, account: str) -> str:
    """Compare a login outside the service without giving the matching token its name."""
    return hashlib.sha256((permission + account).encode()).hexdigest()


def login_id(account: str, workspace: str | None) -> str:
    """What is compared of a login: the address, with the digest of its workspace if chai knows it."""
    return f"{account}\n{workspace}" if workspace else account


def login_of(grant):
    """The sign-in of a job check permission, as a check compares it."""
    # For Antigravity this field of an older permission names what starts with it, no account.
    place = None if grant["provider"] == "antigravity" else grant.get("workspace")
    return login_id(grant["account"], place)


def account_key(grant, plan=None):
    """Tell the accounts of a program apart without keeping a name beyond its permission."""
    key = login_of(grant)
    if plan and plan.group:
        key = encode([key, plan.group])
    return account_digest(grant["provider"], key)


def login_version(permission, login):
    """Bind the permission to whatever is known, including a workspace without an address."""
    identity = login_id(login.get("account") or "", login.get("workspace"))
    return account_digest(permission, identity) if identity else None


def login_ids(account: str, workspace: str | None, permission: str | None = None) -> set[str]:
    """What a permission for this login can hold. One without a workspace covers any of them."""
    ids = {account, login_id(account, workspace)}
    return {account_digest(permission, one) for one in ids} if permission else ids


def matches_login(login, account, permission, *, exact):
    """Only job permissions can cover an address across workspaces."""
    if exact:
        return (account or None) == login_version(permission, login)
    current = login.get("account") or ""
    return (account or "") in login_ids(
        current, login.get("workspace"), permission if current else None
    )


def note_overtaken(conn, job_id, runner):
    """Remember that a change, not the AI program, left the job's last check without an opinion,
    if ``runner`` still has the job."""
    conn.execute(
        "UPDATE settings SET data=json_set(data,?1,(SELECT max(value->>0) "
        "FROM json_each(data,'$.started') WHERE value->>1=?2)) "
        "WHERE key='matching_runtime' AND json_extract(data,?3)=?4",
        (f'$.overtaken."{job_id}"', job_id, f'$.pending."{job_id}"[0]', runner),
    )


def cancel_handouts(conn):
    """Refuse the answers to all jobs handed out so far, whose checks stay counted, and forget
    which jobs the owner asked to check.

    ``cancelled`` tells chai's helper to stop its run (assistant/helper.py).
    """
    for job_id, runner in conn.execute(
        "SELECT p.key,p.value->>0 FROM settings s,json_each(s.data,'$.pending') p "
        "WHERE s.key='matching_runtime'"
    ).fetchall():
        note_overtaken(conn, job_id, runner)
    conn.execute(
        "UPDATE settings SET data=json_set(data,'$.pending',json('{}'),'$.asked',json('{}'),"
        "'$.cancelled',coalesce(json_extract(data,'$.cancelled'),0)+1) "
        "WHERE key='matching_runtime' AND (json_extract(data,'$.pending')<>'{}' "
        "OR json_extract(data,'$.asked')<>'{}')"
    )
