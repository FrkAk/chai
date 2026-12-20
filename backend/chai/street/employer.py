"""What the person's own list and the reviewed boards say about one employer."""

import json
import re
from urllib.parse import urlsplit

from ..actors import current_actor
from ..addresses import is_web_address
from ..errors import DomainError, missing
from ..jobs.collectors.catalog import COMPANY_KINDS
from ..jobs.collectors.policy import PROVIDERS, TERMS, provider_for_url
from ..jobs.discovery.directory import DIRECTORY, destination_board
from ..jobs.discovery.resolution import detect_source
from ..jobs.evidence import extract
from ..jobs.evidence.facts import salary_value
from ..jobs.groups import outdated_sql
from ..jobs.judging.person import still_so
from ..jobs.search import search_terms
from ..jobs.source_keys import stated_company
from ..jobs.verdicts import can_read_answer
from .notes import note_record

# Duplicate detection also drops countries, regions and words like "Group". Those
# distinctions matter when showing someone their own application history.
_LEGAL = re.compile(r",? (?:gmbh(?: & co\. kg)?|se|ag|kg|ug|llc|ltd\.?|inc\.?)$")
_SITES = {name.lower() for _, name, *_ in TERMS} | {
    name.lower() for name, kind, _ in PROVIDERS.values() if kind in {"search", "feed"}
}
_INTERMEDIARY = re.compile(
    r"\b(?:"
    + "|".join(map(re.escape, _SITES))
    + r"|job board|job portal|jobportal|jobbörse|stellenbörse)\b"
)

_ADS = """
SELECT ad.id, ad.title, ad.company, ad.location, ad.triage, ad.url, ad.metadata, ad.metadata_origin, s.duplicate_of,
v.form,v.background,v.basis->>'$.ad.agency.value' AS agency, v.basis->'$.ad.pay' AS pay
FROM jobs ad LEFT JOIN job_signals s ON s.job_id=ad.id AND s.content_version=ad.content_version
LEFT JOIN job_verdicts v ON v.job_id=ad.id AND v.content_version=ad.content_version
"""
EMPLOYER_JOBS = _ADS + "WHERE ad.rowid IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?)"


def _name(company):
    """Ignore case, spacing and one legal ending only."""
    return _LEGAL.sub("", " ".join(company.lower().split()))


def _destination(conn, ad):
    """Return board evidence and, separately, domains that can rule out a local match."""
    keys = set()
    domains = set()
    urls = {ad["url"]}

    def add(kind, config):
        """Keep the provider and, for Lever, the region with its board slug."""
        slug = config.get("board")
        if isinstance(slug, str) and slug:
            keys.add((kind, destination_board(kind, slug, config.get("region"))))

    for post in conn.execute(
        "SELECT p.url, json_extract(p.payload,'$.raw.job_url_direct') AS direct, "
        "s.kind,s.config FROM postings p LEFT JOIN sources s ON s.id=p.source_id WHERE p.job_id=?",
        (ad["id"],),
    ):
        urls.add(post["url"])
        if isinstance(post["direct"], str):
            urls.add(post["direct"])
        if post["kind"] in COMPANY_KINDS:
            add(post["kind"], json.loads(post["config"]))
    for url in urls:
        if not url or not is_web_address(url):
            continue
        try:
            found = detect_source(url)
        except DomainError:
            if provider_for_url(url) == "manual":
                domains.add(urlsplit(url).hostname)
        else:
            add(found["kind"], found["config"])
    # Some reviewed boards use a company's own domain for the entire job list.
    if domains:
        roots = {host + "/" for host in domains}
        for entry in DIRECTORY.items:
            if entry.industries and entry.identity[1] in roots:
                keys.add(entry.identity)
    metadata = json.loads(ad["metadata"])
    kind = metadata.get("ats") or metadata.get("source")
    # Lever omits the region from collected metadata. Only the host or source
    # can disambiguate its slug. A missing region cannot mean global here.
    if kind == "lever" and not metadata.get("region"):
        slug = metadata.get("board")
        if (
            isinstance(slug, str)
            and slug
            and not keys.intersection({("lever", slug), ("lever", "eu:" + slug)})
        ):
            keys.add(("unknown_region", slug))
    elif isinstance(kind, str) and kind in COMPANY_KINDS:
        add(kind, metadata)
    if len(keys) > 1:
        return ("conflict", ad["id"]), set()
    if keys:
        return keys.pop(), set()
    return None, domains


def _matches(conn, job_id, name, word):
    """A name without a destination must not bridge two different boards."""
    candidates = {}
    domains = set()
    goes = still_so(conn) if current_actor().is_agent else None
    for row in conn.execute(EMPLOYER_JOBS, ('company : "' + word + '"',)):
        if _name(row["company"]) == name and stated_company(conn, row["id"]):
            board, unknown = _destination(conn, row)
            domains.update(unknown)
            if row["form"] is not None and not can_read_answer(
                row["form"], row["background"], goes
            ):
                row = dict(row, form=None, agency=None, pay=None)
            candidates[row["id"]] = row, board, unknown
    if job_id not in candidates:
        return [], None, True
    boards = [b for b in DIRECTORY.items if b.industries and _name(b.name) == name]
    known = {b.identity for b in boards}
    known.update(key for _, key, _ in candidates.values() if key)
    _, selected, sites = candidates[job_id]
    matches = list(candidates.values())
    if len(known) + len(domains) > 1 or any(kind == "conflict" for kind, _ in known):
        matches = [item for item in matches if item[1] == selected and item[2] == sites]
        boards = [b for b in boards if b.identity == selected]
    by_name = any(not key or key[0] not in COMPANY_KINDS for _, key, _ in matches)
    return [row for row, _, _ in matches], boards[0] if len(boards) == 1 else None, by_name


