"""One Profile conversation, using the same supervised answer process as the Desk."""

import asyncio
import json
from pathlib import Path

from .. import ai_runs
from ..access import GENERATION, check_owner
from ..assistant import answer, cv_contacts
from ..career import profile_chat, profile_decisions, profile_organization
from ..career.outgoing import chat_line, private_words
from ..career.profile_changes import proposals
from ..common import check_version, encode
from ..errors import DomainError, conflict
from ..jobs.verdicts import profile_demands
from ..store import chats
from ..store.idempotency import fingerprint
from . import chat, profile_web
from .chat_run import preview_for

QUESTION = Path(__file__).parent.parent / "cli" / "profile_chat.prompt.txt"
SHARING = (
    "Your checked, visible Profile entries, employers, facts, skills and languages, "
    "including descriptions, work types, levels, separate titles, stars and links between projects and jobs, "
    "your wishes, "
    "unmet job requirements and this conversation. Saved pay, notes and files stay here. "
    "Pay and links you type go with it. Chai opens your links itself, so those sites see a visit from this computer. "
    "For web searches the harness gets your wishes and last messages. "
    "The search service gets the search words. Check for missed contact details."
)


def _generation(conn):
    """A restore expires both the permission and outstanding decisions."""
    return conn.execute(f"SELECT {GENERATION}").fetchone()[0]


def _material(conn, body, account, answering=None, *, web="", searched=False):
    """Bind the standing grant to who receives which kinds of data, the preview to every word."""
    model, effort = ai_runs.choice(conn, "chat", body.provider)
    maker = {"claude": "Anthropic", "codex": "OpenAI"}.get(body.provider)
    if body.provider == "antigravity":
        maker = {"gemini": "Google", "claude": "Anthropic", "gpt": "OpenAI"}.get(
            model.split("-")[0]
        )
    cv = getattr(body, "cv", None)
    grouping = getattr(body, "group_skills", False)
    if grouping and cv:
        raise DomainError(422, "comparison", "Choose one comparison at a time.")
    sharing = (
        "Your numbered CV and checked, visible Profile entries go to the harness once. Hidden or unchecked facts may be proposed again."
        if cv
        else "Your checked, visible Profile entries, facts and skills go to the harness once. Your jobs keep their skills."
        if grouping
        else SHARING
    )
    scope = {"account": account, "maker": maker, "sharing": sharing}
    search_model, search_effort = ai_runs.choice(conn, "web_search", body.provider)
    disclosure = {"question": profile_web.QUESTION}
    if (model, effort) != (search_model, search_effort):
        disclosure.update(model=search_model, effort=search_effort)
    grant = fingerprint(
        scope | disclosure | {"provider": body.provider, "generation": _generation(conn)}
    )
    marker = fingerprint({"grant": grant, "version": body.expected_version, "text": body.text})[:32]
    if cv or grouping:
        template = "profile_cv.prompt.txt" if cv else "profile_skills.prompt.txt"
        material = profile_chat.comparison(
            conn, QUESTION.with_name(template).read_text(), marker, cv.sent if cv else None
        )
    else:
        material = profile_chat.preview(
            conn,
            body.text,
            template=QUESTION.read_text(),
            demands=profile_demands(conn),
            marker=marker,
            answering=answering,
            web=web,
            searched=searched,
            search_template=profile_web.QUESTION,
        )
    choice = {"model": model, "effort": effort}
    digest = fingerprint(choice | {"material": material, "grant": grant})
    shown = (
        scope | choice | {"digest": digest, "sent": material.sent, "unchecked": material.unchecked}
    )
    shown.update(
        search_model=search_model, search_effort=search_effort, search_text=material.search_text
    )
    return shown, material, grant


def _prepare(ws, conn, request, body, account, code=None):
    """Rebuild the preview under the same lock as the reservation."""
    check_owner(ws, conn, request, "open this conversation")
    current = chats.current(conn, None)
    check_version(current, body.expected_version)
    rows = chats.messages(conn, None)
    if any(row["state"] == "writing" for row in rows):
        code = "busy"
    elif ai_runs.held(ws, conn):
        code = code or "unavailable"
    elif sum(row["delivered"] for row in rows) >= 30:
        code = "chat_full"
    if cv := getattr(body, "cv", None):
        cv_contacts.approved(ws, cv)
    shown, material, grant = _material(conn, body, account)
    saved = json.loads(current["permission"] or "{}")
    shown.update(
        code=code,
        allowed=bool(
            material.search_text and not code and shown["maker"] and saved.get("chat") == grant
        ),
    )
    return shown, material, grant


