"""One owner-authorized CV for an application."""

import asyncio
import fcntl
import json
import logging
import sqlite3
from contextlib import contextmanager

from .. import ai_runs
from ..access import GENERATION, SESSIONS, check_owner, grant_actor
from ..actors import current_actor, require_owner
from ..assistant import browser
from ..assistant.cv_run import require_local
from ..assistant.helper import owned_runs, reserving, run_child
from ..career.photo import photo_bytes
from ..career.records import _setting
from ..common import check_version, encode, new_id, now, same_words, visible_text
from ..errors import DomainError
from ..home import chai_home, run_folder
from ..jobs.judging import permission
from ..store import events
from ..store.db import collect_photos, stop_interrupted_cvs
from ..store.idempotency import fingerprint, remember, replay
from ..store.operations import SET_SETTING
from ..store.readiness import NEWER_CV_SQL, waiting_cvs
from . import inputs
from .documents.pdf import pdf_text
from .documents.revisions import NO_PAGE, WAITING_CV
from .page import other_lines, review
from .proposal import FreshProposal, WrittenLine, entry_order, stored
from .snapshot import Facts, Look, one_line


def preview(ws, application_id, query, request, wish="", in_short=None):
    """The text that would go, with what it needs from the owner or what blocks it."""
    with ws.db.lock, ws.db.connect() as conn:
        conn.execute("BEGIN")
        check_owner(ws, conn, request, "preview a CV")
        result, _ = inputs.preview(
            conn,
            application_id,
            query.language,
            query.ask,
            wish,
            in_short,
            query.look,
            query.with_photo,
        )
        if not result["blocked"]:
            try:
                require_local(request)
            except DomainError:
                result["blocked"] = "unavailable"
            if ai_runs.held(ws, conn):
                result["blocked"] = "unavailable"
            result["blocked"] = result["blocked"] or browser.blocked()
        return result


def _proposal(row):
    """Keep the saved PDF's order and give Profile lines in Other editable ids."""
    draft = stored(row["proposal"])
    implicit_other = draft.page.education and not draft.page.other
    if draft.entry_order is None or implicit_other:
        facts = Facts.model_validate(json.loads(row["snapshot"])["facts"])
        if draft.entry_order is None:
            draft.entry_order = entry_order(facts, draft.page if row["revision_id"] else None)
        if implicit_other:
            other_lines(facts, draft.page)
    return draft


def _view(owned, conn, row):
    """A running row counts if this service owned it when the row was read."""
    data = dict(row)
    record = json.loads(row["snapshot"])
    job, content_version = inputs.job_data(conn, row["application_id"])
    draft = _proposal(row) if row["proposal"] else None
    evidence = json.loads(row["evidence"])
    fresh = {"page": draft.page.model_dump()} if draft else {}
    if fresh and (row["state"] == "review" or row["code"] == "too_long"):
        fresh.update(
            review(
                Facts.model_validate(record["facts"]), fresh["page"], evidence, draft.entry_order
            )
        )
    if row["state"] == "running" and row["id"] not in owned:
        data.update(state="stopped", step=None, code="restarted")
    waiting = waiting_cvs(conn, [row["application_id"]]).get(row["application_id"])
    return {
        key: data[key]
        for key in (
            "id",
            "application_id",
            "state",
            "step",
            "provider",
            "started_at",
            "ended_at",
            "code",
            "reset",
        )
    } | {
        "uses_ai": bool(row["uses_ai"]),
        # A local reprint uses its request fingerprint. A reopened copy uses its PDF id.
        "reopened": row["state"] == "review"
        and not row["uses_ai"]
        and row["inputs_digest"] != record.get("request"),
        "changed": evidence.get("changed", False),
        "language": record["facts"]["language"],
        "document_id": row["revision_id"],
        "waiting": _view(owned, conn, waiting) if waiting and waiting["id"] != row["id"] else None,
        "ad_changed": {**record["job"], "text": ""} != {**job, "text": ""}
        or not same_words(record["job"]["text"], job["text"]),
        "job_content_version": content_version,
        "can_make_pdf": bool(
            draft
            and data["state"] in ("failed", "stopped")
            and data["code"] not in ("facts_changed", "no_heading", "too_long")
        ),
        "to_send": [one.model_dump() for one in draft.to_send] if draft else [],
        **fresh,
    }


