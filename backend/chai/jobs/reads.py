"""Job records: full and compact reads, filters, search and triage counts."""

import json
from functools import cache
from urllib.parse import urlsplit

import idna

from ..actors import AGENT_PREFIX
from ..addresses import clean_address, is_web_address
from ..career.preferences import spoken_languages
from ..common import decode_record, now, posting_complete, posting_complete_sql, visible_text
from ..errors import DomainError, missing
from ..language_signals import (
    normalize_languages,
    primary_language,
    required_languages,
    spoken_codes,
    written_languages,
)
from ..store.readiness import CURRENT_SQL, READY_SQL
from . import places
from .ad_age import AD_DATES_SQL, ad_age
from .evidence import extract
from .evidence.provider import discard_guesses, stated_pay
from .groups import (
    AD_DAY_SQL,
    FOUND_SQL,
    FROM_VERDICT,
    GROUP_SQL,
    GROUPS,
    NEWEST_SQL,
    OTHER_AD_SQL,
    REFUSAL_SQL,
    best_matches,
    group_record,
    verdict_counts_sql,
)
from .job_signals import (
    DISMISSAL_COLUMNS,
    DISMISSED_BY,
    FORMAT,
    POSTING_PLACE,
    SIGNAL_FILTERS,
    SIGNALS_SQL,
    UNLISTED_SQL,
    dismissal_record,
    signal_record,
)
from .judging.close_titles import close_titles
from .posting import circle_match, stated_countries
from .search import JOB_STATES, search_sql
from .verdicts import VERDICT_DETAIL_SQL, VERDICT_SQL, can_read_answer, read_verdict, told_now

# Current ad facts survive a change of wishes, but not a change of the ad.
_READABLE = f"NOT {OTHER_AD_SQL} AND can_read_answer(v.form,v.background)"
_AD = f"(SELECT v.basis->'$.ad' {FROM_VERDICT} AND {_READABLE})"
_UNSPOKEN = f"unspoken({_AD})"
_FILTERS = SIGNAL_FILTERS | {"language_required": f"has_requirement({_AD})"}

# Recompute missing or stale evidence from the original place and site fields.
_EVIDENCE = (
    f"(SELECT s.evidence FROM job_signals s WHERE s.job_id=j.id AND s.format={FORMAT} "
    "AND s.content_version=j.content_version)"
)


def _raw_field(metadata, key):
    """Keep estimates out of the exact metadata filters and their facets."""
    fields = json.loads(metadata)
    discard_guesses(fields)
    value = fields.get(key)
    return value if isinstance(value, (str, bool)) else None


# Where a job came from: its provider, its hiring platform or manual.
JOB_SOURCE_SQL = (
    "coalesce(json_extract(j.metadata,'$.source'),json_extract(j.metadata,'$.ats'),'manual')"
)
# The jobs a saved source observed: one of their postings came from it (postings_source).
SAVED_SOURCE_SQL = "j.id IN (SELECT job_id FROM postings WHERE source_id=?)"
# The fields a facet lists the values of, by facet.
FACETS = {
    "companies": ("company", "j.company"),
    "locations": ("location", "j.location"),
    "sources": ("source", JOB_SOURCE_SQL),
    "job_types": ("job_type", "raw_field(j.metadata,'job_type')"),
}


def _site_url(job):
    """Where the site a job is named for has the ad, as a source or the person recorded it.

    Empty if only a program names an address: the site's name must not lead there.
    """
    metadata = job["metadata"]
    if isinstance(link := metadata.get("attribution_url"), str):
        return link
    site = metadata.get("source") or metadata.get("ats")
    seen = [
        posting["url"]
        for posting in job["postings"]
        if posting["identity"].startswith(f"{site}:")
        and not (posting["added_by"] or "").startswith(AGENT_PREFIX)
    ]
    if job["url"] in seen:
        return job["url"]
    if seen:
        return seen[-1]
    return "" if job["overrides"].get("url") == "program" else job["url"]


def _host(url):
    """Compare international names and their ASCII spelling without looking them up."""
    if not is_web_address(url):
        return ""
    try:
        return idna.encode(urlsplit(url).hostname).decode("ascii")
    except idna.IDNAError:
        return ""


