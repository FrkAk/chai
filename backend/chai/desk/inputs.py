"""Freeze the local inputs of a CV in the caller's transaction."""

import hashlib
import json
import re
from datetime import datetime

from pydantic import ValidationError

from ..access import GENERATION
from ..career.counted import counts_as, languages_in, studied
from ..career.models import DEFAULT_PROFILE, EntryFields
from ..career.outgoing import private_words, without
from ..career.records import _setting
from ..common import encode, now
from ..dates import day_zone
from ..errors import DomainError, missing
from ..jobs.groups import OTHER_AD_SQL
from ..language_signals import written_languages
from ..store.operations import SET_SETTING
from .choosing import fact_numbers, question
from .headings import format_dates
from .page import selection
from .snapshot import Entry, Facts, Highlight, Look, Skill, one_line


def job_data(conn, application_id):
    """Read the ad and its content version together. Only the ad goes to the AI."""
    row = conn.execute(
        "SELECT title,company,location,posting AS text,content_version "
        "FROM applications a JOIN jobs j ON j.id=a.job_id WHERE a.id=?",
        (application_id,),
    ).fetchone()
    if not row:
        missing("Application")
    job = dict(row)
    version = job.pop("content_version")
    return job, version


class InvalidFact(ValueError):
    """Identify a broken entry without including any rejected field values."""

    def __init__(self, parent):
        """Only echo a recognizable entry ID from a damaged database."""
        entry = "career entry"
        if isinstance(parent, str) and re.fullmatch("[0-9a-f]{32}", parent):
            entry += f" {parent}"
        super().__init__(f"Check the verified {entry}.")


def _fact_rows(conn, sql, params):
    """Keep the parent ID available even if a text field is not valid UTF-8."""

    def text(raw):
        """Keep undecodable bytes distinct from database failures and missing text."""
        try:
            return raw.decode()
        except UnicodeDecodeError:
            return raw

    factory = conn.text_factory
    try:
        conn.text_factory = text
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.text_factory = factory
    for row in rows:
        if any(isinstance(value, bytes) for value in row):
            raise InvalidFact(row["entry_id"])
    return rows


