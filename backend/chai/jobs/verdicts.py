"""Relevance verdicts: an agent's stored judgment of a new job, checked by the service.

A job has at most one verdict (``job_verdicts``): ``fits``, ``maybe`` or ``no_fit``.
The agent judges. A ``no_fit`` needs words that the service finds in the ad.
A verdict changes no triage, version or application.
A verdict is outdated once the ad, or what went of the owner with it, is no longer so.
The owner can keep a job marked ``no_fit``, which is then not judged again;
restoring one an agent dismissed keeps it too.
"""

import hashlib
import json
import re
import unicodedata
from contextlib import contextmanager

from ..actors import current_actor, require_owner
from ..career.background import COUNTED, numbered_references, referred
from ..career.employers import without_legal_form
from ..career.outgoing import chat_line, private_words, without
from ..common import clean_line, comparable, encode, now, posting_complete, run_items
from ..errors import DomainError, conflict, missing
from ..language_signals import required_languages, spoken_codes, written_languages
from ..models import REASON_CHARS, JobJudge
from ..store import events
from .evidence import POSTING_CHARS
from .groups import FROM_VERDICT, OTHER_AD_SQL
from .judging import ANSWER_FORM, note_overtaken
from .judging.head import head_lines, open_to, pay_field, released_ad
from .judging.person import (
    check_answer,
    person,
    search_lines,
    still_so,
    went,
)
from .judging.wishes import keeps_opinion, note_refusal

# A longer quote is refused, never cut: without its end it can say the opposite.
STORED_QUOTE_CHARS = 600
# Shorter words prove nothing.
SHORTEST_QUOTE = 3
# What a program reads before these fields of an ad, and can copy with them.
_LABEL = re.compile("^(?:Title|Company|Location): ")
# Why an answer is refused whatever it says: what it was made from is no longer so.
_OVERTAKEN = ("person_changed", "search_not_described", "conflict", "job_not_new", "job_kept")
_SUMMARY = (
    "'verdict',v.verdict,'reason',v.reason,'basis',json(v.basis),"
    f"'form',v.form,'went',v.background,'outdated',json(iif({OTHER_AD_SQL},'true','false')),"
    "'kept_at',v.kept_at,'judged_at',v.judged_at,'judged_by',v.judged_by,'model',v.model"
)
VERDICT_SQL = f"(SELECT json_object({_SUMMARY}) {FROM_VERDICT})"
VERDICT_DETAIL_SQL = f"(SELECT json_object({_SUMMARY},'quotes',json(v.quotes)) {FROM_VERDICT})"

# Walk newest jobs first. An edited ad or changed background invalidates the whole check.
PROFILE_DEMANDS_SQL = f"""
SELECT j.title,j.company,v.basis->'points' AS points
FROM jobs j INDEXED BY jobs_created JOIN job_verdicts v ON v.job_id=j.id
WHERE (j.triage='shortlisted' OR (j.triage='new' AND v.verdict IN ('fits','maybe')))
 AND NOT {OTHER_AD_SQL} AND v.background=? AND v.form=?
 AND json_array_length(v.basis,'$.points')>0
ORDER BY j.created_at DESC,j.id
"""


def profile_demands(conn):
    """Only the job title and unmet requests, inside the Profile chat's outside-text block."""
    require_owner("read the Profile conversation")
    if not conn.execute("SELECT 1 FROM job_verdicts LIMIT 1").fetchone():
        return ""
    status = {"no": "not shown", "partly": "only partly shown", "unknown": "unclear"}
    private = private_words(conn)
    jobs, lines = 0, []
    # Twenty jobs at about 200 characters each, under 7% of the Desk chat's text limit.
    remaining = 4000
    for row in conn.execute(PROFILE_DEMANDS_SQL, (still_so(conn), ANSWER_FORM)):
        points = [p for p in json.loads(row["points"]) if p["meets"] in status and p["asks"]]
        if not points:
            continue
        company = without_legal_form(row["company"])
        employer = (
            re.compile(rf"(?<!\w){re.escape(company)}(?!\w)", re.IGNORECASE) if company else None
        )
        title = chat_line(row["title"], private)
        names = re.findall(r"\w+", company.casefold())
        if set(names).intersection(re.findall(r"\w+", title.casefold())):
            title = ""
        first = True
        for point in points:
            words = chat_line(point["asks"], private)
            # A later word of the name can be the trade the job asks for.
            if (
                not words
                or (employer and employer.search(words))
                or (names and names[0] in re.findall(r"\w+", words.casefold()))
            ):
                continue
            line = f"- {status[point['meets']]}: {words}"
            if first:
                if title:
                    line = title + "\n" + line
                jobs += 1
                first = False
            if len(line) > remaining:
                return "\n".join(lines)
            lines.append(line)
            remaining -= len(line) + 1
        if jobs == 20:
            break
    return "\n".join(lines)


