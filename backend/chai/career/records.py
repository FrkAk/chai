"""Row helpers of the career area: settings rows, entry and highlight records, and
what an agent token may read of them."""

from __future__ import annotations

import json
import re
from typing import get_args

from pydantic import BaseModel

from ..access import readable
from ..actors import current_actor
from ..common import decode_record, encode, now
from ..errors import missing
from .employers import job_words
from .models import Employment


def _fact(conn, table, record_id, label):
    """The row of ``table`` (as in readable) the current actor may read; 404 ``label`` otherwise."""
    row = conn.execute(
        f"SELECT * FROM {table} WHERE id=? AND {readable(table)}", (record_id,)
    ).fetchone()
    if row is None:
        missing(label)
    return dict(row)


def with_sources(db, records):
    """Include the original CV lines only in the owner's full highlight reads."""
    if records and current_actor().label == "owner":
        by_id = {record["id"]: record for record in records}
        sources = db.all(
            f"SELECT key,data FROM settings WHERE key IN ({','.join('?' * len(by_id))})",
            tuple("cv_source:" + key for key in by_id),
        )
        for source in sources:
            by_id[source["key"].removeprefix("cv_source:")]["cv_source"] = json.loads(
                source["data"]
            )
    return records


_INTERNSHIP = re.compile(
    r"\binterns?(?:hips?)?\b|praktik(?:um|ant(?:in)?)\b|\bco-op\b", re.IGNORECASE
)
_STUDENT_JOB = re.compile(
    r"\bwerkstud|\bhiwi\b|\bwissenschaftliche hilfskraft\b"
    r"|(?<!phd )(?<!doctoral )\bstudent(?:in|ische[nrs]?)?\b"
    r"(?! (?:advis|affairs|counsel|success|service|support))"
    r"|\b(?:master|bachelor|diplom)(?:and(?:in)?\b|arbeit\b|'?s?[ -]thesis\b)",
    re.IGNORECASE,
)


def employment_of(row, metadata) -> Employment:
    """What a job was: as the person said, else as its title says."""
    if (stated := metadata.get("employment_kind")) in get_args(Employment):
        return stated
    title = job_words(row["title"], row["organization"])
    if _STUDENT_JOB.search(title):
        return "student_job"
    return "internship" if _INTERNSHIP.search(title) else "work"


def _entry(row, fields=("metadata", "dates", "skills")):
    """A career entry row as returned by reads."""
    row = decode_record(row, fields)
    row["verified"] = bool(row["verified"])
    row["separate"] = bool(row.get("separate"))
    if "visible_job" in row:
        row["job_id"] = row.pop("visible_job")
    if row["kind"] == "experience" and "metadata" in row:
        row["employment"] = employment_of(row, row["metadata"])
    return row


def _highlight(row, *, full=True):
    """A highlight row as returned by reads."""
    row = decode_record(row, ["metadata"]) if full else dict(row)
    row["career_id"] = row.pop("knowledge_id")
    if not full:
        row["text_preview"] = row.pop("text")[:240]
    row["approved"] = bool(row["approved"])
    row["always_include"] = bool(row["always_include"])
    return row


def values(value):
    if isinstance(value, BaseModel):
        return value.model_dump(exclude_unset=True)
    return dict(value)


def _setting(conn, key, default):
    row = conn.execute("SELECT * FROM settings WHERE key=?", (key,)).fetchone()
    return (
        {"data": json.loads(row["data"]), "version": row["version"]}
        if row
        else {"data": default, "version": 0}
    )


def _write_setting(conn, key, data, version):
    conn.execute(
        "INSERT INTO settings(key,data,version,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET data=excluded.data,version=excluded.version,updated_at=excluded.updated_at",
        (key, encode(data), version, now()),
    )
