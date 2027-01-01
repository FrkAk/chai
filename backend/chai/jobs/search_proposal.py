"""Searches the person's own AI program proposes, kept until the person decided.

This module builds the text that is sent, checks the answer and keeps the one proposal in
the settings. A proposal searches nothing: the person saves the searches they want as
sources (``discovery/sources.py``). The run itself is ``assistant/search_run.py``.
"""

import hashlib
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from .._vendor.sites.model import Country
from ..access import GENERATION
from ..career.outgoing import (
    OUTGOING,
    has_contact,
    one_line,
    preference_lines,
    private_words,
    tied_employers,
    title_without,
    without,
)
from ..career.preferences import looking_for_lines, spoken_languages
from ..common import comparable, encode, new_id, now
from ..language_signals import NAMES
from ..store import events
from ..store.operations import SET_SETTING
from .collectors.map import MAX_SEARCHES, Words
from .search_places import without_country

KEY = "search_proposal"
# How First steps begins a line of job titles (BEGINS in screens/setup/model.ts).
ROLES = "Roles: "
QUERY_CHARS, PLACE_CHARS, BECAUSE_CHARS = 80, 100, 160
NEAR_TITLES = 20
PROMPT = Path(__file__).parent.parent / "cli" / "propose.prompt.txt"
# What job sites read as an operator instead of a word.
_OPERATOR = re.compile(r"\b(?:AND|OR|NOT|NEAR)\b|(?:^|\s)[-+]")
_WORDS = re.compile(r"[\w .,&/+#'’-]+")


class ProposedSearch(BaseModel, extra="forbid"):
    """One search as the AI program answers it."""

    query: str
    place: str = Field(
        description="One city or region a job site can search, without the country. "
        "Leave empty for the whole country."
    )
    country: Country
    remote: bool
    because: str


class Answer(BaseModel, extra="forbid"):
    """The structured answer of a run."""

    searches: list[ProposedSearch]
    near_titles: list[str] = Field(
        description="Up to 20 other job titles whose ads are worth reading early for this person, "
        "also in the languages they work in."
    )


def _facts(conn):
    """What a run may read: their own lines, and the titles and skills of Profile."""
    private = private_words(conn)
    wishes = {
        section: preference_lines(items, private)
        for section, items in conn.execute(
            "SELECT section,items FROM preference_sections "
            "WHERE section IN ('looking_for','ruled_out')"
        )
    }
    employers = tied_employers(
        name for (name,) in conn.execute("SELECT DISTINCT organization FROM knowledge")
    )
    languages = [
        next((name.title() for name, of in NAMES.items() if of == code), code)
        for code in spoken_languages(conn)
    ]
    titles, skills = [], []
    for kind, title, tags, metadata in conn.execute(
        f"SELECT kind,title,skills,metadata FROM knowledge k WHERE visibility='visible' AND {OUTGOING} "
        "ORDER BY position,created_at,id"
    ):
        if kind == "experience" and json.loads(metadata).get("employment_kind") == "volunteer":
            continue
        if kind in ("experience", "education", "course"):
            titles.append(title_without(title, employers, private))
        elif kind == "language":
            languages.append(without(title, private))
        elif kind == "skill":
            skills.append(without(title, private))
        skills += [without(tag, private) for tag in json.loads(tags)]
    found = wishes | {"languages": languages, "titles": titles, "skills": skills}
    return {key: list(dict.fromkeys(filter(None, lines))) for key, lines in found.items()}


def role_titles(lines):
    """Split only the role lines saved by First steps."""
    return [
        title
        for line in lines
        if line.startswith(ROLES)
        for title in re.split(r"[,;/|\n]", line.removeprefix(ROLES))
    ]


def map_searches(conn, places, *, review):
    """Include suggestions only when the owner can review the outgoing words."""
    if (
        not review
        and not conn.execute(
            "SELECT 1 FROM preference_sections WHERE section='looking_for' AND updated_by='owner'"
        ).fetchone()
    ):
        return []
    private = private_words(conn)
    titles = role_titles(without(line, private) for line in looking_for_lines(conn))
    saved = load(conn) if review else None
    if saved and saved.get("searches_from") == digest(_facts(conn)):
        titles.extend(item["query"] for item in saved["searches"])
        for title in saved.get("near_titles", []):
            titles.append(title.replace(" — ", ": ").rpartition(": ")[2])
    searches = {}
    for title in titles:
        title = without(title, private)
        if _fault(title, ""):
            continue
        for country, cities in places.items():
            for city in cities if cities is not None else [""]:
                query = f"{title} {city}".strip()
                try:
                    words = Words(query=query, candidate_country=country)
                except ValidationError:
                    continue
                searches.setdefault((query.casefold(), country), words)
                if len(searches) == MAX_SEARCHES:
                    return list(searches.values())
    return list(searches.values())


