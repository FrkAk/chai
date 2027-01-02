"""One Profile conversation, using the same supervised answer process as the Desk."""

import asyncio
import json
from pathlib import Path

from .. import ai_runs
from ..access import GENERATION, check_owner
from ..assistant import answer, cv_contacts, talks
from ..career import profile_chat, profile_decisions, profile_organization
from ..career.outgoing import chat_line, private_words
from ..career.profile_changes import proposals
from ..common import check_version, encode
from ..errors import DomainError, conflict
from ..jobs.judging import permission
from ..jobs.verdicts import profile_demands
from ..store import chats
from ..store.idempotency import fingerprint
from . import chat, profile_web
from .chat_run import preview_for

QUESTION = Path(__file__).parent.parent / "cli" / "profile_chat.prompt.txt"

# What goes once a talk is saved: a later message, and the same one again after a search or after
# an answer that chai could not use.
LATER, SEARCHED, AGAIN = (
    QUESTION.with_name(f"profile_{name}.prompt.txt").read_text()
    for name in ("later", "searched", "again")
)

MESSAGES = {"chat_full": "Delete the talk to ask another question."}


def _generation(conn):
    """A restore expires outstanding decisions."""
    return conn.execute(f"SELECT {GENERATION}").fetchone()[0]


def _material(conn, body, account, talk, answering=None, *, web="", searched=False):
    """The text with who receives it, and a digest of both to notice any change.

    The saved ``talk`` goes on only with the harness and account that have it.
    """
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
    scope = {"account": account, "maker": maker}
    search_model, search_effort = ai_runs.choice(conn, "web_search", body.provider)
    receiver = scope | {
        "provider": body.provider,
        "generation": _generation(conn),
        "search": [search_model, search_effort],
    }
    marker = fingerprint(
        {"receiver": receiver, "version": body.expected_version, "text": body.text}
    )[:32]
    if cv or grouping:
        template = "profile_cv.prompt.txt" if cv else "profile_skills.prompt.txt"
        material = profile_chat.comparison(
            conn, QUESTION.with_name(template).read_text(), marker, cv.sent if cv else None
        )
    else:
        # Nobody knows which model Antigravity uses when a talk goes on with another one.
        kept = model if body.provider == "antigravity" else None
        holder = fingerprint({"account": answer.identity(body.provider, account), "model": kept})
        if talk and talk["holder"] != holder:
            talk = None
        material = profile_chat.preview(
            conn,
            body.text,
            template=QUESTION.read_text(),
            later=LATER,
            talk=talk,
            demands=profile_demands(conn),
            marker=marker,
            answering=answering,
            web=web,
            searched=searched,
            search_template=profile_web.QUESTION,
        )
        material.talk["holder"] = holder
    choice = {"model": model, "effort": effort}
    digest = fingerprint(choice | {"material": material, "receiver": receiver})
    shown = (
        scope | choice | {"digest": digest, "sent": material.sent, "unchecked": material.unchecked}
    )
    shown["continues"] = material.continues
    shown.update(
        search_model=search_model, search_effort=search_effort, search_text=material.search_text
    )
    return shown, material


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
    shown, material = _material(conn, body, account, chats.saved_talk(conn, None))
    shown.update(
        code=code,
        message=(MESSAGES.get(code) or answer.failure(body.provider, code)) if code else None,
        allowed=answer.allowed(conn, body.provider, account),
    )
    return shown, material


async def preview(ws, body, request):
    """Show the exact text even when the owner cannot send yet."""
    return await preview_for(ws, request, body, _prepare)


