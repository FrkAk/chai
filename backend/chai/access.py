"""What a credential may do, checked in the caller's own transaction.

The state of tokens and grants as SQL, the owner check services repeat inside a write,
and the rows of the career record an agent token may read.
"""

from .actors import current_actor, from_columns, require_owner, token_actor
from .common import now
from .errors import DomainError

# The id of the one matching token of chai's own helper (assistant/helper.py).
HELPER = "chai-helper"
# The workspace generation: settings "generation", 0 until a rotation writes one.
GENERATION = (
    "coalesce((SELECT json_extract(data,'$.value') FROM settings WHERE key='generation'),0)"
)
# The browser sessions' generation: a logout or a password change moves it on.
SESSIONS = (
    "coalesce((SELECT json_extract(data,'$.session_generation') FROM settings WHERE key='auth'),0)"
)
# A token is ended once the workspace generation moves past the one it was made in,
# and expired from its expires_at on (the parameter is the current time).
STATE = (
    f"CASE WHEN generation<{GENERATION} THEN 'ended' "
    "WHEN expires_at<=? THEN 'expired' ELSE 'active' END"
)


def check_owner(workspace, conn, request, action):
    """Recheck the credential in case recovery or revocation intervened."""
    require_owner(action)
    actor = current_actor()
    if actor.kind == "owner" and workspace.auth.session(request):
        return
    if (
        actor.kind == "token"
        and conn.execute(
            f"SELECT 1 FROM api_tokens WHERE id=? AND kind='owner' AND generation={GENERATION} "
            "AND expires_at>?",
            (actor.id, now()),
        ).fetchone()
    ):
        return
    raise DomainError(401, "unauthorized", "Sign in or use a current key with Everything.")


def grant_actor(conn, grant):
    """The live actor of a transfer or operation grant's payload, or None once it is dead.

    A grant dies with its workspace generation and with the token that issued it
    (revoked, expired or ended). The owner session and the system issue grants without
    a token (``issuer`` None): those die with the browser sessions' generation, at a
    logout or a password change, and act as the grant's actor. A grant missing a
    stamp is dead.
    """
    current = conn.execute(f"SELECT {GENERATION},{SESSIONS}").fetchone()
    if grant.get("generation") != current[0]:
        return None
    if grant.get("issuer") is None:
        if grant.get("session") != current[1]:
            return None
        return from_columns(*(grant.get("actor") or ()))
    row = conn.execute(
        f"SELECT id,name,kind,scope,{STATE} AS state FROM api_tokens WHERE id=?",
        (now(), grant["issuer"]),
    ).fetchone()
    if row is None or row["state"] != "active":
        return None
    return token_actor(row["id"], row["name"], row["kind"], row["scope"])


# An agent token never reads a hidden entry, a hidden highlight, or a highlight or file of a
# hidden entry, nor a change to one, so withheld facts never reach a model.
_SHOWN_ENTRIES = "knowledge_id IN (SELECT id FROM knowledge WHERE visibility<>'hidden')"
_HIDDEN_ENTRY = "IN (SELECT id FROM knowledge WHERE visibility='hidden')"
_SHOWN = {
    "knowledge": "visibility<>'hidden'",
    "claims": f"visibility<>'hidden' AND {_SHOWN_ENTRIES}",
    "files": f"(knowledge_id IS NULL OR {_SHOWN_ENTRIES}) AND NOT EXISTS "
    "(SELECT 1 FROM preparation_runs r WHERE r.revision_id=document_id "
    "AND json_extract(r.snapshot,'$.photo_version') IS NOT NULL)",
}
# A deleted highlight or file is matched by the entry its event names. coalesce: an event
# without these subjects or payload keys is NULL here, and is shown.
# An answer about Profile names no subject, and may be about a hidden one.
# A refused check names the version of the person's wishes and background.
_SHOWN["events"] = (
    "e.kind NOT IN ('career_question_answered','matching_started','job_check_refused')"
    f" AND NOT coalesce(subject_type='career' AND subject_id {_HIDDEN_ENTRY}"
    " OR subject_type='highlight' AND (subject_id IN"
    f" (SELECT id FROM claims WHERE NOT ({_SHOWN['claims']}))"
    f" OR json_extract(payload,'$.career_id') {_HIDDEN_ENTRY})"
    " OR subject_type='file' AND json_extract(payload,'$.owner_type')='career'"
    f" AND json_extract(payload,'$.owner_id') {_HIDDEN_ENTRY}, 0)"
)


def readable(table):
    """SQL keeping the rows of ``table`` (knowledge, claims, files or events) the current actor
    may read."""
    return _SHOWN[table] if current_actor().is_agent else "1"