def _other_job_url(ad, posting, direct):
    """Only a named site outside the ad and the board that supplied the link."""
    if not isinstance(direct, str) or len(direct) > 4000 or posting["unlisted_at"]:
        return ""
    if (posting["added_by"] or "").startswith(AGENT_PREFIX):
        return ""
    url = clean_address(direct)
    if visible_text(url) != url:
        return ""
    host = _host(url)
    # No DNS requests here. Leave out IP literals, short names and local suffixes.
    suffix = host.rpartition(".")[2]
    if (
        "." not in host
        or suffix.isdigit()
        or suffix in {"localhost", "local", "lan", "home", "internal", "localdomain", "arpa"}
    ):
        return ""
    ad_host = _host(ad)
    if not ad_host or host in (ad_host, _host(posting["url"])):
        return ""
    return url


def _site_fields(job, location=""):
    """Read the same site fields for the list, the job and its filters."""
    metadata = job["metadata"]
    discard_guesses(metadata)
    stored = job.pop("evidence")
    origin = job.pop("metadata_origin")
    facts = json.loads(stored) if stored else None
    if facts is None:
        facts = extract(location, metadata, origin)
    hours = set()
    for fact in facts:
        if fact["disputed"]:
            continue
        name, value = fact["fact"], fact["value"]
        if name == "employment" and value in ("full_time", "part_time"):
            hours.add(value)
        elif name == "employment" and value == "working_student":
            job["job_type"] = value
        elif name == "contract" or (name == "employment" and value in ("internship", "freelance")):
            job.setdefault("site_contract", value)
    if pay := stated_pay(metadata, origin, facts):
        job["site_salary"] = (
            pay
            if isinstance(pay, str)
            else {
                "min_amount": pay["min"],
                "max_amount": pay["max"],
                "currency": pay["currency"],
                "interval": pay["period"] + "ly",
            }
        )
    if hours:
        job["job_type"] = "full_or_part_time" if len(hours) == 2 else hours.pop()
    return facts


def _place_filter(connection, city_id, km, unclear):
    """One nearby or unrestricted copy wins over uncertainty, then over distance."""
    if city_id is None:
        if unclear is None:
            return None, None, None
        # A job without a marker stays on the ordinary list, even after a source edit.
        score = "CASE p.payload->>'place_match' WHEN 'unclear' THEN 1 WHEN 'away' THEN 0 ELSE 2 END"
        rank = f"(SELECT max({score}) FROM postings p WHERE p.job_id=j.id)"
        return None, rank + (" IS 1" if unclear else " IS NOT 1"), rank + " IS 1"
    try:
        city = places.place(city_id) | {"km": km}
    except ValueError as error:
        raise DomainError(422, "city", "Choose another city in Filters.") from error

    @cache
    def distance(location, metadata):
        """Use the same remote eligibility and distance as collection, once per place."""
        item = {"location": location, "metadata": json.loads(metadata or "{}")}
        return {"near": 2, "unclear": 1, "away": 0}[circle_match(item, [city])]

    connection.create_function("distance", 2, distance, deterministic=True)
    rank = (
        f"coalesce((SELECT max(distance({POSTING_PLACE})) FROM postings p "
        "WHERE p.job_id=j.id), distance(j.location,j.metadata))"
    )
    return city, rank + {True: "=1", False: "=2", None: ">0"}[unclear], rank + "=1"


