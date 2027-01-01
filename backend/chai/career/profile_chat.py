"""The exact Profile chat text and the local records behind its labels.

Read in the caller's owner transaction, alongside the job checks. The template is
trusted. Only the rendered text goes to the program.
"""

import json
from collections import Counter
from secrets import token_hex
from typing import NamedTuple

from ..actors import require_owner
from ..errors import DomainError, conflict
from ..store import chats
from ..store.idempotency import fingerprint
from .cv_read import numbered
from .outgoing import chat_line, private_words
from .records import employment_of


class Target(NamedTuple):
    """One revision of an entry, line or preference section, including its place in a list."""

    kind: str
    id: str
    version: int
    index: int | None = None
    parent_id: str | None = None
    parent_version: int | None = None
    word: str | None = None


class Preview(NamedTuple):
    """The outgoing text, its local targets and the person's numbered words for quote checks."""

    sent: str
    targets: dict[str, Target]
    messages: dict[int, str]
    unchecked: int
    sources: dict
    fact_parents: list[str]
    search_text: str = ""
    periods: dict[str, dict] | None = None


def _entry(row, private, jobs):
    """Keep the fields shown on the entry, including a language's level in its summary."""
    fields = [row["title"], row["organization"], row["place"]]
    words = [chat_line(value, private) for value in fields if isinstance(value, str)]
    if row["dates"]:
        dates = json.loads(row["dates"])
        period = dates["start"]
        if dates["kind"] == "period":
            period += " to " + ("now" if dates["current"] else dates["end"])
        words.append(period)
    if row["kind"] == "experience":
        employment = employment_of(row, {"employment_kind": row["employment"]})
        if not row["employment"]:
            employment += " (as the title says)"
        words.extend(
            [
                f"Work type: {employment}",
                f"Level: {row['level'] or 'as the title says'}",
                "Shown separately: " + ("yes" if row["separate"] else "no"),
            ]
        )
    if job := jobs.get(row["job_id"]):
        words.append(f"Job: {job}")
    if description := chat_line(row["narrative"], private):
        words.append(f"Description: {description}")
    return " | ".join(filter(None, words))


def _records(conn, private, *, periods=None):
    """Label checked material only. Count outstanding checks as on the Profile page."""
    require_owner("read the Profile conversation")
    targets, wishes, profile, fact_parents = {}, [], [], []

    numbers = Counter()

    def label(target):
        """Short labels belong to this preview alone. Keep the revision map local."""
        numbers[target.kind] += 1
        key = target.kind[0].upper() + str(numbers[target.kind])
        targets[key] = target
        return key

    for section, items, version in conn.execute(
        "SELECT section,items,version FROM preference_sections "
        "WHERE section IN ('looking_for','ruled_out') ORDER BY section"
    ):
        heading = "Looking for" if section == "looking_for" else "Ruled out"
        for index, item in enumerate(json.loads(items)):
            if text := chat_line(item["text"], private):
                key = label(Target("wish", section, version, index, word=fingerprint(item)))
                wishes.append(f"{key}: {heading}: {text}")

    unchecked = 0
    facts = {}
    for row in conn.execute(
        "SELECT c.id,c.version,c.knowledge_id,c.text,c.always_include,c.approved,k.verified,k.visibility "
        "FROM claims c JOIN knowledge k ON k.id=c.knowledge_id "
        "WHERE c.visibility='visible' AND k.visibility<>'hidden' ORDER BY c.rowid"
    ):
        if not row["approved"]:
            unchecked += 1
        elif row["verified"] and row["visibility"] == "visible":
            facts.setdefault(row["knowledge_id"], []).append(row)

    entries = []
    jobs = {}
    for row in conn.execute(
        "SELECT id,version,kind,title,organization,dates,skills,narrative,separate,job_id,"
        "metadata->>'employment_kind' AS employment,metadata->>'job_level' AS level,"
        "CASE WHEN json_type(metadata,'$.location')='text' THEN metadata->>'location' END AS place,"
        "verified,visibility FROM knowledge "
        "WHERE visibility<>'hidden' ORDER BY rowid"
    ):
        if not row["verified"]:
            unchecked += 1
            continue
        if row["visibility"] != "visible":
            continue
        entry, version = row["id"], row["version"]
        skills = json.loads(row["skills"])
        kind = row["kind"]
        target = "language" if kind == "language" else "entry"
        if kind == "skill" and not skills:
            target = "skill"
        key = label(Target(target, entry, version))
        if periods is not None and row["dates"]:
            periods[key] = json.loads(row["dates"])
        if kind not in ("skill", "language"):
            fact_parents.append(key)
        if kind == "experience":
            jobs[entry] = key
        # A project may precede its job. Render entries once all job labels are known.
        entries.append((len(profile), key, row))
        profile.append("")
        for index, skill in enumerate(skills):
            if text := chat_line(skill, private):
                name = label(
                    Target("skill", entry, version, index, word=fingerprint({"skill": skill}))
                )
                profile.append(f"{name}: Skill on {key}: {text}")
        for fact in facts.get(entry, ()):
            if text := chat_line(fact["text"], private):
                name = label(
                    Target(
                        "fact", fact["id"], fact["version"], parent_id=entry, parent_version=version
                    )
                )
                what = "Starred fact" if fact["always_include"] else "Fact"
                profile.append(f"{name}: {what} on {key}: {text}")
    for index, key, row in entries:
        profile[index] = f"{key}: {row['kind'].capitalize()}: {_entry(row, private, jobs)}"
    return targets, wishes, profile, unchecked, fact_parents


