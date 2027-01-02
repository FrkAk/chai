"""Automatic judgments, each authorized and counted before releasing its input."""

import json
from contextlib import nullcontext

from pydantic import Field

from ...access import GENERATION, HELPER
from ...actors import current_actor
from ...ai_runs import Usage, choice, count
from ...career import background
from ...career.outgoing import ad_text, private_words
from ...common import encode, new_id, now, posting_complete_sql
from ...errors import DomainError
from ...models import Harness, Identifier, Input
from ...store import events
from ...store.operations import SET_SETTING, withdrawal
from ..evidence import POSTING_CHARS
from . import Refusal, ReportState, account_digest, settings
from .head import open_to, pay_field, released_ad
from .person import person, still_so, went


class MatchingNext(Input):
    ready: str | None = Field(
        default=None,
        pattern="^[0-9a-f]{32}$",
        description="The permission whose login the runner just checked.",
    )


class RefusedCheck(Input):
    """What was refused and which version of the inputs it read. No text of the answer."""

    code: Refusal
    content_version: int = Field(ge=1)
    person_version: str = Field(max_length=64)


class MatchingReport(Input):
    handout: Identifier | None = None
    refusal: RefusedCheck | None = None
    harness: Harness
    state: ReportState
    permission: Identifier | None = None
    job_id: Identifier | None = None
    model: str | None = Field(
        default=None, max_length=60, description="The model the run for job_id asked for."
    )
    usage: Usage | None = Field(default=None, description="The tokens the run for job_id used.")


def _runner(conn, stamp):
    """Recheck the matching token after obtaining the write lock."""
    actor = current_actor()
    if actor.scope != "matching":
        raise DomainError(403, "forbidden", "Only a matching token can run automatic judging.")
    row = conn.execute(
        f"SELECT generation={GENERATION},expires_at>? FROM api_tokens "
        "WHERE id=? AND kind='agent' AND scope='matching'",
        (stamp, actor.id),
    ).fetchone()
    if not row:
        raise DomainError(401, "unauthorized", "Provide a current matching token.")
    if not row[0]:
        raise DomainError(401, "token_ended", "This matching token ended.")
    if not row[1]:
        raise DomainError(401, "token_expired", "This matching token expired.")
    history = settings.runtime(conn, stamp)
    if history is None:
        raise DomainError(
            409,
            "matching_runtime",
            "The judging history is unreadable. The owner can grant permission again "
            "to reset the history and pause judging for 24 hours.",
        )
    seen = history["seen_at"]
    refresh = not seen or settings.after(seen, 5) <= stamp or history["seen_by"] != actor.id
    if refresh:
        history["seen_at"], history["seen_by"] = stamp, actor.id
    return history, refresh


def next_job(workspace, ready=None):
    """Release one posting and the owner's lines, background and corrections once ready."""
    helper = workspace.helper if current_actor().id == HELPER else None
    if helper:
        helper.asked()
    with workspace.db.transaction() as conn:
        stamp = now()
        history, refresh = _runner(conn, stamp)
        refresh |= settings.learn_reset(workspace, conn, history, stamp)
        view, pick, grant = settings.status(workspace, conn, history, stamp, ready=ready)
        harness = view["harness"]
        permission = grant.get("id")
        # The helper first ends a child that can still read for what the owner has ended.
        ends = helper and helper.cancelled < history["cancelled"]
        if pick and (ready != permission or ends):
            view["state"], pick = "check_cli", None
        if pick:
            view["used_today"] += 1
            job_id = pick["id"]
            history["started"].append([stamp, job_id])
            asked = job_id in history["asked"] and not history["asked"][job_id]["handed"]
            if asked:
                history["asked"][job_id]["handed"] = stamp
            history["handed"] += not asked  # what the owner asks for takes no turn
            history["pending"][job_id] = [current_actor().id, harness]
            history["handouts"][job_id] = new_id()
            history["turns"].pop(job_id, None)  # of an earlier try
            if "turn" in pick:
                history["turns"][job_id] = pick["turn"]
            history["seen_at"] = stamp  # it may ask for nothing more until a check has ended
        if pick or refresh:
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
        model, effort = choice(conn, "check_job", harness)
        answer = {
            "wait": None if pick else view["state"],
            "resume_at": view["resume_at"],
            "harness": harness,
            "model": model,
            "effort": effort,
            "remaining_today": settings.daily_places(history, 0, view["daily_limit"], stamp)[0],
        }
        told = person(conn) if pick or ready else None
        answer["person_version"] = told and told["person_version"]
        if not pick:
            checks = view["state"] == "check_cli"
            return answer | {
                "permission": permission,
                "account_digest": account_digest(permission, settings.login_of(grant))
                if checks
                else None,
            }

        answer["handout"] = history["handouts"][job_id]
        job = conn.execute(
            "SELECT id,content_version,title,company,location,posting,metadata,metadata_origin,"
            f"{posting_complete_sql()} AS complete FROM jobs j WHERE id=?",
            (pick["id"],),
        ).fetchone()
        job = dict(job) | {"metadata": json.loads(job["metadata"])}
        private = private_words(conn)
        answer["job"] = job | {
            "open_to": ad_text(open_to(job), private),
            "pay_field": ad_text(
                pay_field(job.pop("metadata"), job.pop("metadata_origin")), private
            ),
            **released_ad(job, private),
            "complete": bool(job["complete"]) and len(job["posting"]) <= POSTING_CHARS,
            "recheck": pick["judged_at"] is not None,
        }
        return answer | told | {"background": background.view(conn)["text"]}