def _search_lines(conn):
    """The owner's lines on the search, each as it is and as the judging runner reads it."""
    private = private_words(conn)
    return [
        text
        for (line,) in conn.execute(
            "SELECT value->>'text' FROM preference_sections,json_each(items) "
            "WHERE section IN ('looking_for','ruled_out')"
        )
        for text in (line, without(line, private, wishes=True))
    ]


def _wish_ref(line):
    """Name a search line or an allowed fact without storing its text."""
    return "wish " + hashlib.sha256(line.encode()).hexdigest()


def told_now(conn, detail):
    """What a stored answer is read against: ``still_so`` and, for its ``detail``, the lines of
    the background by reference and the owner's lines on the search."""
    told = person(conn)
    lines = referred(conn) if detail else {}
    if detail:
        lines.update({_wish_ref(text): text for text in told["looking_for"] + told["ruled_out"]})
    return went(told["person_version"]), lines


def can_read_answer(form, made_with, goes):
    """Apply the same permission to a reason and anything inferred from its ad fields."""
    actor = current_actor()
    return not actor.is_agent or (
        actor.scope == "interactive" and form == ANSWER_FORM and made_with == goes
    )


def read_verdict(stored, now_told, signals, *, detail=False):
    """A verdict from the SQL above as the current actor may read it.

    ``now_told`` reads ``told_now``. A line shows only while it still reads the same, and a note
    with its line. A note without a line in the person's own words from Profile can retell any of
    them, so it also needs all that goes of it to be what the answer was made with. A key needs
    that for the whole answer, unchanged wishes and the right to read Profile. The owner always reads
    the reason.
    """
    if not stored:
        return None
    verdict = json.loads(stored)
    basis, made_with, (goes, lines) = verdict.pop("basis"), verdict.pop("went"), now_told()
    (old_wishes, _, old_background), (new_wishes, _, new_background) = (
        parts.partition("-") for parts in (made_with, goes)
    )
    same_wishes = old_wishes == new_wishes
    form = verdict.pop("form")
    current = bool(basis) and old_background == new_background
    told = can_read_answer(form if basis else 0, made_with, goes)
    # The check can repeat a private line even in the currency or language level.
    ad = basis.get("ad") if told and not verdict["outdated"] else None
    verdict["outdated"] |= made_with != goes

    def reworded(ref):
        """Whether only chai writes this line in another way, since the person changed nothing."""
        return bool(ref) and current and not ref.startswith((COUNTED, "wish "))

    if not told:
        verdict["reason"] = ""
    if points := basis.get("points"):
        verdict["points_met"] = sum(point["meets"] == "yes" for point in points)
        verdict["points_total"] = len(points)
    if ad:
        signals["required"] = required_languages(ad)
        signals["languages"] = written_languages(ad)
        if signals["languages"]:
            signals["language"] = signals["languages"][0]
    if ad and (ad["pay"]["from"] or ad["pay"]["to"]):
        verdict["pay"] = ad["pay"]
    if not detail:
        return verdict
    broken = [
        {"line": lines[rule["line"]], "quote": rule["quote"]}
        for rule in basis.get("rules_out", ())
        if told and rule["quote"] and rule["line"] in lines
    ]
    verdict["rules_out"] = broken
    verdict["against"] = broken[0]["line"] if broken else ""
    verdict["highlights"] = basis.get("highlights", [])
    verdict["ad"] = ad
    # Like the reason, these can retell what went of the person.
    verdict["check"] = basis.get("check", []) if told else []
    rows = []
    for point in basis.get("points", ()):
        refs = point["facts"]
        same = all(ref in lines or reworded(ref) for ref in refs) if refs else same_wishes
        if not refs or any(ref.startswith((COUNTED, "wish ")) for ref in refs):
            same &= current
        rows.append(
            {
                # Without the ad's words it can hold anything, also a line that is gone since.
                "asks": point["asks"] if told and (point["quote"] or current) else "",
                "quote": point["quote"],
                "found": bool(point["quote"]),
                "person": point["meets"],
                "line": lines.get(refs[0], "") if refs and told else "",
                "note": point["how"] if same and told else "",
            }
        )
    return verdict | {"rows": rows}


