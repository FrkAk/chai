"""Collection tasks: listing, leases, cancellation, retry and running one collection."""

from __future__ import annotations

import hashlib
import json
import logging
import statistics
import time
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from ...common import (
    decode_record,
    encode,
    missing,
    new_id,
    now,
    posting_complete,
    posting_complete_sql,
    visible_text,
)
from ...dates import published
from ...errors import DomainError
from ...store import events
from ...store.operations import SET_SETTING
from ...store.retention import clear_observations, observation_range
from ..collectors import map as career_map
from ..collectors.catalog import COMPANY_ADAPTERS
from ..collectors.google_careers import PAGE_NOTICE as GOOGLE_PAGE_NOTICE
from ..collectors.policy import ProviderDeferred, end_map_day
from ..job_signals import board_prefix, refresh_place_matches, unlist_missing
from ..judging.close_titles import close_titles
from ..posting import matches_filters
from ..source_keys import job_identities
from . import managed
from .feeds import fetch_postings, normalize_posting
from .network import HTTP_BUDGET, fetch_map
from .resolution import require_started, validate_board

LOG = logging.getLogger(__name__)
# Tries, one a minute, before a source without a connection counts as unreachable.
OFFLINE_TRIES = 10
# Heartbeats extend the live lease. A reclaim, even by the same owner, changes attempts.
LEASE_SQL = "id=? AND state='running' AND lease_owner=? AND attempts=? AND lease_until>?"
# Before a company's id: when its ads that were opened and not kept were last opened.
OPENED = "opened_ads:"
# Just the last whole list of each board, including ads the filters left out.
LISTED = "listed_ads:"
# The jobs sources added since a moment, from the posting that created each (write_posting
# stamps both alike), with the moment the source took the settings it was found with:
# added, or last changed in what it collects, or paused and resumed.
DETECTION_SQL = """
SELECT p.source_id,p.identity,p.first_seen_at,
 json_extract(j.metadata,'$.published_at') AS published_at,
 coalesce((SELECT max(e.created_at) FROM events e WHERE e.subject_type='source'
  AND e.subject_id=p.source_id AND e.kind='source_updated' AND e.created_at<p.first_seen_at
  AND EXISTS(SELECT 1 FROM json_each(e.payload,'$.fields')
   WHERE json_each.value IN ('url','config','filters','enabled'))),s.created_at) AS settled_at
FROM postings p JOIN jobs j ON j.id=p.job_id JOIN sources s ON s.id=p.source_id
WHERE p.source_id IN ({ids}) AND p.first_seen_at>=? AND p.first_seen_at=j.created_at
"""


def live_lease(conn, lease, source_id):
    """Match the exact task, owner, attempt, source and current heartbeat deadline."""
    return (
        conn.execute(
            "SELECT 1 FROM tasks WHERE source_id=? AND " + LEASE_SQL,
            (source_id, *lease, now()),
        ).fetchone()
        is not None
    )