async def preview(ws, body, request):
    """Show the exact text even when the owner cannot send yet."""
    return await preview_for(ws, request, body, _prepare)


def _reserve(ws, body, request, message_id):
    """Only one window can use a preview. Never resend an uncertain message."""
    with ws.db.transaction() as conn:
        shown, material, grant = _prepare(ws, conn, request, body, body.account)
        if code := shown["code"]:
            raise DomainError(
                409, code, answer.MESSAGES.get(code, "Delete the talk to ask another question.")
            )
        if shown["digest"] != body.digest:
            conflict("What goes changed. Read the text again.")
        if not shown["allowed"] and not body.allow:
            raise DomainError(
                409, "permission", "Read what goes and allow this conversation first."
            )
        comparison = material.sources["kind"] == "comparison"
        text = (
            "Compare my old CV with my profile."
            if getattr(body, "cv", None)
            else material.messages[max(material.messages)]
        )
        retry = None
        for row in chats.messages(conn, None):
            if row["by"] == "person" and row["as_sent"] == text and not chats.delivery(row):
                if chats.delivery(row) is None:
                    conflict("Chai does not know whether this message arrived.")
                retry = row["id"]
        chats.save_settings(
            conn, None, {"chat": None if comparison else grant, "turn": body.expected_version + 1}
        )
        run = ai_runs.AiRun(
            purpose="chat", program=body.provider, model=shown["model"], effort=shown["effort"]
        )
        chats.reserve(
            conn,
            None,
            message_id,
            text=text,
            as_sent=text,
            provider=run.program,
            model=run.model,
            retry_id=retry,
        )
        # A decision in this chat can replace sources while the answer is being written.
        conn.execute(
            "UPDATE chat_messages SET parts=? WHERE id=?",
            (encode([material.sources | {"generation": _generation(conn)}]), message_id),
        )
        return material, run, shown, private_words(conn)


async def _write(ws, body, request, writer, material, run, disclosure, private):
    """Retry a malformed proposal once. No unvalidated fragments reach the page."""
    key = writer.id

    def check(conn, ready, *, sending=True):
        """Check the attempt throughout and the exact material before each release."""
        chats.check_active(conn, None, key, body.expected_version + 1)
        if ready:
            if cv := getattr(body, "cv", None):
                cv_contacts.approved(ws, cv)
            shown, _, _ = _material(conn, body, body.account, key)
            if shown["digest"] != body.digest:
                conflict("What goes changed. Read the text again.")
            if sending:
                chats.release(conn, None, key)

    def save(raw, state, code, last):
        """Finish in one transaction, or return false to request a second answer."""
        with ws.db.transaction() as conn:
            text = ""
            pages = {}
            try:
                check(conn, False)
                parts = json.loads(chats.snapshot(conn, None, key)["parts"])
                if state == "complete":
                    check_owner(ws, conn, request, "open this conversation")
                    private = private_words(conn)
                    try:
                        pages = dict.fromkeys(
                            url
                            for line in outside
                            for url, _, content in [line.partition("\n")]
                            if content and content != "could not be read"
                        )
                        preview = material._replace(sources=material.sources | {"web": bool(pages)})
                        changes = proposals(raw, preview, private)
                        current = profile_chat.current_targets(conn, private) if changes else set()
                        for part in changes:
                            if part.get("web"):
                                part["pages"] = list(pages)
                            # Leave stale versions and list positions for a fresh comparison.
                            labels = part.get("targets", ())
                            if any(preview.targets[k] not in current for k in labels):
                                parts.append(part)
                            elif part["kind"] == "change" and profile_decisions.unchanged(
                                conn, part
                            ):
                                continue
                            elif part["kind"] != "organization" or profile_organization.has_changes(
                                ws.career, conn, part
                            ):
                                parts.append(part)
                    except ValueError:
                        if not last:
                            try:
                                check(conn, True, sending=False)
                            except DomainError:
                                pass  # Keep the reply when the old prompt can no longer go.
                            else:
                                return False
                        parts.append({"kind": "omitted"})
                    if isinstance(raw, dict):
                        text = "\n\n".join(
                            chat_line(raw[k], private, links=True)
                            for k in ("reply", "question")
                            if isinstance(raw.get(k), str)
                        )
            except InterruptedError:
                return True
            except DomainError:
                state, code = "stopped", "material_changed"
            shown = text
            if (
                state == "complete"
                and pages
                and any(
                    (part["kind"] == "change" and not part["quotes"])
                    or (
                        part["kind"] == "organization"
                        and (not part["proposal"]["quotes"] or part["web"])
                    )
                    for part in parts
                )
            ):
                shown += "\n\nPages to check\n" + "\n".join(pages)
            if parts[-1]["kind"] == "omitted":
                shown = (shown + "\n\nChai left out a change it could not check.").strip()
            chats.save(
                conn, None, key, state=state, code=code, text=shown, as_sent=text, parts=parts
            )
            return True

    def rebuild():
        """Keep the original permission bound to the local material, adding only outside text."""
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            check(conn, True, sending=False)
            return _material(
                conn, body, body.account, key, web="\n".join(outside), searched=searched
            )[1].sent

    def active(conn, ready):
        """Recheck the original snapshot without releasing a second message."""
        check(conn, ready, sending=False)

    searched = False
    last = not material.search_text
    try:
        outside = (
            []
            if not material.search_text
            else await asyncio.to_thread(
                profile_web.pages,
                ws,
                request,
                active,
                material.messages[max(material.messages)],
                private,
            )
        )
        while True:
            sent = await asyncio.to_thread(rebuild) if outside else material.sent
            raw = await writer.run(
                ws,
                request,
                run,
                account=body.account,
                sent=sent,
                profile=True,
                check=check,
                background=True,
                on_sent=lambda: chats.delivered(ws.db, None, key),
            )
            if (
                writer.outcome[0] == "complete"
                and isinstance(raw, dict)
                and raw.get("reply") == chat.SEARCH
                and raw.get("changes") == []
                and raw.get("organization") is None
                and raw.get("question") is None
            ):
                if searched or not material.search_text:
                    await asyncio.to_thread(save, None, "failed", "unusable_answer", True)
                    return
                searched = True
                try:
                    disclosure["notice"] = await asyncio.to_thread(ws.ai.web_notice, run.program)
                    outside.extend(
                        await profile_web.search(ws, request, run, disclosure, active, private)
                    )
                except OSError:
                    outside.append("The search did not finish.")
            elif await asyncio.to_thread(save, raw, *writer.outcome, last):
                return
            else:
                last = True
            writer = answer.Answer()
    except InterruptedError, DomainError:
        await asyncio.to_thread(save, None, "stopped", "material_changed", True)


