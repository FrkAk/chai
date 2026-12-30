"""The owner's permission and the next small batch of employer searches."""

import asyncio
import json
import logging
import sqlite3
from collections import Counter

from ..access import check_owner
from ..ai_runs import choice, held
from ..common import encode, new_id, now
from ..errors import DomainError, conflict
from ..jobs.groups import outdated_sql
from ..jobs.job_signals import UNLISTED_SQL
from ..jobs.judging import DAY, after, login_version, matches_login, settings
from ..jobs.search_proposal import digest, generation
from ..store import events
from ..store.operations import SET_SETTING, withdrawal
from . import profiles

# These help with any company. Another failure belongs to the companies in the search.
PROGRAM_CODES = (
    "signed_out",
    "pending_login",
    "unsupported_login",
    "keyring_unavailable",
    "login_check_failed",
    "not_installed",
    "update_required",
    "model_unavailable",
)


def _setting(conn, key):
    """Data and version in this snapshot, including a missing row."""
    row = conn.execute("SELECT data,version FROM settings WHERE key=?", (key,)).fetchone()
    if not row:
        return {}, 0
    data = json.loads(row[0])
    # Require the exact login both at preview and at release.
    if key == "lookups" and data.get("grant"):
        data["grant"]["exact_login"] = True
    return data, row[1]


def _versions(conn, key):
    """Track both these lines and deletion across every board and city for the name."""
    return dict(
        conn.execute(
            "SELECT key,version FROM settings WHERE key IN (?,?)", (key, key.rsplit(":", 1)[0])
        )
    )


def _recent(conn):
    """Preserve each release, anchoring future charges on the first clock correction."""
    usage, _ = _setting(conn, "ai_usage")
    stamp = now()
    cutoff = after(stamp, -DAY)
    entries = usage.get("companies", [])
    recent = [(min(at, stamp), key) for at, key in entries if at > cutoff]
    if any(at > stamp for at, _ in entries):
        conn.execute(SET_SETTING, ("ai_usage", encode(usage | {"companies": recent}), stamp))
    return recent


def _batch(conn, job_id, recent):
    """One explicit request, or up to three distinct employers of current fits."""
    if job_id:
        match = profiles.company(conn, job_id)
        return {match[0]: (job_id, match[1])} if match else {}
    if len(recent) >= 10:
        return {}
    rows = conn.execute(
        "SELECT j.id FROM jobs j JOIN job_verdicts v ON v.job_id=j.id "
        # Do not start a search without an explicit agency assessment.
        "WHERE j.triage!='dismissed' AND v.verdict='fits' AND v.basis->>'$.ad.agency.value' IS NOT NULL "
        f"AND NOT {outdated_sql(conn)} AND {UNLISTED_SQL.format(alias='j')} IS NULL "
        "ORDER BY j.created_at DESC,j.id"
    )
    candidates = {}
    for (job,) in rows:
        if match := profiles.company(conn, job, automatic=True):
            key, clues = match
            candidates.setdefault(key, (job, clues))
    # Even the last eligible ad can make the first company's public clues ambiguous.
    counts = Counter(encode(clues) for _, clues in candidates.values())
    batch = {}
    stamp = now()
    cutoff = after(stamp, -90 * DAY)
    for key, (job, clues) in candidates.items():
        if counts[encode(clues)] > 1:
            continue
        if settings.retry_after([at for at, company in recent if company == key]) > stamp:
            continue
        saved, _ = _setting(conn, key)
        if saved and saved.get("attempted_at", saved["checked_at"]) > cutoff:
            continue
        batch[key] = job, clues
        if len(batch) == min(3, 10 - len(recent)):
            break
    return batch