def _matching_ids(connection, wanted, where, args):
    """Group jobs once by the choices that would show them, across pages and counts."""

    absent = ",".join(key for key, value in wanted.items() if value != "unknown")

    def choices(metadata, evidence, checked):
        """Return the missing fields, or NULL if a known value rules the job out."""
        if not metadata and not checked:
            return absent
        site = {}
        facts = []
        if metadata:
            site = {
                "metadata": json.loads(metadata),
                "metadata_origin": "provider",
                "evidence": evidence,
            }
            facts = _site_fields(site)
        ad = json.loads(checked) if checked else {}
        missing = []
        for field, value in wanted.items():
            if field == "only_with_pay":
                pay = ad.get("pay") or {}
                values = (
                    [True] if site.get("site_salary") or pay.get("from") or pay.get("to") else []
                )
            elif field == "work_mode":
                mode = next((f["value"] for f in facts if f["fact"] == field), None)
                mode = mode or (ad.get("home_office") or {}).get("value")
                values = (
                    ["remote_or_hybrid"]
                    if mode in ("remote", "hybrid", "full", "some_days")
                    else ["onsite"]
                    if mode in ("onsite", "no")
                    else []
                )
            elif field == "employment":
                values = [f["value"] for f in facts if f["fact"] in ("employment", "contract")]
                term = (ad.get("contract") or {}).get("value")
                if "site_contract" not in site and term and term != "not_said":
                    values.append(term)
                if site.get("job_type") not in ("full_time", "part_time", "full_or_part_time"):
                    hours = (ad.get("hours") or {}).get("value")
                    if hours == "full_or_part_time":
                        values.extend(("full_time", "part_time"))
                    elif hours and hours != "not_said":
                        values.append(hours)
            else:
                values = [code for group in required_languages(ad) for code in group]
            if field == "requires" and value is True and values:
                continue
            if not values and value != "unknown":
                missing.append(field)
            elif values and value not in values:
                return None
        return ",".join(missing)

    connection.create_function("choices", 3, choices)
    # Counts of missing fields follow the open group. The matching IDs also serve
    # the other groups and facets, each of which has its own WHERE clause.
    rows = connection.execute(
        "SELECT choices(iif(j.metadata_origin='provider',j.metadata,NULL),"
        f"iif(j.metadata_origin='provider',{_EVIDENCE},NULL),{_AD}),"
        f"json_group_array(j.id),count(*) FILTER({where}) FROM jobs j GROUP BY 1",
        args,
    )
    matching, unknown = "[]", []
    for fields, ids, count in rows:
        if fields == "":
            matching = ids
        elif fields and count:
            unknown.append({"fields": fields.split(","), "count": count})
    return matching, unknown