def _latest(conn, application_id):
    """The newest attempt, including one that has no PDF yet."""
    return conn.execute(
        f"SELECT run.*, {NEWER_CV_SQL} AS settled FROM preparation_runs run "
        "WHERE application_id=? ORDER BY started_at DESC,rowid DESC LIMIT 1",
        (application_id,),
    ).fetchone()


def _unfinished(row):
    """A draft without a PDF can still be cut until another CV takes its place."""
    return row["state"] == "failed" and row["code"] == "too_long" and not row["settled"]


def latest(ws, application_id):
    """Read the newest press without extending its lifetime."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        row = _latest(conn, application_id)
        if row is None:
            inputs.job_data(conn, application_id)
            return None
        owned = owned_runs(ws.helper)
        # The task commits its result before letting go. Check outside this snapshot.
        if (
            row["state"] == "running"
            and row["id"] not in owned
            and not ws.db.one(
                "SELECT 1 FROM preparation_runs WHERE id=? AND state='running'", (row["id"],)
            )
        ):
            owned.add(row["id"])
        return _view(owned, conn, row)


def reopen(ws, application_id, body, request):
    """Copy the checked PDF and its page together, without running a writer or printer."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "edit a stored CV")
        owned = owned_runs(ws.helper)
        if waiting := waiting_cvs(conn, [application_id]).get(application_id):
            return _view(owned, conn, waiting)
        latest = _latest(conn, application_id)
        if latest and _unfinished(latest):
            view = _view(owned, conn, latest)
            if view.get("page") and view["code"] == "too_long":
                return view
        if latest and latest["state"] == "running" and latest["id"] in owned:
            raise DomainError(409, "busy", "Chai is putting a CV together. Wait for it to finish.")
        source = conn.execute(
            """SELECT r.*,d.version,d.text,b.content,f.sha256 FROM preparation_runs r
            JOIN documents d ON d.id=r.revision_id JOIN files f ON f.document_id=d.id
            JOIN blobs b ON b.sha256=f.sha256
            WHERE r.application_id=? AND r.revision_id=? AND r.state='used' AND f.media_type='application/pdf'""",
            (application_id, body.document_id),
        ).fetchone()
        if not source or ws.documents._latest(conn, application_id, "cv") != body.document_id:
            raise DomainError(409, "changed", "Open the current CV under Your papers.")
        check_version(source, body.expected_version)
        draft = _proposal(source)
        row = _copy(
            ws,
            conn,
            source,
            json.loads(source["snapshot"]),
            draft,
            source["content"],
            source["sha256"],
            source["text"],
        )
        return _view(owned, conn, row)


def _copy(ws, conn, source, record, draft, data, digest, text, *, change_look=False):
    """Keep the saved page and its new review copy together with the checked PDF."""
    entries, lines = inputs.recheck(
        conn, source["application_id"], record, draft, change_look=change_look
    )
    doc = ws.documents.propose_cv(conn, source, data, digest, text, entries, lines)
    # Undo belongs to the previous draft. Start with just the lines on the stored CV.
    for group in draft.page.groups().values():
        group[:] = [line for line in group if not line.out]
    stamp = now()
    return conn.execute(
        """INSERT INTO preparation_runs(id,application_id,provider,uses_ai,state,inputs_digest,snapshot,
            proposal,evidence,revision_id,started_at,ended_at)
        SELECT ?,application_id,provider,0,'review',?,?,?,
               json_set(json_remove(evidence,'$.version'),'$.sha256',?,'$.change_look',?),?,?,?
        FROM preparation_runs WHERE id=? RETURNING *""",
        (
            new_id(),
            doc,
            encode(record),
            draft.model_dump_json(),
            digest,
            change_look,
            doc,
            stamp,
            stamp,
            source["id"],
        ),
    ).fetchone()


def _draft(ws, conn, application_id, body, request):
    """Check the same draft and owner before and after the local print."""
    check_owner(ws, conn, request, "change a CV line")
    row = waiting_cvs(conn, [application_id]).get(application_id) or _latest(conn, application_id)
    if (
        not row
        or row["id"] != body.run_id
        or not (row["state"] == "review" or _unfinished(row))
        or not row["proposal"]
    ):
        raise DomainError(409, "changed", "Open the latest CV before changing this line.")
    evidence = json.loads(row["evidence"])
    check_version({"version": evidence.get("version", 1)}, body.expected_version)
    evidence["version"] = body.expected_version + 1
    return row, _proposal(row), evidence