def resolve(conn, expected, *, refresh=False):
    """Resolve the chosen labels again before saving, including each fact's parent version."""
    current, *_ = _records(conn, private_words(conn))
    result = expected.copy()
    available = set(current.values())
    for label, old in expected.items():
        if old in available:
            continue
        # A fresh comparison can follow a record, never another word at its old index.
        matches = [
            t
            for t in available
            if (t.kind, t.id, t.parent_id, t.word) == (old.kind, old.id, old.parent_id, old.word)
        ]
        if not refresh or len(matches) != 1:
            conflict()
        result[label] = matches[0]
    if len(set(result.values())) != len(result):
        conflict()
    return result


def comparison(conn, template, marker, sent=None):
    """One comparison reads the checked profile without the chat history or wishes."""
    periods = {}
    targets, _, profile, unchecked, parents = _records(conn, private_words(conn), periods=periods)
    if sent is not None and not profile:
        raise DomainError(409, "empty_profile", "Check an entry before comparing your CV.")
    targets = {key: value for key, value in targets.items() if value.kind != "wish"}
    if sent is None:
        if not any(t.kind == "skill" for t in targets.values()):
            raise DomainError(409, "no_skills", "Check a skill before grouping your skills.")
        sent = "Group my skills."
        targets = {
            key: t
            for key, t in targets.items()
            if t.kind == "skill" or (t.kind == "entry" and key not in parents)
        }
        return Preview(
            template.format(marker="PROFILE-" + marker, profile="\n".join(profile), message=sent),
            targets,
            {1: sent},
            unchecked,
            {"kind": "comparison", "skills": True},
            [],
        )
    prompt = template.format(
        marker="PROFILE-" + marker,
        profile="\n".join(profile),
        numbered=numbered(sent, prepared=True),
    )
    lines = dict(enumerate(sent.split("\n"), 1))
    return Preview(
        prompt, targets, lines, unchecked, {"kind": "comparison"}, parents, periods=periods
    )


def preview(
    conn,
    text,
    *,
    template,
    demands,
    marker=None,
    answering=None,
    web="",
    search_template="",
    searched=False,
):
    """Fill the marked template with this snapshot and the unmet points from profile_demands."""
    private = private_words(conn)
    periods = {}
    targets, wishes, profile, unchecked, fact_parents = _records(conn, private, periods=periods)
    sent = chat_line(text, private, links=True)
    if not sent:
        raise DomainError(422, "empty", "Write a message without contact details.")
    records = {fingerprint(target._asdict()) for target in targets.values()}
    if demands:
        records.add(fingerprint({"demands": demands}))
    sources = {"kind": "sources", "records": sorted(records)}
    rows = chats.messages(conn, None)
    talk, messages = [], {}
    for person, reply in zip(rows[::2], rows[1::2], strict=True):
        if reply["id"] == answering or not chats.delivery(person):
            continue
        # A later answer may repeat anything in the earlier conversation.
        parts = json.loads(reply["parts"])
        if parts and parts[0].get("kind") == "comparison":
            continue
        if (
            not parts
            or parts[0].get("kind") != "sources"
            or not records.issuperset(parts[0]["records"])
        ):
            talk.clear()
            messages.clear()
            continue
        if words := chat_line(person["as_sent"], private, links=True):
            messages[len(talk) + 1] = words
            talk.append(f"{len(talk) + 1} Person: {words}")
        if reply["state"] == "complete" and (words := chat_line(reply["as_sent"], private)):
            talk.append(f"{len(talk) + 1} Chai: {words}")
    messages[len(talk) + 1] = sent
    talk.append(f"{len(talk) + 1} Person: {sent}")

    for name, value in (("demands", demands), ("web", web)):
        token = "{" + name + "}\n"
        if not value and token in template:
            before, after = template.split(token)
            template = before.rsplit("{marker}", 1)[0] + after
    if searched:
        template = "\n\n".join(part for part in template.split("\n\n") if "<search/>" not in part)
    mark = "PROFILE-" + (marker or token_hex(16))
    prompt = template.format(
        marker=mark,
        wishes="\n".join(wishes),
        profile="\n".join(profile),
        demands=demands,
        web=web,
        messages="\n".join(talk),
        number=len(talk),
    )
    search_text = search_template.format(
        marker=mark,
        wishes="\n".join(wishes),
        messages="\n".join(chat_line(line, private) for line in list(messages.values())[-3:]),
    )
    return Preview(
        prompt, targets, messages, unchecked, sources, fact_parents, search_text, periods
    )
