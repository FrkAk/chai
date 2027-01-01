"""Collection sources: schemas, preview, create, update, delete and bulk changes."""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from ...actors import current_actor, require_owner
from ...addresses import clean_address
from ...career.preferences import looking_for_lines, settings_record
from ...common import (
    batch_result,
    check_version,
    decode_record,
    encode,
    missing,
    new_id,
    now,
    visible_text,
)
from ...errors import DomainError
from ...store import events
from ...store.idempotency import fingerprint, remember, replay
from ...store.operations import withdrawal
from ..collectors import (
    arbeitnow as arbeitnow_collector,
    avature,
    company as company_collectors,
    hnhiring as hnhiring_collector,
    sites as sites_collector,
)
from ..collectors.catalog import COMPANY_ADAPTERS
from ..collectors.google_careers import PAGE_NOTICE as GOOGLE_PAGE_NOTICE
from ..collectors.policy import (
    PROVIDERS,
    ProviderDeferred,
    address_kind,
    epoch,
    require_known_address,
    waits_for_owner,
)
from ..duplicate_signals import place_name
from ..evidence.location import field_facts
from ..job_signals import refresh_place_matches
from ..judging.close_titles import wished_places
from ..posting import (
    circle_match,
    city_with_towns,
    in_or_near,
    matches_filters,
    names_place,
    place_names,
)
from ..scheduling import next_due, schedule_adapter
from . import managed, offers, selection
from .directory import DIRECTORY, site_terms
from .feeds import fetch_postings
from .models import (
    RSSConfig,
    RunOverrides,
    SitemapTest,
    SourceBulk,
    SourceCreate,
    SourceKind,
    SourcePatch,
    SourcePreview,
)
from .network import HTTP_BUDGET, feed_url
from .resolution import (
    automatic_collection_supported,
    named_host,
    require_automatic_collection,
    resolve_source,
    source_circles,
    unclear_page,
)
from .runs import BEFORE_START, PERSONIO_REFUSED
from .sitemap import sitemap_scope
from .sitemap_preview import read_sitemap
from .tasks import LISTED, OPENED

# What became of the jobs each source found, counting each job once per source (its
# first posting from that source): found, shortlisted (in the Shortlist or with an
# application), applied (an application was sent) and replied (an employer reply).
SOURCE_COUNTS = """
SELECT p.source_id,count(*) AS found,
 coalesce(sum(j.triage='shortlisted' OR EXISTS(SELECT 1 FROM applications a WHERE a.job_id=p.job_id)),0)
  AS shortlisted,
 coalesce(sum(EXISTS(SELECT 1 FROM applications a WHERE a.job_id=p.job_id AND (a.applied_at IS NOT
  NULL OR a.status IN ('applied','interview','offer') OR EXISTS(SELECT 1 FROM replies r WHERE
  r.application_id=a.id)))),0) AS applied,
 coalesce(sum(EXISTS(SELECT 1 FROM applications a JOIN replies r ON r.application_id=a.id
  WHERE a.job_id=p.job_id)),0) AS replied
FROM postings p JOIN jobs j ON j.id=p.job_id
WHERE p.source_id IN ({ids}) AND NOT EXISTS(SELECT 1 FROM postings q WHERE q.source_id=p.source_id
 AND q.job_id=p.job_id AND q.rowid<p.rowid)
GROUP BY p.source_id
"""
COUNT_KEYS = ("found", "shortlisted", "applied", "replied")

# A Test asks a board several times: its listing, each posting's text, and the listing again
# for every place that the owner ticks. Its answers are kept while somebody may still be
# choosing, but only those of the last board: a listing can have 64 MB.
PREVIEW_SECONDS = 15 * 60
_previews_lock = threading.Lock()


def preview_responses(previews: dict, key: str) -> dict:
    """The answers of the last Test if it was of this board. Each use keeps them longer."""
    moment = time.monotonic()
    with _previews_lock:
        at, responses = previews.pop(key, (moment, {}))
        previews.clear()
        previews[key] = moment, responses if moment - at <= PREVIEW_SECONDS else {}
        return previews[key][1]


# Between two places that somebody wrote in one line.
_BETWEEN = re.compile(r"[,;/]|\b(?:and|or|und|oder)\b", re.IGNORECASE)
# No name of a place: more than five words, or a full stop behind more than "b." or "Str."
_SENTENCE = re.compile(r"\w{4}[.!?]|(?:\w+\W+){5}\w")