def _change_line(page, body):
    """Edit words in place, keeping a removed line and its position for Undo."""
    groups = page.groups()
    if body.action == "add":
        if body.line_id not in groups:
            raise _error("changed")
        line = WrittenLine(
            id=f"line:{new_id()}",
            text=body.words or "",
            words=body.words or "",
            own=True,
            facts=[],
            why="",
        )
        groups[body.line_id].append(line)
    else:
        line = next((item for item in page.lines() if item.id == body.line_id), None)
        if not line or line.out != (body.action == "restore"):
            raise _error("changed")
        if body.action == "edit":
            line.edited = body.words is not None
            line.words = body.words if line.edited else one_line(line.text)
        elif body.words is None and any(line in group for group in groups.values()):
            line.out = body.action == "remove"
        else:
            raise _error("changed")
    limit = 800 if line is page.summary else 500
    if body.words is not None and not visible_text(body.words).strip():
        raise DomainError(422, "words", "Write at least one visible character.")
    if (line.edited or line.own) and (not line.words or len(line.words) > limit):
        raise DomainError(422, "words", f"Write between 1 and {limit} characters.")
    if page.too_many_competencies():
        raise DomainError(422, "words", "Keep up to eight competencies. Take one out first.")


def _reply(raw):
    """Distinguish a text mismatch and log only the failure kind."""
    reply = json.loads(raw)
    if reply.get("code") == "pdf_failed":
        kind = "text_layer" if reply.get("reason") == "text_layer" else "browser"
        logging.getLogger(__name__).warning("CV PDF failed (%s).", kind)
        if kind == "text_layer":
            reply["code"] = "pdf_text_mismatch"
    return reply