def report(workspace, value: MatchingReport):
    """Record a code for the chosen CLI, refunding only runs in which no model read a job."""
    with (
        withdrawal(workspace.db) if value.state == "account_changed" else nullcontext(),
        workspace.db.transaction() as conn,
    ):
        stamp = now()
        history, _ = _runner(conn, stamp)
        # Two presses can send identical inputs through the same runner. Only the
        # report for this particular handout can end it or spend its usage.
        if value.handout or value.refusal:
            if not value.handout or history["handouts"].get(value.job_id) != value.handout:
                return {"state": value.state}
            del history["handouts"][value.job_id]
        # The run used its tokens, whatever the owner has changed since.
        if value.state != "account_changed" and any(
            job_id == value.job_id for _, job_id in history["started"]
        ):
            count(conn, "check_job", value.harness, value.usage)
        data, version, _ = settings.gate(workspace, conn)
        changed = value.state == "account_changed"
        if value.harness != data["harness"] or value.permission != data["allowed"].get("id"):
            if value.handout:
                conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
            return {"state": value.state}
        previous = history["reports"].get(value.harness)
        state, _ = settings.reported_wait(previous, stamp)
        started = history["started"]
        last = next((entry for entry in reversed(started) if entry[1] == value.job_id), None)
        run, wish = history["pending"].get(value.job_id), history["asked"].get(value.job_id)
        mine = [current_actor().id, value.harness]
        if not last or not wish or wish["handed"] != last[0] or run not in (None, mine):
            wish = None  # not about the check that the owner asked for
        else:
            wish["failed"] = True  # one with a newer opinion is not a failure (wishes.py)
        # A repeated refund must not erase a previous attempt at the same job.
        if run == mine:
            del history["pending"][value.job_id]
            if refusal := value.refusal:
                # A refused answer cost a run even when the program also hit its limit.
                version_read = still_so(conn)
                if (
                    went(refusal.person_version) == version_read
                    and conn.execute(
                        "SELECT 1 FROM jobs WHERE id=? AND triage='new' AND content_version=?",
                        (value.job_id, refusal.content_version),
                    ).fetchone()
                ):
                    events.record(
                        conn,
                        "job_check_refused",
                        job_id=value.job_id,
                        payload={
                            "refusal": refusal.code,
                            "content_version": refusal.content_version,
                            "background": version_read,
                        },
                    )
            elif (
                value.state
                in (
                    "pending_login",
                    "pending_quota",
                    "model_unavailable",
                    "cli_missing",
                    "unsent",
                    "account_changed",
                )
                and not (wish and wish["refused"])
                and history["overtaken"].get(value.job_id) != last[0]
                and not conn.execute(
                    "SELECT 1 FROM job_verdicts WHERE job_id=? AND judged_at>?",
                    (value.job_id, last[0]),
                ).fetchone()
            ):
                started.remove(last)
                if wish:
                    wish["handed"], wish["failed"] = None, False
                # The run was the owner's, unless they asked while it was on already.
                history["handed"] -= not (wish and wish["at"] <= last[0])
            elif wish:
                # The retry gave no reason. An earlier refusal still stops automatic retries.
                events.record(conn, "job_check_failed", job_id=value.job_id)
        # Another agent can have found the same change first.
        known = changed and history["changed_permission"] == value.permission
        if known or value.state == "unsent":  # says nothing more of the CLI
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
            return {"state": value.state}
        if changed:
            # A yes from before the mismatch must not approve a different sign-in.
            conn.execute(
                "UPDATE settings SET version=version+1,updated_at=? WHERE key='matching'", (stamp,)
            )
            events.record(
                conn,
                "matching_updated",
                ("settings", "matching"),
                {
                    "fields": ["changed_permission"],
                    "provider": value.harness,
                    "version": version + 1,
                },
            )
            history["changed_permission"] = value.permission
            conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
            # The runner can notice the switch before the next plan refresh.
            key = f"$.{value.harness}"
            conn.execute(
                "UPDATE settings SET data=json_set(json_remove(data,?),?,'unknown'),"
                "version=version+1,updated_at=? WHERE key='ai_plan' "
                "AND json_type(data,?) IS NOT NULL",
                (key + ".last", key + ".state", stamp, key + ".last"),
            )
            return {"state": value.state}
        # Only the owner can resume after a warning, whichever runner reports first.
        if "codex_warning" in (state, value.state):
            replace = state != "codex_warning"
        elif state == "pending_login":
            replace = value.state in ("pending_login", "ready")
        elif state == "pending_quota" or (
            state == "model_unavailable"
            and previous["model"] == choice(conn, "check_job", value.harness)[0]
        ):
            replace = value.state in ("pending_login", "pending_quota")
        else:
            replace = not state or value.state != "ready"
        if replace:
            repeated = previous and previous["state"] == value.state
            history["reports"][value.harness] = {
                "state": value.state,
                "since": previous["since"] if repeated else stamp,
                "at": stamp,
                "model": value.model,
            }
            settings.learn_reset(workspace, conn, history, stamp)
        conn.execute(SET_SETTING, ("matching_runtime", encode(history), stamp))
        return {"state": value.state}