def _town(text):
    """``text`` without a postcode or a word such as "Office" before or after the name."""
    every = list(re.finditer(r"\w+", text))
    named = [word for word in every if place_name(word[0])]
    if not named:  # "℡" has letters only once it is folded.
        return text
    start = 0 if named[0] is every[0] else named[0].start()
    return text[start:] if named[-1] is every[-1] else text[start : named[-1].end()]


def _places_of(counts, lines, city=None):
    """The places of a company's jobs: those ``lines`` name first, then the most frequent.

    All spellings of a town are one place, and a job in two towns counts for each. A large city
    counts the jobs in the towns around it too. As a filter, a place finds all its jobs. Each
    chosen place is one entry, with its text in ``chosen``: the one of the same name, else its own
    with the number it finds.
    """
    jobs, spellings = Counter(), {}
    for text, count in counts["texts"].items():
        text = visible_text(text)[:500].strip()
        if not text:
            continue
        facts = [fact for fact in field_facts(text) if fact["fact"] == "place"]
        named = [_town(fact["excerpt"])[:100] for fact in facts] or [text[:100]]
        for names, name in {place_names(name): name for name in named}.items():
            jobs[names] += count
            spellings.setdefault(names, Counter())[name] += count
    for names in jobs:
        name = spellings[names].most_common(1)[0][0]
        if city_with_towns(name):
            chosen = {"locations": [name]}
            jobs[names] = sum(
                count
                for text, count in counts["texts"].items()
                if (place := visible_text(text).strip())
                and matches_filters({"location": place}, chosen)
            )
    by_names = {
        names: {"name": spellings[names].most_common(1)[0][0], "jobs": count, "chosen": None}
        for names, count in jobs.most_common()
    }
    places = list(by_names.values())
    spelled = {place["name"].casefold() for place in places}
    # Somebody chose "Munich" and "München": the second name of a city has its own entry.
    for text in sorted(counts["chosen"], key=lambda text: text.casefold() not in spelled):
        place = by_names.get(place_names(text))
        if place and place["chosen"] is None:
            place["chosen"] = text
        else:
            places.append({"name": text, "jobs": counts["chosen"][text], "chosen": text})
    wanted = "" if city else wished_places(lines)
    # If the list does not name Munich, "Garching" and "München-Riem" are places of somebody who
    # wrote "Munich".
    wished = {city_with_towns(part) for part in _BETWEEN.split(wanted)} - {None}
    if wished:
        wished -= {city_with_towns(place["name"]) for place in places}
    for place in places:
        if city:
            place["yours"] = circle_match({"location": place["name"]}, [city]) == "near"
            continue
        # "Frankfurt am Main" is the place of somebody who wrote "Frankfurt". Oregon is not that
        # of "Munich or remote": "OR" is too short to tell, but "東京" is a whole name. A town
        # has no more than two words after "am": with a whole sentence of a site, the page would
        # say it in its own name.
        town = re.sub(r" (am|an|bei|im|ob)( [\w-]+){1,2}$", "", place["name"])
        terms = (place["name"], town)
        place["yours"] = any(
            sum(map(str.isalpha, term)) > (2 if term.isascii() else 0)
            and names_place(wanted, term, whole_words=True)
            for term in terms
        ) or (
            any(in_or_near(place["name"], city) for city in wished)
            and not _SENTENCE.search(place["name"])
        )
    # A list has 60 places. The chosen ones are never cut off, and a choice moves none.
    places.sort(key=lambda place: (place["chosen"] is None, not place["yours"]))
    del places[60:]
    for place in places:
        place["around"] = city_with_towns(place["name"]) is not None
    return sorted(places, key=lambda item: (not item["yours"], -item["jobs"], item["name"]))