def _permission(ws, conn, data, provider=None):
    """Match the current notice, including explicit absence, to the owner's grant."""
    grant = data.get("grant", {})
    allowed = grant.get("provider")
    provider = provider or allowed
    notices = {}
    changed = None
    if not ws.demo:
        for name in dict.fromkeys((provider, allowed)):
            if name and ws.ai.notice_error(name):
                try:
                    notices[name] = ws.ai.web_notice(name)
                except OSError:
                    # Keep Stop available even when the owner cannot renew permission.
                    changed = "notice_unavailable"
    if allowed and not changed:
        if "account" not in grant:
            changed = "account_changed"
        elif data.get("form") != digest(profiles.QUESTION):
            changed = "question_changed"
        elif choice(conn, "web_search", allowed) != (grant.get("model"), grant.get("effort")):
            changed = "choice_changed"
        elif ws.ai.notice_error(allowed) and (
            "notice" not in grant or grant["notice"] != notices.get(allowed)
        ):
            changed = "global_instructions"
        elif data.get("code") in ("account_changed", "global_instructions"):
            changed = data["code"]
    return provider, notices.get(provider), changed


def _running(ws, conn, key, wanted):
    """Whether this company, another or a chat has the one web search at a time."""
    # Forgetting a company in the search changes its version.
    companies = {k for k, versions in ws.searching.items() if _versions(conn, k) == versions}
    if companies:
        return "company" if not key or key in companies else "another"
    if wanted:
        match = profiles.company(conn, wanted[0])
        return "waiting" if not key or (match and key == match[0]) else "another_waiting"
    return "busy" if ws.helper and "web_search" in ws.helper.running else None


def _preview(ws, conn, provider, job_id, programs=None):
    """Tie a press to the exact question, choice, workspace and record versions."""
    data, version = _setting(conn, "lookups")
    provider, notice, changed = _permission(ws, conn, data, provider)
    grant = data.get("grant", {})
    allowed = None if changed else grant.get("provider")
    account = None
    code = data.get("code")
    if programs and allowed and not job_id:
        login = programs.get(allowed, {})
        if login.get("state") == "signed_in":
            if matches_login(
                login, grant["account"], grant["permission"], exact=grant["exact_login"]
            ):
                account = login.get("account") or None
            else:
                # An unanswered check alone does not prove a switch.
                code = "account_changed" if login.get("login_version") else "login_check_failed"
    model, effort = choice(conn, "web_search", provider)
    recent = _recent(conn)
    batch = _batch(conn, job_id, recent)
    sent = profiles.QUESTION.format(data=encode([clues for _, clues in batch.values()]))
    # Withdrawal addresses the permission or company, even if the queue moves.
    workspace = generation(conn)
    versions = {key: _versions(conn, key) for key in batch}
    company = next(iter(batch), None) if job_id else None
    if company and code not in PROGRAM_CODES and company not in data.get("searched", ()):
        code = None
    if company:
        target = digest(workspace, job_id, versions)
    else:
        target = digest(workspace, grant.get("permission"))
    stamp = digest(
        sent,
        job_id,
        version,
        workspace,
        provider,
        notice,
        changed,
        model,
        effort,
        versions,
    )
    return {
        "sent": sent,
        "digest": f"{target}.{stamp}",
        "provider": provider,
        "model": model,
        "effort": effort,
        "notice": notice,
        "allowed": allowed,
        "allowed_account": account,
        "remaining": max(0, 10 - len(recent)),
        "available": not held(ws, conn),
        "companies": len(batch),
        "code": "demo" if ws.demo else changed or code,
        "running": _running(ws, conn, company, allowed and data.get("wanted")),
    }, batch