def _facts(conn, language, ask_ids, selected=None):
    """Select CV material. Only a local preview includes every ask-first possibility."""
    selection = encode(selected) if selected is not None else None
    rows = _fact_rows(
        conn,
        """
        SELECT k.id AS entry_id,k.kind,k.organization,k.dates,k.skills,k.visibility,k.separate,k.job_id,
               k.title AS own_title,k.metadata,
               k.kind='fact' AND EXISTS (
                 SELECT 1 FROM claims c
                 WHERE c.knowledge_id=k.id AND c.approved=1 AND c.visibility='visible'
               ) AS has_lines,
               CASE WHEN k.kind='language' AND :language IS NOT NULL
                    THEN k.title || ' ' || k.narrative
                    ELSE k.title END AS title
        FROM knowledge k
        WHERE k.verified=1 AND (:selected IS NULL OR k.kind='education'
          OR k.id IN (SELECT value FROM json_each(:selected)))
          AND (k.visibility='visible' OR
          (k.visibility='ask' AND
            (:ask_ids IS NULL OR k.id IN (SELECT value FROM json_each(:ask_ids)))))
        ORDER BY k.position,k.created_at,k.id
        """,
        {
            "language": language,
            "ask_ids": encode(ask_ids) if ask_ids is not None else None,
            "selected": selection,
        },
    )
    # A study that is not selected still says what the jobs beside it count as.
    chosen = None if selected is None else {*selected.values()}
    parents = {row["entry_id"]: row for row in rows if chosen is None or row["entry_id"] in chosen}
    allowed = {key for key, row in parents.items() if row["visibility"] == "ask"}
    if selected is None and ask_ids is not None and allowed != set(ask_ids):
        raise DomainError(
            422, "validation", "Use only verified ask-first career entry IDs in ask_ids."
        )

    entries, highlights, sources = {}, [], {}
    for parent, row in parents.items():
        kind = row["kind"]
        if kind in ("language", "skill"):
            continue
        try:
            # Imported single facts can name a venue and a separate town.
            place = row["organization"]
            if kind in ("fact", "other"):
                metadata = json.loads(row["metadata"])
                town = metadata.get("location") if isinstance(metadata, dict) else None
                if isinstance(town, str) and town.strip():
                    place = ", ".join(filter(None, (place, town.strip())))
            dates = json.loads(row["dates"]) if row["dates"] else None
            # Count checked lines even if a stored CV only selected the title.
            if kind == "fact" and not (place or dates or row["has_lines"]):
                continue
            entries[parent] = Entry(
                id=parent,
                kind="other" if kind == "fact" else kind,
                title=row["title"],
                organization=place,
                location="",
                separate=bool(row["separate"]),
                job_id=row["job_id"] if row["job_id"] in parents else None,
                dates=dates,
                highlight_ids=[],
            )
            sources[parent] = parent
        except ValueError:
            raise InvalidFact(parent) from None

    children = {}
    for row in _fact_rows(
        conn,
        """
        SELECT c.id,c.knowledge_id AS entry_id,c.always_include,c.text
        FROM claims c
        WHERE c.approved=1 AND c.visibility='visible'
          AND c.knowledge_id IN (SELECT value FROM json_each(:parents))
          AND (:selected IS NULL OR c.id IN (SELECT key FROM json_each(:selected)))
        ORDER BY c.position,c.created_at,c.id
        """,
        {
            "parents": encode(list(parents)),
            "selected": selection,
        },
    ):
        row = dict(row)
        parent = row["entry_id"]
        if parent in entries:
            try:
                highlights.append(Highlight.model_validate(row))
            except ValidationError:
                raise InvalidFact(parent) from None
            entries[parent].highlight_ids.append(row["id"])
            sources[row["id"]] = parent
        else:
            children.setdefault(parent, []).append(row)

    skills, names, languages = [], {}, []

    def add_skill(parent, skill_id, name):
        """Keep the first usable spelling; return the id that now stands for the name."""
        if selected is not None and skill_id not in selected:
            return
        try:
            skill = Skill(id=skill_id, name=name)
        except ValidationError:
            return
        # A CV prints a shared skill once. Keep the source IDs so
        # a different entry cannot stand in for the selected one.
        if skill.name and ask_ids is not None:
            key = skill.name.casefold()
            if key in names:
                return names[key]
            names[key] = skill_id
        sources[skill_id] = parent
        skills.append(skill)
        return skill_id

    today = datetime.now(day_zone.get()).date()
    study = studied(rows, today)
    for parent, row in parents.items():
        kind = row["kind"]
        try:
            raw = json.loads(row["skills"])
            if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
                raise ValueError("Invalid skill list.")
            tags = EntryFields.normalized_skills([" ".join(name.split()) for name in raw])
        except ValueError:
            raise InvalidFact(parent) from None
        lines = children.get(parent, [])
        if (
            kind == "language"
            or (kind == "fact" and parent not in entries)
            or (kind == "skill" and not tags and not lines)
        ):
            kept = add_skill(parent, parent, row["title"])
            if kind == "language" and kept:
                languages.append(kept)
        # These lines have no entry above them, so each gets a number like a skill.
        for line in lines:
            add_skill(parent, line["id"], line["text"])
        if parent in entries:
            entries[parent].skills = tags
            if kind == "experience":
                named = {"title": row["own_title"], "organization": row["organization"]}
                dates = entries[parent].dates and entries[parent].dates.model_dump()
                entries[parent].employment = counts_as(
                    named, json.loads(row["metadata"]), dates, study, today
                )
        for name in tags:
            try:
                key = encode(["skill", parent, name.casefold()]).encode()
            except UnicodeEncodeError:
                raise InvalidFact(parent) from None
            skill_id = "skill:" + hashlib.sha256(key).hexdigest()
            add_skill(parent, skill_id, name)

    profile = DEFAULT_PROFILE
    if ask_ids is not None:
        profile = profile | _setting(conn, "profile", DEFAULT_PROFILE)["data"]
    facts = Facts(
        language=language,
        profile={key: profile[key] for key in ("name", "email", "phone", "location", "links")},
        headline=profile["headline"],
        entries=list(entries.values()),
        highlights=highlights,
        skills=skills,
        languages=languages,
        page_budget={"max_pages": 2},
    )
    return facts, sources, allowed