async def send(ws, body, request):
    """Keep the turn alive on a page reload."""
    answer.local(request)
    writer = answer.Answer()
    work = await asyncio.to_thread(_reserve, ws, body, request, writer.id)
    tasks = ws.helper.answers
    task = asyncio.create_task(_write(ws, body, request, writer, *work))
    tasks[writer.id] = task
    task.add_done_callback(lambda _: tasks.pop(writer.id))
    return {"message_id": writer.id, "version": body.expected_version + 1}


def stop(ws, message_id, version, request):
    """Only the owner can stop this version of this Profile answer."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "stop this conversation")
        return _message(chats.snapshot(conn, None, message_id, version), _generation(conn))


def _message(row, generation):
    """Expose the same fields on REST and in the stream. Keep local evidence and Undo private."""
    parts = json.loads(row["parts"])
    expired = parts and parts[0].get("generation") != generation
    result = {
        key: row[key]
        for key in ("id", "number", "by", "text", "created_at", "provider", "model", "state")
    }
    result["changes"] = [
        {
            "status": "expired" if expired else part.get("status", "pending"),
            "quotes": part["quotes"],
        }
        for part in parts
        if part["kind"] == "change"
    ]
    result["organization"] = None
    for part in parts:
        if part["kind"] == "organization":
            proposal = part["proposal"]
            result["organization"] = {
                "status": "expired" if expired else part.get("status", "pending"),
                "quotes": proposal["quotes"],
                **{name: len(proposal[name]) for name in ("entries", "facts", "skills", "hide")},
            }
    person = row["by"] == "person"
    result["delivered"] = chats.delivery(row) if person else None
    code = None if person else row["code"]
    result["code"] = code
    if code:
        result["message"] = (
            "What goes changed. Read the text again."
            if code in ("material_changed", "conflict")
            else answer.failure(row["provider"], code)
        )
    return result


def read(ws, request):
    """Return only the Profile talk, including any interrupted answers."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        check_owner(ws, conn, request, "open this conversation")
        generation = _generation(conn)
        return {
            "version": chats.current(conn, None)["version"],
            "messages": [_message(row, generation) for row in chats.messages(conn, None)],
        }


def snapshot(ws, message_id, request):
    """A stream ends when either its row or the owner's session goes away."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        check_owner(ws, conn, request, "open this conversation")
        return _message(chats.snapshot(conn, None, message_id), _generation(conn))


def clear(ws, version, request):
    """Forget this conversation, including its permission, without changing saved facts."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "delete this conversation")
        chats.clear(conn, None, version)
    return {"deleted": True}
