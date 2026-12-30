"""Where a new job stands and why, and which one is checked next.

A new job is in one group: ``relevant``, ``hidden`` or ``unchecked``. Lists, counts and
each job read it here. A job the owner circled or put aside has none.
"""

import json
from datetime import date, timedelta

from ..common import encode
from .ad_age import FIRST_DATE_SQL
from .job_signals import SIGNAL_FILTERS, UNLISTED_SQL
from .judging import MAX_AD_AGE_DAYS
from .judging.close_titles import close_titles
from .judging.person import still_so

FROM_VERDICT = "FROM job_verdicts v WHERE v.job_id=j.id"
# A later judgment clears a failure, even when both were recorded on the same clock tick.
_REFUSAL = (
    "(SELECT CASE WHEN e.kind='job_check_refused' AND e.payload->>'content_version'=j.content_version "
    "THEN e.payload END "
    "FROM events e WHERE e.job_id=j.id "
    "AND e.kind IN ('job_check_refused','job_judged') ORDER BY e.rowid DESC LIMIT 1)"
)
OTHER_AD_SQL = "(v.content_version<>j.content_version)"
# A failed retry can supersede the explanation without lifting the stop on the same inputs.
REFUSAL_SQL = (
    "(SELECT CASE WHEN r IS NULL THEN NULL WHEN (SELECT kind='job_check_failed' FROM events "
    "WHERE job_id=j.id AND kind IN ('job_check_refused','job_check_failed','job_judged') "
    "ORDER BY rowid DESC LIMIT 1) THEN json_set(r,'$.refusal','failed') ELSE r END "
    f"FROM (SELECT {_REFUSAL} AS r LIMIT 1))"
)
_OUTDATED = f"({OTHER_AD_SQL} OR v.background<>'{{background}}')"
GROUP_SQL = (
    "CASE WHEN j.triage='new' THEN coalesce("
    f"(SELECT iif(v.verdict='no_fit' AND v.kept_at IS NULL,'hidden','relevant') {FROM_VERDICT}),"
    "'unchecked') END"
)
# Unlisted overlaps the three groups, which add up to the new jobs. Each names triage itself:
# from within the CASE no index is used.
GROUPS = {
    **{
        name: f"(j.triage='new' AND {GROUP_SQL}='{name}')"
        for name in ("relevant", "hidden", "unchecked")
    },
    "unlisted": f"(j.triage='new' AND {SIGNAL_FILTERS['no_longer_listed']})",
}
# The UTC day of a metadata date. A plain day or UTC moment that SQLite writes back unchanged
# is real; "+0 days" makes every version roll 2026-02-30 to 2 March. publication_day reads
# any other form, more slowly.
_DATE = (
    "(SELECT CASE value WHEN date(value,'+0 days') THEN value "
    "WHEN strftime('%Y-%m-%dT%H:%M:%SZ',value,'+0 days') THEN substr(value,1,10) "
    "ELSE publication_day(value) END "
    "FROM (SELECT json_extract(j.metadata,'$.{}') AS value) WHERE value IS NOT NULL)"
)
# The day the source published the ad, never after the day chai found it, which stands in
# for a missing or impossible date.
AD_DAY_SQL = (
    f"min(date(j.created_at),coalesce({_DATE.format('published_at')},"
    f"{_DATE.format('date_posted')},date(j.created_at)),"
    "coalesce((SELECT min(min(date(first_seen_at),coalesce("
    f"substr({FIRST_DATE_SQL},1,10),date(first_seen_at)))) "
    "FROM postings WHERE job_id=j.id),date(j.created_at)))"
)
# An undated ad of an employer's board is only known to be recent if the board did not have
# it before. The others stay in the queue, behind the ads with known dates.
_BACKLOG = (
    f"{_DATE.format('published_at')} IS NULL AND {_DATE.format('date_posted')} IS NULL AND "
    "EXISTS(SELECT 1 FROM postings WHERE job_id=j.id GROUP BY job_id HAVING "
    "max(first_seen_at=j.created_at AND json_extract(payload,'$.history.first_look') IS NOT NULL) "
    "AND count(json_extract(payload,'$.history.dates'))=0 "
    "AND (count(json_extract(payload,'$.history.new_since'))=0 "
    f"OR {SIGNAL_FILTERS['likely_duplicate']}))"
)
NEWEST_SQL = f"({_BACKLOG}),{AD_DAY_SQL} DESC,j.created_at DESC,j.id"
_CHECKABLE_SQL = f"""
j.triage='new' AND v.kept_at IS NULL AND {UNLISTED_SQL.format(alias="j")} IS NULL
 AND {AD_DAY_SQL} >= date(?, '-{MAX_AD_AGE_DAYS} days')
"""
# Taking back facts alone must not send the ad again.
_DUE = f"""({OTHER_AD_SQL} OR
 (v.background<>'{{background}}' AND v.basis->>'without_facts' IS NOT '{{background}}'))"""