class TaskOperations:
    """Persisted provider tasks of DiscoveryService and the collection they run."""

    def _map_turn(self, source, budget):
        """Read one page into the leased task. The gate reserves it before DNS."""
        from ..fetching import map_target

        state = source["checkpoint"]
        moment = time.time()
        day = datetime.fromtimestamp(moment, UTC).date()
        if state.get("day") != day.isoformat():
            # A restore discards the cards, but cannot give back a spent search.
            row = self.db.one("SELECT runtime FROM providers WHERE id='career_ops'")
            visits = json.loads(row["runtime"]).get("events", [])
            pages = [[] for stamp in visits if datetime.fromtimestamp(stamp, UTC).date() == day]
            state.clear()
            state.update(day=day.isoformat(), pages=pages, complete=False)
        if state.get("complete"):
            source["on_checkpoint"](state)
            return
        grant = career_map.MapSearch.model_validate(source["config"]["map_search"])
        keys = [
            (key, card["id"])
            for page in state["pages"]
            for card in page
            for key in job_identities(card["url"], "career_ops:" + card["id"])
        ]
        known = {
            row["card"]
            for row in self.db.all(
                "SELECT json_extract(k.value,'$[1]') AS card FROM json_each(?) k "
                "CROSS JOIN job_identities i ON i.identity=json_extract(k.value,'$[0]') "
                "JOIN jobs j ON j.id=i.job_id WHERE " + posting_complete_sql(),
                (encode(keys),),
            )
        }
        cutoff = (day - timedelta(days=7)).isoformat()
        source["opened"] = {
            key: stamp for key, stamp in source["opened"].items() if cutoff < stamp <= state["day"]
        }
        known.update(
            card["id"]
            for page in state["pages"]
            for card in page
            if card.get("revision") in source["opened"]
        )
        call = career_map.next_call(state, grant, day, known)
        if call is None:
            source["on_checkpoint"](state)
            return
        try:
            content = fetch_map(budget, call)
            if isinstance(call, career_map.Lookup):
                state["cards"] = career_map.with_boards(content, state["cards"])
                pending = [i for i, card in enumerate(state["cards"]) if map_target(card)]
                state.update(
                    pending_details=pending,
                    unavailable_descriptions=len(state["cards"]) - len(pending),
                    complete=not pending,
                )
            else:
                state["pages"][-1] = career_map.read_page(
                    content, source["config"].get("filters") or {}, source["close_title"]
                )
        except DomainError as error:
            if not budget.requests:
                raise
            if error.code in ("map_paused", "provider_cooldown"):
                with self.db.transaction() as conn:
                    end_map_day(conn, moment)
                state["paused"] = True
                career_map.finish(state, known)
            if error.code != "provider_cooldown":
                state["map_error"] = error.message
        except ValueError, RecursionError:
            # A malformed reply costs only the turn already reserved.
            if not budget.requests:
                raise
            state["map_error"] = "Chai could not read the Map reply."
        source["on_checkpoint"](state)

    def _map_detail(self, source, card, budget):
        """Read one employer reply. A site refusal leaves unrelated ads available."""
        from ..fetching import map_postings, map_target

        state = source["checkpoint"]
        pending, cards = state["pending_details"], state["cards"]
        target = map_target(card)
        batch = {}
        left = []
        for index in pending:
            item = cards[index]
            if map_target(item) != target:
                left.append(index)
                continue
            info = item["source"]
            batch[f"{info['ats']}:{info['board']}:{info['posting_id']}"] = item
        known = self.db.all(
            "SELECT i.identity FROM job_identities i JOIN jobs j ON j.id=i.job_id "
            "WHERE i.identity IN (SELECT value FROM json_each(?)) AND " + posting_complete_sql(),
            (encode(list(batch)),),
        )
        for row in known:
            del batch[row["identity"]]
        refused = False
        ads = []
        if batch:
            try:
                ads = list(map_postings(list(batch.values()), budget, source))
            except DomainError as error:
                if error.status in (403, 409) or (
                    isinstance(error, ProviderDeferred)
                    and error.code not in ("provider_cooldown", "provider_paused")
                ):
                    raise
                refused = error.code == "provider_access"
            except ValueError, RecursionError:
                # A malformed listing costs only this employer turn.
                pass
        for ad in ads:
            source["on_item"](ad)
        # A gate wait or a robots response does not count as opening the listing.
        if budget.last_response_url == target:
            for item in batch.values():
                if revision := item.get("revision"):
                    source["opened"][revision] = state["day"]
        state["unavailable_descriptions"] += len(batch) - len(ads)
        if refused or any(row["status"] in (401, 403, 407, 451) for row in budget.responses):
            state["access_refused"] = True
            rest = [i for i in left if cards[i]["source"]["ats"] != budget.provider]
            state["unavailable_descriptions"] += len(left) - len(rest)
            left = rest
        state.update(pending_details=left, complete=not left)
        source["on_checkpoint"](state)

    def list_tasks(self, limit=50, offset=0, state=None, kind=None, source_id=None, job_id=None):
        limit, offset = min(max(limit, 1), 200), max(offset, 0)
        clauses, params = [], []
        for key, value in (
            ("state", state),
            ("kind", kind),
            ("source_id", source_id),
            ("job_id", job_id),
        ):
            if value is not None:
                if key == "state" and value not in (
                    "queued",
                    "running",
                    "succeeded",
                    "failed",
                    "cancelled",
                ):
                    raise DomainError(422, "task_state", "Use a supported task state.")
                if key == "kind" and value != "collect":
                    raise DomainError(422, "task_kind", "Use collect.")
                clauses.append("t." + key + "=?")
                params.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.db.all(
            "SELECT t.*,s.name AS source_name,j.title AS job_title FROM tasks t LEFT JOIN sources s ON s.id=t.source_id LEFT JOIN jobs j ON j.id=t.job_id"
            + where
            + " ORDER BY t.created_at DESC,t.id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        return {
            "items": [self._task_record(row) for row in rows],
            "total": self.db.one("SELECT COUNT(*) AS n FROM tasks t" + where, params)["n"],
            "limit": limit,
            "offset": offset,
        }

    @staticmethod
    def _task_record(row, include_checkpoint=False):
        task = decode_record(row, ("payload", "result"))
        if not include_checkpoint:
            task["payload"] = {
                key: value
                for key, value in task["payload"].items()
                if key not in ("checkpoint", "observed_identities")
            }
        return task

    def get_task(self, task_id, *, include_checkpoint=False):
        """Read a task and, for workers only, its progress in the same snapshot."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            row = conn.execute(
                "SELECT t.*,s.name AS source_name,j.title AS job_title FROM tasks t "
                "LEFT JOIN sources s ON s.id=t.source_id LEFT JOIN jobs j ON j.id=t.job_id "
                "WHERE t.id=?",
                (task_id,),
            ).fetchone()
            if row is None:
                missing("Task")
            task = self._task_record(row, include_checkpoint)
            if include_checkpoint:
                observed = set(task["payload"].get("observed_identities") or [])
                rows = conn.execute(
                    "SELECT data FROM settings WHERE key>=? AND key<?", observation_range(task_id)
                )
                observed.update(json.loads(item[0]) for item in rows)
                if observed:
                    task["payload"]["observed_identities"] = sorted(observed)
            return task

    def cancel_task(self, task_id):
        task = self.get_task(task_id)
        with self.db.transaction() as connection:
            changed = connection.execute(
                "UPDATE tasks SET state='cancelled',error=NULL,lease_until=NULL,lease_owner=NULL,updated_at=? WHERE id=? AND state IN ('queued','running')",
                (now(), task_id),
            ).rowcount
            if changed:
                events.record(
                    connection,
                    "task_cancelled",
                    ("task", task_id),
                    {"source_id": task["source_id"], "run_id": task.get("run_id")},
                )
        return self.get_task(task_id)

    def retry_task(self, task_id):
        """Promote a retry without rewriting the task's private progress."""
        self.providers.require_open()
        task = self.get_task(task_id)
        if task["state"] not in ("failed", "cancelled"):
            raise DomainError(409, "task_state", "Only a failed or cancelled task can be retried.")
        if task["source_id"] is None:
            raise DomainError(
                409, "source_removed", "Create a source before starting another collection."
            )
        managed.require_manual(task["source_id"])
        require_started(self._source(task["source_id"]))
        active = self.db.one(
            "SELECT id FROM tasks WHERE id<>? AND kind=? AND state IN ('queued','running') AND (job_id=? OR (source_id=? AND json_extract(payload,'$.provider')=?)) LIMIT 1",
            (
                task_id,
                task["kind"],
                task["job_id"],
                task["source_id"],
                task["payload"].get("provider"),
            ),
        )
        if active:
            raise DomainError(409, "task_active", "Equivalent work is already queued or running.")
        with self.db.transaction() as connection:
            source = connection.execute(
                "SELECT t.source_id,r.source_id,json_extract(r.source_snapshot,'$.id'),"
                "r.id IS NULL OR json_extract(r.source_snapshot,'$.config.url') "
                "IS json_extract(s.config,'$.url'), "
                "s.kind<>'sites' OR json_extract(t.payload,'$.provider') IN "
                "(SELECT value FROM json_each(s.config,'$.providers')) "
                "FROM tasks t LEFT JOIN collection_runs r ON r.id=t.run_id "
                "LEFT JOIN sources s ON s.id=t.source_id WHERE t.id=?",
                (task_id,),
            ).fetchone()
            *source_ids, same_address, selected = source or (True, True)
            for source_id in source_ids:
                managed.require_manual(source_id)
            if not selected:
                raise DomainError(
                    409, "source_provider", "This site is no longer in the saved search."
                )
            if not same_address:
                raise DomainError(
                    409,
                    "address_changed",
                    "The address of this source has changed since. Check the source again instead.",
                )
            changed = connection.execute(
                "UPDATE tasks SET state='queued',payload=json_set(payload,'$.manual',json('true')),"
                "result=json_set(result,'$.failure_attempts',0),next_run_at=?,lease_until=NULL,"
                "lease_owner=NULL,error=NULL,updated_at=? WHERE id=? AND state IN ('failed','cancelled')",
                (now(), now(), task_id),
            ).rowcount
            if changed:
                events.record(
                    connection,
                    "task_retried",
                    ("task", task_id),
                    {"source_id": task["source_id"], "run_id": task.get("run_id")},
                )
        return self.get_task(task_id)

    def claim_task(self, owner, kind=None):
        """Claim due work and load only the attempt this worker just acquired."""
        with self.db.transaction() as connection:
            managed.reconcile(self, connection, self._directory[0])
            if self.providers.hold(collection=True, connection=connection):
                return None
            stamp = now()
            connection.execute(
                "UPDATE tasks SET state='queued',lease_until=NULL,lease_owner=NULL,updated_at=? WHERE state='running' AND lease_until<=?",
                (stamp, stamp),
            )
            # One collection worker takes turns between the two groups. If its
            # preferred group is empty or held, the other can still run.
            due = connection.execute(
                "SELECT id,source_id,attempts FROM tasks WHERE state='queued' AND next_run_at<=?1 "
                "AND (?2 IS NULL OR kind=?2) AND (source_id IS NULL OR source_id NOT GLOB ?3 OR ("
                " NOT EXISTS (SELECT 1 FROM settings WHERE key='collection' AND json_extract(data,'$.enabled')=0)"
                " AND NOT EXISTS (SELECT 1 FROM providers WHERE id=json_extract(tasks.payload,'$.provider')"
                " AND json_extract(policy,'$.enabled')=0))) "
                "ORDER BY (source_id GLOB ?3) = ?4 DESC,next_run_at,created_at,id",
                (stamp, kind, managed.MANAGED_PREFIX + "*", self._directory_turn),
            )
            for row in due:
                try:
                    watch = managed.verify_task(self, connection, row)
                except ProviderDeferred:
                    continue
                except DomainError:
                    connection.execute(
                        "UPDATE tasks SET state='cancelled',lease_owner=NULL,lease_until=NULL,"
                        "updated_at=? WHERE id=?",
                        (stamp, row["id"]),
                    )
                    continue
                if row["attempts"] and self._expire_listing(connection, row["id"], stamp):
                    # The worker may see a missed visit before the scheduler does.
                    continue
                if watch and not row["attempts"]:
                    # If the claim wins the startup race, this check also covers any missed slots.
                    connection.execute(
                        "UPDATE sources SET last_scheduled_at=? WHERE id=?",
                        (stamp, row["source_id"]),
                    )
                break
            else:
                self._directory_turn = False
                return None
            expiry = (datetime.now(UTC) + timedelta(seconds=90)).isoformat(timespec="microseconds")
            connection.execute(
                "UPDATE tasks SET state='running',attempts=attempts+1,lease_owner=?,lease_until=?,updated_at=? WHERE id=?",
                (owner, expiry, stamp, row["id"]),
            )
            self._directory_turn = not watch
        task = self.get_task(row["id"], include_checkpoint=True)
        # A reclaim can race the read, even when the owner name is reused.
        if task["lease_owner"] != owner or task["attempts"] != row["attempts"] + 1:
            return None
        return task

    def heartbeat(self, task_id, owner, attempt):
        """Extend only a live claim, checking its deadline after obtaining the write lock."""
        with self.db.transaction() as connection:
            moment = datetime.now(UTC)
            expiry = (moment + timedelta(seconds=90)).isoformat(timespec="microseconds")
            return bool(
                connection.execute(
                    "UPDATE tasks SET lease_until=? WHERE " + LEASE_SQL,
                    (expiry, task_id, owner, attempt, moment.isoformat(timespec="microseconds")),
                ).rowcount
            )

    def _active(self, lease):
        """Check the attempt against the deadline extended by the latest heartbeat."""
        return self.db.one("SELECT id FROM tasks WHERE " + LEASE_SQL, (*lease, now())) is not None

    @staticmethod
    def _check_scope(connection, task, lease):
        """Check source authority and return the last provider result safe to reuse.

        A retry keeps its run's place, even among runs created at the same instant.
        A newer success on this provider supersedes the retry (None). Another site
        can still finish its own work, but cannot update the newer source status.
        """
        row = connection.execute(
            "SELECT s.kind,s.config,s.version,r.source_version,r.source_snapshot,r.overrides, "
            "r.id=(SELECT id FROM collection_runs WHERE source_id=s.id "
            "ORDER BY created_at DESC,rowid DESC LIMIT 1) AS latest "
            "FROM collection_runs r JOIN sources s ON s.id=r.source_id "
            "WHERE r.id=? AND s.id=? AND EXISTS (SELECT 1 FROM tasks "
            "WHERE run_id=r.id AND source_id=s.id AND " + LEASE_SQL + ")",
            (task["run_id"], task["source_id"], *lease, now()),
        ).fetchone()
        if row is None:
            return False, None
        # A retry keeps its frozen search terms, never a site the owner removed.
        config = json.loads(row["config"])
        if row["kind"] == "sites" and task["payload"]["provider"] not in config["providers"]:
            return False, None
        # Search one indexed range: the immediately preceding check (even if
        # cancelled), or only newer successes that would supersede an older run.
        run_filter = (
            "(r.created_at,r.rowid)<(c.created_at,c.rowid)"
            if row["latest"]
            else "(r.created_at,r.rowid)>(c.created_at,c.rowid) AND t.state='succeeded'"
        )
        provider_check = connection.execute(
            "SELECT t.id,t.state,t.result, "
            "r.source_version=c.source_version AND r.overrides=c.overrides "
            "AND r.source_snapshot=c.source_snapshot AS same_scope "
            "FROM collection_runs c JOIN collection_runs r ON r.source_id=c.source_id "
            "JOIN tasks t ON t.run_id=r.id WHERE c.id=? "
            "AND t.source_id=? AND t.kind='collect' AND json_extract(t.payload,'$.provider')=? "
            f"AND {run_filter} ORDER BY r.created_at DESC,r.rowid DESC LIMIT 1",
            (task["run_id"], task["source_id"], task["payload"]["provider"]),
        ).fetchone()
        if not row["latest"]:
            return False, None if provider_check else {}
        snapshot = json.loads(row["source_snapshot"])
        current = (
            snapshot["id"] == task["source_id"]
            and row["version"] == row["source_version"] == snapshot["version"]
            and row["kind"] == snapshot["kind"]
            and {**config, **json.loads(row["overrides"])} == snapshot["config"]
        )
        # An interrupted attempt breaks the sequence even if filters excluded every post.
        if task["attempts"] > 1:
            # Waiting for the feed after robots.txt has not interrupted a listing.
            history = task["result"].get("attempt_history", [])
            if (
                snapshot["kind"] not in ("dvinci", "successfactors")
                or len(history) != task["attempts"] - 1
                or any(step["reason"] != "provider_interval" for step in history)
            ):
                return current, {}
        if (
            current
            and provider_check
            and provider_check["state"] == "succeeded"
            and provider_check["same_scope"]
        ):
            last = json.loads(provider_check["result"])
            if not (
                last.get("candidate_capped")
                or last.get("result_capped")
                or last.get("unavailable_descriptions")
            ):
                return True, {**last, "task_id": provider_check["id"]}
        return current, {}

    def _collect(self, task, lease, observed):
        """Collect one frozen snapshot, extending observed only for committed postings."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            watch = managed.verify_task(self, conn, task, lease)
            run = conn.execute(
                "SELECT source_snapshot,planned_at FROM collection_runs WHERE id=?",
                (task["run_id"],),
            ).fetchone()
            if run is None:
                raise DomainError(409, "collection_run", "The collection invocation is missing.")
            source = json.loads(run["source_snapshot"])
            # Checking now can mark an active scheduled task manual without changing its run.
            source["scheduled"] = bool(run["planned_at"]) or not task["payload"]["manual"]
        provider = task["payload"]["provider"]
        source["provider"] = provider
        source["task_id"] = task["id"]
        filters = source["config"].get("filters") or {}
        if watch and "only_cities" in filters:
            key = source["id"].removeprefix(managed.MANAGED_PREFIX).partition("_")[0]
            entry = self._directory[1][key]
            if provider == "workday":
                source["workday_offices"] = entry.config.offices
            filters = source["config"]["filters"] = entry.collection_filters(filters)
        if source["kind"] == "avature":
            from ..collectors.avature import office_filters

            filters = office_filters(filters)
        board = source["config"].get("board", "")
        prefix = board_prefix(source) or (
            provider + ":" if source["kind"] == "sites" else f"{source['kind']}:{board}:"
        )
        known_rows = self.db.all(
            "SELECT i.identity,j.metadata,j.metadata_origin,d.checked_at,"
            + posting_complete_sql()
            + " AS complete FROM job_identities i JOIN jobs j ON j.id=i.job_id "
            "LEFT JOIN posting_details d ON d.identity=i.identity AND d.job_id=j.id "
            "WHERE i.identity>=? AND i.identity<?",
            (prefix, prefix + "\uffff"),
        )
        # A job can have several posts and URL aliases. All can reuse its archived
        # text, but only the same board posting can reuse its metadata.
        linkedin = source["kind"] == "sites" and provider == "linkedin"
        source["known"] = {}
        for row in known_rows:
            if not row["complete"]:
                continue
            identity = row["identity"]
            source["known"][identity] = {}
            if row["metadata_origin"] != "provider" or not (board or linkedin):
                continue
            metadata = json.loads(row["metadata"])
            if metadata.get("external_id") == identity.removeprefix(prefix) and (
                (board and metadata.get("ats") == source["kind"] and metadata.get("board") == board)
                or (
                    linkedin
                    and metadata.get("source") == "linkedin"
                    and metadata.get("collector") == "sites"
                )
            ):
                source["known"][identity] = metadata

        def known_posting(identity):
            """The archived text of a complete known posting, read only when a collector needs it."""
            if identity not in source["known"]:
                return ""
            row = self.db.one(
                "SELECT j.posting FROM job_identities i JOIN jobs j ON j.id=i.job_id "
                "WHERE i.identity=?",
                (identity,),
            )
            return row["posting"] if row else ""

        source["known_posting"] = known_posting
        source["detail_checked"] = {
            row["identity"]: row["checked_at"] for row in known_rows if row["checked_at"]
        }
        source["checkpoint"] = dict(task["payload"].get("checkpoint") or {})
        card = None
        if provider == "career_ops":
            from ..fetching import map_target

            if not watch or watch["kind"] != "career_ops":
                raise managed.invalid_watch()
            card = career_map.pending_card(source["checkpoint"])
            if card is not None and not map_target(card):
                raise managed.invalid_watch()
        # Other filters, or another list, make every ad worth a look again.
        scope = {key: value for key, value in source["config"].items() if key != "max_results"}
        row = self.db.one("SELECT data FROM settings WHERE key=?", (OPENED + source["id"],))
        remembered = json.loads(row["data"]) if row else {}
        remembered = remembered if remembered.get("scope") == scope else {}
        source["opened"] = dict(remembered.get("ads", {}))
        source["waiting_details"] = dict(remembered.get("waiting", {}))
        source["new_first"] = remembered.get("new_first", False)

        def active():
            """Recheck the live assignment before DNS, dial and pooled sends."""
            if watch is None:
                return self._active(lease)
            with self.db.connect() as conn:
                conn.execute("BEGIN")
                return bool(managed.verify_task(self, conn, task, lease, card=card))

        def authorize(conn, method, url, *, body=None):
            """Charge only a released adapter URL under the same live lease."""
            managed.require_destination(watch, method, url, card=card, body=body)
            if provider == "career_ops" and card is None:
                state = source["checkpoint"]
                if state["day"] != datetime.now(UTC).date().isoformat():
                    raise ProviderDeferred(provider, "collection_batch")
                if state.get("complete"):
                    end_map_day(conn, time.time())
                persist(conn, result, encode(state))
            else:
                managed.verify_task(self, conn, task, lease, card=card)

        budget = self.http_budget(
            card["source"]["ats"] if card else provider,
            active=active,
            authorize=authorize if watch else None,
            max_wait=0 if provider == "career_ops" else 5,
        )
        task["budget"] = budget
        result = dict(task["result"])
        for key in ("received", "created", "existing", "invalid"):
            result.setdefault(key, 0)
        result.setdefault("started_at", now())
        task["partial_result"] = result
        key_prefix, _ = observation_range(task["id"])

        def persist(connection, progress, checkpoint_json=None):
            """Reject all writes if this attempt lost its lease before the update."""
            if watch:
                managed.verify_task(self, connection, task, lease)
            fields, values = "result=?", (encode(progress),)
            if checkpoint_json is not None:
                fields += ",payload=json_set(payload,'$.checkpoint',json(?))"
                values += (checkpoint_json,)
            stamp = now()
            changed = connection.execute(
                "UPDATE tasks SET " + fields + ",updated_at=? WHERE " + LEASE_SQL,
                (*values, stamp, *lease, stamp),
            )
            if changed.rowcount != 1:
                raise DomainError(409, "task_cancelled", "Collection was cancelled.")

        def checkpoint(value):
            """Persist the adapter's progress while this attempt owns the task."""
            if (
                source["scheduled"]
                and value.get("complete") is False
                and "pending_details" in value
            ):
                value.setdefault("listed_at", now())
            progress = dict(result)
            for key, target in (
                ("pending_details", "pending_descriptions"),
                ("unavailable_descriptions", "unavailable_descriptions"),
                ("postponed_descriptions", "postponed_descriptions"),
            ):
                count = value.get(key, 0)
                progress[target] = (
                    len(count) if isinstance(count, (list, dict)) else int(count or 0)
                )
            if isinstance(value.get("listed"), int):
                progress["listed"] = value["listed"]
            encoded = encode(value)
            with self.db.transaction() as connection:
                persist(connection, progress, encoded)
            result.update(progress)
            source["checkpoint"] = value

        def store(posting):
            """Commit a matching posting with its identity, detail check and counts."""
            if not matches_filters(posting, filters):
                return
            posting = normalize_posting({**posting, "source_id": source["id"]})
            location = posting.get("location")
            limit = 300 if source["kind"] == "hnhiring" else 500
            if isinstance(location, str):
                location = visible_text(location)
                # The board filter can use a country supplied separately from the job text.
                job_location = posting.pop("job_location", None)
                posting["location"] = (
                    visible_text(job_location) if job_location is not None else location
                )[:limit]
            job_key = posting.pop("job_key", None)
            if not posting_complete(posting.get("posting"), posting.get("metadata"), {}):
                # Incomplete candidates remain in the adapter checkpoint, outside the archive.
                return
            identity = (
                posting.get("source_key")
                or posting.get("url")
                or hashlib.sha256(encode(posting).encode()).hexdigest()
            )
            progress = dict(result)
            with self.db.transaction() as connection:
                if watch:
                    managed.verify_task(self, connection, task, lease)
                # A validation error can follow writes. Keep only the invalid observation.
                connection.execute("SAVEPOINT posting")
                try:
                    job_id, created = self.workspace.write_posting(
                        connection,
                        posting,
                        job_key=job_key,
                        metadata_origin="provider",
                        collector_lease=lease,
                        from_map=provider == "career_ops",
                        board_location=location
                        if board_prefix(source) or filters.get("circles")
                        else None,
                        keep_place_flags=bool(filters.get("circles")),
                        first_look=first_look,
                        new_since=(
                            last["started_at"]
                            if previous is not None
                            and identity not in previous
                            and job_key not in previous
                            else None
                        ),
                    )
                except (ValidationError, DomainError) as error:
                    if (
                        isinstance(error, DomainError)
                        and error.status != 422
                        and error.code != "identity_conflict"
                    ):
                        raise
                    connection.execute("ROLLBACK TO posting")
                    created = False
                    outcome = "invalid"
                    if isinstance(error, DomainError) and error.code == "identity_conflict":
                        # Opened again as soon as the owner has merged the two jobs.
                        source["opened"].pop(identity, None)
                        progress["conflict_count"] = result.get("conflict_count", 0) + 1
                        conflicts = result.get("identity_conflicts", [])
                        if len(conflicts) < 20:
                            progress["identity_conflicts"] = [
                                *conflicts,
                                {"source_key": posting.get("source_key"), **error.details},
                            ]
                else:
                    if not current or filters.get("circles"):
                        refresh_place_matches(connection, job_id=job_id)
                    outcome = "created" if created else "existing"
                    checked_at = (source.get("detail_checks") or {}).get(posting.get("source_key"))
                    if checked_at:
                        connection.execute(
                            "INSERT INTO posting_details(identity,job_id,checked_at) VALUES(?,?,?) "
                            "ON CONFLICT(identity) DO UPDATE SET job_id=excluded.job_id,checked_at=excluded.checked_at",
                            (posting["source_key"], job_id, checked_at),
                        )
                        source["opened"].pop(identity, None)
                connection.execute("RELEASE posting")
                if identity not in observed:
                    progress["received"] += 1
                    progress[outcome] += 1
                    connection.execute(
                        "INSERT INTO settings(key,data,updated_at) VALUES(?,?,?)",
                        (key_prefix + new_id(), encode(identity), now()),
                    )
                persist(connection, progress)
            observed.add(identity)
            result.update(progress)
            if created:
                # The duplicate signal, outside the lock (see ingest_job).
                try:
                    self.workspace.signals.after_ingest(job_id)
                except Exception:  # a signal never fails the collection
                    LOG.exception("Ingest signals failed for a collected job.")

        source["on_item"] = store
        source["on_checkpoint"] = checkpoint
        with self.db.transaction() as connection:
            if watch:
                managed.verify_task(self, connection, task, lease)
            current, last = self._check_scope(connection, task, lease)
            if last is None or (watch and not current):
                return {**result, "discarded": True}, None
            if current:
                connection.execute(
                    "UPDATE sources SET last_run_at=? WHERE id=?",
                    (result["started_at"], source["id"]),
                )
            previous = first_look = None
            if board_prefix(source):
                first_look = not connection.execute(
                    "SELECT 1 FROM tasks WHERE source_id=? AND kind='collect' "
                    "AND state='succeeded' AND json_extract(result,'$.candidate_capped') IS NULL "
                    "AND json_extract(result,'$.result_capped') IS NULL LIMIT 1",
                    (source["id"],),
                ).fetchone()
            if first_look is not None and "task_id" in last:
                listing = connection.execute(
                    "SELECT data FROM settings WHERE key=? AND json_extract(data,'$.task')=?",
                    (LISTED + source["id"], last["task_id"]),
                ).fetchone()
                if listing:
                    previous = set(json.loads(listing["data"])["keys"])
            source["close_title"] = close_titles(connection)
        # Reuse a validator only when it names a single recent listing.
        day_ago = (datetime.now(UTC) - timedelta(hours=24)).isoformat(timespec="microseconds")
        source["validators"] = (
            last["validators"]
            if len(last.get("validators", {})) == 1
            and not last.get("listing_empty")
            and last.get("listing_read_at", "") >= day_ago
            else {}
        )
        if source["kind"] in COMPANY_ADAPTERS:
            # A stored board can be on a host that is no longer allowed.
            validate_board(source["config"].get("board", ""), source["kind"])
        if provider == "career_ops":
            source["streamed"] = True
            if card:
                self._map_detail(source, card, budget)
            else:
                self._map_turn(source, budget)
            postings = []
        else:
            with HTTP_BUDGET.set(budget):
                postings = fetch_postings(source)
        if (
            source["opened"] != remembered.get("ads", {})
            or source["waiting_details"] != remembered.get("waiting", {})
            or source["new_first"] != remembered.get("new_first", False)
        ):
            with self.db.transaction() as connection:
                persist(connection, result)
                connection.execute(
                    "INSERT INTO settings(key,data,updated_at) VALUES(?,?,?) ON CONFLICT(key) "
                    "DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at",
                    (
                        OPENED + source["id"],
                        encode(
                            {
                                "scope": scope,
                                "ads": source["opened"],
                                "waiting": source["waiting_details"],
                                "new_first": source["new_first"],
                            }
                        ),
                        now(),
                    ),
                )
        if len(postings) > 2000:
            raise DomainError(
                422,
                "collection_limit",
                "This feed has more than 2000 matching postings. Narrow the source filters.",
            )
        if not source.get("streamed"):
            result["unavailable_descriptions"] = sum(
                not posting_complete(posting.get("posting"), posting.get("metadata"), {})
                for posting in postings
                if matches_filters(posting, filters)
            )
            for posting in postings:
                store(posting)
        diagnostic = source.get("diagnostic") or budget.diagnostics()
        if provider == "career_ops" and source["checkpoint"]["complete"]:
            reason = source["checkpoint"].get("map_error", "")
            if source["checkpoint"].get("access_refused"):
                reason = (
                    f"{reason} A job site refused access. Chai skipped its remaining ads. "
                    "Check the site in your browser."
                ).strip()
            if reason:
                result["map_error"] = reason
                diagnostic.setdefault("warnings", []).append(reason)
        if skipped := source.get("skipped_ads"):
            result["skipped_ads"] = skipped
        for key, message in (
            (
                "candidate_capped",
                GOOGLE_PAGE_NOTICE
                if source["kind"] == "google_careers"
                else "Only a bounded part of this board was inspected; additional matching jobs may exist.",
            ),
            (
                "result_capped",
                "This company has more ads than chai opens in one check. The others follow at the next checks."
                if result.get("postponed_descriptions")
                else "This source has more ads than chai keeps from it.",
            ),
        ):
            if source.get(key):
                result[key] = True
                diagnostic.setdefault("warnings", []).append(message)
        result["diagnostics"] = [diagnostic]
        if budget.blocked and not card:
            raise budget.blocked
        if source.get("collection_error"):
            raise source["collection_error"]
        if result.get("identity_conflicts"):
            raise DomainError(
                409,
                "identity_conflict",
                "Some postings have conflicting archived identities. Other results were retained; retry after the owner merges the verified duplicates in the dashboard.",
            )
        if source["checkpoint"].get("complete") is False:
            result["continuing"] = True
        else:
            result.pop("continuing", None)
            found = self._detection([source["id"]], result["started_at"], provider)
            result["detect"] = found[source["id"]]
        return result, source

    @staticmethod
    def _finish_listing(connection, source, result, last, *, prior_observations):
        """Apply a complete listing in the transaction that accepts its task."""
        if result.get("candidate_capped"):
            return
        prefix = board_prefix(source)
        validators = source["checkpoint"].get("validators")
        if source.get("unchanged"):
            if (
                not prefix
                or not validators
                or validators != source["validators"]
                or validators != last.get("validators")
            ):
                return
            connection.execute(
                "UPDATE postings SET last_seen_at=? WHERE identity>=? AND identity<? "
                "AND unlisted_at IS NULL AND last_seen_at>=?",
                (now(), prefix, prefix + "\uffff", last["started_at"]),
            )
            result["unchanged"] = True
            result["validators"] = validators
            result["listing_read_at"] = last["listing_read_at"]
            connection.execute(
                "UPDATE settings SET data=json_set(data,'$.task',?),updated_at=? "
                "WHERE key=? AND json_extract(data,'$.task')=?",
                (source["task_id"], now(), LISTED + source["id"], last["task_id"]),
            )
            return
        if prefix and source.get("listed_keys") is None:
            return
        # A 304 would refresh even postings observed before a retry that are
        # absent from its final listing, since both attempts share started_at.
        if validators and not prior_observations:
            result["validators"] = validators
            result["listing_read_at"] = result["started_at"]
        if source.get("listing_empty"):
            result["listing_empty"] = True
            if not last.get("listing_empty"):
                result["diagnostics"][0].setdefault("warnings", []).append(
                    "The board listed no jobs. Its jobs are marked no longer listed "
                    "only if the next run finds it empty too."
                )
                return
        if (
            prefix
            and not source["config"].get("facets")
            and not any(
                result.get(key)
                for key in (
                    "invalid",
                    "skipped_ads",
                    "result_capped",
                    "unavailable_descriptions",
                    "postponed_descriptions",
                )
            )
        ):
            keys = source["listed_keys"] | source.get("listed_jobs", set())
            connection.execute(
                SET_SETTING,
                (
                    LISTED + source["id"],
                    encode({"task": source["task_id"], "keys": sorted(keys)}),
                    now(),
                ),
            )
        unlisted = unlist_missing(connection, source, result["started_at"], now())
        if unlisted:
            result["unlisted"] = result.get("unlisted", 0) + len(unlisted)

    def _detection(self, source_ids, since, provider=None):
        """Seconds from publication to first sight of the jobs each source added since ``since``.

        A job counts when its source gave a publication time, it was published after the
        source took its settings (what was already listed then is not news) and found
        within 30 days. The others count as ``no_time`` or ``excluded``.
        """
        found = {
            source_id: {"seconds": [], "no_time": 0, "excluded": 0} for source_id in source_ids
        }
        rows = self.db.all(
            DETECTION_SQL.format(ids=",".join("?" for _ in source_ids)), (*source_ids, since)
        )
        for row in rows:
            if provider and not row["identity"].startswith(provider + ":"):
                continue
            entry = found[row["source_id"]]
            # Metadata written over REST or MCP holds whatever was given.
            moment = published(row["published_at"])
            if moment is None or moment.tzinfo is None:
                entry["no_time"] += 1
                continue
            lag = (datetime.fromisoformat(row["first_seen_at"]) - moment).total_seconds()
            if moment > datetime.fromisoformat(row["settled_at"]) and 0 <= lag <= 30 * 86400:
                entry["seconds"].append(lag)
            else:
                entry["excluded"] += 1
        for entry in found.values():
            seconds = entry.pop("seconds")
            tenths = statistics.quantiles(seconds, n=10, method="inclusive") if seconds else None
            entry.update(
                count=len(seconds),
                p50_s=round(tenths[4]) if tenths else None,
                p90_s=round(tenths[8]) if tenths else None,
                max_s=round(max(seconds)) if seconds else None,
            )
        return found

    def run_task(self, task, owner):
        """Run one leased attempt and commit its result and listing together."""
        lease = (task["id"], owner, task["attempts"])
        if not self._active(lease):
            return
        started = time.monotonic()
        observed = set(task["payload"].get("observed_identities") or [])

        def finish(result, state, next_run, *, source=None, message=None, error_code=None):
            """Record one attempt, keeping provisional listing effects out of failure history."""
            result = dict(result)
            requests = task["budget"].requests if task.get("budget") else 0
            if task["kind"] == "collect":
                result["processing_seconds"] = round(
                    result.get("processing_seconds", 0) + time.monotonic() - started, 3
                )
                result["http_requests"] = result.get("http_requests", 0) + requests
                history = result.get("attempt_history", [])[-49:]
                history.append(
                    {
                        "attempt": task["attempts"],
                        "finished_at": now(),
                        "state": state,
                        "reason": error_code,
                        "requests": requests,
                    }
                )
                result["attempt_history"] = history
            fields, values = "", ()
            if state == "succeeded":
                fields = "payload=json_set(payload,'$.observed_identities',json(?)),"
                values = (encode(sorted(observed)),)
            with self.db.transaction() as connection:
                try:
                    managed.verify_task(self, connection, task, lease)
                except DomainError as error:
                    # Keep committed checkpoints on a hold, never a provisional listing.
                    state = "queued" if isinstance(error, ProviderDeferred) else "cancelled"
                    stamp = now()
                    connection.execute(
                        "UPDATE tasks SET state=?,lease_owner=NULL,lease_until=NULL,updated_at=? "
                        "WHERE " + LEASE_SQL,
                        (state, stamp, *lease, stamp),
                    )
                    return
                current, last = self._check_scope(connection, task, lease)
                if current and state == "succeeded":
                    message = result.get("map_error")
                    if notice := source.get("office_notice"):
                        message = result["office_notice"] = notice
                        result["diagnostics"][0].setdefault("warnings", []).append(notice)
                    self._finish_listing(
                        connection,
                        source,
                        result,
                        last,
                        prior_observations=task["result"].get("received"),
                    )
                message = message[:1000] if message else None
                encoded = encode(result)
                if state == "succeeded":
                    clear_observations(connection, task["id"])
                stamp = now()
                changed = connection.execute(
                    "UPDATE tasks SET state=?,result=?,error=?,next_run_at=?,lease_owner=NULL,"
                    "lease_until=NULL," + fields + "updated_at=? WHERE " + LEASE_SQL,
                    (state, encoded, message, next_run, *values, stamp, *lease, stamp),
                )
                if changed.rowcount != 1:
                    connection.rollback()
                    return
                offline = result.get("offline_tries", 0) > OFFLINE_TRIES
                waiting = error_code in (
                    "provider_interval",
                    "daily_limit",
                    "provider_cooldown",
                    "provider_paused",
                )
                if offline and waiting and requests == 0:
                    return
                if current:
                    unreachable = offline and error_code == "network_unavailable"
                    connection.execute(
                        "UPDATE sources SET last_error=? WHERE id=?",
                        (
                            message if unreachable or state in ("failed", "succeeded") else None,
                            task["source_id"],
                        ),
                    )

        next_run = now()
        try:
            result, source = self._collect(task, lease, observed)
            result.pop("offline_tries", None)
            state = (
                "cancelled"
                if result.get("skipped") or result.get("cancelled") or result.get("discarded")
                else "queued"
                if result.pop("continuing", False)
                else "succeeded"
            )
            if state == "queued":
                next_run = (datetime.now(UTC) + timedelta(seconds=1)).isoformat(
                    timespec="microseconds"
                )
            finish(result, state, next_run, source=source)
        except Exception as error:  # noqa: BLE001 - task boundary records any failure
            message = (
                error.message
                if isinstance(error, DomainError)
                else "The background task failed. Review the settings and retry."
            )
            error_code = getattr(error, "code", type(error).__name__)
            # The owner's pause and a recovery hold stop a task at its next request; it waits
            # like a quota wait.
            paused = error_code in ("automation_paused", "recovery_required")
            deferred = paused or isinstance(error, ProviderDeferred)
            retryable = not isinstance(error, DomainError) or error.status >= 500
            # Quota waits do not consume the transient error retry allowance.
            failures = task.get("result", {}).get("failure_attempts", 0) + int(not deferred)
            retry = deferred or (retryable and failures < 3)
            state = "queued" if retry else "failed"
            delay = min(3600, 15 * 4 ** min(max(failures - 1, 0), 8))
            offline = task.get("result", {}).get("offline_tries", 0) if deferred else 0
            if error_code == "network_unavailable":
                # A broken name server looks like a missing network, so the waits grow.
                offline += 1
                delay = min(3600, 60 * 2 ** min(max(offline - OFFLINE_TRIES, 0), 6))
            elif paused or (deferred and error.code == "collection_batch"):
                delay = 1
            next_run = getattr(error, "next_run_at", None) or (
                datetime.now(UTC) + timedelta(seconds=delay)
            ).isoformat(timespec="microseconds")
            result = task.get("partial_result", dict(task.get("result", {})))
            result["failure_attempts"] = failures
            result["offline_tries"] = offline
            if task.get("budget"):
                result["diagnostics"] = [task["budget"].diagnostics()]
            LOG.warning("Background task %s paused or failed (%s).", task["id"], error_code)
            finish(result, state, next_run, message=message, error_code=error_code)
