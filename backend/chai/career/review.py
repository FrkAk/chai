"""The owner's review of career facts: verification and visibility.

One request reviews up to 200 entries and highlights in one transaction, so a refused
item refuses the request and nothing changes. A highlight's verification is its
approval (``claims.approved``); ask first is for entries only.
"""

from __future__ import annotations

from contextlib import nullcontext

from ..common import check_version, get_row, now
from ..store import chats, events
from .models import CareerReview

# By item type: table, 404 label, verification column, event subject and event kind.
_TYPES = {
    "entry": ("knowledge", "Career entry", "verified", "career", "career_updated"),
    "highlight": ("claims", "Highlight", "approved", "highlight", "highlight_updated"),
}


def check_withdrawal(conn, row, entries):
    """End the saved talk. A chat decision may already have removed this record from its sources."""
    chats.end_profile_talk(conn)
    if "knowledge_id" in row:
        key = row["knowledge_id"]
        parent = entries.get(key) or get_row(conn, "knowledge", key, "Career entry")
        shared = row["approved"] and parent["verified"] and parent["visibility"] == "visible"
    else:
        shared = row["verified"]
    if not shared or row["visibility"] != "visible":
        chats.keep_profile_local(conn)


class ReviewOperations:
    """career_review."""

    def review_facts(self, value: CareerReview, *, connection=None) -> dict:
        """Verify career facts and set their visibility, all items or none."""
        items, entries = [], {}
        with nullcontext(connection) if connection is not None else self.db.transaction() as conn:
            for item in value.items:
                table, label, column, subject, kind = _TYPES[item.type]
                row = get_row(conn, table, item.id, label)
                check_version(row, item.expected_version)
                previous = {
                    "verified": bool(row[column]),
                    "visibility": row["visibility"],
                }
                merged = previous | item.model_dump(include=set(previous), exclude_none=True)
                changed = [key for key in previous if previous[key] != merged[key]]
                version = row["version"] + bool(changed)
                if changed:
                    # Check the parent as it stood before any other item in this review.
                    if item.type == "entry":
                        entries.setdefault(item.id, previous)
                    if connection is None and (
                        ("visibility" in changed and item.visibility == "hidden")
                        or ("verified" in changed and item.verified is False)
                    ):
                        check_withdrawal(conn, row, entries)
                    conn.execute(
                        f"UPDATE {table} SET {column}=?,visibility=?,version=?,"
                        "updated_at=? WHERE id=?",
                        (
                            int(merged["verified"]),
                            merged["visibility"],
                            version,
                            now(),
                            item.id,
                        ),
                    )
                    fields = [column if key == "verified" else key for key in changed]
                    payload = {"fields": fields, "version": version}
                    if item.type == "highlight":
                        payload = {"career_id": row["knowledge_id"], **payload}
                    events.record(conn, kind, (subject, item.id), payload)
                items.append({"type": item.type, "id": item.id, "version": version, **merged})
        return {"items": items}