def _check_call(conn, value, *, item=None):
    """Check the person's version before resolving the numbers of this answer."""
    numbered = bool(item and (item.rules_out or any(point.facts for point in item.points)))
    told, without_facts = check_answer(conn, value.person_version, numbered)
    if not any(_search_lines(conn)):
        raise DomainError(
            422,
            "search_not_described",
            "The owner has not said what they look for or rule out. Ask them first.",
        )
    if not numbered:
        return {}, without_facts
    refs = numbered_references(conn)
    search = search_lines(refs, told["looking_for"], told["ruled_out"])
    return refs | {n: _wish_ref(text) for n, text in search.items()}, without_facts


def check_new(row):
    """Refuse a job that is not new or was kept by the owner."""
    if row is None:
        missing("Job")
    if row["triage"] != "new":
        raise DomainError(
            409, "job_not_new", "Only a new job takes a verdict.", {"triage": row["triage"]}
        )
    if row["kept_at"]:
        raise DomainError(409, "job_kept", "The owner kept this job. It is not judged again.")


def _check_job(row, item):
    """Refuse a job that takes no verdict or changed since it was read."""
    check_new(row)
    if row["content_version"] != item.content_version:
        conflict(details={"current_version": row["content_version"], "id": row["id"]})


def _found(texts, raw):
    """Keep only whole words found in the ad, never a guess about the person."""
    quote = clean_line(raw)
    copies = [quote]
    if _LABEL.match(quote):
        copies.append(_LABEL.sub("", quote))
    elif quote[:1] + quote[-1:] in ('""', "“”", "„“", "«»"):
        # A harness sometimes puts quotation marks around an otherwise exact copy.
        copies.append(quote[1:-1].strip())
    for words in copies:
        if len(words) < SHORTEST_QUOTE:
            continue
        # Whole words: "Java" does not stand in "JavaScript".
        whole = re.compile(rf"(?:(?<!\w)|(?!\w)){re.escape(comparable(words))}(?:(?!\w)|(?<!\w))")
        if any(whole.search(text) for text in texts):
            return words
    return ""


def _has_address(text):
    """Whether a link or an address stands in ``text``."""
    return any(mark in comparable(text) for mark in ("://", "www.", "@"))


def _check_reason(raw, runner):
    """The reason as it is stored: one line for the owner."""
    reason = clean_line(raw)
    if runner and len(reason) > REASON_CHARS:
        raise DomainError(422, "reason_too_long", f"Use at most {REASON_CHARS} characters.")
    if (
        not 1 <= len(reason) <= REASON_CHARS
        # A harness can wrap its sentence. Only the spaces change.
        or (not runner and len(raw.splitlines()) > 1)
        or not any(char.isalnum() for char in reason)
        # A lone surrogate cannot be stored. JobJudge refuses it wherever a length is given.
        or any(unicodedata.category(char) == "Cs" for char in reason)
        or _has_address(reason)
    ):
        raise DomainError(
            422,
            "verdict_reason",
            f"The reason is one line of text, 1 to {REASON_CHARS} characters, without a link or "
            "address.",
        )
    return reason


