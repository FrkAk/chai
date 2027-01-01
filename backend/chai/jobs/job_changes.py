"""Job changes: ingest, corrections, triage and permanent deletion."""

import hashlib
import json

from ..actors import current_actor
from ..common import (
    check_version,
    encode,
    new_id,
    now,
    posting_complete,
    same_words,
    visible_text,
)
from ..errors import DomainError
from ..models import JobInput, JobPatch
from ..store import events
from ..store.db import collect_unused
from ..store.idempotency import fingerprint, remember, replay
from ..store.retention import REFRESH_EVENT, REFRESH_FIELDS, observation_payload
from .ad_age import posted_at
from .collectors.company import places
from .collectors.google_careers import RESULTS
from .discovery.managed import is_managed, require_manual
from .discovery.tasks import live_lease
from .evidence.provider import discard_guesses
from .job_signals import (
    SIGNAL_FIELDS,
    dismissed_by_category,
    refresh_place_matches,
    store_text_signals,
)
from .source_keys import job_identities, normalize_url, posting_identity, stand_in_company
from .verdicts import keep_hidden

# What a connected program may state about an ad. Every other field of a job's metadata is
# chai's own record of where it found the ad and how it read it.
AD_FACTS = {
    "application_deadline",
    "closes_at",
    "date_posted",
    "deadline",
    "is_remote",
    "job_type",
    "job_types",
    "published_at",
    "salary",
    "valid_through",
    "workplace_type",
}
# With a text, a program may also state that it is only a part, never that it is whole.
PART = {"description_complete": False}
# What a failed read leaves in ``extraction``.
_UNREAD = ("needs_text", "deferred")


def _is_part(posting, metadata):
    """Whether a program sends this text as a part of the ad."""
    return bool(posting.strip()) and metadata.get("description_complete") is False


def _is_whole(job):
    """Whether the stored text counts as the whole ad."""
    return posting_complete(job["posting"], job["metadata"], job["overrides"])


def _is_fuller(job, part):
    """Whether the stored text is whole, or no shorter than this part."""
    return _is_whole(job) or len(job["posting"]) >= len(part)


def _with_facts(stored, given):
    """chai's own fields of ``stored`` with the facts of ``given``, a program's metadata."""
    own = {key: value for key, value in json.loads(stored).items() if key not in AD_FACTS}
    return own | {key: value for key, value in given.items() if key in AD_FACTS}


def _changed_value(key, stored, incoming):
    """Return a changed job field ready for SQLite, or None if unchanged."""
    if key == "metadata":
        # Python equates True with 1 and False with 0. Compare JSON types while
        # ignoring key order and whitespace.
        incoming = encode(incoming)
        if incoming == stored:
            return None
        stored = encode(json.loads(stored))
    return incoming if incoming != stored else None


def _only_unread_changed(row, changes, *, collected=False):
    """Whether the ad changed only in ways that keep its check valid."""
    if not changes.keys() <= {"metadata", "posting"}:
        return False
    before, after = (
        json.loads(row["metadata"]),
        json.loads(changes.get("metadata", row["metadata"])),
    )
    if "posting" in changes and not same_words(row["posting"], changes["posting"]):
        return False
    for fields in (before, after):
        fields.pop("application_deadline", None)
        if collected:
            discard_guesses(fields)
    if (
        collected
        and after.get("source") == "linkedin"
        and after.get("collector") == "sites"
        and before.get("salary") is None
    ):
        # The first verified pay fills a gap in the reader's data.
        after["salary"] = None
    return encode(before) == encode(after)


