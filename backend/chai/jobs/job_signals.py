"""Ingest signals of a job: labels and filters, never an automatic dismissal.

- ``evidence``: the facts a job states, with the values they came from;
- ``duplicate``: the earlier job this one most likely repeats, with the confidence
  of ``duplicates.score_pair`` (at least ``DEFAULT_MIN_CONFIDENCE``). A flag only:
  nothing is merged;
- ``no_longer_listed``: a company board that lists its whole board stopped listing
  every posting of the job it had. It is an observation (``postings.unlisted_at``),
  cleared when the posting is seen again; search results never say that a posting
  is gone.

The text signals are stored in ``job_signals`` (derived, rebuildable: a row of
another ``FORMAT`` is computed again) when a job is collected or
a field they use changes. The duplicate is computed once, when the job is
collected or when missing signals are filled in, against the
jobs collected earlier. Signals label jobs and filter lists; they never dismiss a job.
"""

from __future__ import annotations

import json
import logging
import threading
from urllib.parse import urlsplit

from ..common import decode_record, encode, now
from .collectors.catalog import COMPANY_KINDS
from .duplicates import confidence_tier
from .evidence import extract
from .posting import circle_match, matches_filters

LOG = logging.getLogger(__name__)

FORMAT = 1

# The compact signals of a job in list queries (one primary-key read per row).
SIGNALS_SQL = (
    "(SELECT json_object('duplicate_checked',s.duplicate_checked,'duplicate_of',s.duplicate_of,"
    "'duplicate_confidence',s.duplicate_confidence) "
    "FROM job_signals s WHERE s.job_id={alias}.id)"
)
# A posting no longer listed by a source that lists no other posting of the job: a
# board that closes one of a job's posts and keeps the others still lists the job.
_GONE = (
    "p.unlisted_at IS NOT NULL AND NOT EXISTS(SELECT 1 FROM postings q "
    "WHERE q.job_id=p.job_id AND q.source_id IS p.source_id AND q.unlisted_at IS NULL)"
)
UNLISTED_SQL = (
    "(SELECT max(p.unlisted_at) FROM postings p WHERE p.job_id={alias}.id AND " + _GONE + ")"
)
DISMISSAL_COLUMNS = ("dismissed_at", "dismissed_by", "dismissed_reason")
# Dismissed jobs without an actor label count as unknown.
DISMISSED_BY = {
    "agent": "j.dismissed_by LIKE 'agent:%'",
    "owner": "j.dismissed_by='owner'",
    "system": "j.dismissed_by='system'",
    "unknown": "j.dismissed_by IS NULL",
}


def dismissed_by_category(label):
    """owner, agent, system or unknown (not recorded) for an actor label."""
    if not label:
        return "unknown"
    if label.startswith("agent:"):
        return "agent"
    return "owner" if label == "owner" else "system"


SIGNAL_FILTERS = {
    "likely_duplicate": "EXISTS(SELECT 1 FROM job_signals s WHERE s.job_id=j.id "
    "AND s.duplicate_of IS NOT NULL)",
    "no_longer_listed": "EXISTS(SELECT 1 FROM postings p WHERE p.job_id=j.id AND " + _GONE + ")",
    "pending": "NOT EXISTS(SELECT 1 FROM job_signals s WHERE s.job_id=j.id)",
}
SIGNAL_FIELDS = {"title", "location", "posting", "metadata", "metadata_origin"}
_BATCH = 200


def signal_record(raw, unlisted_at=None):
    """The signals of a job as reads return them; ``computed`` is false until stored."""
    data = json.loads(raw) if isinstance(raw, str) else raw
    computed = data is not None
    data = data or {}
    duplicate = None
    if data.get("duplicate_of"):
        confidence = data["duplicate_confidence"]
        duplicate = {
            "job_id": data["duplicate_of"],
            "confidence": confidence,
            "tier": confidence_tier(confidence),
        }
    return {
        "computed": computed,
        "language": None,
        "languages": [],
        "required": [],
        "duplicate_checked": bool(data.get("duplicate_checked")),
        "duplicate": duplicate,
        "no_longer_listed": unlisted_at is not None,
        "unlisted_at": unlisted_at,
    }


