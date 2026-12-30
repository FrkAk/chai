"""The owner's review of career facts: verification and visibility.

One request reviews up to 200 entries and highlights in one transaction, so a refused
item refuses the request and nothing changes. A highlight's verification is its
approval (``claims.approved``); ask first is for entries only.
"""

from __future__ import annotations

from contextlib import nullcontext

from ..common import check_version, get_row, now
from ..store import events
from .models import CareerReview

# By item type: table, 404 label, verification column, event subject and event kind.
_TYPES = {
    "entry": ("knowledge", "Career entry", "verified", "career", "career_updated"),
    "highlight": ("claims", "Highlight", "approved", "highlight", "highlight_updated"),
}


class ReviewOperations:
    """career_review."""

    def review_facts(self, value: CareerReview, *, connection=None) -> dict:
        """Verify career facts and set their visibility, all items or none."""
        items = []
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
