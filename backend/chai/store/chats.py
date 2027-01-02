"""Chat history shared by Desk and Profile. The caller checks access and permission.

The key is an application id or None for Profile. SQL IS matches both, including NULL.
"""

import json

from ..common import check_version, encode, new_id, now
from ..errors import conflict, missing
from . import events
from .db import STOP_CHAT


def current(conn, key):
    """The version survives deletion, so an old window cannot add to a new talk."""
    return conn.execute("SELECT * FROM chats WHERE application_id IS ?", (key,)).fetchone() or {
        "version": 0,
        "permission": None,
        "kept": "{}",
    }


def talks(db):
    """The IDs of the talks at a harness that chats still continue."""
    rows = db.all("SELECT permission->>'$.talk.id' AS id FROM chats WHERE json_valid(permission)")
    return {row["id"] for row in rows}


def saved_talk(conn, key):
    """What chai knows of the talk at a harness that this chat continues, or None."""
    return json.loads(current(conn, key)["permission"] or "{}").get("talk")


def keep_talk(conn, key, message_id, talk, *, started=False):
    """Only the answer being written changes the talk. One that ended meanwhile stays ended."""
    conn.execute(
        "UPDATE chats SET permission=json_set(permission,'$.talk',json(?)) "
        "WHERE application_id IS ? AND (? OR permission->>'$.talk.id'=?) AND EXISTS "
        "(SELECT 1 FROM chat_messages m WHERE m.id=? AND m.chat_key=chats.chat_key "
        "AND m.state='writing')",
        (encode(talk), key, started, talk["id"], message_id),
    )


def end_talks(conn, *, desk=True):
    """The next message starts a new talk. The clean-up deletes those that no chat names.

    What the Desk never sends, such as a wish, ends only the one of Profile.
    """
    conn.execute(
        "UPDATE chats SET permission=json_remove(permission,'$.talk') "
        "WHERE (? OR application_id IS NULL) AND json_valid(permission)",
        (desk,),
    )


def leave_talk(conn, key):
    """The clean-up deletes the talk at the harness. What is left tells which messages a new talk
    may begin with, should the person write again.
    """
    conn.execute(
        "UPDATE chats SET permission=json_remove(permission,'$.talk.id','$.talk.used') "
        "WHERE application_id IS ? AND json_valid(permission)",
        (key,),
    )


def advance_profile(conn):
    """A previous Clear must not remove a new answer, decision or chance to undo."""
    conn.execute("UPDATE chats SET version=version+1 WHERE application_id IS NULL")


def keep_profile_local(conn, *, desk=True):
    """Keep earlier turns on screen only, even if a chat change already hid the deleted record."""
    conn.execute(
        "UPDATE chat_messages SET parts=json_set(parts,'$[0].kind','local') "
        "WHERE application_id IS NULL AND by='chai' AND parts->>'$[0].kind'='sources'"
    )
    end_talks(conn, desk=desk)
    # A late reply must not reopen the talk after a deletion.
    if conn.execute(STOP_CHAT + " AND application_id IS NULL").rowcount:
        advance_profile(conn)


def save_settings(conn, key, values):
    """Save a new attempt's version in values["turn"] in the transaction that reserves it.

    A switch advances the version but keeps the running attempt's turn.
    """
    conn.execute(
        "INSERT INTO chats(application_id,permission) VALUES(?,?) ON CONFLICT(chat_key) "
        "DO UPDATE SET permission=excluded.permission,version=version+1",
        (key, encode(values)),
    )


def messages(conn, key):
    """Return both sides in the order they were written."""
    return conn.execute(
        "SELECT * FROM chat_messages WHERE application_id IS ? ORDER BY number", (key,)
    ).fetchall()


def delivery(row):
    """Before release nothing went. After release only a receipt settles delivery."""
    if row["delivered"]:
        return True
    if row["code"] == "not_delivered":
        return False
    return None


def record(conn, key, kind, message_id=None):
    """Put the event on the right timeline without any words from the talk."""
    events.record(
        conn,
        kind,
        subject=("profile", "profile") if key is None else None,
        application_id=key,
        job_id=events.application_job(conn, key) if key is not None else None,
        payload={"message_id": message_id} if message_id else None,
    )


