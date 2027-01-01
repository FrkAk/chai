"""Questions from a reading and the answers that become facts in Profile."""

from __future__ import annotations

import json
from typing import NamedTuple

from ..actors import current_actor
from ..common import check_version, encode, new_id, now
from ..dates import local_day
from ..errors import DomainError, conflict
from ..store import events
from ..store.operations import SET_SETTING
from .models import HighlightCreate, HighlightItem
from .records import _fact, _setting

ANSWERS = "career_questions"
# An agent's answer beside one it may not see.
BESIDE = "beside:"


class Question(NamedTuple):
    """The saved question with the current versions of what it asks about."""

    id: str
    because: str
    question: str
    career_id: str
    career_version: int
    highlight_id: str | None
    highlight_version: int | None


def _visible(conn):
    """Follow a fact when it moves. Keep the order across entries in one reading."""
    # Older readings and restored questions use the entry time. At the position
    # limit the shared reading time precedes the individual entry times.
    rows = conn.execute(
        "SELECT s.data,min(k.created_at,s.updated_at),k.id,k.version,c.id,c.version FROM settings s "
        "LEFT JOIN claims c ON c.id=substr(s.key,length('cv_questions:')+1) "
        "JOIN knowledge k ON k.id=coalesce(c.knowledge_id,substr(s.key,length('cv_questions:')+1)) "
        "WHERE s.key GLOB 'cv_questions:*' AND k.visibility<>'hidden' "
        "AND k.kind NOT IN ('skill','language') "
        "AND (c.id IS NULL OR c.visibility='visible')"
    )
    ordered = []
    for data, created, entry, version, line, revision in rows:
        for index, item in enumerate(json.loads(data)):
            question = Question(
                f"cv:{line or entry}:{index}",
                item["why"],
                item["question"],
                entry,
                version,
                line,
                revision,
            )
            ordered.append((created, item["order"], question))
    return {q.id: q for _, _, q in sorted(ordered)}


def _kept(conn):
    """The stored answers. One whose line is gone is no answer any more."""
    row = conn.execute("SELECT data FROM settings WHERE key=?", (ANSWERS,)).fetchone()
    line = "SELECT 1 FROM claims WHERE id=?"
    return {
        key: answer
        for key, answer in (json.loads(row[0]) if row else {}).items()
        if "line" not in answer or conn.execute(line, (answer["line"],)).fetchone()
    }


def for_undo(conn, line):
    """Return only unanswered questions before the owner deletes their line."""
    saved = _setting(conn, "cv_questions:" + line, [])["data"]
    if not saved:
        return []
    kept = _kept(conn)
    return [q for i, q in enumerate(saved) if f"cv:{line}:{i}" not in kept]


def _answers(conn, kept, entries):
    """The answers by question, as far as the current actor may know of them. For a program there
    is none about something that it may not read, and none whose line it may not read."""
    if not current_actor().is_agent:
        return {key: answer for key, answer in kept.items() if not key.startswith(BESIDE)}
    lines = {
        row[0]
        for row in conn.execute(
            "SELECT c.id FROM claims c JOIN knowledge k ON c.knowledge_id=k.id "
            "WHERE c.visibility='visible' AND k.visibility<>'hidden'"
        )
    }
    found = {}
    # What stands beside comes last: it counts only where nothing else does.
    for key in sorted(kept, key=lambda key: key.startswith(BESIDE)):
        question, answer = key.removeprefix(BESIDE), kept[key]
        if question in entries and (not answer.get("line") or answer["line"] in lines):
            found.setdefault(question, answer)
    return found


def _same(row, item, owner):
    """Whether ``row`` is the line that ``item`` asks for, so that it was sent twice."""
    given = item.answer
    wanted = (given.career_id, item.text, owner, "visible")
    fields = ("knowledge_id", "text", "approved", "visibility")
    return tuple(row[field] for field in fields) == wanted