def chat_facts(conn, private):
    """Use checked original wording, including undated work, for the chat permission alone."""
    try:
        facts, *_ = _facts(conn, None, [])
    except ValueError:
        raise DomainError(422, "validation", "Check the wording and dates in Profile.") from None
    stories = _stories(_in_short(conn, facts.entries, private, {}))
    for entry in facts.entries:
        entry.in_short = stories.get(entry.id, "")
    if any(not item.title for item in facts.entries) or any(
        not item.text for item in facts.highlights
    ):
        raise DomainError(422, "validation", "Check the wording in Profile.")
    facts.skills = [skill for skill in facts.skills if skill.name]
    return facts


def chat_rules(conn, private):
    """The Writing rules for a text on a form or a letter, without contacts."""
    rows = conn.execute(
        """SELECT i.value->>'text', i.value->>'scope' FROM preference_sections p, json_each(p.items) i
           WHERE p.section='writing' AND i.value->>'scope' IS NOT 'cv' ORDER BY i.key"""
    )
    rules = ((without(text, private), scope) for text, scope in rows)
    return [f"Letters: {text}" if scope == "letter" else text for text, scope in rules if text]


def _agreed(conn):
    """The digests of the texts the person allowed for a CV."""
    row = conn.execute("SELECT data FROM settings WHERE key='in_short'").fetchone()
    return set(json.loads(row[0]).get("for_new_lines", [])) if row else set()


def _in_short(conn, entries, private, said):
    """What the person wrote about these entries under "In short", as it would go to the AI.

    A yes belongs to the exact text and is named by its digest, so changed words need another.
    ``said`` has the person's new answers. Without one, only an earlier yes lets a text go.
    """
    agreed = _agreed(conn)
    written = dict(conn.execute("SELECT id,narrative FROM knowledge WHERE narrative<>''"))
    texts = []
    for entry in entries:
        if not (text := without(written.get(entry.id, ""), private)):
            continue
        digest = hashlib.sha256(text.encode()).hexdigest()
        texts.append(
            {
                "digest": digest,
                "entry_id": entry.id,
                "title": entry.title,
                "organization": entry.organization,
                "text": text,
                "agreed": digest in agreed,
                "goes": said.get(digest, digest in agreed),
            }
        )
    return texts


def _stories(texts):
    """The approved text of each shared entry."""
    return {item["entry_id"]: item["text"] for item in texts if item["goes"]}


def remember(conn, texts):
    """Keep the person's answer about each "In short" text that they were shown."""
    agreed = _agreed(conn)
    kept = agreed - {one["digest"] for one in texts} | {
        one["digest"] for one in texts if one["goes"]
    }
    if kept != agreed:
        conn.execute(SET_SETTING, ("in_short", encode({"for_new_lines": sorted(kept)}), now()))


def _work_places(conn, data):
    """Add the place of work to the local print record only, after building the question."""
    jobs = {e["id"]: e for e in data["entries"] if e["kind"] == "experience"}
    if not jobs:
        return
    for key, place in conn.execute(
        """SELECT id,metadata->>'location' FROM knowledge
           WHERE id IN (SELECT value FROM json_each(?)) AND json_type(metadata,'$.location')='text'""",
        (encode(list(jobs)),),
    ):
        try:
            jobs[key]["location"] = one_line(place)
        except ValueError:
            raise DomainError(422, "validation", "Check the place of work in Profile.") from None