def _pay(ads):
    """Count each ad once and keep currencies, periods and open bounds apart."""
    ranges = {}
    count = unclear = 0
    for row in ads:
        facts = extract("", json.loads(row["metadata"]), row["metadata_origin"])
        items = [item for item in facts if item["fact"] == "salary"]
        if not items:
            pay = json.loads(row["pay"] or "{}")
            if not (pay.get("from") or pay.get("to")):
                continue
            value = salary_value(pay["from"], pay["to"], pay["currency"], pay["per"])
            items = [{"value": value, "disputed": value is None}]
        if any(item["disputed"] or not item["value"]["currency"] for item in items):
            unclear += 1
            continue
        count += 1
        for item in items:
            value = item["value"]
            low, high = value["min"], value["max"]
            key = value["currency"], value["period"], low is None, high is None
            group = ranges.setdefault(
                key, {k: value[k] for k in ("currency", "period", "min", "max")}
            )
            if low is not None:
                group["min"] = min(low, group["min"])
            if high is not None:
                group["max"] = max(high, group["max"])
    return count, unclear, list(ranges.values())


def _employer_name(conn, job_id):
    """Exclude stand-ins, job sites and intermediaries before either lookup."""
    name = _name(stated_company(conn, job_id))
    return "" if name == "unknown company" or _INTERMEDIARY.search(name) else name


def profile_employer(conn, job_id):
    """Only the ad's own board can supply a reviewed careers address."""
    ad = conn.execute(_ADS + "WHERE ad.id=?", (job_id,)).fetchone()
    if not ad:
        missing("Job")
    name = _employer_name(conn, job_id)
    if not search_terms(name) or (
        ad["agency"] == "yes" and can_read_answer(ad["form"], ad["background"], still_so(conn))
    ):
        return None
    destination, _ = _destination(conn, ad)
    if destination and destination[0] in {"conflict", "unknown_region"}:
        return None
    if destination:
        for board in DIRECTORY.items:
            if board.industries and board.identity == destination and _name(board.name) == name:
                return name, destination, ad, board
    return name, destination, ad, None


def at_employer(db, job_id):
    """Read one snapshot. A website, an agency or just a name gets no block."""
    with db.connect() as conn:
        conn.execute("BEGIN")
        if not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
            missing("Job")
        name = _employer_name(conn, job_id)
        if not (words := search_terms(name)):
            return None
        rows, board, by_name = _matches(conn, job_id, name, words[0])
        if not rows or any(row["agency"] == "yes" for row in rows):
            return None
        jobs = {
            row["id"]: {key: row[key] for key in ("id", "company", "title", "triage")}
            | {"likely_duplicate": row["duplicate_of"] is not None}
            for row in rows
        }
        paid, unclear, pay = _pay(rows)
        ids = json.dumps(list(jobs))
        applications = conn.execute(
            "SELECT a.id,a.job_id,j.title,a.status AS stage,a.applied_at,a.closed_on,a.outcome AS recorded_outcome,"
            "(SELECT min(date) FROM replies WHERE application_id=a.id) AS first_recorded_reply "
            "FROM applications a JOIN jobs j ON j.id=a.job_id "
            "WHERE a.job_id IN (SELECT value FROM json_each(?)) ORDER BY a.created_at DESC,a.id DESC",
            (ids,),
        ).fetchall()
        notes = [
            note_record(row)
            for row in conn.execute(
                "SELECT * FROM notes WHERE job_id IN (SELECT value FROM json_each(?)) "
                "ORDER BY pinned_at IS NULL,created_at DESC,id",
                (ids,),
            )
        ]
        del jobs[job_id]
        if not (board or paid or unclear or jobs or applications or notes):
            return None
        visible = [row["id"] for row in rows if row["id"] in jobs and row["form"] is not None]
        if visible:
            for row in conn.execute(
                "SELECT j.id,v.reason,v.judged_by,v.model FROM jobs j JOIN job_verdicts v ON v.job_id=j.id "
                "WHERE j.id IN (SELECT value FROM json_each(?)) AND v.verdict='fits' "
                f"AND NOT {outdated_sql(conn)}",
                (json.dumps(visible),),
            ):
                jobs[row["id"]]["fit"] = {key: row[key] for key in ("reason", "judged_by", "model")}
        return {
            "names": sorted({row["company"] for row in rows}),
            "name_match_only": by_name,
            "reviewed_name": board.name if board else None,
            "industries": board.industries if board else [],
            "cities": board.cities if board else [],
            "careers": board.provenance if board else None,
            "applications": [dict(row) for row in applications],
            "notes": notes,
            "other_jobs": sorted(
                jobs.values(), key=lambda job: ("fit" not in job, job["title"], job["id"])
            ),
            "ads": len(rows),
            "ads_with_pay": paid,
            "ads_with_unclear_pay": unclear,
            "pay": pay,
        }