def preview(ws, request, provider, job_id):
    """Only name an account that matches this permission, without another probe."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "read company search settings")
        return _preview(ws, conn, provider, job_id, ws.ai.programs)[0]


def change(ws, request, body):
    """Allow one program and account, withdraw, request one company or forget it."""
    with withdrawal(ws.db), ws.db.transaction() as conn:
        check_owner(ws, conn, request, "change company searches")
        previous, _ = _setting(conn, "lookups")
        data = previous.copy()
        shown, batch = _preview(ws, conn, body.provider, body.job_id)
        if (
            body.job_id
            and body.expected_version is not None
            and (not batch or body.expected_version != _setting(conn, next(iter(batch)))[1])
        ):
            conflict("Read the company search again.")
        if body.action in ("stop", "delete"):
            if body.digest.partition(".")[0] != shown["digest"].partition(".")[0]:
                conflict("Read the company search again.")
        elif body.digest != shown["digest"] or (
            body.action == "allow" and body.notice != shown["notice"]
        ):
            conflict("Read the company search again.")
        if body.action == "stop":
            data = {}
        elif body.action == "delete" and batch:
            key = next(iter(batch))
            profiles.forget(conn, key)
            if (wanted := data.get("wanted")) and wanted[-1] == key.rsplit(":", 1)[0]:
                del data["wanted"]
        elif not shown["available"]:
            raise DomainError(409, "unavailable", "Resume chai on this computer first.")
        elif shown["code"] == "notice_unavailable":
            message = ws.ai.notice_error(shown["provider"]) or ws.ai.notice_error(
                data["grant"]["provider"]
            )
            raise DomainError(409, "unavailable", message)
        elif body.action == "allow" and body.provider and not body.job_id:
            permission = new_id()
            account = login_version(permission, ws.ai.check_login(body))
            data = {
                "grant": {k: shown[k] for k in ("provider", "model", "effort", "notice")}
                | {"account": account, "permission": permission, "exact_login": True},
                "form": digest(profiles.QUESTION),
            }
        elif (
            body.action == "check"
            and batch
            and shown["allowed"]
            and not shown["running"]
            and shown["provider"] == shown["allowed"]
        ):
            data["wanted"] = [body.job_id, digest(batch), next(iter(batch)).rsplit(":", 1)[0]]
            data.pop("code", None)
            data.pop("report", None)
        else:
            conflict("Check the company, harness and account before asking again.")
        if data != previous:
            conn.execute(SET_SETTING, ("lookups", encode(data), now()))
        events.record(conn, "company_" + body.action, ("settings", "lookups"))


def _next(ws):
    """Pass only the public fields to the child. Keep the local job ids here."""
    with ws.db.transaction() as conn:
        data, version = _setting(conn, "lookups")
        if not (grant := data.get("grant")) or held(ws, conn):
            return None
        if report := data.get("report"):
            stamp = now()
            corrected = report["at"] > stamp
            if corrected:
                report["at"] = stamp
                report.pop("until", None)
            if settings.learn_report_reset(ws, conn, grant["provider"], report, stamp) or corrected:
                conn.execute(SET_SETTING, ("lookups", encode(data), stamp))
                version += 1
            if settings.reported_wait(report, stamp)[0]:
                return None
        job_id, expected = data.get("wanted", (None, None))[:2]
        if not job_id and settings.plan_held(ws, conn, grant["provider"]):
            return None
        if job_id and not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
            return version, grant, {}, "", expected, _setting(conn, "automation")[1], {}
        shown, batch = _preview(ws, conn, None, job_id)
        if not shown["allowed"] or (not batch and not job_id):
            return None
        versions = {key: _versions(conn, key) for key in batch}
        return (
            version,
            grant,
            batch,
            shown["sent"],
            expected,
            _setting(conn, "automation")[1],
            versions,
        )


def _check(ws, work, ready, *, retry=False, charge=True):
    """Charge when the child is released and stop on any intervening withdrawal."""
    version, grant, batch, _, expected, pause, versions = work
    with ws.db.transaction() if ready else ws.db.connect() as conn:
        data, current = _setting(conn, "lookups")
        if (
            version != current
            or grant != data.get("grant")
            or held(ws, conn)
            or pause != _setting(conn, "automation")[1]
        ):
            conflict()
        # Before release the whole question must still apply. Once sent, keep
        # running while any company can still use the answer.
        changed = [key for key in batch if _versions(conn, key) != versions[key]]
        if changed and (ready or len(changed) == len(batch)):
            conflict()
        if not ready:
            return
        job_id = next(iter(batch.values()))[0] if expected else None
        recent = _recent(conn)
        # Ignore the first attempt only for the per-company wait, never for the daily cap.
        eligible = [(at, key) for at, key in recent if key not in batch] if retry else recent
        automatic = retry or not expected
        if (
            _permission(ws, conn, data)[2]
            or (automatic and settings.plan_held(ws, conn, grant["provider"]))
            or (automatic and len(recent) + len(batch) > 10)
            or (expected and not retry and "wanted" not in data)
            or (expected and digest(batch) != expected)
            or _batch(conn, job_id, eligible) != batch
        ):
            conflict()
        if not charge:
            return
        if not automatic:
            conn.execute(
                "UPDATE settings SET data=json_remove(data,'$.wanted') WHERE key='lookups'"
            )
        else:
            usage, _ = _setting(conn, "ai_usage")
            usage["companies"] = recent + [(now(), key) for key in batch]
            conn.execute(SET_SETTING, ("ai_usage", encode(usage), now()))
        ws.searching = versions
        events.record(conn, "companies_asked", ("settings", "lookups"), {"count": len(batch)})


def _finish(ws, work, found, code):
    """Never revive a deletion, replace good lines with nothing or cross a restore."""
    version, grant, batch, _, _, pause, versions = work
    with ws.db.transaction() as conn:
        ws.searching = {}
        data, current = _setting(conn, "lookups")
        if version != current or grant != data.get("grant"):
            return
        if held(ws, conn) or pause != _setting(conn, "automation")[1]:
            found, code = {}, "interrupted"
        current_keys = {key for key in batch if _versions(conn, key) == versions[key]}
        if batch and not current_keys:
            return
        for key, (lines, dropped_lines) in found.items():
            if key not in current_keys:
                continue
            job, clues = batch[key]
            if not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job,)).fetchone():
                continue
            if profiles.company(conn, job) == (key, clues):
                profiles.save(conn, key, grant["provider"], lines, dropped_lines=dropped_lines)
        data.pop("wanted", None)
        data["code"], data["searched"] = code, [*batch]
        data.pop("report", None)
        # A waiting login is checked by the child on the next poll, before release.
        stamp = now()
        if code and code not in (
            "signed_out",
            "pending_login",
            "unsupported_login",
            "keyring_unavailable",
            "account_changed",
            "global_instructions",
        ):
            report = {"state": code, "at": stamp}
            settings.learn_report_reset(ws, conn, grant["provider"], report, stamp)
            data["report"] = report
        conn.execute(SET_SETTING, ("lookups", encode(data), stamp))


async def run(ws, search):
    """Run one batch. Keep diagnostics and outside text out of the stored error."""
    if not (work := await asyncio.to_thread(_next, ws)):
        return
    _, grant, batch, sent, _, _, _ = work
    if not batch:
        return await asyncio.to_thread(_finish, ws, work, {}, "conflict")

    async def ask(retry=False):
        """Use the same question and recheck permission after each sign-in."""
        return await search(
            ws.helper,
            grant,
            sent,
            profiles.Answer.model_json_schema(),
            lambda ready: asyncio.to_thread(_check, ws, work, ready, retry=retry),
            companies=len(batch),
        )

    found = {}
    code = None
    try:
        reply = await ask()
        if reply.get("code") == "restricted_page":
            code = "restricted_page"
            await asyncio.to_thread(_check, ws, work, True, retry=True, charge=False)
            reply = await ask(retry=True)
        code = reply.get("code")
        if code == "schema_rejected":
            code = "unusable_answer"
        if not code:
            found = profiles.checked(reply, {key: clues for key, (_, clues) in batch.items()})
            if len(found) != len(batch):
                code = "unusable_answer"
    except DomainError as error:
        if error.code == "web_busy" and not code:
            return  # A chat is searching. The companies stay due.
        code = code or error.code
    except TimeoutError:
        code = "timeout"
    except OSError, ValueError, TypeError, KeyError, RecursionError:
        code = "unusable_answer"
    await asyncio.to_thread(_finish, ws, work, found, code)


async def watch(ws, search):
    """Wake on a press and check for new fits once a minute while the server is up."""
    while True:
        ws.lookup_wake.clear()
        if ws.helper:
            try:
                await run(ws, search)
            except sqlite3.Error, DomainError:
                logging.getLogger(__name__).warning("Could not check which companies are due.")
        try:
            await asyncio.wait_for(ws.lookup_wake.wait(), 60)
        except TimeoutError:
            pass