def _printable(facts):
    """A job needs dates. Skip empty text."""
    entries = [e for e in facts.entries if e.title and (e.kind != "experience" or e.dates)]
    parents = {e.id for e in entries}
    lines = [h for h in facts.highlights if h.text and h.entry_id in parents]
    ids = {h.id for h in lines}
    for entry in entries:
        entry.highlight_ids = [key for key in entry.highlight_ids if key in ids]
    return facts.model_copy(
        update={
            "entries": entries,
            "highlights": lines,
            "skills": [s for s in facts.skills if s.name],
            "languages": [s.id for s in facts.skills if s.name and s.id in facts.languages],
        }
    )


def _rows(facts):
    """Show the exact local wording and dates of each offered item."""
    texts = {line.id: line.text for line in facts.highlights}
    rows = [
        {
            "id": e.id,
            "kind": e.kind,
            "title": e.title,
            "organization": e.organization,
            "dates": format_dates(e.dates),
            "lines": [texts[i] for i in e.highlight_ids],
        }
        for e in facts.entries
    ]
    rows.extend(
        {"id": s.id, "kind": "skill", "title": s.name, "organization": "", "dates": "", "lines": []}
        for s in facts.skills
    )
    return rows


def _has_heading(facts):
    """Tell whether the printable facts include a job, project or degree."""
    return any(e.kind in ("experience", "project", "education") for e in facts.entries)


def _usual_language(conn, application_id):
    """The language a CV begins with: the ad's if Profile has it, else the last CV's unless
    Profile hides it, else the first in Profile."""
    titles = conn.execute(
        "SELECT title,visibility='hidden' FROM knowledge WHERE kind='language' "
        "ORDER BY position,created_at,id"
    ).fetchall()
    spoken = [title for title, hidden in titles if not hidden]
    withheld = {title for title, hidden in titles if hidden} - {*spoken}
    ad = conn.execute(
        "SELECT v.basis->'$.ad' FROM applications a JOIN jobs j ON j.id=a.job_id "
        f"JOIN job_verdicts v ON v.job_id=j.id WHERE a.id=? AND NOT {OTHER_AD_SQL}",
        (application_id,),
    ).fetchone()
    for code in written_languages(json.loads(ad[0])) if ad and ad[0] else ():
        for title in spoken:
            if code in languages_in(title):
                return title
    last = conn.execute(
        "SELECT snapshot->>'$.facts.language' FROM preparation_runs WHERE id="
        "(SELECT id FROM preparation_runs ORDER BY started_at DESC,rowid DESC LIMIT 1)"
    ).fetchone()
    if last and last[0] not in withheld:
        return last[0]
    return next(iter(spoken), None)