class SourceOperations:
    """Saved searches and company/feed sources of DiscoveryService."""

    def _patient_budget(self, provider_id):
        """The gate for a request whose answer a person waits for.

        A check of the same site can take several turns first. An agent waits no longer than a
        check does: testing one board after the other, it would keep the checks away.
        """
        return self.http_budget(provider_id, max_wait=5 if current_actor().is_agent else 20)

    def _resolve_source(self, value, unopened=False):
        """Resolve a source, reading its careers page and a job list on the same domain once."""
        # A long gate interval can separate the page, robots.txt and the feed.
        # Only the same owner retrying the same request may resume at the next step.
        pending = self.__dict__.pop("_deferred_page", None)
        if (
            pending
            and not unopened
            and pending[:2] == (current_actor(), value)
            and time.time() <= pending[2]
        ):
            source = pending[3]
        else:
            token = HTTP_BUDGET.set(self._patient_budget("manual"))
            try:
                source = resolve_source(value, unopened)
            finally:
                HTTP_BUDGET.reset(token)
        if value.get("kind", "auto") == "auto" and address_kind(source) == "manual":
            try:
                self._confirm_board(source)
            except ProviderDeferred as error:
                if (
                    source["kind"] in ("dvinci", "successfactors")
                    and error.code == "provider_interval"
                ):
                    self._deferred_page = (
                        current_actor(),
                        value,
                        epoch(error.next_run_at) + 60,
                        source,
                    )
                raise
        return source

    def _confirm_board(self, source):
        """Refuse a page that only looks like a board on the company's own domain.

        The board's answer has to name its ads on that domain, whatever the filters leave of
        them. A Test that follows uses it too.
        """
        board = source["config"]["board"]
        attempt = {
            **source,
            "config": {**source["config"], "filters": {}},
            "name": board,
            "preview": True,
            "preview_responses": self._answers(source),
        }
        if source["kind"] == "avature":
            # Prove the portal from the same filtered list the owner asked to read.
            attempt.update(config=source["config"], details=False)
        token = HTTP_BUDGET.set(self._patient_budget(source["kind"]))
        try:
            postings = fetch_postings(attempt)
        finally:
            HTTP_BUDGET.reset(token)
        for posting in postings:
            try:
                # The board is in ASCII. Its answer can spell the same host with an umlaut.
                named = urlsplit(feed_url(posting["url"])).hostname
            except DomainError:
                named = None
            if named != board.partition("/")[0]:
                raise unclear_page()

    @staticmethod
    def _refuse_named_host(source):
        """Refuse an agent's board on a host it chose: the page would not show the address."""
        if (kind := address_kind(source)) == "manual" and waits_for_owner(kind):
            raise named_host()

    def _answers(self, source):
        """What a Test of this board read a moment ago."""
        config = {
            key: value for key, value in source["config"].items() if key not in ("url", "filters")
        }
        actor = current_actor()
        key = json.dumps(
            [actor.kind, actor.id, source["kind"], source["url"], config], sort_keys=True
        )
        return preview_responses(self.__dict__.setdefault("_previews", {}), key)

    def bulk_sources(self, value: SourceBulk):
        items = []
        for selected in value.items:
            try:
                if value.action in ("enable", "pause"):
                    result = self.update_source(
                        selected.id,
                        SourcePatch(
                            expected_version=selected.expected_version,
                            enabled=value.action == "enable",
                        ),
                    )
                elif value.action == "configure":
                    result = self.update_source(
                        selected.id,
                        SourcePatch(
                            expected_version=selected.expected_version,
                            **value.patch.model_dump(exclude_unset=True),
                        ),
                    )
                else:
                    with self.db.lock:
                        source = self._source(selected.id)
                        check_version(source, selected.expected_version)
                        result = (
                            self.delete_source(selected.id, selected.expected_version)
                            if value.action == "delete"
                            else self.queue_collection(
                                selected.id,
                                expected_version=selected.expected_version,
                                overrides=value.overrides,
                            )
                        )
                items.append({"id": selected.id, "ok": True, "result": result})
            except DomainError as error:
                items.append(
                    {
                        "id": selected.id,
                        "ok": False,
                        "error": {
                            "code": error.code,
                            "message": error.message,
                            "status": error.status,
                            "details": error.details,
                        },
                    }
                )
        return batch_result(items)

    def _source(self, source_id):
        row = self.db.one(
            f"SELECT *,{PERSONIO_REFUSED} AS refused FROM sources WHERE id=?", (source_id,)
        )
        if row is None:
            missing("Source")
        return self._source_records([row])[0]

    def _source_records(self, rows, summary=False):
        if not rows:
            return []
        ids = [row["id"] for row in rows]
        placeholders = ",".join("?" for _ in ids)
        runs = self.db.all(
            "SELECT * FROM (SELECT *,ROW_NUMBER() OVER (PARTITION BY source_id ORDER BY created_at DESC,id DESC) AS position FROM collection_runs WHERE source_id IN ("
            + placeholders
            + ")) WHERE position=1",
            ids,
        )
        run_ids = [row["id"] for row in runs]
        tasks = (
            self.db.all(
                "SELECT * FROM tasks WHERE run_id IN (" + ",".join("?" for _ in run_ids) + ")",
                run_ids,
            )
            if run_ids
            else []
        )
        grouped = {run_id: [] for run_id in run_ids}
        for task in tasks:
            grouped[task["run_id"]].append(task)
        latest = {row["source_id"]: self._run_record(row, grouped[row["id"]]) for row in runs}
        counts = {
            row["source_id"]: {key: row[key] for key in COUNT_KEYS}
            for row in self.db.all(SOURCE_COUNTS.format(ids=placeholders), ids)
        }
        week = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="microseconds")
        detection = self._detection(ids, week)
        enabled = self.db.one(
            "SELECT NOT EXISTS (SELECT 1 FROM settings WHERE key='collection' "
            "AND json_extract(data,'$.enabled')=0) "
            f"AND NOT EXISTS ({BEFORE_START}) AS enabled"
        )["enabled"]
        result = []
        for raw in rows:
            row = decode_record(raw, ("config", "schedule"))
            row["enabled"] = bool(row["enabled"])
            row["managed"] = managed.is_managed(row["id"])
            row["automatic_collection"] = automatic_collection_supported(row["kind"])
            row["url"] = row["config"].get("url", "")
            row["filters"] = {
                "titles": [],
                "locations": [],
                "exclude_titles": [],
                "exclude_companies": [],
                **row["config"].get("filters", {}),
            }
            row["around"] = [
                place for place in row["filters"]["locations"] if city_with_towns(place)
            ]
            try:
                row["circles"] = source_circles(row["filters"])
            except DomainError as error:
                row["circle_error"] = error.message
            run = latest.get(row["id"])
            row["last_run"] = run
            row["last_outcome"] = run["state"] if run else None
            row["last_task_id"] = run["task_ids"][0] if run and run["task_ids"] else None
            row["last_counts"] = run["counts"] if run else {}
            row["counts"] = counts.get(row["id"], dict.fromkeys(COUNT_KEYS, 0))
            row["detect"] = detection[row["id"]]
            diagnostics = (
                [diag for task in run["tasks"] for diag in task["result"].get("diagnostics", [])]
                if run
                else []
            )
            if summary:
                row["last_diagnostic_count"] = len(diagnostics)
            else:
                row["last_diagnostics"] = diagnostics
            row["last_error"] = (
                "; ".join(
                    task["error"]
                    for task in run["tasks"]
                    if task["error"] and task["state"] == "failed"
                )[:1000]
                if run
                else ""
            ) or raw["last_error"]
            if row.pop("refused"):
                row["access_refused"] = True
            row["next_run_at"] = (
                run["next_run_at"]
                if run and run["state"] in ("queued", "running")
                else (
                    next_due(
                        row["schedule"], row["last_scheduled_at"] or row["created_at"]
                    ).isoformat(timespec="microseconds")
                    if row["enabled"] and enabled and not row.get("access_refused")
                    else None
                )
            )
            if summary and run:
                row["last_run"] = self._run_summary(run)
            result.append(row)
        return result

    def source_directory(self):
        """Return a detached copy of the release options for the owner."""
        require_owner("read the reviewed sources")
        return DIRECTORY.model_dump()

    def directory_places(self, circles):
        """Show the exact centres and offices for a choice before checking the providers."""
        require_owner("read the reviewed sources")
        with self.db.connect() as conn:
            saved = selection.read(conn, DIRECTORY)["selection"]
        area = selection.nearby(DIRECTORY, circles, saved).model_dump()
        return area | {"centres": source_circles(area)}

    def source_selection(self):
        """Read the owner's saved choices and confirmed scope without activating anything."""
        require_owner("read the source selection")
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            return managed.state(conn, DIRECTORY)

    def review_source_confirmation(self, body: selection.SelectionUpdate):
        """Review the proposed activation with proof of the manual watches seen."""
        require_owner("review the source selection")
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            reviewed, proof, *_ = managed.review(conn, DIRECTORY, body)
            return reviewed | proof

    def confirm_source_selection(
        self,
        body: selection.SelectionUpdate,
        *,
        expected_confirmation_version: int,
        review_digest: str,
    ):
        """Confirm the reviewed selection and queue its first checks together."""
        require_owner("confirm the source selection")
        with withdrawal(self.db), self.db.transaction() as conn:
            return managed.confirm(
                self, conn, DIRECTORY, body, expected_confirmation_version, review_digest
            )

    @property
    def _directory(self):
        """Index the immutable release once for per-request checks."""
        cached = getattr(self, "_release", None)
        if cached is None or cached[0] is not DIRECTORY:
            cached = self._release = DIRECTORY, {item.key: item for item in DIRECTORY.items}
        return cached

    def save_source_selection(self, body: selection.SelectionUpdate):
        """Save choices and revoke affected watches without starting new ones."""
        require_owner("save the source selection")
        with withdrawal(self.db), self.db.transaction() as conn:
            current, choice, _, additions = selection.checked_selection(conn, DIRECTORY, body)
            if choice == current["selection"]:
                return current
            selection.reserve(conn, additions)
            saved = selection.save(conn, current, choice)
            managed.narrow(self, conn, DIRECTORY, saved)
            return saved

    def source_schemas(self):
        items = []
        for kind in SourceKind.__args__:
            if kind in ("auto", "phenom", "radancy", "suxess", "typo3"):
                continue
            cls, label = {
                "sites": (sites_collector.SitesConfig, "Saved portal search"),
                "rss": (RSSConfig, "RSS / Atom feed"),
                "hnhiring": (hnhiring_collector.HNHiringConfig, "HN Who is hiring"),
                "arbeitnow": (arbeitnow_collector.ArbeitnowConfig, "Arbeitnow"),
            }.get(kind) or (company_collectors.config_model(kind), PROVIDERS[kind][0])
            items.append(
                {
                    "kind": kind,
                    "label": label,
                    "config_schema": cls.model_json_schema(),
                    "capabilities": {
                        "automatic_collection": automatic_collection_supported(kind),
                        "search": kind == "sites",
                        "lookback": kind == "sites",
                        "details": kind == "sites"
                        or (
                            kind in COMPANY_ADAPTERS
                            and COMPANY_ADAPTERS[kind].description_mode == "separate"
                        ),
                        "description_mode": "portal"
                        if kind == "sites"
                        else "inline"
                        if kind in ("rss", "hnhiring", "arbeitnow")
                        else COMPANY_ADAPTERS[kind].description_mode,
                    },
                }
            )
        return {
            "items": items,
            "terms": site_terms(),
            "schedule_schema": schedule_adapter.json_schema(),
            "run_overrides_schema": RunOverrides.model_json_schema(),
        }

    def list_sources(self, limit=100, offset=0, summary=True):
        """List sources; summary=true returns a compact last run and a diagnostic count instead of diagnostics."""
        limit, offset = min(max(limit, 1), 500), max(offset, 0)
        rows = self.db.all(
            f"SELECT *,{PERSONIO_REFUSED} AS refused FROM sources ORDER BY name,id LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {
            "items": self._source_records(rows, summary=summary),
            "total": self.db.one("SELECT COUNT(*) AS n FROM sources")["n"],
            "limit": limit,
            "offset": offset,
        }

    def get_source(self, source_id):
        return self._source(source_id)

    def preview_sitemap(self, value: SitemapTest):
        """Check the owner's selection under a single persisted request budget."""
        require_owner("preview a careers sitemap")
        self.providers.require_open()
        scope = sitemap_scope(value.url, value.job_path)
        return read_sitemap(scope, self.http_budget("sitemap"))

    def preview_source(self, value: SourcePreview, *, member=None, authorize=None):
        """Check a source, optionally looking for one posting on a fresh list."""
        details = getattr(value, "details", True)
        only = getattr(value, "only", None)
        self.providers.require_open()
        previous = getattr(value, "previous_filters", None)
        if previous:
            source_circles(previous.model_dump())
        resolved = self._resolve_source(
            value.model_dump(exclude={"details", "only", "previous_filters"})
        )
        require_known_address(address_kind(resolved))
        default = {"hnhiring": "HN Who is hiring", "arbeitnow": "Arbeitnow"}.get(
            resolved["kind"], "RSS source"
        )
        source = {**resolved, "name": value.name or resolved["config"].get("board", default)}
        config = {
            key: val for key, val in source["config"].items() if key not in ("url", "filters")
        }
        providers = source["config"]["providers"] if source["kind"] == "sites" else [source["kind"]]

        def estimate(preview):
            """Estimate the listing and detail calls shown for this check."""
            if source["kind"] == "sites":
                return sites_collector.request_estimate(config, preview=preview)
            adapter = COMPANY_ADAPTERS.get(source["kind"])
            count = source["config"].get("max_results", 100)
            count = min(count, 3) if preview else config.get("max_candidates", 2000)
            if source["kind"] == "avature":
                from ..collectors.avature import PAGE_LIMIT, cities_to_search

                cities = cities_to_search(source["config"]["filters"])
                listing = 1 + max(1, len(cities)) * (1 if preview else PAGE_LIMIT)
            elif source["kind"] in ("dvinci", "successfactors", "softgarden", "google_careers"):
                listing = 2  # robots.txt and the listing.
            elif source["kind"] == "arbeitnow":
                listing = 1 if preview else config["max_pages"]  # one request a page
            else:
                listing = 2 if source["kind"] == "hnhiring" else 1  # the thread, then its comments
            if source["kind"] == "softgarden" and config["board"].endswith(".career.softgarden.de"):
                count = 0
            requests = listing + (
                count if adapter and adapter.description_mode == "separate" else 0
            )
            if source["kind"] == "personio":
                requests += 2  # A missing description can need robots.txt and the English feed.
            return {
                "total": requests,
                "providers": [{"id": providers[0], "min": listing, "max": requests}],
                "note": "Extra list pages, redirects and retries can add requests. Scheduled checks continue with unread ads. Chai reuses recent ad text.",
            }

        items, diagnostics, listed = [], [], None
        company = {"on_list": None, "read": None, "whole_list": None, "places": []}
        place_matches = []
        for provider in providers:
            budget = self._patient_budget(provider)
            if authorize:
                budget.authorize = authorize
            token = HTTP_BUDGET.set(budget)
            attempt = {
                **source,
                "provider": provider,
                "preview": True,
                "details": details,
                "only": only,
                "previous_filters": previous.model_dump() if previous else None,
                "member": member,
                "preview_responses": {} if member else self._answers(source),
            }
            try:
                items.extend(fetch_postings(attempt))
                if member:
                    # Check all the employer's links before the dashboard sample drops them.
                    if error := attempt.get("collection_error"):
                        raise error
                    return items
                if attempt.get("listed") is not None:
                    listed = (listed or 0) + attempt["listed"]
                if "place_counts" in attempt:
                    place_matches.extend(attempt["place_counts"].get("matches", []))
                    if source["kind"] == "sites":
                        company["read"] = (company["read"] or 0) + attempt["read"]
                        company["whole_list"] = False
                    else:
                        with self.db.connect() as conn:
                            lines = looking_for_lines(conn)
                            city = settings_record(conn)["city"]
                        if city:
                            source_circles({"circles": [city]})
                        company = {
                            **{key: attempt[key] for key in ("on_list", "read", "whole_list")},
                            "places": _places_of(attempt["place_counts"], lines, city),
                        }
                if source["kind"] in ("avature", "personio", "softgarden") and (
                    error := attempt.get("collection_error")
                ):
                    raise error
                diagnostic = attempt.get("diagnostic") or budget.diagnostics()
                if skipped := attempt.get("skipped_ads"):
                    ads = "ad" if skipped == 1 else "ads"
                    diagnostic.update(
                        skipped_ads=skipped,
                        message=f"Chai could not read {skipped} {ads} on this list.",
                    )
                if source["kind"] == "google_careers" and attempt.get("candidate_capped"):
                    diagnostic["message"] = " ".join(
                        filter(None, (diagnostic.get("message"), GOOGLE_PAGE_NOTICE))
                    )
                diagnostics.append(diagnostic)
            except DomainError as error:
                if member:
                    raise
                diagnostic = budget.diagnostics()
                diagnostic.update(
                    state="deferred" if isinstance(error, ProviderDeferred) else "error",
                    message=error.message,
                )
                diagnostics.append(diagnostic)
            finally:
                HTTP_BUDGET.reset(token)
        return {
            **resolved,
            "items": [
                {key: val for key, val in item.items() if key not in ("raw", "job_key")}
                for item in items[:20]
            ],
            "total": len(items),
            "listed": listed,
            "place_matches": place_matches,
            **company,
            "preview_limit": 20,
            "request_estimate": estimate(True),
            "full_request_estimate": estimate(False),
            "automatic_collection": automatic_collection_supported(source["kind"]),
            "diagnostics": diagnostics,
        }

    def create_source(self, value: SourceCreate, *, choice=None, request=None):
        """Save a manual source or finish a checked company offer under the same lock."""
        if not value.name.strip():
            raise DomainError(422, "source_name", "Give the company or feed a name.")
        # A retry with the key returns the source before resolving its board again.
        digest = fingerprint(choice or value)
        if value.idempotency_key:
            with self.db.transaction() as connection:
                replayed = replay(connection, "sources", value.idempotency_key, digest)
            if replayed:
                return self._source(replayed)
        resolved = self._resolve_source(value.model_dump(exclude={"idempotency_key"}))
        require_automatic_collection(resolved["kind"])
        self._refuse_named_host(resolved)
        enabled = value.enabled and not waits_for_owner(address_kind(resolved))
        record_id, stamp = new_id(), now()
        with withdrawal(self.db), self.db.transaction() as connection:
            # Another request with the key may have created it in the meantime.
            replayed = replay(connection, "sources", value.idempotency_key, digest)
            if replayed is None:
                if choice:
                    offers.record(self, connection, choice, request)
                self._insert_source(
                    connection,
                    record_id,
                    value.name.strip(),
                    resolved,
                    enabled,
                    value.schedule.model_dump(),
                    stamp,
                )
                managed.manual_overlap(connection, DIRECTORY, resolved["kind"], resolved["config"])
                remember(connection, "sources", value.idempotency_key, digest, record_id)
        if replayed is None and enabled:
            self._queue_first_check(record_id, stamp)
        return self._source(replayed or record_id)

    @staticmethod
    def _insert_source(conn, source_id, name, resolved, enabled, schedule, stamp):
        """Insert a resolved watch without leaving the caller's transaction."""
        conn.execute(
            "INSERT INTO sources(id,name,kind,config,enabled,schedule,last_scheduled_at,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                source_id,
                name,
                resolved["kind"],
                encode(resolved["config"]),
                int(enabled),
                encode(schedule),
                stamp,
                stamp,
                stamp,
            ),
        )
        events.record(conn, "source_created", ("source", source_id), {"kind": resolved["kind"]})

    def _queue_first_check(self, source_id, stamp):
        """Queue a new or re-enabled source's first check as its current schedule slot.

        It takes the scheduler's path, so the global switch and the provider gate's
        spacing apply, and the next scheduled check follows one interval later.
        """
        if self.providers.hold(collection=True):
            return  # a closed or paused gate: nothing to check now, and nothing failed
        try:
            self.queue_collection(source_id, manual=False, planned_at=stamp)
        except DomainError as error:
            self.db.execute(
                "UPDATE sources SET last_error=? WHERE id=?", (error.message[:1000], source_id)
            )

    def update_source(self, source_id, value: SourcePatch):
        managed.require_manual(source_id)
        old = self._source(source_id)
        check_version(old, value.expected_version)
        updates = value.model_dump(exclude_unset=True)
        merged = {
            **old,
            **{
                key: val
                for key, val in updates.items()
                if key != "expected_version" and val is not None
            },
        }
        if "kind" in updates and updates["kind"] != old["kind"]:
            raise DomainError(
                422, "source_kind_immutable", "To change the source type, add a new source."
            )
        if "config" in updates:
            merged["config"] = {**old["config"], **updates["config"]}
        if "filters" in updates:
            merged["filters"] = {**old["filters"], **updates["filters"]}
        if not merged["name"].strip():
            raise DomainError(422, "source_name", "Give the company or feed a name.")
        enabling = merged["enabled"] and not old["enabled"]
        # A careers page an agent saved gets its board when the owner starts it.
        finds_board = enabling and old["kind"] == "auto"
        if finds_board or any(key in updates for key in ("url", "kind", "config", "filters")):
            resolved = self._resolve_source(merged, not merged["enabled"])
        else:
            resolved = old
        moved = resolved["url"] != clean_address(old["url"] or "") or (
            resolved["config"].get("board") != old["config"].get("board")
        )
        if moved:
            self._refuse_named_host(resolved)
        if (
            merged["enabled"]
            and resolved["kind"] == "avature"
            and avature.cities_to_search(resolved["config"].get("filters") or {})
            != avature.cities_to_search(old["config"].get("filters") or {})
        ):
            require_owner("change the cities sent to Avature")
        if (
            enabling
            or moved
            or (
                merged["enabled"]
                and "config" in updates
                and address_kind(resolved) in ("arbeitsagentur", "eleman", "kariyer")
            )
        ):
            for source in (old, resolved):
                require_known_address(address_kind(source))
        if merged["enabled"]:
            require_automatic_collection(resolved["kind"])
        schedule = schedule_adapter.validate_python(
            merged["schedule"] or {"kind": "interval"}
        ).model_dump()
        stamp = now()
        saved = {
            "name": merged["name"].strip(),
            "url": resolved["url"],
            "config": resolved["config"],
            "filters": resolved["config"].get("filters", merged["filters"]),
            "enabled": merged["enabled"],
            "schedule": schedule,
        }
        with withdrawal(self.db), self.db.transaction() as connection:
            row = connection.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
            managed.require_manual(source_id)
            check_version(row, value.expected_version)
            managed.manual_overlap(
                connection,
                DIRECTORY,
                resolved["kind"],
                current=resolved["config"],
                previous=json.loads(row["config"]),
            )
            connection.execute(
                "UPDATE sources SET name=?,kind=?,config=?,enabled=?,schedule=?,last_scheduled_at=?,version=version+1,updated_at=? WHERE id=?",
                (
                    merged["name"].strip(),
                    resolved["kind"],
                    encode(resolved["config"]),
                    int(merged["enabled"]),
                    encode(schedule),
                    stamp if "schedule" in updates or enabling else row["last_scheduled_at"],
                    stamp,
                    source_id,
                ),
            )
            if old["filters"].get("circles") != saved["filters"].get("circles"):
                refresh_place_matches(connection, source_id=source_id)
            if resolved["kind"] == "sites" and "config" in updates:
                # Withdraw the lease before a running search asks for its next detail.
                connection.execute(
                    "UPDATE tasks SET state='cancelled',error=NULL,lease_owner=NULL,lease_until=NULL,"
                    "updated_at=? WHERE source_id=? AND state IN ('queued','running') "
                    "AND json_extract(payload,'$.provider') NOT IN (SELECT value FROM json_each(?))",
                    (stamp, source_id, encode(resolved["config"]["providers"])),
                )
            events.record(
                connection,
                "source_updated",
                ("source", source_id),
                {
                    # DETECTION_SQL reads these, and the editor resends every setting.
                    "fields": sorted(
                        key for key in updates if key in saved and saved[key] != old[key]
                    ),
                    "version": row["version"] + 1,
                },
            )
        if enabling:
            self._queue_first_check(source_id, stamp)
        return self._source(source_id)

    def delete_source(self, source_id, expected_version=None):
        with withdrawal(self.db), self.db.transaction() as connection:
            row = connection.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
            if row is None:
                missing("Source")
            managed.require_manual(source_id)
            check_version(row, expected_version)
            managed.manual_overlap(
                connection, DIRECTORY, row["kind"], previous=json.loads(row["config"])
            )
            connection.execute(
                "UPDATE tasks SET state='cancelled',error=NULL,lease_owner=NULL,lease_until=NULL,updated_at=? WHERE source_id=? AND state IN ('queued','running')",
                (now(), source_id),
            )
            connection.execute(
                "UPDATE postings SET payload=json_remove(payload,'$.place_match') "
                "WHERE source_id=? AND json_extract(payload,'$.place_match') IS NOT NULL",
                (source_id,),
            )
            connection.erase("DELETE FROM sources WHERE id=?", (source_id,))
            connection.execute(
                "DELETE FROM settings WHERE key IN (?,?)", (OPENED + source_id, LISTED + source_id)
            )
            events.record(connection, "source_deleted", ("source", source_id))
        return {"deleted": True, "id": source_id}
