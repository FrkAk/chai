"""Collection runs: the global switch, provider policies, queueing, scheduling and run records."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import ValidationError

from ...actors import require_owner
from ...common import check_version, decode_record, encode, missing, new_id, now
from ...errors import DomainError, conflict
from ...store import events
from ...store.operations import CONFIRMATION, withdrawal
from ...store.retention import clear_observations
from ..collectors import sites as sites_collector
from ..collectors.catalog import COMPANY_ADAPTERS
from ..collectors.google_careers import PAGE_SIZE as GOOGLE_PAGE_SIZE
from ..collectors.policy import ProviderPatch
from ..judging import cancel_handouts
from ..scheduling import next_due
from . import managed
from .models import RunOverrides
from .resolution import require_automatic_collection, require_started

BEFORE_START = (
    "SELECT 1 FROM settings WHERE key='matching' AND json_extract(data,'$.before_start')=1"
)

# A workspace-wide interruption must retry the page, unlike a stale source or invalid search.
_SCHEDULE_INTERRUPTED = object()


# The scheduler and both next-check dates follow the same refusal for this source version.
PERSONIO_REFUSED = """
    CASE WHEN sources.kind='personio' THEN COALESCE((
        SELECT t.state='failed' AND json_extract(t.result,'$.attempt_history[#-1].reason')='source_http'
            AND json_extract(t.result,'$.diagnostics[#-1].responses[#-1].status') IN (401,403)
        FROM collection_runs r JOIN tasks t ON t.run_id=r.id
        WHERE r.source_id=sources.id AND r.source_version=sources.version
            AND t.state IN ('failed','succeeded')
        ORDER BY r.created_at DESC,r.rowid DESC LIMIT 1
    ),0) ELSE 0 END
"""


def parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


# Enabled sources whose latest check failed: one of its tasks failed and none is still
# queued or running. The page Where jobs come from also calls a switched-off source failed.
FAILING_SOURCES_SQL = """
    SELECT s.id,s.name,r.id AS run_id FROM sources s JOIN collection_runs r ON r.id=(
        SELECT id FROM collection_runs WHERE source_id=s.id ORDER BY created_at DESC,id DESC LIMIT 1
    ) WHERE s.enabled=1
    AND EXISTS(SELECT 1 FROM tasks t WHERE t.run_id=r.id AND t.state='failed')
    AND NOT EXISTS(SELECT 1 FROM tasks t WHERE t.run_id=r.id AND t.state IN ('queued','running'))