def preview(
    conn, application_id, language, ask_ids, wish="", in_short=None, look=None, with_photo=None
):
    """Build what the CV page shows and the frozen local inputs from one SQLite snapshot.

    ``in_short`` has the person's yes or no to texts by their digest.
    """
    job, _ = job_data(conn, application_id)
    if language is None:
        language = _usual_language(conn, application_id)
    if not language or not language.strip():
        raise DomainError(422, "language", "Choose a language for the CV.")
    try:
        raw, sources, _ = _facts(conn, language, sorted(set(ask_ids)))
        facts = _printable(raw)
        all_facts, parents, optional = _facts(conn, language, None)
        all_facts = _printable(all_facts)
    except ValueError:
        raise DomainError(422, "validation", "Check the wording and dates in Profile.") from None
    ask = {}
    for item in _rows(all_facts):
        parent = parents[item["id"]]
        if parent in optional:
            if parent in ask:
                ask[parent]["lines"].append(item["title"])
            else:
                ask[parent] = {
                    "id": parent,
                    "title": item["title"],
                    "organization": item["organization"],
                    "lines": item["lines"],
                    "included": parent in ask_ids,
                }
    hidden, unchecked = conn.execute("""
        SELECT count(*) FILTER(WHERE hidden), count(*) FILTER(WHERE NOT hidden AND NOT checked)
        FROM (SELECT visibility='hidden' hidden, verified checked FROM knowledge
              UNION ALL SELECT c.visibility='hidden' OR k.visibility='hidden', c.approved AND k.verified
              FROM claims c JOIN knowledge k ON k.id=c.knowledge_id)
    """).fetchone()
    no_dates = sum(
        1 + len(entry.highlight_ids)
        for entry in raw.entries
        if entry.kind == "experience" and not entry.dates
    )
    status, last, generation = conn.execute(
        f"""
        SELECT status,(SELECT id FROM preparation_runs WHERE application_id=a.id ORDER BY started_at DESC,rowid DESC LIMIT 1),{GENERATION}
        FROM applications a WHERE id=?""",
        (application_id,),
    ).fetchone()
    blocked = None
    if status == "closed":
        blocked = "closed"
    elif not job["text"].strip():
        blocked = "no_ad_text"
    elif any(len(word) > 100 for word in facts.profile.name.split()):
        # A long unbroken name clips even in the renderer's compact header.
        blocked = "unsupported_text"
    elif not _has_heading(facts):
        blocked = "no_selected_heading" if _has_heading(all_facts) else "no_facts"
    private = private_words(conn)
    in_short = _in_short(conn, facts.entries, private, in_short or {})
    going = _stories(in_short)
    for entry in facts.entries:
        entry.in_short = going.get(entry.id, "")
    data = facts.model_dump(mode="json")
    # The start builds the approved text again, so this cannot be drawn by lot. An ad cannot know the
    # ids in it.
    marker = hashlib.sha256(encode([application_id, last, generation, job, data]).encode())
    today = datetime.now(day_zone.get()).date()
    rules = conn.execute(
        """SELECT i.value->>'text' FROM preference_sections p, json_each(p.items) i
           WHERE p.section='writing' AND i.value->>'scope' IS NOT 'letter' ORDER BY i.key"""
    )
    rules = [text for (text,) in rules]
    sent = question(facts, job, private, wish, rules, marker.hexdigest()[:32], today)
    _work_places(conn, data)
    photo = _setting(conn, "cv_photo", False)
    if with_photo is None:
        with_photo = photo["data"] and _setting(conn, "cv_with_photo", False)["data"]
    elif not photo["data"]:
        with_photo = False
    look = look or _setting(conn, "cv_look", Look.CLASSIC)["data"]
    record = {
        "photo_version": photo["version"] if with_photo else None,
        "look": look,
        "job": job,
        "facts": data,
        "ask_ids": sorted(set(ask_ids)),
        "sources": sources,
        "sent": sent,
    }
    digest = hashlib.sha256(encode([application_id, last, generation, record]).encode()).hexdigest()
    return {
        "has_photo": photo["data"],
        "with_photo": with_photo,
        "look": look,
        "job": job,
        "language": language,
        "left_out": {"hidden": hidden, "unchecked": unchecked, "no_dates": no_dates},
        "sent": sent,
        "digest": digest,
        "blocked": blocked,
        "facts": _rows(facts),
        "ask": list(ask.values()),
        "in_short": in_short,
    }, record