class JobReads:
    """Reading and searching jobs."""

    @staticmethod
    def _job_columns():
        columns = [
            f"j.{key} AS j_{key}"
            for key in (
                "id",
                "title",
                "company",
                "location",
                "url",
                "triage",
                "metadata",
                "metadata_origin",
                "content_version",
                "version",
                "created_at",
                "updated_at",
            )
        ]
        columns += [f"j.{name} AS j_{name}" for name in DISMISSAL_COLUMNS]
        columns += [
            # More than the preview shows, because unseen characters are dropped first.
            "substr(j.posting,1,2000) AS j_posting_preview",
            posting_complete_sql() + " AS j_complete",
            "(SELECT json_object('id',app.id,'stage',app.status,'ready',json(CASE WHEN "
            + READY_SQL
            + " THEN 'true' ELSE 'false' END),'outcome',app.outcome,'version',app.version) "
            "FROM applications app WHERE app.job_id=j.id "
            "ORDER BY (app.status='closed'),app.created_at DESC,app.id DESC LIMIT 1) AS j_application",
            "(SELECT count(*) FROM applications WHERE job_id=j.id) AS j_application_count",
            _EVIDENCE + " AS j_evidence",
            SIGNALS_SQL.format(alias="j") + " AS j_signals",
            UNLISTED_SQL.format(alias="j") + " AS j_unlisted_at",
            VERDICT_SQL + " AS j_verdict",
            GROUP_SQL + " AS j_group",
            REFUSAL_SQL + " AS j_refusal",
            AD_DAY_SQL + " AS j_ad_day",
            AD_DATES_SQL + " AS j_ad_dates",
        ]
        return ",".join(columns)

    def _told_now(self, detail=False):
        """What reads ``told_now`` for ``read_verdict``, at most once."""

        @cache
        def read():
            """All of it in one snapshot."""
            with self.db.connect() as conn:
                conn.execute("BEGIN")
                return told_now(conn, detail)

        return read

    @staticmethod
    def _compact_job(row, now_told, today=None):
        """A row of ``_job_columns`` as a job, with what ``_told_now`` returned."""
        result = {key[2:]: value for key, value in dict(row).items() if key.startswith("j_")}
        result["posting_preview"] = visible_text(result["posting_preview"])[:240]
        result["metadata"] = json.loads(result["metadata"])
        result["complete"] = bool(result["complete"])
        result["application"] = json.loads(result["application"]) if result["application"] else None
        result["source"] = (
            result["metadata"].get("source") or result["metadata"].get("ats") or "manual"
        )
        _site_fields(result)
        if "date_posted" in result["metadata"]:
            result["date_posted"] = result["metadata"]["date_posted"]
        result["signals"] = signal_record(result["signals"], result.pop("unlisted_at"))
        result["ad_age"] = ad_age(result)
        result["dismissal"] = dismissal_record(result)
        result["verdict"] = read_verdict(result["verdict"], now_told, result["signals"])
        result["group"] = group_record(
            result["group"],
            result["verdict"],
            result.pop("ad_day"),
            today or now()[:10],
            result.pop("refusal"),
            now_told,
        )
        return result

    def get_job(self, job_id):
        """Read a full job with the signals and evidence from the same version."""
        row = self.db.one(
            f"SELECT j.*,{_EVIDENCE} AS evidence,"
            + SIGNALS_SQL.format(alias="j")
            + " AS signals,"
            + UNLISTED_SQL.format(alias="j")
            + " AS unlisted_at,"
            + VERDICT_DETAIL_SQL
            + f' AS verdict,{REFUSAL_SQL} AS refusal,{GROUP_SQL} AS "group",{AD_DAY_SQL} AS ad_day,{AD_DATES_SQL} AS ad_dates,'
            "(SELECT count(*) FROM notes WHERE job_id=j.id) AS note_count,"
            "(SELECT count(*) FROM applications a JOIN documents d ON d.application_id=a.id "
            f"WHERE a.job_id=j.id AND {CURRENT_SQL}) AS document_count FROM jobs j WHERE j.id=?",
            (job_id,),
        )
        if not row:
            missing("Job")
        row = decode_record(row, ("metadata", "overrides"))
        now_told = self._told_now(detail=True)
        row["signals"] = signal_record(row["signals"], row.pop("unlisted_at"))
        row["verdict"] = read_verdict(row["verdict"], now_told, row["signals"], detail=True)
        # What the filters of the sources refuse is no fact on the page either.
        if not stated_countries(row["metadata"].get("eligible_countries")):
            row["metadata"].pop("eligible_countries", None)
        row["signals"]["evidence"] = _site_fields(row, row["location"])
        with self.db.connect() as connection:
            row["postings"] = []
            row["employer_url"] = ""
            newest = ""
            for posting in connection.execute(
                "SELECT p.id,p.source_id,s.name AS source_name,s.kind AS source_kind,p.identity,"
                "p.url,p.first_seen_at,p.last_seen_at,p.unlisted_at,"
                "json_extract(p.payload,'$.raw.job_url_direct') AS direct,"
                "json_extract(p.payload,'$.added_by') AS added_by FROM postings p "
                "LEFT JOIN sources s ON s.id=p.source_id WHERE p.job_id=? ORDER BY p.first_seen_at",
                (row["id"],),
            ):
                item = dict(posting)
                direct = item.pop("direct")
                row["postings"].append(item)
                if item["last_seen_at"] >= newest and (
                    link := _other_job_url(row["url"], item, direct)
                ):
                    row["employer_url"] = link
                    newest = item["last_seen_at"]
            application = connection.execute(
                "SELECT app.id,app.status AS stage,"
                + READY_SQL
                + " AS ready,app.outcome,app.version,"
                "(SELECT count(*) FROM applications WHERE job_id=?) AS application_count "
                "FROM applications app WHERE app.job_id=? "
                "ORDER BY (app.status='closed'),app.created_at DESC,app.id DESC LIMIT 1",
                (row["id"], row["id"]),
            ).fetchone()
            row["application"] = dict(application) if application else None
            if application:
                row["application"]["ready"] = bool(application["ready"])
            row["application_count"] = (
                row["application"].pop("application_count") if application else 0
            )
        row["site_url"] = _site_url(row)
        row["complete"] = posting_complete(row["posting"], row["metadata"], row["overrides"])
        row["ad_age"] = ad_age(row)
        row["dismissal"] = dismissal_record(row)
        row["group"] = group_record(
            row["group"],
            row["verdict"],
            row.pop("ad_day"),
            now()[:10],
            row.pop("refusal"),
            now_told,
        )
        return row

    def job_summary(self, job_id, conn=None):
        """Return the compact list-item shape of one job: no full posting or observations.

        With `conn`, as the open transaction of the caller has it.
        """
        sql = "SELECT " + self._job_columns() + " FROM jobs j WHERE j.id=?"
        row = conn.execute(sql, (job_id,)).fetchone() if conn else self.db.one(sql, (job_id,))
        if not row:
            missing("Job")
        return self._compact_job(row, self._told_now())

    @staticmethod
    def _job_filters(
        q="",
        triage=None,
        company=None,
        location=None,
        source=None,
        remote=None,
        job_type=None,
        created_since=None,
        created_until=None,
        complete=None,
        signal=None,
        posting_language=None,
        posting_language_not=None,
        dismissed_by=None,
        unspoken=None,
        batch_id=None,
        since=None,
        source_id=None,
        verdict=None,
        matching=None,
        place_filter=None,
    ):
        conditions, args = [], []
        if place_filter:
            conditions.append(place_filter)
        if matching is not None:
            conditions.append("j.id IN (SELECT value FROM json_each(?))")
            args.append(matching)
        if verdict:
            conditions.append(GROUPS[verdict])
        if signal:
            if signal not in _FILTERS:
                raise DomainError(422, "signal", "Choose " + ", ".join(sorted(_FILTERS)) + ".")
            conditions.append(_FILTERS[signal])
        for value, operator in ((posting_language, "="), (posting_language_not, "<>")):
            if value:
                # MAX is NULL for an unknown language and false only for a known mismatch.
                conditions.append(
                    f"(SELECT (SELECT max(primary_language(w.value->>'tag'){operator}?) "
                    f"FROM json_each(v.basis,'$.ad.written_in') w) "
                    f"{FROM_VERDICT} AND {_READABLE}) IS NOT 0"
                )
                args.append(primary_language(value) or normalize_languages([value])[0])
        if dismissed_by:
            if dismissed_by in DISMISSED_BY:
                conditions.append("j.triage='dismissed' AND " + DISMISSED_BY[dismissed_by])
            elif dismissed_by.startswith("agent:") and len(dismissed_by) > len("agent:"):
                conditions.append("j.triage='dismissed' AND j.dismissed_by=?")
                args.append(dismissed_by)
            else:
                raise DomainError(
                    422,
                    "dismissed_by",
                    "Choose owner, agent, system, unknown or agent:<token name>.",
                )
        if batch_id:
            # Jobs changed by one REST request or MCP tool call.
            conditions.append("EXISTS(SELECT 1 FROM events e WHERE e.job_id=j.id AND e.batch_id=?)")
            args.append(batch_id)
        if since:
            conditions.append("j.triage='dismissed' AND j.dismissed_at>=?")
            args.append(since)
        if unspoken:
            conditions.append("NOT " + _UNSPOKEN)
        if triage == "active":
            conditions.append("j.triage!='dismissed'")
        elif triage:
            if triage not in ("new", "shortlisted", "dismissed"):
                raise DomainError(422, "triage", "Choose new, shortlisted or dismissed.")
            conditions.append("j.triage=?")
            args.append(triage)
        if company:
            conditions.append("j.company=?")
            args.append(company)
        if location:
            conditions.append("j.location LIKE ? ESCAPE '\\'")
            escaped = location.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            args.append("%" + escaped + "%")
        if source:
            conditions.append(JOB_SOURCE_SQL + "=?")
            args.append(source)
        if source_id:
            conditions.append(SAVED_SOURCE_SQL)
            args.append(source_id)
        if remote is not None:
            conditions.append("raw_field(j.metadata,'is_remote')=?")
            args.append(int(remote))
        if complete is not None:
            conditions.append(posting_complete_sql() + "=?")
            args.append(int(complete))
        if job_type:
            conditions.append("raw_field(j.metadata,'job_type')=?")
            args.append(job_type)
        for value, operator in ((created_since, ">="), (created_until, "<=")):
            if value:
                conditions.append("j.created_at" + operator + "?")
                args.append(value)
        found = search_sql(q, JOB_STATES)
        if found:
            conditions.append(found[0])
            args.extend(found[1])
        return (" WHERE " + " AND ".join(conditions)) if conditions else "", args

    def list_jobs(
        self,
        q="",
        triage=None,
        company=None,
        limit=50,
        offset=0,
        sort="relevance",
        location=None,
        source=None,
        remote=None,
        job_type=None,
        created_since=None,
        created_until=None,
        complete=None,
        include_facets=False,
        signal=None,
        posting_language=None,
        posting_language_not=None,
        requires=None,
        dismissed_by=None,
        include_counts=False,
        hide_unspoken_required=None,
        batch_id=None,
        dismissed_since=None,
        url=None,
        source_id=None,
        verdict=None,
        work_mode=None,
        employment=None,
        only_with_pay=False,
        city_id=None,
        km=30,
        unclear=None,
    ):
        if url:
            # The archived jobs posted at a URL (its identities), as resolve_jobs finds them.
            found = self.resolve_jobs({"url": url})
            return {"items": found["items"], "total": found["total"]}
        limit, offset = min(max(int(limit), 1), 200), max(int(offset), 0)
        signal_filters = {
            "signal": signal,
            "posting_language": posting_language,
            "posting_language_not": posting_language_not,
        }
        with self.db.connect() as connection:
            # A background refresh can change which jobs count between the page and its totals.
            connection.execute("BEGIN")
            now_told = cache(lambda: told_now(connection, detail=False))
            connection.create_function(
                "can_read_answer",
                2,
                cache(lambda form, made_with: can_read_answer(form, made_with, now_told()[0])),
            )
            connection.create_function("raw_field", 2, _raw_field, deterministic=True)
            connection.create_function(
                "primary_language",
                1,
                cache(lambda tag: primary_language(tag or "") or None),
                deterministic=True,
            )
            spoken = spoken_languages(connection) if hide_unspoken_required is not None else []

            known = spoken_codes(spoken)

            def unspoken(raw):
                """Only a quoted requirement with no spoken alternative can hide the job."""
                return bool(known and raw) and any(
                    known.isdisjoint(group)
                    for group in required_languages(json.loads(raw), quoted=True)
                )

            connection.create_function("unspoken", 1, unspoken, deterministic=True)
            connection.create_function(
                "has_requirement", 1, lambda raw: bool(raw and required_languages(json.loads(raw)))
            )
            hide = bool(hide_unspoken_required and known)
            signal_filters["unspoken"] = hide
            city, place_filter, uncertain = _place_filter(connection, city_id, km, unclear)
            filters = {
                "place_filter": place_filter,
                "q": q,
                "triage": triage,
                "company": company,
                "location": location,
                "source": source,
                "remote": remote,
                "job_type": job_type,
                "created_since": created_since,
                "created_until": created_until,
                "complete": complete,
                "dismissed_by": dismissed_by,
                "batch_id": batch_id,
                "since": dismissed_since,
                "source_id": source_id,
                "verdict": verdict,
            }
            wanted = {
                "work_mode": work_mode,
                "employment": employment,
                "only_with_pay": only_with_pay,
                "requires": (primary_language(requires) or normalize_languages([requires])[0])
                if requires
                else None,
            }
            if signal == "language_required" and requires != "unknown":
                signal_filters["signal"] = None
                wanted["requires"] = wanted["requires"] or True
            unknown = []
            if any(wanted.values()):
                scope, params = (
                    self._job_filters(**filters, **signal_filters)
                    if include_counts
                    else (" WHERE 0", [])
                )
                signal_filters["matching"], unknown = _matching_ids(
                    connection, {k: v for k, v in wanted.items() if v}, scope or " WHERE 1", params
                )
            where, args = self._job_filters(**filters, **signal_filters)
            base = " FROM jobs j"
            close = close_titles(connection) if sort == "best" or include_counts else None
            if close:
                # The order and the count ask about the same titles.
                connection.create_function("close_title", 1, cache(close), deterministic=True)
            order = {
                "oldest": f"{AD_DAY_SQL},j.created_at,j.id DESC",
                "company": "j.company,j.title,j.id",
                "title": "j.title,j.id",
                "dismissed": "j.dismissed_at IS NULL,j.dismissed_at DESC,j.created_at DESC,j.id",
                "found": FOUND_SQL,
            }.get(sort, NEWEST_SQL)
            # relevance: with words to search, the best matches first, then the newest.
            found = search_sql(q, JOB_STATES) if sort == "relevance" else None
            rank, rank_args = (found[2] + ",", found[3]) if found else ("", [])
            if sort == "best":
                ids = best_matches(connection, where, args, titles=bool(close))
                total = len(ids)
                rows = connection.execute(
                    f"SELECT {self._job_columns()} FROM json_each(?) p "
                    "CROSS JOIN jobs j ON j.id=p.value ORDER BY p.key",
                    (json.dumps(ids[offset : offset + limit]),),
                ).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT {self._job_columns()}{base}{where} ORDER BY {rank}{order} LIMIT ? OFFSET ?",
                    (*args, *rank_args, limit, offset),
                ).fetchall()
                total = connection.execute("SELECT count(*)" + base + where, args).fetchone()[0]
            today = now()[:10]
            result = {
                "items": [self._compact_job(row, now_told, today) for row in rows],
                "total": total,
                "limit": limit,
                "offset": offset,
            }
            if city:
                result["city"] = city
            if include_counts and place_filter:
                scope, params = self._job_filters(
                    **{**filters, "place_filter": uncertain}, **signal_filters
                )
                result["unclear_count"] = connection.execute(
                    "SELECT count(*)" + base + scope, params
                ).fetchone()[0]
            if hide_unspoken_required is not None:
                result["unspoken_required"] = self._unspoken_count(
                    connection,
                    spoken,
                    hide,
                    **filters,
                    **{**signal_filters, "unspoken": None},
                )
            if include_counts:
                result["counts"] = self._job_counts(
                    connection,
                    today,
                    now_told()[0],
                    close=bool(close),
                    **{
                        key: value
                        for key, value in filters.items()
                        if key not in ("triage", "dismissed_by", "verdict")
                    },
                    **signal_filters,
                )
            if unknown:
                result["unknown_fields"] = unknown
            if not include_facets:
                return result
            # Keep all observed languages available when switching filters.
            written, required = set(), set()
            for (raw,) in connection.execute(
                "SELECT DISTINCT v.basis->>'$.ad' FROM job_verdicts v JOIN jobs j ON j.id=v.job_id "
                f"WHERE {_READABLE}"
            ):
                if raw:
                    ad = json.loads(raw)
                    written.update(written_languages(ad))
                    for group in required_languages(ad):
                        required.update(group)
            facets = {"posting_languages": sorted(written), "required_languages": sorted(required)}
            # Each other facet follows every filter but its own, most frequent value first.
            for name, (field, expression) in FACETS.items():
                facet_where, facet_args = self._job_filters(
                    **{**filters, field: None}, **signal_filters
                )
                facet_rows = connection.execute(
                    f"SELECT {expression} value,count(*) n{base}{facet_where} "
                    "GROUP BY value ORDER BY n DESC,value LIMIT 500",
                    facet_args,
                )
                facets[name] = [r[0] for r in facet_rows if r[0] not in (None, "")]
        return {**result, "facets": facets}

    def _unspoken_count(self, connection, spoken, hidden, q="", **filters):
        """How many jobs of the same filters require a language the owner does not speak."""
        count = 0
        if spoken:
            where, args = self._job_filters(q, **filters)
            joined = (where + " AND " if where else " WHERE ") + _UNSPOKEN
            count = connection.execute("SELECT count(*) FROM jobs j" + joined, args).fetchone()[0]
        return {"spoken_languages": spoken, "count": count, "hidden": hidden}

    def _job_counts(self, connection, today, background, q="", close=False, **filters):
        """Jobs of each triage, new jobs by verdict group and dismissed jobs by who dismissed
        them, for the same filters. ``close``: the connection has ``close_title``, so the
        unchecked jobs with such a title are counted too."""
        where, args = self._job_filters(q, **filters)
        groups = verdict_counts_sql(background)
        close_sql = f"coalesce(sum(iif({GROUPS['unchecked']},close_title(j.title),0)),0)"
        *row, titles = connection.execute(
            "SELECT count(*),"
            "coalesce(sum(j.triage='new'),0),"
            "coalesce(sum(j.triage='shortlisted'),0),"
            "coalesce(sum(j.triage='dismissed'),0),"
            + ",".join(
                f"coalesce(sum(j.triage='dismissed' AND {sql}),0)" for sql in DISMISSED_BY.values()
            )
            + ","
            + ",".join(f"coalesce(sum({sql}),0)" for sql in groups.values())
            + ","
            + (close_sql if close else "NULL")
            + " FROM jobs j"
            + where,
            [today, today, *args],
        ).fetchone()
        return {
            "all": row[0],
            "new": row[1],
            "shortlisted": row[2],
            "dismissed": row[3],
            "dismissed_by": dict(zip(DISMISSED_BY, row[4 : -len(groups)], strict=True)),
            "verdicts": dict(zip(groups, row[-len(groups) :], strict=True)),
            "close": titles,
        }