def _place(conn, question, given):
    """Check that the entry and any line still match what the person read."""
    career_id = question.career_id
    if given.career_version is None or (question.highlight_id and given.highlight_version is None):
        raise DomainError(422, "answer", "Send the ids and versions that you read with the answer.")
    if (given.career_id, given.highlight_id) != (career_id, question.highlight_id):
        conflict()
    if question.highlight_id:
        line = _fact(conn, "claims", question.highlight_id, "Highlight")
        check_version(line, given.highlight_version)
    entry = _fact(conn, "knowledge", career_id, "Career entry")
    check_version(entry, given.career_version)
    if entry["visibility"] == "hidden" or entry["kind"] in ("skill", "language"):
        raise DomainError(422, "career_id", "Name a job, a project or the like that is not hidden.")
    return entry


def questions(conn) -> list[dict]:
    """Unanswered questions in the order of the reading."""
    visible = _visible(conn)
    answers = _answers(conn, _kept(conn), visible)
    return [q._asdict() for key, q in visible.items() if key not in answers]


class QuestionOperations:
    """The answers of the owner, which highlights_save takes."""

    def answer_question(self, item: HighlightItem) -> dict | None:
        """Keep an answer and return its line. The question names it: the same one sent twice is
        one answer, and another one is refused."""
        given = item.answer
        is_line = given.said == "line"
        if item.model_fields_set - {"answer", "text"} or is_line != bool(
            item.text and item.text.strip()
        ):
            raise DomainError(
                422, "answer", "Send a line with its text only, and another answer without a text."
            )
        owner, line_id = not current_actor().is_agent, None
        with self.db.transaction() as conn:
            kept, entries = _kept(conn), _visible(conn)
            answers = _answers(conn, kept, entries)
            before = answers.get(given.question)
            # A program neither replaces nor hears of an answer that it may not know.
            key = given.question if kept.get(given.question) == before else BESIDE + given.question
            if given.said == "ask_again":
                if before:
                    del kept[key]
                    self._write_answers(conn, given, kept)
            elif before:
                line_id = before.get("line")
                if before["said"] != given.said or (
                    is_line and not _same(_fact(conn, "claims", line_id, "Highlight"), item, owner)
                ):
                    conflict("This question is answered already. Add more in Profile, with Edit.")
            else:
                question = entries.get(given.question)
                if question is None:
                    conflict(
                        "Chai is not asking this now. If the line belongs in Profile, add it there, "
                        "with Edit."
                    )
                entry = _place(conn, question, given)
                answer = kept[key] = {"said": given.said, "at": now()}
                if is_line:
                    line_id = answer["line"] = self._keep_line(conn, question, entry, item, owner)
                self._write_answers(conn, given, kept)
        return self.get_highlight(line_id) if line_id else None

    @staticmethod
    def _write_answers(conn, given, kept):
        """Store the answers. The change log gets no skill and no words. A line stands there
        itself, for those who may read it."""
        conn.execute(SET_SETTING, (ANSWERS, encode(kept), now()))
        if given.said != "line":
            payload = {"asked": given.question.partition(":")[0], "said": given.said}
            events.record(conn, "career_question_answered", payload=payload)

    def _keep_line(self, conn, question, entry, item, owner):
        """Write the line where it belongs and return its id. A program's line waits for the owner,
        and what the owner confirmed stays as it is."""
        timestamp = now()
        origin = {
            "from": "question",
            "asked": question.id.partition(":")[0],
            "by": current_actor().label,
            "on": local_day(timestamp),
        }
        line_id = question.highlight_id
        if owner and line_id:
            row = _fact(conn, "claims", line_id, "Highlight")
            metadata = json.loads(row["metadata"]) | {"origin": origin}
            conn.execute(
                "UPDATE claims SET text=?,approved=1,metadata=?,version=version+1,updated_at=? "
                "WHERE id=?",
                (item.text, encode(metadata), timestamp, line_id),
            )
            events.record(
                conn,
                "highlight_updated",
                ("highlight", line_id),
                {
                    "career_id": entry["id"],
                    "fields": ["text", "approved", "metadata"],
                    "version": row["version"] + 1,
                },
            )
        else:
            line_id = new_id()
            line = HighlightCreate(
                career_id=entry["id"], text=item.text, approved=owner, metadata={"origin": origin}
            )
            self._insert_highlight(conn, line, line_id, timestamp)
        return line_id