def dismissal_record(row):
    """Who dismissed a job, when and why; None unless dismissed."""
    values = {name: row.pop(name, None) for name in DISMISSAL_COLUMNS}
    if row.get("triage") != "dismissed":
        return None
    return {
        "at": values["dismissed_at"],
        "by": values["dismissed_by"],
        "category": dismissed_by_category(values["dismissed_by"]),
        "reason": values["dismissed_reason"] or "",
    }


def store_text_signals(conn, job_id, job, stamp=None):
    """Compute a job's text signals and evidence, keeping its duplicate.

    The job comes from ingest with decoded metadata or from a stored row with JSON.
    """
    job = decode_record(job, ("metadata",))
    evidence = extract(job["location"], job["metadata"], job["metadata_origin"])
    conn.execute(
        "INSERT INTO job_signals(job_id,format,content_version,computed_at,evidence) "
        "VALUES(?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET "
        "format=excluded.format,content_version=excluded.content_version,"
        "computed_at=excluded.computed_at,evidence=excluded.evidence",
        (job_id, FORMAT, job["content_version"], stamp or now(), encode(evidence)),
    )


# Collection: postings a whole board no longer lists ---------------------------


def board_prefix(source):
    """The identity prefix of a company board's postings, or None for other sources."""
    if source.get("kind") not in COMPANY_KINDS:
        return None
    config = source.get("config") or {}
    board = config.get("board") or config.get("host") or ""
    if source["kind"] == "softgarden":
        board = board.removesuffix(".career.softgarden.de")
    return f"{source['kind']}:{board}:" if board else None


_POSTING_PLACE = (
    "CASE WHEN json_extract(j.overrides,'$.location') IS 1 THEN j.location "
    "ELSE coalesce(json_extract(p.payload,'$.board_location'),j.location) END, "
    "CASE WHEN json_extract(j.overrides,'$.metadata') IS 1 THEN j.metadata "
    "ELSE coalesce(json_extract(p.payload,'$.place_flags'),j.metadata) END"
)


def lost_places(conn, changes):
    """Compare live ads from changed or stopped watches with their proposed filters."""
    lost, kept = {}, set()
    for source_id, filters in changes.items():
        for key, title, location, metadata in conn.execute(
            "SELECT j.id,j.title,"
            + _POSTING_PLACE
            + " FROM postings p JOIN jobs j ON j.id=p.job_id WHERE p.source_id=? "
            "AND p.unlisted_at IS NULL AND json_extract(p.payload,'$.place_match') IS NOT 'away'",
            (source_id,),
        ):
            if filters and matches_filters(
                {"location": location, "metadata": json.loads(metadata)}, filters
            ):
                kept.add(key)
            else:
                lost[key] = {"title": title, "location": location}
    return [lost[key] for key in sorted(lost.keys() - kept)]


def refresh_place_matches(conn, *, job_id=None, source_id=None):
    """Keep the current circle decision per posting, respecting a corrected job place."""
    where = "p.job_id=?" if job_id else "p.source_id=?"
    rows = conn.execute(
        "SELECT p.id, json_extract(s.config,'$.filters.circles'), "
        + _POSTING_PLACE
        + ", json_extract(p.payload,'$.place_match') FROM postings p "
        "JOIN jobs j ON j.id=p.job_id JOIN sources s ON s.id=p.source_id WHERE " + where,
        (job_id or source_id,),
    )
    for key, raw, location, metadata, previous in rows:
        circles = json.loads(raw) if raw else []
        if not circles:
            if previous:
                conn.execute(
                    "UPDATE postings SET payload=json_remove(payload,'$.place_match') WHERE id=?",
                    (key,),
                )
            continue
        try:
            decision = circle_match(
                {"location": location, "metadata": json.loads(metadata)}, circles
            )
        except ValueError:
            # A stale saved place must not prevent a correction or a merge.
            decision = "unclear"
        if decision != previous:
            conn.execute(
                "UPDATE postings SET payload=json_set(payload,'$.place_match',?) WHERE id=?",
                (decision, key),
            )


