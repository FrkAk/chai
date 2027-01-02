"""The exact Profile chat text and the local records behind its labels.

Read in the caller's owner transaction, alongside the job checks. The template is
trusted. Only the rendered text goes to the program.
"""

import json
from collections import Counter
from secrets import token_hex
from typing import NamedTuple

from ..actors import require_owner
from ..common import encode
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
    # What to keep of the saved talk once this message is answered, and whether one goes on.
    talk: dict | None = None
    continues: bool = False


def _entry(row, private, jobs):
    """Keep the fields shown on the entry, including a language's level in its summary."""
    words = [
        chat_line(row["title"], private),
        chat_line(row["organization"], private, organization=True),
        chat_line(row["place"] or "", private),
    ]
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


def _records(conn, private, *, periods=None, after=0):
    """Label checked material only, with numbers above ``after``. Count outstanding checks as on
    the Profile page."""
    require_owner("read the Profile conversation")
    targets, wishes, profile, fact_parents = {}, [], [], []

    numbers = Counter()

    def label(target):
        """Short labels belong to this preview alone. Keep the revision map local."""
        numbers[target.kind] += 1
        key = target.kind[0].upper() + str(after + numbers[target.kind])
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


def current_targets(conn, private):
    """The revisions that can still be used with their original list positions."""
    current, *_ = _records(conn, private)
    return set(current.values())


def resolve(conn, expected, *, refresh=False):
    """Resolve the chosen labels again before saving, including each fact's parent version."""
    available = current_targets(conn, private_words(conn))
    result = expected.copy()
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


def _identities(targets):
    """Only list members need their own fingerprint. Their index can change."""
    return {
        fingerprint({"id": t.id, "word": t.word, "fact": t.kind == "fact"})
        for t in targets.values()
    }


def check_list_removal(conn, stored, items):
    """Outside chat, a missing skill or wish ends sharing even when another takes its place."""

    def identities(values):
        """Use the same item fingerprints as the labels, independent of list order."""
        return Counter(fingerprint({"skill": v} if isinstance(v, str) else v) for v in values)

    if identities(json.loads(stored)) - identities(items):
        chats.keep_profile_local(conn)


def _exchanges(conn):
    """Each message with its reply and the record of what went with it. A comparison is no talk."""
    rows = chats.messages(conn, None)
    for person, reply in zip(rows[::2], rows[1::2], strict=True):
        parts = json.loads(reply["parts"])
        source = parts[0] if parts else {}
        if source.get("kind") != "comparison":
            yield person, reply, source


def _history(conn, targets, identities, demands=""):
    """Return the shared exchanges and the last reply that cut off earlier ones."""
    history = []
    cutoff = None
    # Older replies prove visibility only for an exact revision and job block.
    available = identities | {fingerprint(t._asdict()) for t in targets.values()}
    if demands:
        available.add(fingerprint({"demands": demands}))
    for person, reply, source in _exchanges(conn):
        # A stopped answer proves nothing, but what went with its message is in the talk.
        if chats.delivery(person) is False:
            continue
        if source.get("kind") == "sources" and available.issuperset(source["records"]):
            history.append((person, reply))
        else:
            # A later answer may repeat anything in the earlier conversation.
            history.clear()
            cutoff = reply
    return history, cutoff


def shared_replies(ws, conn):
    """Before a decision, establish which turns can follow the replacement records."""
    targets, *_ = _records(conn, private_words(conn))
    history, cutoff = _history(conn, targets, _identities(targets), ws.profile_demands(conn))
    return [reply["id"] for _, reply in history], cutoff and cutoff["id"]


def follow_replacements(conn, replies, cutoff):
    """A rewrite can hide its sources and create new rows. Undo does the reverse."""
    if cutoff:
        # A skill or wish added back in chat has the same fingerprint as the deleted one.
        conn.execute(
            "UPDATE chat_messages SET parts=json_set(parts,'$[0].kind','local') WHERE id=?",
            (cutoff,),
        )
    if not replies:
        return
    targets, *_ = _records(conn, private_words(conn))
    identities = encode(sorted(_identities(targets)))
    conn.executemany(
        "UPDATE chat_messages SET parts=json_set(parts,'$[0].records',json(?)) WHERE id=?",
        ((identities, key) for key in replies),
    )


def _fill(template, **sections):
    """Put in the words of each section. One without any goes with its heading."""
    for name, words in sections.items():
        token = "{" + name + "}\n"
        if words is None and token in template:
            before, after = template.split(token)
            template = before.rsplit("{marker}", 1)[0] + after
    return template.format(**sections)


def _said(conn, talk, private, answering):
    """The person's numbered messages that the harness may have in this talk."""
    words = [
        chat_line(person["as_sent"], private, links=True)
        for person, reply, _ in _exchanges(conn)
        if person["number"] >= talk["from"]
        and reply["id"] != answering
        and chats.delivery(person) is not False
    ]
    return dict(enumerate(words, 1))


def preview(
    conn,
    text,
    *,
    template,
    later="",
    demands,
    marker=None,
    talk=None,
    answering=None,
    web="",
    search_template="",
    searched=False,
):
    """Fill the marked template with this snapshot and the unmet points from profile_demands.

    To go on with ``talk``, ``later`` takes only the message and, if it changed, the profile. The
    talk ends once something that went with it is no longer shared, except what the person changed
    in the chat itself (follow_replacements). ``answering`` is the reply that is being written to
    this very message.
    """
    private = private_words(conn)
    sent = chat_line(text, private, links=True)
    if not sent:
        raise DomainError(422, "empty", "Write a message without contact details.")

    def read(after):
        """The profile with labels above this number, and a mark to notice any change of it."""
        periods = {}
        records = _records(conn, private, periods=periods, after=after)
        return records, periods, fingerprint({"records": records[1:3], "demands": demands})

    after = talk["after"] if talk else 0
    records, periods, state = read(after)
    identities = _identities(records[0])
    if talk:
        _, cutoff = _history(conn, records[0], identities, demands)
        if cutoff and cutoff["number"] > talk["from"]:
            talk = None
    known = bool(talk) and talk["profile"] == state
    if not known:
        # Labels are never used twice, so an old one cannot name another record.
        after = talk["labels"] if talk else 0
        records, periods, state = read(after)
    targets, wishes, profile, unchecked, fact_parents = records

    messages = _said(conn, talk, private, answering) if talk else {}
    number = len(messages) + 1
    messages[number] = sent
    mark = "PROFILE-" + (marker or token_hex(16))
    # The labels of the newest profile start above "after". "labels" is the highest one so far.
    kept = {
        "marker": talk["marker"] if talk else mark,
        "profile": state,
        "after": after,
        "labels": max([after, *(int(label[1:]) for label in targets)]),
    }
    if searched:
        template = "\n\n".join(part for part in template.split("\n\n") if "<search/>" not in part)
    # A changed profile without any demands must say so, or the earlier ones would still count.
    prompt = _fill(
        later if talk else template,
        marker=kept["marker"],
        wishes=None if known else "\n".join(wishes),
        profile=None if known else "\n".join(profile),
        demands=None if known or not (demands or talk) else demands,
        web=web or None,
        messages=f"{number} Person: {sent}",
        number=number,
    )
    search_text = search_template.format(
        marker=mark,
        wishes="\n".join(wishes),
        messages="\n".join(chat_line(line, private) for line in list(messages.values())[-3:]),
    )
    return Preview(
        prompt,
        targets,
        messages,
        unchecked,
        {"kind": "sources", "records": sorted(identities)},
        fact_parents,
        search_text,
        periods,
        (talk or {}) | kept,
        bool(talk),
    )
