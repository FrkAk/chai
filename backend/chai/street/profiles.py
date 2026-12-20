"""Public clues about an employer and dated, attributed lines from one search."""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..career.outgoing import has_contact, one_line
from ..common import encode, now
from ..jobs.judging import DAY, after
from ..jobs.posting import CITIES, names_city
from ..jobs.search_proposal import digest
from ..models import Harness
from ..store import events
from ..store.operations import SET_SETTING
from ..web_lines import WebLine, checked_line, source_url
from .employer import profile_employer

QUESTION = (Path(__file__).parent.parent / "cli" / "company.prompt.txt").read_text("utf-8")

Kind = Literal["experience", "pay", "product", "size", "office", "news", "question"]


class Line(WebLine):
    """A fact or a question about a fact."""

    kind: Kind = Field(
        description="experience = what employees report, and how many. office = days on site. "
        "question = one thing to ask them, about a fact you found."
    )


class Finding(BaseModel, extra="forbid"):
    """An empty list with no identity is a useful answer."""

    name: str = Field(description="As given.")
    city: str = Field(description="As given.")
    careers: str = Field(description="As given.")
    identity_url: str | None = Field(
        description="A result that shows it is this company and no other of the same name. Null "
        "if you are not sure, then no lines."
    )
    lines: list[Line] = Field(
        description="5 to 8 where the sources have them, the newest source for each. No guesses."
    )


class Answer(BaseModel, extra="forbid"):
    """The form filled in by the search program."""

    companies: list[Finding] = Field(description="One for each company.")


class SourceLine(Line):
    """The service supplies the site name."""

    site: str


class CompanyProfile(BaseModel):
    """Web findings from the named harness. An empty list means it found nothing."""

    version: int
    program: Harness
    checked_at: str
    attempted_at: str | None
    outdated: bool
    lines: list[SourceLine]


def company(conn, job_id, *, automatic=False):
    """Use one board per name, falling back to the city only for a boardless ad."""
    if not (employer := profile_employer(conn, job_id)):
        return None
    normalized, destination, ad, board = employer
    prefix = "company:" + digest(normalized)
    if automatic and conn.execute("SELECT 1 FROM settings WHERE key=?", (prefix,)).fetchone():
        return None
    name = one_line(board.name if board else ad["company"])
    if len(name) > 160 or has_contact(name) or not name.isprintable():
        return None
    # Codex scans even inside words and treats a linked mention as a skill path.
    name = one_line(re.sub(r"\[\$[a-zA-Z0-9_:-]+\]\s*\([^)]*\)|[$@]\S*", " ", name))
    if not any(char.isalnum() for char in name):
        return None
    place = ad["location"]
    city = next((town for town in CITIES if names_city(place, town)), "")
    careers = board.provenance if board and source_url(board.provenance) else ""
    if "$" in careers or "@" in careers:
        careers = ""  # Removing only part of a URL can point to another page.
    key = prefix + ":" + digest(destination or ("place", city or place))
    return key, {"name": name, "city": city, "careers": careers}


def forget(conn, key):
    """Remove every board and place for the name and keep its stop through manual checks."""
    prefix = key.rsplit(":", 1)[0]
    conn.execute("DELETE FROM settings WHERE key GLOB ?", (prefix + ":*",))
    conn.execute(SET_SETTING, (prefix, "{}", now()))


def checked(reply, batch):
    """Return each unambiguous company's lines and whether any were dropped."""
    urls = set(reply["urls"])
    answers = Answer.model_validate(reply["proposal"]).companies
    if len(answers) > len(batch):
        raise ValueError
    identities = Counter(answer.identity_url for answer in answers if answer.identity_url)
    matches = {}
    for answer in answers:
        keys = [
            key
            for key, clues in batch.items()
            if (clues["name"], clues["city"]) == (answer.name, answer.city)
        ]
        if len(keys) > 1:
            keys = [key for key in keys if batch[key]["careers"] == answer.careers]
        if len(keys) == 1:
            matches.setdefault(keys[0], []).append(answer)

    found = {}
    for key, entries in matches.items():
        if len(entries) != 1:
            continue
        answer = entries[0]
        if identities[answer.identity_url] > 1:
            continue
        if any(
            other != key
            and clues["careers"]
            and clues["careers"] in (answer.careers, answer.identity_url)
            for other, clues in batch.items()
        ):
            continue
        if answer.identity_url is None and not answer.lines:
            # A failed search in the batch could belong to any of its misses.
            if reply.get("searches_complete") is True:
                found[key] = ([], False)
        elif source_url(answer.identity_url) and (
            answer.identity_url in urls or answer.identity_url == batch[key]["careers"]
        ):
            lines = {}
            candidates = answer.lines[:8]
            for line in candidates:
                if kept := checked_line(line, urls):
                    lines[kept["text"]] = kept | {"kind": line.kind}
            if lines:
                found[key] = (list(lines.values()), len(lines) < len(candidates))
    return found


def read(conn, key):
    """Recheck links on read, including those from a restored database."""
    row = conn.execute("SELECT data,version FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    data = json.loads(row["data"])
    if not data:
        return None
    lines = []
    for item in data["lines"]:
        line = Line.model_validate(item)
        if kept := line.checked({line.url}):
            lines.append(kept | {"kind": line.kind})
    return {
        "version": row["version"],
        "checked_at": data["checked_at"],
        "attempted_at": data.get("attempted_at"),
        "outdated": data["checked_at"] <= after(now(), -90 * DAY),
        "program": data["program"],
        "lines": lines,
    }


def save(conn, key, program, lines, *, dropped_lines=False):
    """Keep earlier results if a refresh is empty or drops lines and leaves fewer."""
    record = {
        "checked_at": now(),
        "program": program,
        "lines": [{k: v for k, v in line.items() if k != "site"} for line in lines],
    }
    if not lines or dropped_lines:
        previous = conn.execute("SELECT data FROM settings WHERE key=?", (key,)).fetchone()
        saved = json.loads(previous[0]) if previous else {}
        if len(saved.get("lines", [])) > len(lines):
            record = saved | {"attempted_at": now()}
    conn.execute(SET_SETTING, (key, encode(record), now()))
    events.record(conn, "company_checked", ("settings", key), {"program": program})


def for_job(conn, job_id):
    """Match the employer and read its checked sources in the caller's snapshot."""
    match = company(conn, job_id)
    return read(conn, match[0]) if match else None


def profile(db, job_id):
    """Read only the record that belongs to this ad."""
    with db.connect() as conn:
        conn.execute("BEGIN")
        return for_job(conn, job_id)