def _check_verdict(conn, row, item, refs, without_facts):
    """Keep the model's answer in order, with only proven quotes and permitted references."""
    runner = current_actor().scope == "matching"
    if item.verdict == "fits" and (
        (runner and len(row["posting"]) > POSTING_CHARS)
        or not posting_complete(row["posting"], row["metadata"], row["overrides"])
    ):
        raise DomainError(
            422,
            "posting_incomplete",
            "The posting text is incomplete. Add it with jobs_update, or judge maybe.",
        )

    metadata = json.loads(row["metadata"])
    fields = head_lines(
        open_to(dict(row) | {"metadata": metadata}), pay_field(metadata, row["metadata_origin"])
    )
    original = [comparable(row[name]) for name in ("title", "company", "location", "posting")]
    texts = [*original, *map(comparable, fields)]

    def note(text):
        """Keep notes on one line and leave out addresses."""
        return "" if _has_address(text) else clean_line(text)

    points = []
    for point in item.points:
        quote = _found(texts, point.quote)
        points.append(
            {
                "asks": note(point.asks),
                "quote": quote,
                "meets": point.meets,
                "how": note(point.how),
                "facts": [ref for n in point.facts if (ref := refs.get(n))],
            }
        )
    broken = []
    quotes = []
    for rule in item.rules_out:
        if quote := _found(texts, rule.quote):
            quotes.append(quote)
            if ref := refs.get(rule.line):
                broken.append({"line": ref, "quote": quote})
    highlights = [quote for raw in item.highlights if (quote := _found(texts, raw))]
    quotes.extend(p["quote"] for p in points if p["quote"])
    # The current page puts these quotes beside the broken wish. Keep other
    # highlights apart unless they are the only evidence for a rejection.
    if item.verdict == "no_fit" and not quotes:
        if not highlights:
            raise DomainError(
                422,
                "quote_not_found",
                "no_fit needs exact words from the ad. Copy them or judge maybe.",
            )
        quotes = highlights
    ad = item.ad.model_dump(by_alias=True, exclude_unset=True)
    for part in (ad["home_office"], ad["contract"], ad["agency"], ad["pay"]):
        part["quote"] = _found(texts, part["quote"])
    if hours := ad.get("hours"):
        hours["quote"] = _found(texts, hours["quote"])
    released = None
    if runner and (ad.get("written_in") or ad["languages"]):
        released = [comparable(text) for text in released_ad(row, private_words(conn)).values()]

    def language_quote(raw):
        """Neither a generated heading nor text withheld from the check is evidence."""
        quote = _found(original, raw)
        return _found(released, quote) if released and quote else quote

    if ad.get("written_in") is not None:
        ad["written_in"] = [
            {"tag": note(entry["tag"]), "quote": quote}
            for entry in ad["written_in"]
            if (quote := language_quote(entry["quote"]))
        ]
    for language in ad["languages"]:
        language["quote"] = language_quote(language["quote"])
        if language.get("tag"):
            language["tag"] = note(language["tag"])
        language["language"] = note(language["language"])
        language["level"] = note(language["level"] or "") or None
    basis = {
        "points": points,
        "rules_out": broken,
        "highlights": highlights,
        "check": list(filter(None, map(note, item.check))),
        "ad": ad,
        "score": item.score,
    }
    if without_facts:
        basis["without_facts"] = without_facts
    return item.verdict, _check_reason(item.reason, runner), encode(quotes), encode(basis)


@contextmanager
def _refusals_noted(workspace, items):
    """Note a refusal of the judging runner's ``items``: for the jobs the owner asked for, and
    where a change is the reason."""
    try:
        yield
    except DomainError as error:
        actor = current_actor()
        if actor.scope == "matching":
            with workspace.db.transaction() as conn:
                for item in items:
                    note_refusal(conn, item.job_id, actor.id)
                    if error.code in _OVERTAKEN:
                        note_overtaken(conn, item.job_id, actor.id)
        raise


def _take_handout(workspace, conn, item):
    """End the job's handout, so no late or repeated answer of the judging runner replaces
    this verdict; the runner itself answers only a job it still has, from the CLI that may
    still check jobs."""
    from .judging.settings import gate

    actor = current_actor()
    entry = f'$.pending."{item.job_id}"'
    runner, cli = actor.scope == "matching", None
    if runner:
        data, _, hold = gate(workspace, conn)
        cli = None if hold else data["harness"]
    taken = conn.execute(
        "UPDATE settings SET data=json_remove(data,?1,?5) WHERE key='matching_runtime' "
        "AND (NOT ?2 OR (json_extract(data,?1||'[0]')=?3 AND json_extract(data,?1||'[1]')=?4))",
        (entry, runner, actor.id, cli, f'$.recheck.jobs."{item.job_id}"'),
    ).rowcount
    if runner and (not taken or keeps_opinion(conn, item)):
        raise DomainError(409, "not_handed_out", "This job is not waiting for your verdict.")


def keep_hidden(conn, job_id):
    """Keep the job if its verdict hides it, and record whose. Returns whether it did."""
    kept = conn.execute(
        "UPDATE job_verdicts SET kept_at=? WHERE job_id=? AND verdict='no_fit' "
        "AND kept_at IS NULL RETURNING judged_by",
        (now(), job_id),
    ).fetchone()
    if kept is None:
        return False
    # A merge can move this event to a job another agent judged.
    events.record(conn, "verdict_kept", payload={"judged_by": kept["judged_by"]}, job_id=job_id)
    return True