def preview(conn):
    """The exact text a run would send, a digest that allows one run, and what is in its way.

    ``basis`` is a digest of the facts alone, without the instructions of chai.
    """
    facts = _facts(conn)
    sent = PROMPT.read_text(encoding="utf-8").format(data=encode(facts))
    last = (load(conn) or {}).get("id")
    return {
        "sent": sent,
        "digest": digest(sent, last, generation(conn)),
        "blocked": None if facts["looking_for"] else "search_not_described",
        "basis": digest(facts),
    }


def digest(*parts):
    """One value that changes with any of ``parts``."""
    return hashlib.sha256(encode(parts).encode()).hexdigest()


def generation(conn):
    """The workspace generation, which a restore moves on."""
    return conn.execute(f"SELECT {GENERATION}").fetchone()[0]


def check(answer):
    """The usable searches of an answer and the codes of the faults that cost it the others.

    A bad reason costs only itself, as the person can still use the words. An answer can be
    long, so each text shows its length before anything else reads it.
    """
    kept, problems, seen = [], [], set()
    for item in Answer.model_validate(answer).searches:
        if fault := _fault(item.query, item.place):
            problems.append(fault)
            continue
        query, place = item.query.strip(), item.place.strip()
        country = item.country.value
        # Match marketName in the dashboard, which saves this label for a blank place.
        market = {"uk": "United Kingdom", "usa": "United States"}.get(country, country.title())
        key = query, place or market, country, item.remote
        if key in seen:
            problems.append("double")
            continue
        seen.add(key)
        because = one_line(item.because) if len(item.because) <= BECAUSE_CHARS else ""
        if has_contact(because) or not re.search(r"\w", because):
            because = ""
        kept.append(
            {"id": new_id(), **item.model_dump(mode="json")}
            | {"query": query, "place": place, "because": because}
        )
    return kept, problems


def near_titles(answer):
    """The titles to read early. One that no ad can have costs only itself."""
    titles = [
        one_line(title)
        for title in Answer.model_validate(answer).near_titles
        if len(title) <= QUERY_CHARS and not has_contact(title) and re.search(r"\w", title)
    ]
    return list(dict.fromkeys(titles))[:NEAR_TITLES]


def _fault(query, place):
    """Why chai does not search for these words, or None."""
    if len(query) > QUERY_CHARS:
        return "query"
    if len(place) > PLACE_CHARS:
        return "place"
    if not query.isprintable() or not place.isprintable():
        return "characters"
    if not _WORDS.fullmatch(query) or not re.search(r"\w", query):
        return "query"
    if has_contact(query) or has_contact(place):
        return "contact"
    if _OPERATOR.search(query):
        return "operator"


def _same(query, place, country, remote):
    """What makes two searches one, however the country is named beside the place."""
    return comparable(query), comparable(without_country(place, country)), country, bool(remote)


def load(conn):
    """The stored proposal, or None."""
    row = conn.execute("SELECT data FROM settings WHERE key=?", (KEY,)).fetchone()
    return json.loads(row[0]) if row else None


def save(conn, record):
    """Replace the stored proposal."""
    conn.execute(SET_SETTING, (KEY, encode(record), now()))


def begin(conn, record):
    """Store a new run, and note in the history that a program may read the text, never the text."""
    save(conn, record)
    payload = {"run_id": record["id"], "provider": record["provider"]}
    events.record(conn, "searches_asked", ("settings", KEY), payload)


def view(conn, record, running):
    """The proposal as its owner reads it. A run counts only while this service has it."""
    shown = {
        key: record[key]
        for key in ("id", "state", "provider", "started_at", "ended_at", "code", "reset")
    }
    if record["state"] == "running" and not running:
        shown |= {"state": "stopped", "code": "restarted"}
    sources = [
        (json.loads(config), enabled)
        for config, enabled in conn.execute("SELECT config,enabled FROM sources WHERE kind='sites'")
    ]
    searches = [search | _saved(search, sources) for search in record["searches"]]
    outdated = bool(searches) and record["searches_from"] != digest(_facts(conn))
    return shown | {"searches": searches, "outdated": outdated}


def _saved(search, sources):
    """Whether a source has this search already, and whether every such source is paused."""
    country = search["country"]
    wanted = _same(search["query"], search["place"], country, search["remote"])
    found = [
        enabled
        for config, enabled in sources
        # A search of LinkedIn alone may name no country.
        if wanted
        == _same(
            config["query"],
            config.get("location", ""),
            config.get("country") or country,
            config.get("is_remote", False),
        )
    ]
    return {"saved": bool(found), "paused": bool(found) and not any(found)}