def _ingest_target(conn, url, aliases, job_key):
    """Resolve the posting's owner and the aliases it can retain under the write lock."""
    keys = [*aliases, job_key] if job_key else aliases
    placeholders = ",".join("?" for _ in keys) or "NULL"
    found = conn.execute(
        f"SELECT identity,job_id FROM job_identities WHERE identity IN ({placeholders})",
        keys,
    ).fetchall()
    if url and (google_key := posting_identity(url)).startswith("google_careers:google:"):
        # Older archives contain the URL alias alone. Check the indexed ranges,
        # then verify each number so a prefix such as 12 does not match 123.
        number = google_key.rsplit(":", 1)[-1]
        for port in ("", ":443"):
            prefix = f"url:https://www.google.com{port}{RESULTS}{number}"
            legacy = conn.execute(
                "SELECT identity,job_id FROM job_identities WHERE identity>=? AND identity<?",
                (prefix, prefix + "\uffff"),
            )
            found.extend(
                (google_key, job)
                for alias, job in legacy
                if posting_identity(alias.removeprefix("url:")) == google_key
            )
    url_key = "url:" + url if url else None
    strong = set(aliases) - {url_key}
    posted = {job for key, job in found if key in strong}
    keyed = {job for key, job in found if key == job_key}
    urls = {job for key, job in found if key == url_key}

    # A post archived separately stays there until the owner merges it.
    exact = posted or keyed
    matches = exact or urls
    if exact and urls and exact.isdisjoint(urls):
        # A shared URL is harmless on replay, but moving to another job's URL is not.
        matches = exact | urls
    elif not exact and urls and strong:
        # A new key may corroborate another provider, never another post of its kind.
        kinds = {key.partition(":")[0] for key in strong}
        existing = conn.execute(
            "SELECT other.job_id,other.identity FROM job_identities url "
            "JOIN job_identities other ON other.job_id=url.job_id WHERE url.identity=?",
            (url_key,),
        )
        matches = urls - {job for job, key in existing if key.partition(":")[0] in kinds}
    if len(matches) > 1 or len(keyed) > 1:
        raise DomainError(
            409,
            "identity_conflict",
            "These exact identities belong to different jobs. Import this posting after the owner merges the verified duplicates in the dashboard.",
            {"job_ids": sorted(matches | keyed)},
        )
    if not matches:
        return None, keys
    (job_id,) = matches

    # A post can arrive without a job key. Changing an established key is a conflict.
    if job_key and posted and posted != keyed:
        scope = job_key.rpartition(":")[0]
        prior_keys = conn.execute("SELECT identity FROM job_identities WHERE job_id=?", (job_id,))
        if any(key.rpartition(":")[0] == scope for (key,) in prior_keys):
            raise DomainError(
                409,
                "identity_conflict",
                "The provider assigned this posting to a different job. Review the archived jobs.",
                {"job_ids": sorted(posted | keyed)},
            )
    prior = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return prior, aliases if keyed - matches else keys


def _posting_writer(postings, source_id, observation):
    """Choose the earliest still-listed post for this source, falling back to its first."""
    # The refresh assigns this source only if the observation has none.
    owned = (
        post
        for post in postings.values()
        if post["source_id"] == source_id or (post is observation and post["source_id"] is None)
    )
    return min(owned, key=lambda post: post["unlisted_at"] is not None, default=None)


def _posting_observation(job, postings, value, url, identity, collected):
    """Return the observation to refresh and whether to add one if none matched."""
    if job is None:
        return None, True
    url_key = "url:" + url
    observation = postings.get(identity)
    if identity == url_key:
        if observation and observation["source_id"] and not collected:
            return None, False
        return observation, collected

    if not observation:
        # A collector can adopt an unkeyed URL unless another source owns it.
        candidate = postings.get(url_key)
        if (
            collected
            and candidate
            and candidate["source_id"] in (None, value.source_id)
            and candidate["url"] == url
            and candidate["source_key"] in (None, "", url_key)
        ):
            return candidate, True
        return None, True

    if not collected and not value.source_key and observation["source_id"]:
        # A paste cannot report a sighting on behalf of the board.
        return None, False
    return observation, True