def unlist_missing(conn, source, started_at, stamp):
    """Mark the board's postings not seen since ``started_at`` as no longer listed.

    A complete board names every posting before local filters run. A partial
    listing or server-side facets leave board-wide absence unknown. Return
    the ids of newly marked jobs whose archived fields still match the filters,
    using each post's board location when recorded, subject to owner corrections.
    """
    prefix = board_prefix(source)
    listed = source.get("listed_keys")
    config = source.get("config") or {}
    if prefix is None or listed is None or config.get("facets"):
        return []
    filters = config.get("filters") or {}
    rows = conn.execute(
        "SELECT p.id,p.identity,p.job_id,j.title,"
        + _POSTING_PLACE
        + ",j.company,p.url FROM postings p "
        "JOIN jobs j ON j.id=p.job_id "
        "WHERE p.identity>=? AND p.identity<? AND p.unlisted_at IS NULL AND p.last_seen_at<?",
        (prefix, prefix + "￿", started_at),
    ).fetchall()
    marked = {}
    for posting_id, identity, job_id, title, location, metadata, company, url in rows:
        if identity in listed:
            continue  # Still on the board, even if its new fields failed the filters.
        if source["kind"] == "lever":
            other = "jobs.lever.co" if config.get("region") == "eu" else "jobs.eu.lever.co"
            if urlsplit(url).hostname == other:
                continue
        # The same facts the run filtered on, remote flags included.
        posting = {
            "title": title,
            "location": location,
            "company": company,
            "metadata": json.loads(metadata or "{}"),
        }
        if not matches_filters(posting, filters, require_near=True):
            continue  # the filters changed: the run could not have seen it
        conn.execute("UPDATE postings SET unlisted_at=? WHERE id=?", (stamp, posting_id))
        marked[job_id] = None
    return list(marked)


class SignalService:
    """Compute signals at ingest and finish missing checks in batches."""

    def __init__(self, workspace):
        self.workspace = workspace
        self.db = workspace.db
        self._backfill = threading.Lock()

    # Ingest -------------------------------------------------------------------

    def after_ingest(self, job_id):
        """Second step of ingesting a new job: its duplicate.

        Runs outside the collector's database lock: building the duplicate index
        the first time after a start reads every job.
        """
        duplicate = self.workspace.earlier_duplicate(job_id)
        with self.db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM job_signals WHERE job_id=?", (job_id,)).fetchone():
                return  # deleted or merged meanwhile
            self._store_duplicate(conn, job_id, duplicate)

    @staticmethod
    def _store_duplicate(conn, job_id, duplicate):
        other, confidence = duplicate or (None, None)
        if (
            other is not None
            and not conn.execute("SELECT 1 FROM jobs WHERE id=?", (other,)).fetchone()
        ):
            other, confidence = None, None
        conn.execute(
            "UPDATE job_signals SET duplicate_checked=1,duplicate_of=?,duplicate_confidence=? "
            "WHERE job_id=?",
            (other, confidence, job_id),
        )

    # Backfill -----------------------------------------------------------------

    def backfill(self, stopping=None, duplicates=True):
        """Compute the signals jobs do not have yet, in short batches.

        First the text signals of jobs without a row (or with a row of another
        format), then the duplicate of every job not
        checked yet, against the jobs collected before it. Returns the counts.
        """
        counts = {"text": 0, "duplicates": 0}
        with self._backfill:
            while not (stopping and stopping.is_set()):
                # A correction or deletion must not slip between reading a job and writing
                # its evidence. Take the write lock before selecting the batch.
                with self.db.transaction() as conn:
                    rows = conn.execute(
                        "SELECT j.id,j.location,j.metadata,j.metadata_origin,j.content_version "
                        "FROM jobs j LEFT JOIN job_signals s ON s.job_id=j.id "
                        "WHERE s.job_id IS NULL OR s.format<>? "
                        "ORDER BY j.rowid LIMIT ?",
                        (FORMAT, _BATCH),
                    ).fetchall()
                    if not rows:
                        break
                    stamp = now()
                    for row in rows:
                        store_text_signals(conn, row["id"], row, stamp)
                counts["text"] += len(rows)
            if not duplicates:
                return counts
            while not (stopping and stopping.is_set()):
                with self.db.connect() as conn:
                    ids = [
                        row[0]
                        for row in conn.execute(
                            "SELECT job_id FROM job_signals WHERE duplicate_checked=0 "
                            "ORDER BY rowid LIMIT ?",
                            (_BATCH,),
                        )
                    ]
                if not ids:
                    break
                found = self.workspace.earlier_duplicates(ids)
                with self.db.transaction() as conn:
                    for job_id in ids:
                        self._store_duplicate(conn, job_id, found.get(job_id))
                counts["duplicates"] += len(ids)
        return counts