"""
# Checks read per source to date its failures, so that a long history costs no more. At the
# default of one check a day they reach further back than finished checks are kept.
FAILURE_LOOKBACK = 200
# The error codes and HTTP statuses a failed check stores; any other is "other". A 429 is
# missing because it only delays a check.
FAILURE_REASONS = {
    "provider_access": "blocked",
    "blocked_site": "blocked",
    401: "blocked",
    403: "blocked",
    999: "blocked",
    "board_unavailable": "not_found",
    404: "not_found",
    410: "not_found",
    "source_unavailable": "no_response",
    "unreachable_url": "no_response",
    408: "no_response",
    502: "no_response",
    503: "no_response",
    504: "no_response",
    "invalid_url": "invalid_config",
    "private_url": "invalid_config",
    "unsupported_source": "invalid_config",
    "provider_redirect": "invalid_config",
}


def source_failures(conn):
    """Count the failing sources and name the three that have failed longest."""
    failing = conn.execute(FAILING_SOURCES_SQL).fetchall()
    longest = sorted(
        failing, key=lambda source: (_failing_since(conn, source["id"]), source["name"])
    )[:3]
    return {
        "sources_failing": len(failing),
        "source_failures": [
            {"name": source["name"], "reason": _failure_reason(conn, source["run_id"])}
            for source in longest
        ],
    }


def _failing_since(conn, source_id):
    """When the first failed check since the last successful one was created.

    Only a check whose every task succeeded ends the failures. A cancelled check says
    nothing about the source, and one that failed at a single provider still failed.
    """
    since = None
    for run in conn.execute(
        "SELECT r.created_at,CASE "
        "WHEN EXISTS(SELECT 1 FROM tasks WHERE run_id=r.id AND state='failed') THEN 'failed' "
        "WHEN (SELECT min(state='succeeded') FROM tasks WHERE run_id=r.id) THEN 'succeeded' "
        "END AS outcome FROM collection_runs r WHERE r.source_id=? "
        "ORDER BY r.created_at DESC,r.id DESC LIMIT ?",
        (source_id, FAILURE_LOOKBACK),
    ):
        if run["outcome"] == "succeeded":
            break
        if run["outcome"] == "failed":
            since = run["created_at"]
    return since


def _failure_reason(conn, run_id):
    """Why the run's last failed task failed, without its diagnostic text."""
    code, status = conn.execute(
        "SELECT json_extract(result,'$.attempt_history[#-1].reason'),"
        "json_extract(result,'$.diagnostics[#-1].responses[#-1].status') "
        "FROM tasks WHERE run_id=? AND state='failed' ORDER BY updated_at DESC,id DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    if code in ("source_http", "provider_response"):
        # Both end the attempt at the answer that failed, so its last status is theirs.
        # Without a status, the request got no answer.
        code = status or "source_unavailable"
    return FAILURE_REASONS.get(code, "other")


def _collection_config(source, options, *, active):
    """Check overrides and validate the effective configuration only for a new run."""
    require_automatic_collection(source["kind"])
    if source["kind"] == "auto":
        raise DomainError(
            409, "source_not_started", "Start this source first: then chai finds its list of jobs."
        )
    allowed_overrides = (
        {"hours_old", "results_wanted"} if source["kind"] == "sites" else {"max_results"}
    )
    if set(options) - allowed_overrides:
        raise DomainError(
            422, "run_options", "These run options do not apply to this source service."
        )
    if active:
        return source["config"]
    config = {**source["config"], **options}
    if source["kind"] == "sites":
        try:
            sites_collector.SitesConfig.model_validate(
                {k: v for k, v in config.items() if k not in ("url", "filters")}
            )
        except ValidationError as error:
            raise DomainError(
                422,
                "source_config",
                "Check the search settings and correct any missing or invalid values.",
                error.errors(include_url=False, include_context=False),
            ) from error
    return config


class RunOperations:
    """Collection settings, provider policies and logical runs of DiscoveryService."""

    def before_start(self):
        """Whether to leave automatic visits out of both the schedule and its previews."""
        return bool(self.db.one(BEFORE_START))

    def get_collection(self):
        stored = self.workspace.get_settings("collection", {"enabled": True})
        enabled = bool((stored["data"] or {}).get("enabled", True))
        counts = self.db.one(
            "SELECT COUNT(*) AS source_count,COALESCE(SUM(enabled),0) AS enabled_sources FROM sources"
        )
        tasks = self.db.one(
            "SELECT SUM(state='queued') AS queued_tasks,SUM(state='running') AS running_tasks,MIN(CASE WHEN state='queued' THEN next_run_at END) AS next_run_at FROM tasks WHERE kind='collect'"
        )
        upcoming = [tasks["next_run_at"]] if tasks["next_run_at"] else []
        if enabled and not self.before_start():
            upcoming.extend(
                next_due(
                    json.loads(row["schedule"]), row["last_scheduled_at"] or row["created_at"]
                ).isoformat(timespec="microseconds")
                for row in self.db.all(
                    "SELECT schedule,last_scheduled_at,created_at FROM sources WHERE enabled=1 "
                    "AND NOT EXISTS(SELECT 1 FROM tasks WHERE source_id=sources.id "
                    f"AND kind='collect' AND state IN ('queued','running')) AND NOT ({PERSONIO_REFUSED})"
                )
            )
        return {
            "enabled": enabled,
            "version": stored["version"],
            **counts,
            "queued_tasks": tasks["queued_tasks"] or 0,
            "running_tasks": tasks["running_tasks"] or 0,
            "next_run_at": min(upcoming) if upcoming else None,
        }

    def set_collection_switch(self, expected_version, enabled):
        """Check the collection's version and, when ``enabled`` is given, turn it on or off."""
        if enabled:
            require_owner("turn collection on")
        with withdrawal(self.db), self.db.transaction() as connection:
            row = connection.execute("SELECT * FROM settings WHERE key='collection'").fetchone()
            current = row["version"] if row else 0
            if current != expected_version:
                conflict(
                    "Collection settings changed. Reload before saving.",
                    details={"current_version": current, "id": "collection"},
                )
            if enabled is None:
                return
            stamp = now()
            connection.execute(
                "INSERT INTO settings(key,data,version,updated_at) VALUES('collection',?,1,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data,version=settings.version+1,updated_at=excluded.updated_at",
                (encode({"enabled": enabled}), stamp),
            )
            events.record(
                connection,
                "collection_updated",
                ("collection", "collection"),
                {"enabled": enabled, "version": current + 1},
            )

    def set_automation(self, paused):
        """Pause or resume job site requests and AI runs; an unchanged state records nothing."""
        with withdrawal(self.db), self.db.transaction() as connection:
            row = connection.execute("SELECT data FROM settings WHERE key='automation'").fetchone()
            if bool(row and json.loads(row["data"]).get("paused")) == paused:
                return
            stamp = now()
            connection.execute(
                "INSERT INTO settings(key,data,version,updated_at) VALUES('automation',?,1,?) ON CONFLICT(key) DO UPDATE SET data=excluded.data,version=settings.version+1,updated_at=excluded.updated_at",
                (encode({"paused": paused, "paused_at": stamp if paused else None}), stamp),
            )
            if paused:
                cancel_handouts(connection)
            events.record(
                connection,
                "automation_paused" if paused else "automation_resumed",
                ("automation", "automation"),
            )

    def complete_recovery(self):
        """End the recovery hold; the sources it turned off stay off."""
        with self.db.transaction() as connection:
            if connection.execute("DELETE FROM settings WHERE key='recovery'").rowcount:
                events.record(connection, "recovery_completed", ("recovery", "recovery"))

    def list_providers(self):
        return self.providers.list()

    def update_provider(self, provider_id, value: ProviderPatch, clear_cooldown=False):
        """Change a provider's policy or lift its cooldown; requeue requests it deferred."""
        require_owner("change a provider's policy or lift its cooldown")
        with withdrawal(self.db):
            result = self.providers.update(provider_id, value, clear_cooldown)
        fields = set(value.model_dump(exclude_unset=True, exclude={"expected_version"}))
        if clear_cooldown:
            fields.add("cooldown_until")
        with self.db.transaction() as connection:
            events.record(
                connection,
                "provider_updated",
                ("provider", provider_id),
                {"fields": sorted(fields), "version": result["version"]},
            )
        if result["policy"]["enabled"]:
            # Policy changes may make a previously deferred queued request eligible.
            self.db.execute(
                "UPDATE tasks SET next_run_at=?,updated_at=? WHERE kind='collect' AND state='queued' AND json_extract(payload,'$.provider')=? AND error LIKE '%provider paused%'",
                (now(), now(), provider_id),
            )
        return result

    @staticmethod
    def _run_summary(record):
        """Drop the frozen source snapshot and task payload/result bodies from a run record."""
        summary = {key: value for key, value in record.items() if key != "source_snapshot"}
        summary["tasks"] = [
            {
                "id": task["id"],
                "kind": task["kind"],
                "provider": task["payload"].get("provider"),
                "state": task["state"],
                "attempts": task["attempts"],
                "error": task["error"],
                "next_run_at": task["next_run_at"],
                "updated_at": task["updated_at"],
            }
            for task in record["tasks"]
        ]
        return summary

    def _run_record(self, row, tasks):
        record = decode_record(row, ("source_snapshot", "overrides"))
        record.pop("position", None)
        record["managed"] = managed.is_managed(record["source_id"])
        decoded = [decode_record(task, ("payload", "result")) for task in tasks]
        states = {task["state"] for task in decoded}
        record["state"] = next(
            (
                state
                for state in ("running", "queued", "failed", "cancelled", "succeeded")
                if state in states
            ),
            "cancelled",
        )
        record["counts"] = {
            key: sum(task["result"].get(key, 0) for task in decoded)
            for key in (
                "received",
                "created",
                "existing",
                "invalid",
                "pending_descriptions",
                "unavailable_descriptions",
                "postponed_descriptions",
                "listed",
            )
        }
        record["task_ids"] = [task["id"] for task in decoded]
        if skipped := sum(task["result"].get("skipped_ads", 0) for task in decoded):
            record["counts"]["skipped_ads"] = skipped
        if any(
            task["payload"].get("provider") == "google_careers"
            and task["result"].get("candidate_capped")
            for task in decoded
        ):
            record["counts"]["first_page_limit"] = GOOGLE_PAGE_SIZE
        record["started_at"] = min(
            (task["result"]["started_at"] for task in decoded if task["result"].get("started_at")),
            default=None,
        )
        record["finished_at"] = (
            max((task["updated_at"] for task in decoded), default=None)
            if not states.intersection(("queued", "running"))
            else None
        )
        ending = parse_time(record["finished_at"]) or datetime.now(UTC)
        record["total_seconds"] = max(
            0, round((ending - parse_time(record["created_at"])).total_seconds(), 3)
        )
        record["processing_seconds"] = round(
            sum(task["result"].get("processing_seconds", 0) for task in decoded), 3
        )
        record["waiting_seconds"] = max(
            0, round(record["total_seconds"] - record["processing_seconds"], 3)
        )
        record["http_requests"] = sum(task["result"].get("http_requests", 0) for task in decoded)
        record["next_run_at"] = min(
            (task["next_run_at"] for task in decoded if task["state"] == "queued"), default=None
        )
        record["partial"] = any(
            task["result"].get("map_error")
            or task["result"].get("candidate_capped")
            or task["result"].get("skipped_ads")
            or task["result"].get("result_capped")
            or task["result"].get("unavailable_descriptions")
            for task in decoded
        )
        record["unchanged"] = any(task["result"].get("unchanged") for task in decoded)
        record["tasks"] = [
            {key: value for key, value in task.items() if key not in ("lease_owner", "lease_until")}
            for task in decoded
        ]
        for task in record["tasks"]:
            task["payload"] = {
                key: value
                for key, value in task["payload"].items()
                if key not in ("checkpoint", "observed_identities")
            }
        return record

    def list_runs(self, limit=50, offset=0, source_id=None, state=None, summary=True):
        """List collection runs; summary=true omits frozen source snapshots and task payload/result bodies."""
        if state not in (None, "queued", "running", "succeeded", "failed", "cancelled"):
            raise DomainError(422, "run_state", "Use a supported collection run state.")
        states_sql = (
            "CASE "
            + " ".join(
                "WHEN EXISTS(SELECT 1 FROM tasks t WHERE t.run_id=r.id AND t.state='"
                + item
                + "') THEN '"
                + item
                + "'"
                for item in ("running", "queued", "failed", "cancelled", "succeeded")
            )
            + " ELSE 'cancelled' END"
        )
        clauses, params = [], []
        if source_id:
            clauses.append("source_id=?")
            params.append(source_id)
        if state:
            clauses.append("state=?")
            params.append(state)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        query = "SELECT r.*," + states_sql + " AS state FROM collection_runs r"
        limit, offset = min(max(limit, 1), 200), max(offset, 0)
        rows = self.db.all(
            "SELECT * FROM ("
            + query
            + ")"
            + where
            + " ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        ids = [row["id"] for row in rows]
        tasks = (
            self.db.all(
                "SELECT * FROM tasks WHERE run_id IN ("
                + ",".join("?" for _ in ids)
                + ") ORDER BY created_at,id",
                ids,
            )
            if ids
            else []
        )
        grouped = {run_id: [] for run_id in ids}
        for task in tasks:
            grouped[task["run_id"]].append(task)
        records = [self._run_record(row, grouped[row["id"]]) for row in rows]
        return {
            "items": [self._run_summary(record) for record in records] if summary else records,
            "total": self.db.one("SELECT COUNT(*) AS n FROM (" + query + ")" + where, params)["n"],
            "limit": limit,
            "offset": offset,
        }

    def get_run(self, run_id):
        row = self.db.one("SELECT * FROM collection_runs WHERE id=?", (run_id,))
        if row is None:
            missing("Collection run")
        return self._run_record(
            row, self.db.all("SELECT * FROM tasks WHERE run_id=? ORDER BY created_at,id", (run_id,))
        )

    def cancel_run(self, run_id):
        run = self.get_run(run_id)
        with self.db.transaction() as connection:
            changed = connection.execute(
                "UPDATE tasks SET state='cancelled',error=NULL,lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=? AND state IN ('queued','running')",
                (now(), run_id),
            ).rowcount
            if changed:
                events.record(
                    connection,
                    "collection_run_cancelled",
                    ("collection_run", run_id),
                    {"source_id": run.get("source_id")},
                )
        return self.get_run(run_id)

    @staticmethod
    def _expire_listing(connection, task_id, stamp):
        """Close an unfinished scheduled list without using it to infer missing jobs."""
        row = connection.execute(
            "SELECT t.source_id,r.source_version,json_extract(r.source_snapshot,'$.schedule'),"
            "coalesce(json_extract(t.payload,'$.checkpoint.listed_at'),json_extract(t.result,'$.started_at')),"
            "json_extract(t.payload,'$.provider'),t.result "
            "FROM tasks t JOIN collection_runs r ON r.id=t.run_id "
            "WHERE t.id=? AND t.state='queued' AND r.planned_at IS NOT NULL "
            "AND json_extract(t.payload,'$.checkpoint.complete')=0",
            (task_id,),
        ).fetchone()
        if not row:
            return False
        source_id, version, schedule, started, provider, saved = row
        board = COMPANY_ADAPTERS.get(provider)
        if not (board and board.description_mode == "separate") and provider not in (
            "arbeitsagentur",
            "eleman",
            "kariyer",
        ):
            return False
        moment = datetime.fromisoformat(stamp)
        if not started or next_due(json.loads(schedule), started, moment) > moment:
            return False
        # A partial check cannot establish absence or end a board's first look.
        result = json.loads(saved)
        result["result_capped"] = True
        pending = result.get("pending_descriptions", 0)
        if pending and result.get("listed"):
            result["postponed_descriptions"] = result.get("postponed_descriptions", 0) + pending
            result["pending_descriptions"] = 0
        connection.execute(
            "UPDATE tasks SET state='succeeded',error=NULL,updated_at=?,"
            "payload=json_remove(payload,'$.checkpoint'),result=? WHERE id=?",
            (stamp, encode(result), task_id),
        )
        clear_observations(connection, task_id)
        # A previous tick may have counted a missed visit while the task was running.
        connection.execute(
            "UPDATE sources SET last_scheduled_at=? WHERE id=? AND version=? AND last_scheduled_at>?",
            (started, source_id, version, started),
        )
        return True

    def queue_collection(
        self,
        source_id,
        *,
        manual=True,
        _stopping=None,
        _scheduled_from=None,
        expected_version=None,
        overrides=None,
        planned_at=None,
    ):
        """Queue a check or coalesce it with active work on the same source."""
        if _scheduled_from is None:
            self.providers.require_open()
        options = (
            overrides
            if isinstance(overrides, RunOverrides)
            else RunOverrides.model_validate(overrides or {})
        ).model_dump(exclude_none=True)
        with self.db.transaction() as connection:
            row = connection.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
            if _scheduled_from is not None:
                # Another tick can advance the cursor without changing the source version.
                if (
                    row is None
                    or row["version"] != _scheduled_from["version"]
                    or row["last_scheduled_at"] != _scheduled_from["last_scheduled_at"]
                ):
                    return None
                try:
                    self.providers.require_open()
                except DomainError:
                    return _SCHEDULE_INTERRUPTED
            if row is None:
                missing("Source")
            if managed.is_managed(source_id):
                if manual or options or _scheduled_from is None:
                    managed.require_manual(source_id)
                try:
                    managed.authorized_source(self, connection, source_id)
                except DomainError:
                    return None
            check_version(row, expected_version)
            source = decode_record(row, ("config", "schedule"))
            require_started(source)
            if _stopping is not None and _stopping.is_set():
                return _SCHEDULE_INTERRUPTED if _scheduled_from is not None else None
            if not manual and not row["enabled"]:
                return None
            # Start may have filled the slot between saving the source and its first check.
            if (
                not manual
                and _scheduled_from is None
                and planned_at
                and (row["last_scheduled_at"] or "") > planned_at
            ):
                return None
            setting = connection.execute(
                "SELECT data FROM settings WHERE key='collection'"
            ).fetchone()
            if not manual and setting and not json.loads(setting["data"]).get("enabled", True):
                return _SCHEDULE_INTERRUPTED if _scheduled_from is not None else None
            active = connection.execute(
                "SELECT * FROM tasks WHERE source_id=? AND kind='collect' AND state IN ('queued','running') ORDER BY created_at,id",
                (source_id,),
            ).fetchall()
            if _scheduled_from is not None and active:
                stamp = now()
                active = [
                    task
                    for task in active
                    if not self._expire_listing(connection, task["id"], stamp)
                ]
            try:
                source["config"] = _collection_config(source, options, active=bool(active))
            except DomainError as error:
                if _scheduled_from is None:
                    raise
                # Consume the invalid slot under the same lock as its source and gate checks.
                connection.execute(
                    "UPDATE sources SET last_error=?,last_scheduled_at=? WHERE id=?",
                    (error.message[:1000], planned_at, source_id),
                )
                return None
            if active:
                if not manual:
                    connection.execute(
                        "UPDATE sources SET last_scheduled_at=? WHERE id=?",
                        (planned_at or now(), source_id),
                    )
                active_run = connection.execute(
                    "SELECT overrides FROM collection_runs WHERE id=?", (active[0]["run_id"],)
                ).fetchone()
                if options and (not active_run or json.loads(active_run["overrides"]) != options):
                    raise DomainError(
                        409,
                        "collection_active",
                        "A check is already in progress for this source. Wait for it to finish or stop it before changing the options.",
                    )
                first = active[0]
                if manual:
                    connection.execute(
                        # Do not make a person wait for the next try after an outage.
                        "UPDATE tasks SET payload=json_set(payload,'$.manual',json('true')),"
                        "next_run_at=CASE WHEN json_extract(result,'$.offline_tries')>0 THEN ? "
                        "ELSE next_run_at END,updated_at=? "
                        "WHERE source_id=? AND kind='collect' AND state IN ('queued','running')",
                        (now(), now(), source_id),
                    )
                    first = connection.execute(
                        "SELECT * FROM tasks WHERE id=?", (first["id"],)
                    ).fetchone()
                task_ids = [task["id"] for task in active]
                return {**self._task_record(first), "task_ids": task_ids}
            queued = self._queue_run(connection, source, options, manual, planned_at)
            if not queued:
                return None
            run_id, task_ids = queued
        task_ids.sort()
        return {**self.get_task(task_ids[0]), "task_ids": task_ids, "run_id": run_id}

    @staticmethod
    def _run_snapshot(source):
        """Freeze only the versioned fields that a collector may use."""
        return {key: source[key] for key in ("id", "name", "kind", "config", "version", "schedule")}

    def _queue_run(self, connection, source, options, manual, planned_at):
        """Freeze a new run and update its slot in the caller's transaction."""
        # Both directory and ordinary sources pass here. Freeze the first snapshot
        # only at Start, after any edits or withdrawals.
        if not manual and connection.execute(BEFORE_START).fetchone():
            return None
        source_id = source["id"]
        if (
            not manual
            and source["kind"] == "personio"
            and connection.execute(
                f"SELECT 1 FROM sources WHERE id=? AND ({PERSONIO_REFUSED})", (source_id,)
            ).fetchone()
        ):
            connection.execute(
                "UPDATE sources SET last_scheduled_at=? WHERE id=?",
                (planned_at or now(), source_id),
            )
            return None
        providers = source["config"]["providers"] if source["kind"] == "sites" else [source["kind"]]
        run_id, stamp = new_id(), now()
        snapshot = self._run_snapshot(source)
        connection.execute(
            "INSERT INTO collection_runs(id,source_id,source_name,source_version,source_snapshot,overrides,planned_at,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                run_id,
                source_id,
                source["name"],
                source["version"],
                encode(snapshot),
                encode(options),
                planned_at,
                stamp,
            ),
        )
        task_ids = []
        for provider in providers:
            task_id = new_id()
            connection.execute(
                "INSERT INTO tasks(id,kind,source_id,run_id,payload,dedupe_key,next_run_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    "collect",
                    source_id,
                    run_id,
                    encode(
                        {
                            "manual": manual,
                            "source_version": source["version"],
                            "provider": provider,
                            "run_id": run_id,
                        }
                    ),
                    "collect:" + source_id + ":" + provider + ":" + task_id,
                    stamp,
                    stamp,
                    stamp,
                ),
            )
            task_ids.append(task_id)
        if not manual:
            connection.execute(
                "UPDATE sources SET last_scheduled_at=? WHERE id=?",
                (planned_at or stamp, source_id),
            )
        else:
            # Scheduled runs are routine; only a requested run is a recorded change.
            events.record(
                connection,
                "collection_queued",
                ("collection_run", run_id),
                {"source_id": source_id, "overrides": sorted(options)},
            )
        return run_id, task_ids

    def start_sources(self, conn):
        """Queue the sites just approved, counting a manual visit only for the same version."""
        stamp = now()
        for row in conn.execute("SELECT * FROM sources WHERE enabled=1").fetchall():
            source = decode_record(row, ("config", "schedule"))
            if managed.is_managed(source["id"]):
                managed.authorized_source(self, conn, source["id"])
            # A visit under way can finish. A queued one for an earlier board must not start.
            conn.execute(
                "UPDATE tasks SET state='cancelled',error=NULL,updated_at=? "
                "WHERE source_id=? AND state='queued' AND json_extract(payload,'$.source_version') IS NOT ?",
                (stamp, source["id"], source["version"]),
            )
            if conn.execute(
                "SELECT 1 FROM tasks WHERE source_id=? AND state IN ('queued','running') "
                "AND json_extract(payload,'$.source_version')=?",
                (source["id"], source["version"]),
            ).fetchone():
                conn.execute(
                    "UPDATE sources SET last_scheduled_at=? WHERE id=?", (stamp, source["id"])
                )
                continue
            _collection_config(source, {}, active=False)
            self._queue_run(conn, source, {}, False, stamp)

    def schedule_due(self, stopping=None):
        """Scan one page of enabled sources and queue one catch-up per current due slot."""
        directory, _ = self._directory
        if self.db.one(
            "SELECT 1 FROM settings WHERE key=? AND json_extract(data,'$.revision')<>? "
            "UNION ALL SELECT 1 FROM settings WHERE key='auth' "
            "AND NOT EXISTS (SELECT 1 FROM settings WHERE key=?)",
            (CONFIRMATION, directory.revision, CONFIRMATION),
        ):
            with self.db.transaction() as connection:
                managed.reconcile(self, connection, directory)
        # A held gate schedules nothing; the sources keep their state.
        if self.providers.hold(collection=True) or self.before_start():
            return
        settings = self.workspace.get_settings("collection", {"enabled": True})["data"] or {}
        if not settings.get("enabled", True):
            return

        # Freeze the end so appends cannot postpone the next sweep. A restart loses
        # only this scan position. Each source retains its own durable scheduled slot.
        scan = self._schedule_scan
        if scan is None:
            end = self.db.one(
                "SELECT created_at,id FROM sources WHERE enabled=1 "
                "ORDER BY created_at DESC,id DESC LIMIT 1"
            )
            if not end:
                return
            after = ("", "")
            through = (end["created_at"], end["id"])
        else:
            after, through = scan
        limit = 2000
        rows = self.db.all(
            "SELECT created_at,id,version,last_scheduled_at,schedule FROM sources "
            "WHERE enabled=1 AND (created_at,id)>(?,?) AND (created_at,id)<=(?,?) "
            "ORDER BY created_at,id LIMIT ?",
            (*after, *through, limit),
        )
        moment = datetime.now(UTC)
        for row in rows:
            if stopping is not None and stopping.is_set():
                return
            source = decode_record(row, ("schedule",))
            due = next_due(
                source["schedule"], source["last_scheduled_at"] or source["created_at"], moment
            )
            if due <= moment:
                planned = (
                    due if (source["schedule"] or {}).get("kind") == "daily" else moment
                ).isoformat(timespec="microseconds")
                result = self.queue_collection(
                    source["id"],
                    manual=False,
                    _stopping=stopping,
                    _scheduled_from=source,
                    planned_at=planned,
                )
                if result is _SCHEDULE_INTERRUPTED:
                    return

        # A short page also ends the sweep if its last source disappeared.
        last = (rows[-1]["created_at"], rows[-1]["id"]) if rows else None
        self._schedule_scan = (last, through) if len(rows) == limit and last != through else None