def _reserve(ws, body, request, message_id):
    """Only one window can use a preview. Never resend an uncertain message."""
    with ws.db.transaction() as conn:
        shown, material = _prepare(ws, conn, request, body, body.account)
        if code := shown["code"]:
            raise DomainError(409, code, shown["message"])
        if shown["digest"] != body.digest:
            conflict("What goes changed. Try again.")
        if not shown["allowed"]:
            raise permission.not_allowed()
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
        talk = chats.saved_talk(conn, None)
        chats.save_settings(conn, None, {"turn": body.expected_version + 1, "talk": talk})
        run = ai_runs.AiRun(
            purpose="chat", program=body.provider, model=shown["model"], effort=shown["effort"]
        )
        number = chats.reserve(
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
        return material, run, shown, private_words(conn), talk, number


async def _write(ws, body, request, writer, material, run, disclosure, private, before, number):
    """Retry a malformed proposal once. No unvalidated fragments reach the page.

    ``before`` is the saved talk as the preview read it. A talk that starts now begins at ``number``.
    """
    key = writer.id
    talk = material.talk and {"from": number} | material.talk
    begun = material.continues

    def keep(conn, *, answered=False, started=False):
        """Only an answer proves that the harness has the profile that went along."""
        if talk and "id" in talk:
            state = talk if answered else talk | {"profile": None}
            chats.keep_talk(conn, None, key, state, started=started)

    def told(news):
        """The harness gave its talk an ID, or counted its tokens."""
        talk.update(news)
        with ws.db.transaction() as conn:
            keep(conn)

    def accepted():
        """The harness has the message. A talk that starts with it takes the place of the last one."""
        nonlocal begun
        with ws.db.transaction() as conn:
            keep(conn, started=not begun)
        begun = True
        chats.delivered(ws.db, None, key)

    def check(conn, ready, *, sending=True):
        """Check the attempt throughout and the exact material before each release."""
        chats.check_active(conn, None, key, body.expected_version + 1)
        if ready:
            if cv := getattr(body, "cv", None):
                cv_contacts.approved(ws, cv)
            shown, _ = _material(conn, body, body.account, before, key)
            if shown["digest"] != body.digest:
                conflict("What goes changed. Try again.")
            if not answer.allowed(conn, run.program, body.account):
                raise permission.not_allowed()
            if sending:
                chats.release(conn, None, key)
                keep(conn)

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
                    keep(conn, answered=True)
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
                            chat_line(raw[k], private, links=True, organization=True)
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

    def rebuild(talk):
        """Compare the local material once more, adding only outside text."""
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            check(conn, True, sending=False)
            return _material(
                conn, body, body.account, talk, key, web="\n".join(outside), searched=searched
            )[1]

    def once_more(template, web=""):
        """Only what is new, since the harness has the message. The rest must be as it was."""
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            check(conn, True, sending=False)
        return template.format(marker=talk["marker"], web=web, number=max(material.messages))

    def active(conn, ready):
        """Recheck the original snapshot without releasing a second message."""
        check(conn, ready, sending=False)

    searched = anew = False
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
        if outside:
            material = await asyncio.to_thread(rebuild, before)
        sent = material.sent
        while True:
            raw = await writer.run(
                ws,
                request,
                run,
                account=body.account,
                sent=sent,
                profile=True,
                check=check,
                background=True,
                on_sent=accepted,
                talk=talk
                and {"database": talks.database_name(ws.db)}
                | {name: talk[name] for name in ("id", "used") if name in talk},
                on_talk=told,
            )
            if writer.outcome == ("failed", "session_gone") and not anew:
                # The harness took nothing, so the same message starts a new talk.
                anew, begun = True, False
                material = await asyncio.to_thread(rebuild, None)
                talk = {"from": number} | material.talk
                sent = material.sent
            elif (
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
                    found = await profile_web.search(ws, request, run, disclosure, active, private)
                except OSError:
                    found = ["The search did not finish."]
                outside.extend(found)
                sent = await asyncio.to_thread(once_more, SEARCHED, "\n".join(found))
            elif await asyncio.to_thread(save, raw, *writer.outcome, last):
                return
            else:
                last = True
                sent = await asyncio.to_thread(once_more, AGAIN)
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
            "What goes changed. Try again."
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
        rows = chats.messages(conn, None)
        talk = chats.saved_talk(conn, None)
        return {
            "version": chats.current(conn, None)["version"],
            "messages": [_message(row, generation) for row in rows],
            "new_talk": talk["from"] if talk and rows[0]["number"] < talk["from"] else None,
        }


def snapshot(ws, message_id, request):
    """A stream ends when either its row or the owner's session goes away."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        check_owner(ws, conn, request, "open this conversation")
        return _message(chats.snapshot(conn, None, message_id), _generation(conn))


def clear(ws, version, request):
    """Forget this conversation without changing saved facts."""
    with ws.db.transaction() as conn:
        check_owner(ws, conn, request, "delete this conversation")
        chats.clear(conn, None, version)
    return {"deleted": True}