def clear(conn, key, version):
    """Forget the talk and which drafts were kept."""
    check_version(current(conn, key), version)
    conn.erase("DELETE FROM chat_messages WHERE application_id IS ?", (key,))
    conn.execute(
        "UPDATE chats SET version=version+1,permission=NULL,kept='{}' WHERE application_id IS ?",
        (key,),
    )
    record(conn, key, "chat_cleared")


def reserve(
    conn, key, message_id, *, text, as_sent, provider, model, question_id=None, retry_id=None
):
    """Append a pair, replacing only an unsent pair in the same conversation. Return its number."""
    if retry_id:
        retry = conn.execute(
            "SELECT number,delivered,code FROM chat_messages "
            "WHERE application_id IS ? AND id=? AND by='person'",
            (key, retry_id),
        ).fetchone()
        if not retry or delivery(retry) is not False:
            conflict("Choose the unsent message again.")
        conn.execute(
            "DELETE FROM chat_messages WHERE application_id IS ? AND number IN (?,?)",
            (key, retry["number"], retry["number"] + 1),
        )
    number = conn.execute(
        "SELECT coalesce(max(number),0)+1 FROM chat_messages WHERE application_id IS ?", (key,)
    ).fetchone()[0]
    common = (key, now(), provider, model, question_id)
    conn.executemany(
        "INSERT INTO chat_messages(id,number,by,text,as_sent,state,code,application_id,"
        "created_at,provider,model,question_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                retry_id or new_id(),
                number,
                "person",
                text,
                as_sent,
                "complete",
                "not_delivered",
                *common,
            ),
            (message_id, number + 1, "chai", "", "", "writing", None, *common),
        ],
    )
    record(conn, key, "chat_started", message_id)
    return number


def check_active(conn, key, message_id, turn):
    """A stop, restore, or newer attempt wins over a late result."""
    if not conn.execute(
        "SELECT 1 FROM chat_messages m JOIN chats c USING(chat_key) "
        "WHERE m.id=? AND m.application_id IS ? AND json_extract(c.permission,'$.turn')=? "
        "AND (m.state='writing' OR m.checking IS NOT NULL)",
        (message_id, key, turn),
    ).fetchone():
        raise InterruptedError


def release(conn, key, message_id):
    """Delivery becomes uncertain in the same transaction that allows sending."""
    conn.execute(
        "UPDATE chat_messages SET code=NULL WHERE application_id IS ? "
        "AND number=(SELECT number-1 FROM chat_messages WHERE id=? AND application_id IS ?)",
        (key, message_id, key),
    )


def delivered(db, key, message_id):
    """Only the child's completed write makes this pair part of later prompts."""
    db.execute(
        "UPDATE chat_messages SET delivered=1 WHERE application_id IS ? "
        "AND number=(SELECT number-1 FROM chat_messages WHERE id=? AND application_id IS ?)",
        (key, message_id, key),
    )


def save(conn, key, message_id, *, state, code, text, as_sent, parts, checking=None):
    """Publish a checked snapshot. On interruption keep the last published words."""
    if state == "stopped":
        changed = conn.execute(
            "UPDATE chat_messages SET state='stopped',code=? "
            "WHERE id=? AND application_id IS ? AND state='writing'",
            (code, message_id, key),
        )
    else:
        changed = conn.execute(
            "UPDATE chat_messages SET text=?,as_sent=?,state=?,code=?,parts=?,checking=? "
            "WHERE id=? AND application_id IS ? AND state='writing'",
            (text, as_sent, state, code, encode(parts), checking, message_id, key),
        )
    if changed.rowcount and state != "writing":
        if key is None:
            advance_profile(conn)
        record(conn, key, "chat_" + state, message_id)


def snapshot(conn, key, message_id, stop_version=None):
    """Read or stop only the named answer in this conversation."""
    if stop_version is not None:
        check_version(current(conn, key), stop_version)
        if conn.execute(
            STOP_CHAT + " AND id=? AND application_id IS ?", (message_id, key)
        ).rowcount:
            if key is None:
                advance_profile(conn)
            record(conn, key, "chat_stopped", message_id)
    row = conn.execute(
        "SELECT * FROM chat_messages WHERE id=? AND application_id IS ? AND by='chai'",
        (message_id, key),
    ).fetchone()
    if not row:
        missing("Answer")
    return row