def _lost_fact(conn, facts, page, key, reason=None, *, story=False):
    """Identify the original citation without disclosing withdrawn words."""
    numbers = fact_numbers(facts)
    number = next(n for n, ids in numbers.items() if key in ids and (not story or n.endswith(".0")))
    details = {"fact": number}
    for line in page.lines():
        if line.out:
            continue
        if number in line.facts or any(n.partition(".")[0] == number for n in line.facts):
            details["line_id"] = line.id
            break
    if not reason:
        exists = conn.execute(
            "SELECT 1 FROM knowledge WHERE id=? UNION ALL SELECT 1 FROM claims WHERE id=?",
            (key, key),
        ).fetchone()
        reason = "is no longer shared" if exists or key.startswith("skill:") else "was deleted"
    return DomainError(
        409, "facts_changed", f"Fact {number} {reason}. Check Profile and start again.", details
    )


def recheck(conn, application_id, record, proposal, *, change_look=False):
    """Revalidate only printed facts, their parents and what new words rest on, in the document
    transaction.

    A parent can be loaded without being selected, such as the job a printed skill is tagged
    on. It must stay visible and checked; nothing else of it is printed.
    """
    frozen = record["facts"]
    given = Facts.model_validate(frozen)
    checked = selection(given, proposal.page)
    if checked.invalid:
        raise DomainError(409, "changed", "Check the selected entries.", checked.invalid)
    printed, behind, told = checked.used, checked.stories, checked.parents
    stories = [entry for entry in given.entries if entry.id in behind]
    ids = printed | behind | told
    selected = {key: record["sources"][key] for key in ids}
    row = conn.execute("SELECT status FROM applications WHERE id=?", (application_id,)).fetchone()
    if not row or row[0] == "closed":
        raise DomainError(409, "closed", "Choose an open application.")
    try:
        facts, sources, *_ = _facts(conn, frozen["language"], record["ask_ids"], selected)
        current = facts.model_dump(mode="json")
        _work_places(conn, current)
    except ValueError:
        raise DomainError(409, "facts_changed", "Check the selected facts and try again.") from None

    def used(data):
        """What is not printed does not count, such as the other highlights of an entry."""
        unprinted = {"highlight_ids", "in_short", "employment", "skills"}
        return {
            item["id"]: {
                k: v
                for k, v in item.items()
                if k not in unprinted or (k in ("employment", "skills") and item["id"] in told)
            }
            for group in ("entries", "highlights", "skills")
            for item in data[group]
            if item["id"] in ids
        }

    short = _in_short(conn, stories, private_words(conn), {})
    agreed = _stories(short)
    before, after = used(frozen), used(current)
    for key, original in before.items():
        if key not in after:
            raise _lost_fact(conn, given, proposal.page, key)
        now = after[key]
        if "job_id" not in original:
            now.pop("job_id", None)
        if "separate" not in original and "separate" in now:
            # Older drafts printed neither the place of work nor grouped headings.
            now.pop("separate")
            if not original.get("location"):
                now["location"] = ""
        if original.get("job_id") not in printed and now.get("job_id") not in printed:
            original.pop("job_id", None)
            now.pop("job_id", None)
        if sources.get(key) != selected[key] or now != original:
            reason = (
                "can no longer be used" if "name" in original and "name" not in now else "changed"
            )
            raise _lost_fact(conn, given, proposal.page, key, reason)
    for entry in stories:
        if agreed.get(entry.id) != entry.in_short:
            same = any(s["entry_id"] == entry.id and s["text"] == entry.in_short for s in short)
            reason = "is no longer shared" if same else "changed or was removed"
            raise _lost_fact(conn, given, proposal.page, entry.id, reason, story=True)
    contacts = frozen["profile"]
    if change_look:
        # A reprint keeps the old contact line. New links can appear between its links.
        links = iter(facts.profile.links)
        same = all(link in links for link in given.profile.links) and all(
            not value or current["profile"][key] == value
            for key, value in contacts.items()
            if key != "links"
        )
    else:
        same = current["profile"] == contacts
    if not same:
        raise DomainError(409, "facts_changed", "Your contact details changed. Start again.")
    parents = {selected[key] for key in printed}
    claims = [key for key in printed if key != selected[key] and not key.startswith("skill:")]
    return sorted(parents), sorted(claims)