class JobChanges:
    """Adding, correcting, triaging and forgetting jobs."""

    def replayed_job(self, key, digest):
        """The job an earlier request with this idempotency key gave, or None."""
        if not key:
            return None
        with self.db.transaction() as c:
            job_id = replay(c, "jobs", key, digest)
        if job_id is None:
            return None
        return {**self.get_job(job_id), "created": False}

    def ingest_job(
        self, value, defer_signals=False, digest=None, job_key=None, metadata_origin="caller"
    ):
        """Store a posting as a new job or as a refresh of the job it identifies.

        A new job gets its text signals in the same transaction, then its duplicate
        (``SignalService.after_ingest``). A caller holding the
        database lock passes ``defer_signals`` and runs that step after releasing it.
        A request with an idempotency key gives the same job when retried; ``digest``
        is the fingerprint of the request as sent, before a URL was read.

        A collector's ``job_key`` names the provider's job behind a post (a Greenhouse
        internal job id): its posts become one job with an observation each. The job
        takes its fields from the source's earliest post still listed and names the
        places of its posts that fit 500 characters. A post whose own aliases already
        name a job stays with it; when another job holds the key, the two stay apart
        as duplicates to merge.

        ``metadata_origin`` is who wrote ``value.metadata``, stored with it whenever it
        is written: ``provider`` for a collected posting or a URL import that came with
        no posting, metadata, source or raw record, ``caller`` otherwise.
        """
        with self.db.transaction() as c:
            job_id, created = self.write_posting(
                c, value, digest=digest, job_key=job_key, metadata_origin=metadata_origin
            )
        if created and not defer_signals:
            self.signals.after_ingest(job_id)
        return {**self.get_job(job_id), "created": created}

    def write_posting(
        self,
        c,
        value,
        *,
        job_key,
        metadata_origin,
        digest=None,
        collector_lease=None,
        from_map=False,
        board_location=None,
        keep_place_flags=False,
        first_look=None,
        new_since=None,
    ):
        """Write a posting and its text signals in the caller's transaction.

        Return the job ID and whether it was created. Check a new job for
        duplicates only after committing and releasing the database lock.
        The board posting's own location belongs to its observation. ``first_look`` is
        None unless an employer's board has the posting.
        """
        value = value if isinstance(value, JobInput) else JobInput.model_validate(value)
        actor = current_actor()
        if collector_lease is None:
            require_manual(value.source_id)
        elif metadata_origin != "provider" or not live_lease(c, collector_lease, value.source_id):
            raise DomainError(409, "task_cancelled", "Collection was cancelled.")
        if value.idempotency_key:
            digest = digest or fingerprint(value)
            replayed = replay(c, "jobs", value.idempotency_key, digest)
            if replayed:
                return replayed, False
        part = actor.is_agent and _is_part(value.posting, value.metadata)
        if actor.is_agent:
            # Only a run of a source records that the source had the ad.
            facts = _with_facts("{}", value.metadata) | (PART if part else {})
            value = value.model_copy(update={"source_id": None, "metadata": facts})
        data = value.model_dump(exclude={"idempotency_key"})
        # A person can note a job by its title. A source has to bring more.
        titled = metadata_origin == "caller" and value.title.strip()
        if not (value.url or value.posting.strip() or titled):
            raise DomainError(422, "job_content", "Provide a job URL, posting text or a title.")
        url = normalize_url(value.url)
        aliases = job_identities(url, value.source_key)
        identity = aliases[0] if aliases else "manual:" + new_id()
        title = value.title.strip() or "Untitled opportunity"
        company = value.company.strip() or stand_in_company(url)
        data.update(title=title, company=company, url=url)
        prior, attached = _ingest_target(c, url, aliases, job_key)
        job_id = prior["id"] if prior else new_id()
        stamp = now()
        # Callers can name a source. URL imports alone can have provider metadata.
        # Only collection supplies both.
        collected = metadata_origin == "provider" and value.source_id is not None
        added_by = None if collected or actor.label == "system" else actor.label
        postings = {}
        if prior:
            rows = c.execute(
                "SELECT id,source_id,identity,url,first_seen_at,unlisted_at,"
                "json_extract(payload,'$.history') AS history,"
                "json_extract(payload,'$.source_key') AS source_key,"
                "json_extract(payload,'$.added_by') AS added_by "
                "FROM postings WHERE job_id=? ORDER BY first_seen_at,id",
                (job_id,),
            )
            postings = {row["identity"]: row for row in rows}
        observation, add_observation = _posting_observation(
            prior, postings, value, url, identity, collected
        )
        if observation and is_managed(observation["source_id"]) and collector_lease is None:
            # A leased replacement watch can renew the same board posting. A paste cannot.
            observation, add_observation = None, False
        if observation and actor.is_agent and observation["added_by"] != added_by:
            # A program renews only what it added itself.
            observation, add_observation = None, False
        writer = _posting_writer(postings, value.source_id, observation) if job_key else None
        writes = writer is None or (observation is not None and observation["id"] == writer["id"])
        if prior is None:
            c.execute(
                "INSERT INTO jobs(id,title,company,location,url,posting,metadata,created_at,updated_at,metadata_origin) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    title,
                    company,
                    value.location,
                    url,
                    value.posting,
                    encode(value.metadata),
                    stamp,
                    stamp,
                    metadata_origin,
                ),
            )
            events.record(
                c, "job_added", payload={"title": title, "company": company}, job_id=job_id
            )
            job = data | {"metadata_origin": metadata_origin, "content_version": 1}
            store_text_signals(c, job_id, job, stamp)
        else:
            overrides = json.loads(prior["overrides"])
            updates = {}
            keeps = _is_whole(prior)
            # Without a new text, what is known of the stored one stays.
            keeps = keeps or (prior["posting"].strip() and not value.posting.strip())
            preserve_body = (
                not overrides.get("posting")
                and keeps
                and not posting_complete(value.posting, value.metadata, {})
            ) or (part and _is_fuller(prior, value.posting))
            # A provider job with several postings names the place of each; any other
            # job takes the location it is given, so a moved post does not keep its old city.
            gathers = c.execute(
                "SELECT EXISTS(SELECT 1 FROM job_identities WHERE job_id=?1 "
                "AND identity GLOB '*:job:*' AND identity NOT GLOB 'url:*') "
                "AND EXISTS(SELECT 1 FROM postings WHERE job_id=?1 AND id IS NOT ?2)",
                (job_id, observation and observation["id"]),
            ).fetchone()[0]
            # A single employer link has the posting identity but no board metadata.
            employer_copy = (
                collected
                and value.metadata.get("source") == "arbeitsagentur"
                and prior["metadata_origin"] == "provider"
                and (
                    (metadata := json.loads(prior["metadata"])).get("ats")
                    or (
                        keeps
                        and metadata.get("source") != "arbeitsagentur"
                        and prior["url"]
                        and not posting_identity(prior["url"]).startswith("url:")
                    )
                )
            )
            for key in ("title", "company", "location", "url", "posting", "metadata"):
                if employer_copy or (not writes and key != "location"):
                    continue
                incoming = data[key]
                if actor.is_agent and key == "url" and prior["url"]:
                    # Only a correction (update_job) changes the address, and says who did.
                    continue
                if actor.is_agent and key == "metadata" and incoming:
                    stated = incoming if AD_FACTS & incoming.keys() else json.loads(prior[key])
                    incoming = _with_facts(prior[key], stated) | (PART if part else {})
                if (
                    key == "metadata"
                    and incoming.get("extraction") in _UNREAD
                    and url != updates.get("url", prior["url"])
                ):
                    # The address that could not be read is no longer the job's.
                    continue
                if gathers and key == "location":
                    held = visible_text(prior["location"]).split(" · ")
                    incoming = places(*held, *incoming.split(" · "))
                    # Places past JobPatch's 500 characters would block every edit.
                    while len(incoming) > 500:
                        incoming = incoming.rpartition(" · ")[0]
                if preserve_body and key == "posting":
                    incoming = prior["posting"]
                elif preserve_body and key == "metadata":
                    # A failed detail refresh or a search preview cannot replace
                    # an archived full body. Keep the incoming raw observation.
                    incoming = dict(incoming)
                    previous_metadata = json.loads(prior["metadata"])
                    for field in ("description_complete", "description_status"):
                        incoming.pop(field, None)
                        if field in previous_metadata:
                            incoming[field] = previous_metadata[field]
                if (
                    key in overrides
                    or not incoming
                    or (key == "title" and not value.title)
                    or (key == "company" and not value.company)
                ):
                    continue
                if (changed := _changed_value(key, prior[key], incoming)) is not None:
                    updates[key] = changed
            unread_only = _only_unread_changed(prior, updates, collected=collected)
            if "metadata" in updates:
                updates["metadata_origin"] = metadata_origin
            if updates:
                c.execute(
                    "UPDATE jobs SET "
                    + ",".join(k + "=?" for k in updates)
                    + ",version=version+1,content_version=content_version+?,updated_at=? WHERE id=?",
                    (*updates.values(), int(not unread_only), stamp, job_id),
                )
                # A re-sighting is recorded on the observation (last_seen_at) only.
                visible = [key for key in updates if key in REFRESH_FIELDS]
                if visible and not unread_only:
                    events.record(c, REFRESH_EVENT, payload={"fields": visible}, job_id=job_id)
                if SIGNAL_FIELDS.intersection(updates):
                    self._refresh_text_signals(c, job_id)
        c.executemany(
            "INSERT OR IGNORE INTO job_identities(identity,job_id) VALUES(?,?)",
            [(key, job_id) for key in attached],
        )
        content_hash = hashlib.sha256(encode(data).encode()).hexdigest()
        if observation and not collected:
            added_by = observation["added_by"]
        payload = observation_payload(data, board_location=board_location, added_by=added_by)
        # A paste may change the job without replacing its managed observation.
        if from_map and collector_lease:
            payload["map_board"] = c.execute(
                "SELECT CASE WHEN company=? AND title=? AND url=? THEN content_version END "
                "FROM jobs WHERE id=?",
                (company, title, url, job_id),
            ).fetchone()[0]
        if keep_place_flags:
            # Merged jobs share a description, but each posting has its own remote scope.
            payload["place_flags"] = {
                key: value.metadata[key]
                for key in ("workplace_type", "is_remote", "eligible_countries")
                if key in value.metadata
            }
        history = json.loads(observation["history"] or "{}") if observation else {}
        if first_look is not None and not observation:
            history["first_look"] = first_look
        # A link already known elsewhere may predate the board's last check.
        found = min((row["first_seen_at"] for row in postings.values()), default=stamp)
        if new_since and history.get("new_since", "") < new_since < found:
            history["new_since"] = new_since
        if observation and collected and observation["unlisted_at"]:
            history.setdefault("returns", []).append([observation["unlisted_at"], stamp])
        if metadata_origin == "provider":
            dates = history.get("dates", [])
            stated = posted_at(value.metadata)
            if stated and not any(day[:10] == stated[:10] for day in dates):
                previous = dates[-1] if dates else observation and observation["first_seen_at"]
                # Glassdoor gives an age in days. The day worked out from it can move by itself.
                counted = value.metadata.get("source") == "glassdoor"
                if not counted and previous and previous[:10] < stated[:10] <= stamp[:10]:
                    history["renewed_at"] = stated
                dates.append(stated)
            if dates:
                history["dates"] = sorted(dates)
        if history:
            payload["history"] = history
        kept = encode(payload)
        if observation:
            # Seen again: a posting the source had stopped listing is listed again.
            c.execute(
                "UPDATE postings SET identity=?,source_id=coalesce(source_id,?),url=?,payload=?,content_hash=?,last_seen_at=?,unlisted_at=NULL WHERE id=?",
                (identity, value.source_id, url, kept, content_hash, stamp, observation["id"]),
            )
        elif add_observation:
            c.execute(
                "INSERT INTO postings(id,job_id,source_id,identity,url,payload,content_hash,first_seen_at,last_seen_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    job_id,
                    value.source_id,
                    identity,
                    url,
                    kept,
                    content_hash,
                    stamp,
                    stamp,
                ),
            )
        remember(c, "jobs", value.idempotency_key, digest, job_id)
        return job_id, prior is None

    @staticmethod
    def _refresh_text_signals(conn, job_id):
        """Recompute the job's signals and evidence while keeping its duplicate."""
        row = conn.execute(
            "SELECT location,metadata,metadata_origin,content_version FROM jobs WHERE id=?",
            (job_id,),
        ).fetchone()
        store_text_signals(conn, job_id, row)

    def update_job(self, job_id, value):
        """Record the caller's corrections and protect changed fields from refreshes."""
        value = value if isinstance(value, JobPatch) else JobPatch.model_validate(value)
        changes = value.model_dump(exclude_unset=True, exclude={"expected_version"})
        changes = {k: v for k, v in changes.items() if v is not None}
        by_program = current_actor().is_agent
        given = changes.get("metadata", {})
        part = by_program and _is_part(changes.get("posting", ""), given)
        if by_program and given and not AD_FACTS & given.keys():
            del changes["metadata"]
        with self.db.transaction() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            check_version(row, value.expected_version)
            text = changes.get("posting", "")
            if part and text != row["posting"] and _is_fuller(row, text):
                raise DomainError(
                    422,
                    "partial_text",
                    "The job has a fuller text than this part. Send the whole text, or no posting.",
                )
            if by_program and "metadata" in changes:
                changes["metadata"] = _with_facts(row["metadata"], changes["metadata"])
            overrides = json.loads(row["overrides"])
            before = json.loads(row["metadata"])
            after = changes.get("metadata", before)
            if after.get("date_posted") not in (None, before.get("date_posted")) and after.get(
                "published_at"
            ) == before.get("published_at"):
                # The moment the site gave must not hide the corrected day.
                after.pop("published_at", None)
            if posted_at(after) != posted_at(before):
                overrides["date_posted"] = bool(posted_at(after))
            actual = {}
            for key, val in changes.items():
                val = normalize_url(val) if key == "url" else val
                changed = _changed_value(key, row[key], val)
                if key == "posting" and val.strip() and not part and not _is_whole(row):
                    changed = val  # sent as a correction, also the stored text is whole
                if changed is not None:
                    actual[key] = changed
                    if part and key == "posting":
                        continue  # a source or the person may still bring the whole text
                    # A program's address is not where a site had the ad (_site_url in reads.py).
                    overrides[key] = "program" if by_program and key == "url" else True
            if "url" in actual:
                aliases = job_identities(actual["url"])
                if (
                    aliases
                    and c.execute(
                        "SELECT 1 FROM job_identities WHERE job_id<>? AND identity IN ("
                        + ",".join("?" for _ in aliases)
                        + ") LIMIT 1",
                        (job_id, *aliases),
                    ).fetchone()
                ):
                    raise DomainError(
                        409,
                        "identity_conflict",
                        "This URL belongs to another archived job. Change the URL after the owner merges the verified duplicates in the dashboard.",
                    )
            if actual:
                # Sent as the whole ad, the same words can now support more than before.
                completes = "posting" in actual and not part and not _is_whole(row)
                material = completes or (
                    actual.keys() != {"url"} and not _only_unread_changed(row, actual)
                )
                c.execute(
                    "UPDATE jobs SET "
                    + ",".join(k + "=?" for k in actual)
                    + (",metadata_origin='caller'" if "metadata" in actual else "")
                    + ",overrides=?,version=version+1,content_version=content_version+?,updated_at=? WHERE id=?",
                    (*actual.values(), encode(overrides), int(material), now(), job_id),
                )
                if part and "posting" in actual:
                    c.execute(
                        "UPDATE jobs SET metadata=json_patch(metadata,?) WHERE id=?",
                        (encode(PART), job_id),
                    )
                if "url" in actual:
                    # chai has not tried to read the new address.
                    c.execute(
                        "UPDATE jobs SET metadata="
                        "json_remove(metadata,'$.extraction','$.extraction_error') WHERE id=? "
                        "AND json_extract(metadata,'$.extraction') IN (?,?)",
                        (job_id, *_UNREAD),
                    )
                    c.executemany(
                        "INSERT OR IGNORE INTO job_identities(identity,job_id) VALUES(?,?)",
                        [(key, job_id) for key in job_identities(actual["url"])],
                    )
                if SIGNAL_FIELDS.intersection(actual):
                    self._refresh_text_signals(c, job_id)
                if {"location", "metadata"}.intersection(actual):
                    refresh_place_matches(c, job_id=job_id)
                events.record(c, "job_edited", payload={"fields": list(actual)}, job_id=job_id)
        return self.job_summary(job_id)

    def set_triage(self, job_id, triage, expected_version, reason=None):
        """Set new/shortlisted/dismissed. A dismissal records who made it and, optionally, why.

        The owner restoring a job an agent dismissed also keeps it if its verdict is
        ``no_fit`` (``verdicts.py``). Shortlisting starts the job's application and undoing
        it removes that application while it is empty, in the same transaction
        (``street/shortlist.py``).
        """
        if triage not in {"new", "shortlisted", "dismissed"}:
            raise DomainError(422, "triage", "Unknown job disposition.")
        if reason and triage != "dismissed":
            raise DomainError(422, "triage_reason", "A reason goes with a dismissal only.")
        with self.db.transaction() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            check_version(row, expected_version)
            if row["triage"] != triage:
                if row["triage"] == "shortlisted":
                    self.leave_shortlist(c, job_id)
                self._triage(c, row, triage, current_actor(), reason=reason or "")
                if triage == "shortlisted":
                    self.start_from_shortlist(c, row)
            elif triage == "dismissed" and reason is not None and reason != row["dismissed_reason"]:
                c.execute(
                    "UPDATE jobs SET dismissed_reason=?,version=version+1,updated_at=? WHERE id=?",
                    (reason, now(), job_id),
                )
                events.record(
                    c, "job_edited", payload={"fields": ["dismissed_reason"]}, job_id=job_id
                )
        return self.job_summary(job_id)

    def _triage(self, conn, row, triage, actor, reason=""):
        """Move a job to another triage state, keeping the record of a dismissal."""
        stamp = now()
        if triage == "dismissed":
            conn.execute(
                "UPDATE jobs SET triage=?,dismissed_at=?,dismissed_by=?,"
                "dismissed_reason=?,version=version+1,updated_at=? WHERE id=?",
                (
                    triage,
                    stamp,
                    actor.label,
                    reason,
                    stamp,
                    row["id"],
                ),
            )
            conn.execute(
                "UPDATE tasks SET state='cancelled',updated_at=? WHERE job_id=? AND state IN ('queued','running')",
                (stamp, row["id"]),
            )
        else:
            conn.execute(
                "UPDATE jobs SET triage=?,dismissed_at=NULL,dismissed_by=NULL,dismissed_reason='',"
                "version=version+1,updated_at=? WHERE id=?",
                (triage, stamp, row["id"]),
            )
            if (
                triage == "new"
                and actor.label == "owner"
                and dismissed_by_category(row["dismissed_by"]) == "agent"
            ):
                # The owner overruled the agent: its verdict must not hide the job again.
                keep_hidden(conn, row["id"])
        payload = {"from": row["triage"], "to": triage}
        if triage == "dismissed" and reason:
            # Kept for the owner's corrections an agent reads (workspace_context feedback).
            payload["reason"] = reason
        events.record(conn, "triage_changed", payload=payload, job_id=row["id"], actor=actor)

    def forget_job(self, job_id, expected_version, collect=True):
        """Delete a job; bulk callers pass collect=False and collect blobs once."""
        with self.db.transaction() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            check_version(row, expected_version)
            c.execute(
                "DELETE FROM transfer_grants WHERE json_extract(payload,'$.job_id')=?", (job_id,)
            )
            c.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            if collect:
                collect_unused(c, forgot_jobs=True)
            # The job's own history is deleted with it; this record keeps only its id.
            events.record(c, "job_forgotten", subject=("job", job_id))
        return {"deleted": True, "id": job_id}