class Verdicts:
    """Judging new jobs, and the owner's Keep on one an agent marked as not relevant."""

    @staticmethod
    @contextmanager
    def carry_verdicts(conn, before, after):
        """Carry current verdicts across the language edit made inside, unless their evidence
        changed.

        A cited language line changes with the edit. Otherwise only a required
        group that changed between unknown, met and unmet needs a check.
        """
        told = still_so(conn)
        yield

        previous, current = spoken_codes(before), spoken_codes(after)

        def changed(raw):
            """Compare only languages this answer says are required."""
            if not raw:
                return False
            return any(
                not previous
                or not current
                or previous.isdisjoint(group) != current.isdisjoint(group)
                for group in required_languages(json.loads(raw))
            )

        conn.create_function("languages_changed", 1, changed)
        conn.execute(
            """
            UPDATE job_verdicts SET background=:now_told
            WHERE background=:told
              AND NOT EXISTS(SELECT 1 FROM json_tree(basis) WHERE atom LIKE 'counted Languages %')
              AND NOT languages_changed(basis->'$.ad')
            """,
            {"told": told, "now_told": still_so(conn)},
        )

    def judge_jobs(self, value: JobJudge):
        """Store a verdict per job; each item is checked and fails on its own."""
        with _refusals_noted(self, value.items), self.db.connect() as conn:
            _check_call(conn, value)

        def apply(item):
            """Check one verdict and replace the job's current one."""
            with _refusals_noted(self, [item]), self.db.transaction() as conn:
                refs, without_facts = _check_call(conn, value, item=item)
                row = conn.execute(
                    "SELECT j.*,v.kept_at FROM jobs j "
                    "LEFT JOIN job_verdicts v ON v.job_id=j.id WHERE j.id=?",
                    (item.job_id,),
                ).fetchone()
                _check_job(row, item)
                checked = _check_verdict(conn, row, item, refs, without_facts)
                _take_handout(self, conn, item)
                conn.execute(
                    "INSERT OR REPLACE INTO job_verdicts(job_id,verdict,reason,quotes,"
                    "basis,form,background,content_version,looking_for_version,"
                    "ruled_out_version,judged_by,judged_at,model) "
                    "VALUES(?,?,?,?,?,?,?,?,"
                    "(SELECT version FROM preference_sections WHERE section='looking_for'),"
                    "(SELECT version FROM preference_sections WHERE section='ruled_out'),?,?,?)",
                    (
                        item.job_id,
                        *checked,
                        ANSWER_FORM,
                        went(value.person_version),
                        item.content_version,
                        current_actor().label,
                        now(),
                        clean_line(value.model),
                    ),
                )
                payload = {"verdict": item.verdict}
                if current_actor().scope == "matching":
                    payload["automatic"] = True  # the label cannot say it: names can be the same
                    (turn,) = conn.execute(
                        "SELECT json_extract(data,?) FROM settings WHERE key='matching_runtime'",
                        (f'$.turns."{item.job_id}"',),
                    ).fetchone()
                    if turn:
                        payload["turn"] = turn
                events.record(conn, "job_judged", payload=payload, job_id=item.job_id)
            return payload

        return run_items(self.db, value.items, lambda item: item.job_id, apply)

    def keep_job(self, job_id, kept, expected_kept_at=None):
        """Keep a hidden job despite its verdict, or undo the Keep made at expected_kept_at.

        A job that is already kept, or no longer kept, stays as it is.
        """
        require_owner("keep a job")
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT j.triage,v.kept_at FROM jobs j "
                "LEFT JOIN job_verdicts v ON v.job_id=j.id WHERE j.id=?",
                (job_id,),
            ).fetchone()
            if row is None:
                missing("Job")
            if kept and not row["kept_at"]:
                if row["triage"] != "new" or not keep_hidden(conn, job_id):
                    raise DomainError(
                        409, "job_not_hidden", "Only a new job marked as not relevant can be kept."
                    )
            elif row["kept_at"] and not kept:
                if row["kept_at"] != expected_kept_at:
                    conflict(
                        "This job was kept again since. Reload it first.",
                        {"current_kept_at": row["kept_at"], "id": job_id},
                    )
                conn.execute("UPDATE job_verdicts SET kept_at=NULL WHERE job_id=?", (job_id,))
                events.record(conn, "verdict_unkept", job_id=job_id)
            # Read here: after the commit it could be the Keep of another request.
            return self.job_summary(job_id, conn)