@contextmanager
def _printer(busy="Wait for it to finish."):
    """Only one local print can use the private write folder at a time."""
    with (chai_home() / "write.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DomainError(409, "busy", f"Chai is putting another CV together. {busy}") from None
        yield


async def _print(ws, row, record, draft, photo, overflow):
    """Print an existing page locally. Only an unfinished draft may still need more cuts."""
    kept = "Your previous PDF is kept." if row["revision_id"] else "Your draft is kept."
    payload = {
        "with_photo": bool(photo),
        "look": record.get("look", Look.CLASSIC),
        "facts": record["facts"],
        "proposal": draft.model_dump(mode="json"),
    }
    with run_folder("write") as folder:
        try:
            if photo:
                _put_photo(folder, photo)
            async with run_child(row["provider"], encode(payload).encode(), "write") as child:
                reply = _reply(await asyncio.wait_for(child.stdout.readline(), 300))
            if reply.get("code") == "pdf_text_mismatch":
                raise DomainError(
                    409,
                    "pdf_text_mismatch",
                    f"The PDF does not match the text of your CV. {kept}",
                )
            if reply.get("code") == "missing_glyph":
                raise DomainError(
                    409,
                    "missing_glyph",
                    f"The PDF fonts cannot print these characters. {kept}",
                )
            if reply.get("code") == "too_long":
                if row["revision_id"]:
                    raise DomainError(409, "too_long", overflow)
                return None
            digest = reply["sha256"]
            data, text = await asyncio.to_thread(_read_pdf, ws, folder)
            return data, digest, text
        except TimeoutError, OSError, ValueError, KeyError:
            raise DomainError(409, "pdf_failed", f"Could not print this change. {kept}") from None


async def edit_line(ws, application_id, body, request):
    """Render without holding a transaction. Keep the previous PDF if anything changes."""
    require_local(request)
    with _printer("Save this line when it is done."):
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            row, draft, _ = _draft(ws, conn, application_id, body, request)
            _change_line(draft.page, body)
            record = json.loads(row["snapshot"])
            inputs.recheck(conn, application_id, record, draft)
            photo = photo_bytes(conn, record.get("photo_version"))
        printed = await _print(
            ws, row, record, draft, photo, "The CV ran over two pages. Shorten this line."
        )
        return await asyncio.to_thread(_replace, ws, application_id, body, request, draft, printed)


def _replace(ws, application_id, body, request, draft, printed):
    """Replace the pending PDF and its draft in one transaction."""
    with ws.db.transaction() as conn:
        row, _, evidence = _draft(ws, conn, application_id, body, request)
        entries, lines = inputs.recheck(conn, application_id, json.loads(row["snapshot"]), draft)
        doc = None
        if printed:
            data, digest, text = printed
            doc = ws.documents.propose_cv(conn, row, data, digest, text, entries, lines)
            evidence["sha256"] = digest
        else:
            events.record(
                conn,
                "cv_failed",
                job_id=events.application_job(conn, application_id),
                application_id=application_id,
                payload={"run_id": body.run_id, "code": "too_long", "version": evidence["version"]},
            )
        evidence["changed"] = True
        evidence.pop("change_look", None)
        row = conn.execute(
            "UPDATE preparation_runs SET state=?,code=?,proposal=?,evidence=?,revision_id=? WHERE id=? RETURNING *",
            (
                "review" if doc else "failed",
                None if doc else "too_long",
                draft.model_dump_json(),
                encode(evidence),
                doc,
                body.run_id,
            ),
        ).fetchone()
        result = _view(owned_runs(ws.helper), conn, row)
    ws.db.collect_blobs()
    return result


def _look_source(conn, document_id, version):
    """Check before and after printing so a new proposal cannot displace another draft."""
    row = conn.execute(
        """SELECT r.*,d.version FROM documents d
            LEFT JOIN preparation_runs r ON r.revision_id=d.id
            WHERE d.id=? AND d.kind='cv'""",
        (document_id,),
    ).fetchone()
    check_version(row, version)
    if not row["proposal"]:
        raise DomainError(409, "look_blocked", NO_PAGE)
    if waiting_cvs(conn, [row["application_id"]]):
        raise DomainError(409, "look_blocked", WAITING_CV)
    if _unfinished(_latest(conn, row["application_id"])):
        raise DomainError(409, "busy", "Finish the CV that still needs a cut first.")
    return row


async def change_look(ws, document_id, body):
    """Print a frozen CV in a new look. Publish only a complete, checked review copy."""
    key = body.idempotency_key
    digest = fingerprint(dict(body.model_dump(), document_id=document_id))
    actor = current_actor()
    if body.with_photo:
        require_owner("include a CV photo")
    with _printer():
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            if old := replay(conn, "documents", key, digest):
                return ws.documents.get_document(old)
            source = _look_source(conn, document_id, body.expected_version)
            record, draft = json.loads(source["snapshot"]), _proposal(source)
            inputs.recheck(conn, source["application_id"], record, draft, change_look=True)
            grant = dict(
                conn.execute(f"SELECT {GENERATION} AS generation,{SESSIONS} AS session").fetchone()
            )
            grant["issuer"] = actor.id
            current = None
            version = record.get("photo_version") if body.with_photo else None
            if body.with_photo and version is None:
                current = _setting(conn, "cv_photo", False)
                if not current["data"]:
                    raise DomainError(409, "photo", "Add a photo in Profile first.")
                version = current["version"]
            photo = photo_bytes(conn, version) if body.with_photo else None
            record.update(look=body.look, photo_version=version, sent="")
        pdf = await _print(
            ws,
            source,
            record,
            draft,
            photo,
            "The CV ran over two pages. Try another look or print without a photo.",
        )
        with ws.db.transaction() as conn:
            if not grant_actor(conn, grant):
                raise DomainError(401, "unauthorized", "Sign in or use a current key.")
            source = _look_source(conn, document_id, body.expected_version)
            if current and _setting(conn, "cv_photo", False) != current:
                raise DomainError(409, "changed", "Your photo changed. Choose it again.")
            if old := replay(conn, "documents", key, digest):
                return ws.documents.get_document(old)
            copy = _copy(ws, conn, source, record, draft, *pdf, change_look=True)
            doc = copy["revision_id"]
            remember(conn, "documents", key, digest, doc)
            if not actor.is_agent:
                _remember_look(conn, body, _setting(conn, "cv_photo", False)["data"])
        return ws.documents.get_document(doc)


def _remember_look(conn, body, has_photo):
    """Remember the owner's choice for the next CV."""
    conn.execute(SET_SETTING, ("cv_look", encode(body.look), now()))
    if has_photo:
        conn.execute(SET_SETTING, ("cv_with_photo", encode(body.with_photo), now()))


def _error(code, details=None):
    """Keep raw diagnostics and input text out of responses."""
    return DomainError(409, code, "This CV run could not continue.", details)


def _reserve(ws, request, application_id, body, lock, run_id):
    """Rebuild the previewed prompt and reserve the single local writer in one transaction."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "prepare a CV")
        request_digest = fingerprint(body)
        change = hasattr(body, "run_id")
        digest = request_digest if change else body.digest
        old = conn.execute(
            "SELECT * FROM preparation_runs WHERE application_id=? AND inputs_digest=?",
            (application_id, digest),
        ).fetchone()
        owned = owned_runs(ws.helper)
        if old and change and _view(owned, conn, old)["state"] in ("stopped", "failed"):
            # The CV that waits takes the same change again after a try that gave no PDF.
            conn.execute("UPDATE preparation_runs SET inputs_digest=id WHERE id=?", (old["id"],))
            old = None
        if old:
            if json.loads(old["snapshot"])["request"] != request_digest:
                raise _error("changed")
            return _view(owned, conn, old), None
        if ai_runs.held(ws, conn):
            raise _error("unavailable")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            active = ws.helper.writing
            raise _error("busy", {"application_id": active[1] if active else None}) from None
        waiting = waiting_cvs(conn, [application_id]).get(application_id)
        choice = None
        chosen = None, None
        if change:
            source = conn.execute(
                "SELECT * FROM preparation_runs WHERE application_id=? AND id=?",
                (application_id, body.run_id),
            ).fetchone()
            if not source or not source["proposal"] or source["state"] == "thrown_away":
                raise _error("changed")
            if waiting and source["started_at"] < waiting["started_at"]:
                # An old window would replace a CV that it does not show.
                raise _error("changed")
            if blocked := browser.blocked():
                raise _error(blocked)
            provider = source["provider"]
            record = json.loads(source["snapshot"])
            selection = _proposal(source)
            if not _view(owned, conn, source)["can_make_pdf"]:
                raise _error("changed")
            record.update(request=request_digest, sent="")
            choice = selection.model_dump()
            inputs.recheck(conn, application_id, record, selection)
        else:
            if waiting:
                # The new CV would delete the one that waits.
                raise _error("changed")
            provider = body.provider
            try:
                shown, record = inputs.preview(
                    conn,
                    application_id,
                    body.language,
                    body.ask_ids,
                    body.wish,
                    body.in_short,
                    body.look,
                    body.with_photo,
                )
            except DomainError as error:
                if error.status == 422:
                    raise _error("changed") from None
                raise
            if digest != shown["digest"] or body.with_photo != shown["with_photo"]:
                raise _error("changed")
            if blocked := shown["blocked"] or browser.blocked():
                raise _error(blocked)
            permission.check_yes(conn, ws, body)
            chosen = ai_runs.choice(conn, "make_cv", body.provider)
            inputs.remember(conn, shown["in_short"])
            _remember_look(conn, body, shown["has_photo"])
            record["request"] = request_digest
        stamp = now()
        stop_interrupted_cvs(conn)
        conn.execute(
            "INSERT INTO preparation_runs(id,application_id,provider,uses_ai,state,step,inputs_digest,snapshot,started_at,proposal,evidence) VALUES(?,?,?,?,'running',?,?,?,?,?,?)",
            (
                run_id,
                application_id,
                provider,
                int(not change),
                "making_pdf" if change else "checking",
                digest,
                encode(record),
                stamp,
                encode(choice) if choice else None,
                "{}",
            ),
        )
        events.record(
            conn,
            "cv_started",
            job_id=events.application_job(conn, application_id),
            application_id=application_id,
            payload={"run_id": run_id, "provider": provider},
        )
        generation = conn.execute(f"SELECT {GENERATION}").fetchone()[0]
        row = conn.execute("SELECT * FROM preparation_runs WHERE id=?", (run_id,)).fetchone()
        work = generation, record, choice, chosen, photo_bytes(conn, record.get("photo_version"))
        return _view(owned, conn, row), work


async def start(ws, application_id, body, request):
    """Hand off to the service before responding. Closing the tab cannot start another run."""
    require_local(request)
    lock = (chai_home() / "write.lock").open("a")
    try:
        with reserving(ws.helper) as run_id:
            run, work = await asyncio.to_thread(
                _reserve, ws, request, application_id, body, lock, run_id
            )
            if work:
                task = asyncio.create_task(_run(ws, run, work, body, lock))
                ws.helper.writing = (run["id"], application_id, task)
                lock = None
            return run
    finally:
        if lock:
            lock.close()


def _active(ws, conn, run_id, generation):
    """A restore, pause, closed application or explicit stop invalidates late work."""
    row = conn.execute(
        f"SELECT r.* FROM preparation_runs r JOIN applications a ON a.id=r.application_id WHERE r.id=? AND r.state='running' AND a.status!='closed' AND {GENERATION}=?",
        (run_id, generation),
    ).fetchone()
    if not row or ai_runs.held(ws, conn):
        raise _error("unavailable")
    return row


def _check(ws, run_id, generation):
    """Poll without an open transaction between reads."""
    with ws.db.connect() as conn:
        _active(ws, conn, run_id, generation)


def _advance(ws, run_id, generation, body, reply):
    """Recheck the facts and the yes before release and persist the answer before printing."""
    with ws.db.transaction() as conn:
        row = _active(ws, conn, run_id, generation)
        if reply is None and row["step"] == "checking":
            record = json.loads(row["snapshot"])
            _, fresh = inputs.preview(
                conn, row["application_id"], record["facts"]["language"], record["ask_ids"]
            )
            if fresh["facts"] != record["facts"]:
                raise _error("facts_changed")
            permission.check_yes(conn, ws, body)
            conn.execute("UPDATE preparation_runs SET step='choosing' WHERE id=?", (run_id,))
        elif reply and "proposal" in reply and row["step"] == "choosing":
            draft = FreshProposal.model_validate(reply["proposal"])
            conn.execute(
                "UPDATE preparation_runs SET step='making_pdf',proposal=?,evidence=? WHERE id=?",
                (draft.model_dump_json(), encode({"usage": reply.get("usage")}), run_id),
            )
        else:
            # One press covers one question.
            raise _error("unusable_answer")


def _finish(ws, run_id, generation, code, reset=None, problem=None):
    """Never update a restored copy, a stopped run or a different press."""
    with ws.db.transaction() as conn:
        stopping = ws.helper.stopping.is_set()
        state = "stopped" if stopping else "failed"
        if stopping:
            code, reset = "restarted", None
        evidence = {}
        if problem:
            evidence["problems"] = [{"code": problem, "list": "answer"}]
        row = conn.execute(
            f"UPDATE preparation_runs SET state=?,step=NULL,code=?,reset=?,ended_at=?,evidence=json_patch(evidence,?) WHERE id=? AND state='running' AND {GENERATION}=? RETURNING application_id",
            (state, code, reset, now(), encode(evidence), run_id, generation),
        ).fetchone()
        if row:
            collect_photos(conn)
            events.record(
                conn,
                f"cv_{state}",
                job_id=events.application_job(conn, row[0]),
                application_id=row[0],
                payload={"run_id": run_id, "code": code},
            )


async def _message(ws, child, run_id, generation):
    """Read one bounded line while checking cancellation independently of HTTP."""
    task = asyncio.create_task(child.stdout.readline())
    try:
        while not task.done():
            await asyncio.wait([task], timeout=0.15)
            await asyncio.to_thread(_check, ws, run_id, generation)
        raw = task.result()
        if raw == b"ready\n":
            return None
        reply = _reply(raw)
        if "used" in reply:
            await asyncio.to_thread(ws.helper.end, "make_cv", reply["used"])
            return await _message(ws, child, run_id, generation)
        if "code" in reply:
            code = reply["code"]
            if code in ("pending_login", "unsupported_login", "keyring_unavailable"):
                code = "signed_out"
            if code not in (
                "account_changed",
                "signed_out",
                "not_installed",
                "update_required",
                "pending_quota",
                "codex_warning",
                "model_unavailable",
                "timeout",
                "too_long",
                "no_heading",
                "missing_glyph",
                "pdf_failed",
                "pdf_text_mismatch",
                "login_check_failed",
            ):
                # Keep which way the program failed to give an answer.
                raise _error("unusable_answer", {"problem": code})
            details = {"reset": reply.get("reset")}
            raise _error(code, details)
        return reply
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _put_photo(folder, photo):
    """Only the printer reads the portrait, after the harness has exited."""
    with (folder / "photo.png").open("xb") as file:
        file.write(photo)


async def _run(ws, run, work, body, lock):
    """Own both pipes and the private folder through shutdown or cancellation."""
    generation, record, choice, (model, effort), photo = work
    run_id = run["id"]
    payload = {
        "provider": run["provider"],
        "exact_login": True,
        "account": getattr(body, "login_version", None),
        "permission": run["provider"],
        "model": model,
        "effort": effort,
        "sent": record["sent"],
        "with_photo": bool(photo),
        "look": record.get("look", Look.CLASSIC),
        "facts": record["facts"],
        "job": record["job"],
        "proposal": choice,
    }
    printing = choice is not None
    code = reset = None
    problem = None
    try:
        with run_folder("write") as folder:
            if printing and photo:
                _put_photo(folder, photo)
            async with run_child(run["provider"], encode(payload).encode(), "write") as child:
                async with asyncio.timeout(300 if choice else 620 + 300):
                    result = {}
                    while "sha256" not in result:
                        reply = await _message(ws, child, run_id, generation)
                        result = reply or {}
                        if "sha256" not in result:
                            await asyncio.to_thread(_advance, ws, run_id, generation, body, reply)
                            printing = reply is not None
                            if printing and photo:
                                _put_photo(folder, photo)
                            if reply is None:
                                ws.helper.begin(
                                    ai_runs.AiRun(
                                        purpose="make_cv",
                                        program=run["provider"],
                                        model=model,
                                        effort=effort,
                                        subject=run["application_id"],
                                    )
                                )
                            child.stdin.write(b"+")
            await asyncio.to_thread(_publish, ws, run_id, generation, folder, result)
            return
    except DomainError as error:
        code = error.code
        reset = (error.details or {}).get("reset")
        problem = (error.details or {}).get("problem")
    except TimeoutError:
        code = "timeout"
    except ValueError, RecursionError, KeyError:
        code = "unusable_answer"
    except OSError, sqlite3.Error:
        code = "unavailable"
    finally:
        try:
            await asyncio.to_thread(ws.helper.end, "make_cv")
            if code:
                if printing and code in ("unusable_answer", "unavailable", "timeout"):
                    code = "pdf_failed"
                await asyncio.to_thread(_finish, ws, run_id, generation, code, reset, problem)
        finally:
            ws.helper.writing = None
            lock.close()


def _read_pdf(ws, folder):
    """Read only a PDF that fits the document limit."""
    with (folder / "cv.pdf").open("rb") as stream:
        data = stream.read(ws.documents.max_file_bytes + 1)
    if len(data) > ws.documents.max_file_bytes:
        raise _error("pdf_failed")
    return data, pdf_text(data)


def _publish(ws, run_id, generation, folder, result):
    """Check the final selection, used facts and PDF before a single atomic publication."""
    data, text = _read_pdf(ws, folder)
    with ws.db.transaction() as conn:
        row = _active(ws, conn, run_id, generation)
        record = json.loads(row["snapshot"])
        choice = _proposal(row)
        entries, lines = inputs.recheck(conn, row["application_id"], record, choice)
        doc = ws.documents.propose_cv(conn, row, data, result["sha256"], text, entries, lines)
        evidence = json.loads(row["evidence"])
        evidence["sha256"] = result["sha256"]
        conn.execute(
            "UPDATE preparation_runs SET state='review',step=NULL,evidence=?,revision_id=?,ended_at=? WHERE id=?",
            (encode(evidence), doc, now(), run_id),
        )
    ws.db.collect_blobs()


def stop(ws, application_id, body, request):
    """Stop by ID so an old tab cannot stop a later run."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "stop a CV")
        row = conn.execute(
            "UPDATE preparation_runs SET state='stopped',step=NULL,ended_at=? WHERE id=? AND application_id=? AND state='running' RETURNING *",
            (now(), body.run_id, application_id),
        ).fetchone()
        if not row:
            raise _error("changed")
        collect_photos(conn)
        events.record(
            conn,
            "cv_stopped",
            job_id=events.application_job(conn, application_id),
            application_id=application_id,
            payload={"run_id": body.run_id},
        )
        return _view(set(), conn, row)