# A runner names the harness and model. A connected agent can give just the model.
OFFER_SQL = f"""
SELECT j.id,v.judged_at FROM jobs j JOIN job_verdicts v ON v.job_id=j.id
WHERE v.model NOT IN ('',?,?)
 AND {_CHECKABLE_SQL} AND NOT {_DUE}
 AND {_REFUSAL}->>'background' IS NOT '{{background}}'
"""
WAITING_SQL = f"""
SELECT j.rowid, j.id, j.content_version, j.title, v.judged_at, {_REFUSAL} AS refusal, CASE v.verdict WHEN 'fits' THEN 0 WHEN 'maybe' THEN 1
 WHEN 'no_fit' THEN 3 ELSE iif({SIGNAL_FILTERS["likely_duplicate"]},4,2) END AS rank
FROM jobs j LEFT JOIN job_verdicts v ON v.job_id=j.id
WHERE (v.job_id IS NULL OR {_DUE} {{requested}}) AND {_CHECKABLE_SQL}
"""
# The last found first, by what ad_age gives as found_at.
FOUND_SQL = (
    "min(j.created_at,coalesce((SELECT min(first_seen_at) FROM postings WHERE job_id=j.id),"
    "j.created_at)) DESC,j.id"
)


def outdated_sql(conn):
    """Whether the verdict ``v`` rests on what is no longer so of the job ``j`` or of the owner."""
    return _OUTDATED.format(background=still_so(conn))


def verdict_counts_sql(background):
    """Count each unchecked job once as failed, old, unlisted or still waiting."""
    outdated = _OUTDATED.format(background=background)
    failed = f"({_REFUSAL}->>'background' IS '{background}')"
    unchecked = GROUPS["unchecked"]
    oldest = f"date(?, '-{MAX_AD_AGE_DAYS} days')"
    return {
        **GROUPS,
        "hidden_outdated": f"({GROUPS['hidden']} AND EXISTS(SELECT 1 {FROM_VERDICT} AND {outdated}))",
        "unchecked_failed": f"iif({unchecked},{failed},0)",
        "unchecked_old": f"iif({unchecked} AND {AD_DAY_SQL} < {oldest},NOT {failed},0)",
        "unchecked_unlisted_fresh": (
            f"iif({unchecked} AND {GROUPS['unlisted']} AND {AD_DAY_SQL} >= {oldest},NOT {failed},0)"
        ),
    }


def best_match_sql(where, titles):
    """Read the filtered ids in found order within each verdict, with answers to compare."""
    unchecked = "3-close_title(j.title)" if titles else "3"
    return f"""
    SELECT j.id,
      CASE WHEN v.kept_at IS NOT NULL OR v.verdict='fits' THEN 0
           WHEN v.verdict='maybe' THEN 1 WHEN v.verdict='no_fit' THEN 4
           ELSE {unchecked} END AS bucket,
      CASE WHEN v.kept_at IS NULL AND v.verdict IN ('fits','maybe') THEN v.basis->>'score' END
    FROM jobs j LEFT JOIN job_verdicts v ON v.job_id=j.id {where}
    ORDER BY bucket,{FOUND_SQL}
    """


def best_matches(conn, where, args, titles):
    """Fill the Fits and Maybe places, leaving kept jobs in place and ties in found order."""
    rows = conn.execute(best_match_sql(where, titles), args)
    ids, places, matches = [], [], []
    for job_id, bucket, score in rows:
        if score is not None:
            places.append(len(ids))
            matches.append((bucket, -score, len(ids), job_id))
        ids.append(job_id)
    for index, match in zip(places, sorted(matches), strict=True):
        ids[index] = match[-1]
    return ids


def _current_refusal(stored, background):
    """The last refusal for this version of the ad and the shared search and profile."""
    if stored:
        result = json.loads(stored)
        if result["background"] == background:
            return result["refusal"]
    return None


def group_record(name, verdict, ad_day, today, stored, now_told):
    """The group of a new job with the reason, or None for a job that is not new.

    ``name`` and ``ad_day`` are what ``GROUP_SQL`` and ``AD_DAY_SQL`` give for it.
    """
    if name is None:
        return None
    refusal = _current_refusal(stored, now_told()[0]) if stored else None
    kept_at = verdict and verdict["kept_at"]
    if verdict:
        why = "kept" if kept_at else verdict["verdict"]
    elif refusal:
        why = "failed"
    else:
        oldest = date.fromisoformat(today) - timedelta(days=MAX_AD_AGE_DAYS)
        why = "waiting" if ad_day >= oldest.isoformat() else "old"
    group = {"name": name, "why": why, "kept_at": kept_at}
    if refusal:
        group["refusal"] = refusal
    return group


def waiting_jobs(conn, day, others_first=False, recheck=None):
    """The jobs to check before the runner orders the fresh ads.

    Jobs worth a look whose verdict is outdated come first, then the ads nobody judged yet, then
    the hidden ones to judge again and likely copies, whatever their titles. Checks requested for a
    new model follow this queue.
    """
    background = still_so(conn)
    requested = ""
    values = []
    if recheck:
        requested = "OR (j.id,v.judged_at) IN (SELECT key,value FROM json_each(?))"
        values.append(encode(recheck))
    sql = WAITING_SQL.format(background=background, requested=requested)
    waiting = [
        job
        for job in conn.execute(f"{sql} ORDER BY rank,{NEWEST_SQL}", (*values, day))
        if not _current_refusal(job["refusal"], background)
    ]
    close = close_titles(conn)
    if close:
        waiting.sort(
            key=lambda job: (job["rank"], job["rank"] != 2 and close(job["title"]) == others_first)
        )
    if recheck:
        # Even a close title must wait for fresh ads, including the likely copies.
        waiting.sort(key=lambda job: job["id"] in recheck)
    return waiting
