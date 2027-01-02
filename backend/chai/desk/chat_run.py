"""One turn that the owner sent. The service keeps writing when the page closes."""

import asyncio
import json
from dataclasses import replace
from datetime import datetime
from typing import NamedTuple

from .. import ai_runs
from ..access import GENERATION
from ..assistant import answer
from ..career.outgoing import one_line, private_words, without
from ..common import check_version, encode
from ..dates import day_zone
from ..errors import DomainError, conflict, missing
from ..jobs.judging import permission
from ..models import Question
from ..store import chats
from ..store.idempotency import fingerprint
from . import chat, chat_web, conversation, inputs, second_look
from .saved_talk import SEARCHED, SavedTalk, holder

MESSAGES = {"sent": "You can only read this conversation after sending."}


class Going(NamedTuple):
    """What goes with one message: in the talk that the harness has, or as the first of a new one."""

    sent: str
    state: dict
    number: int
    first: Going | None = None


def _context(ws, conn, app, provider, account):
    """What the talk rests on, a digest to notice any change of it while the turn runs, and what of
    the person's the harness gets.
    """
    key = app["id"]
    job, _ = inputs.job_data(conn, key)
    private = private_words(conn)
    facts = inputs.chat_facts(conn, private)
    company, saved = ws.chat_company(conn, app["job_id"])
    lines = [
        line | {"text": text} for line in saved if (text := chat.as_sent(line["text"], private))
    ]
    rules = inputs.chat_rules(conn, private)
    questions = [Question.model_validate(q) for q in json.loads(app["questions"])]
    scope = fingerprint(
        {
            "application": key,
            "generation": conn.execute(f"SELECT {GENERATION}").fetchone()[0],
            "provider": provider,
            "account": account,
            "job": job,
            "company": company,
            "questions": app["questions"],
            "facts": facts.model_dump(mode="json"),
            "rules": rules,
            "private": private,
        }
    )
    for q in questions:
        q.label = without(q.label, private)
        q.options = [without(option, private) for option in q.options]
    job = {name: chat.as_sent(value, private) for name, value in job.items()}
    today = datetime.now(day_zone.get()).date()
    talk = chat.Talk(job, facts, [], questions, private, today, lines, rules)
    shared = [f"story {entry.id}" for entry in facts.entries if entry.in_short]
    shared += [item.id for item in (*facts.entries, *facts.highlights)]
    # Another entry can stand for the same skill once the order changes.
    shared += [s.name.casefold() if s.id.startswith("skill:") else s.id for s in facts.skills]
    shared += [encode(company)] * bool(lines)
    return talk, scope, sorted(shared)


def _doubts(rows, private):
    """Each sentence of a draft that a second look doubts, with its reason."""
    return [
        chat.as_sent(f'"{mark["text"]}" {mark["why"]}', private, reply=True)
        for row in rows
        for part in json.loads(row["parts"])
        for mark in part.get("marks") or ()
        if mark["reason"] == "unsaid"
    ]


def _has_contacts(text, private):
    """Compare with the exact words the second look would read, including wrapped contacts."""
    return " ".join(chat.as_sent(text, private, reply=True).split()) != one_line(text)


def _look(talk, draft, marker):
    """Keep the original draft local if removing contacts would change what is checked."""
    if not marker or len(draft) > 2000:
        return None, "The text is too long to check."
    if _has_contacts(draft, talk.private):
        return None, "The draft contains contact details."
    try:
        return second_look.question(talk, draft, marker), None
    except DomainError as error:
        if error.code != "chat_too_long":
            raise
        return None, "The conversation is too long to check."


def _prepare(ws, conn, key, request, body, account, code=None):
    """Rebuild what goes from the same snapshot used to reserve the turn or the look."""
    app = conversation.application(ws, conn, request, key)
    current = chats.current(conn, key)
    check_version(current, body.expected_version)
    rows = chats.messages(conn, key)
    if app["applied_at"]:
        code = "sent"
    elif any(row["state"] == "writing" or row["checking"] is not None for row in rows):
        code = "busy"
    elif ai_runs.held(ws, conn):
        code = code or "unavailable"
    if (body.message_id is None) != (body.part is None) or (
        body.message_id and (body.question_id or body.text or body.retry_id)
    ):
        raise DomainError(422, "draft", "Choose a draft or write a message.")
    # A new turn covers today's lines. A running turn uses its own copy until Forget.
    talk, scope, shared = _context(ws, conn, app, body.provider, account)
    model, effort = ai_runs.choice(conn, "chat", body.provider)
    who = holder(body.provider, account, model)
    last = saved = chats.saved_talk(conn, key)
    # It ends once something that went is no longer shared.
    if saved and not (saved["holder"] == who and {*saved["shared"]} <= {*shared}):
        saved = None
    material = fingerprint(
        {"scope": scope, "company_lines": talk.company_lines, "model": model, "effort": effort}
    )
    retry = draft = None
    for person, reply in zip(rows[::2], rows[1::2], strict=True):
        if last and person["number"] == last["from"]:
            talk.messages.clear()
        delivered = chats.delivery(person)
        if (
            not delivered
            and not body.message_id
            and (person["text"], person["question_id"]) == (body.text, body.question_id)
            and (not body.retry_id or body.retry_id == person["id"])
        ):
            if delivered is False:
                retry = person
            elif not code:
                conflict("Chai does not know whether this message arrived.")
        if delivered is False:
            continue
        talk.messages.append(chat.Message("person", person["as_sent"], person["question_id"]))
        if reply["id"] == body.message_id:
            draft = conversation.draft_at(reply, body.part)
            evidence = conversation.evidence(json.loads(reply["parts"]))
            if evidence:
                talk = replace(talk, company_lines=evidence["lines"])
            if draft["looked"]:
                conflict("This draft has been checked.")
            if draft.get("private"):
                conflict("The draft contains contact details.")
            break
        talk.messages.append(chat.Message("chai", reply["as_sent"], reply["question_id"]))
    if body.message_id and not draft:
        missing("Draft")
    if body.retry_id and not retry:
        conflict("Choose the unsent message again.")
    if body.question_id and not any(q.id == body.question_id for q in talk.questions):
        missing("Form question")
    text = ""
    if not draft:
        if not saved:
            talk.messages.clear()
        text = chat.as_sent(retry["as_sent"] if retry else body.text, talk.private)
        talk.messages.append(chat.Message("person", text, body.question_id))
    setting = conversation.settings(current)
    talk = replace(talk, search=setting["on"] and not draft)
    search_text = "" if draft else chat_web.question(talk)
    notice = None
    if not draft and not ws.demo:
        try:
            notice = ws.ai.web_notice(body.provider)
        except OSError:
            if talk.search:
                code = code or "unavailable"
    search_model, search_effort = ai_runs.choice(conn, "web_search", body.provider)
    web = [notice, search_model, search_effort] if talk.search else None
    marker = fingerprint(
        {
            "material": material,
            "version": current["version"],
            "messages": talk.messages,
            "answer": body.message_id,
            "part": body.part,
            "retry": body.retry_id,
        }
    )[:32]
    sent, going = chat.Sent("", False), None
    if not draft:
        sent, going = _going(talk, marker, saved, {"holder": who, "shared": shared}, rows)
    look_marker = fingerprint({"look": marker})[:32]
    look, reason = _look(talk, draft["text"] if draft else "(the last complete draft)", look_marker)
    if draft and not look:
        conflict(reason)
    digest = fingerprint(
        {
            "material": material,
            "sent": sent.text,
            "web": web,
            "search_text": search_text,
            "look": look,
            "code": code,
        }
    )
    shown = {
        "account": account,
        "code": code,
        "message": (MESSAGES.get(code) or answer.failure(body.provider, code)) if code else None,
        "model": model,
        "effort": effort,
        "digest": digest,
        "sent": sent.text,
        "second_look": look,
        "as_sent": text,
        "ad_cut": sent.ad_cut,
        "continues": bool(going and going.first),
        "allowed": answer.allowed(conn, body.provider, account),
        "search": talk.search,
        "search_model": search_model,
        "search_effort": search_effort,
        "search_text": search_text,
        "notice": notice,
    }
    # Stop follows each turn.
    setting["turn"] = current["version"] + 1
    return shown, talk, setting, scope, look_marker if look else None, retry, going


def _going(talk, marker, saved, terms, rows):
    """The text for this message, and what chai keeps of the talk once it is answered."""
    alone = replace(talk, messages=talk.messages[-1:])
    sent = chat.question(alone, marker)
    state = terms | {"marker": marker, "known": chat.state_of(alone) | {"doubts": []}}
    going = Going(sent.text, state, 1)
    if not saved:
        return sent, going
    number = sum(message.by == "person" for message in talk.messages)
    if "id" not in saved:
        # The stamp Applied ended it and was taken back. A new one begins with the same messages.
        try:
            sent = chat.question(talk, marker)
        except DomainError:
            del talk.messages[:-1]
            return sent, going
        state |= {"from": saved["from"], "known": chat.state_of(talk) | {"doubts": []}}
        return sent, Going(sent.text, state, number)
    replies = [row for row in rows if row["by"] == "chai" and row["number"] > saved["from"]]
    known = saved["known"] or {}
    doubts = {fingerprint({"doubt": line}): line for line in _doubts(replies, talk.private)}
    fresh = [line for mark, line in doubts.items() if mark not in known.get("doubts", ())]
    sent = chat.later(talk, saved["marker"], number, known, fresh)
    state = saved | terms | {"known": chat.state_of(talk) | {"doubts": [*doubts]}}
    return sent, Going(sent.text, state, number, going)


async def preview(ws, key, body, request):
    """Show current material even when the program cannot take a message."""
    return await preview_for(ws, request, body, _prepare, key)


async def preview_for(ws, request, body, prepare, *args):
    """Both chats still show their text when a harness is unavailable."""
    answer.local(request)
    account = code = None
    try:
        account = await answer.preview(ws, request, body.provider)
    except DomainError as error:
        if error.status != 409:
            raise
        code = error.code

    def build():
        """Close the read transaction before returning to the event loop."""
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            return prepare(ws, conn, *args, request, body, account, code)[0]

    return await asyncio.to_thread(build)


def _reserve(ws, key, body, request, message_id):
    """A second window cannot reuse the same preview or release a changed prompt."""
    with ws.db.transaction() as conn:
        shown, talk, setting, scope, marker, retry, going = _prepare(
            ws, conn, key, request, body, body.account
        )
        if code := shown["code"]:
            raise DomainError(409, code, shown["message"])
        if shown["digest"] != body.digest:
            conflict("What goes changed. Try again.")
        if not shown["allowed"]:
            raise permission.not_allowed()
        chats.save_settings(conn, key, setting)
        if body.message_id:
            parts = json.loads(
                conn.execute(
                    "SELECT parts FROM chat_messages WHERE id=?", (message_id,)
                ).fetchone()[0]
            )
            draft = parts[body.part]
            _count(talk, draft)
            draft["look_reason"] = "The check stopped."
            conn.execute(
                "UPDATE chat_messages SET checking=?,parts=? WHERE id=?",
                (body.part, encode(parts), message_id),
            )
            chats.record(conn, key, "chat_check_started", message_id)
            number = None
        else:
            if not shown["as_sent"] and not body.question_id:
                raise DomainError(422, "empty", "Write a message or choose a question on the form.")
            number = chats.reserve(
                conn,
                key,
                message_id,
                text=body.text,
                as_sent=shown["as_sent"],
                provider=body.provider,
                model=shown["model"],
                question_id=body.question_id,
                retry_id=retry["id"] if retry else None,
            )
        run = ai_runs.AiRun(
            purpose="chat",
            program=body.provider,
            subject=key,
            model=shown["model"],
            effort=shown["effort"],
        )
        return run, shown, talk, scope, marker, going, number


def _count(talk, item):
    """Count against the limit of the linked question in this preview."""
    most = next(
        (q.max_length for q in talk.questions if q.id == talk.messages[-1].question_id), None
    )
    checked = chat.check(item["text"], most)
    item.update(
        length=checked.length,
        over=checked.over,
        looked=False,
        marks=[mark._asdict() for mark in checked.marks],
    )


def _drafts(talk, text, marker):
    """Count all closed drafts locally. Only the last one gets an automatic second look."""
    parts = [part._asdict() for part in chat.parts(text)]
    last = None
    for index, item in enumerate(parts):
        if item["kind"] == "draft" and item["complete"]:
            _count(talk, item)
            item["look_reason"] = "Only the last draft is checked automatically."
            if _has_contacts(item["text"], talk.private):
                item["private"] = True
            last = index
    if last is None:
        return parts, None, None
    prompt, reason = _look(talk, parts[last]["text"], marker)
    parts[last]["look_reason"] = reason or "The check stopped."
    return parts, last if prompt else None, prompt


def _finish_look(conn, key, row, reply, reason, provider):
    """Save the check with the draft."""
    parts = json.loads(row["parts"])
    index = row["checking"]
    item = parts[index]
    local = chat.Checked(
        [chat.Mark(**mark) for mark in item["marks"]], item["length"], item["over"]
    )
    result = second_look.taken_in(local, item["text"], reply)
    item.update(
        looked=result.looked,
        checked_by=provider if result.looked else None,
        marks=[mark._asdict() for mark in result.marks],
        look_reason=None if result.looked else reason,
    )
    conn.execute(
        "UPDATE chat_messages SET parts=?,checking=NULL WHERE id=?", (encode(parts), row["id"])
    )
    chats.record(conn, key, "chat_checked" if result.looked else "chat_unchecked", row["id"])


async def _write(ws, request, answering, body, run, shown, talk, scope, marker, going, number):
    """Save each phase independently. A later retry of the same draft has another version.

    A talk that starts now begins at ``number``.
    """
    key, account = run.subject, shown["account"]
    message_id = body.message_id or answering.id
    web = {"kind": "web", "lines": talk.company_lines}
    # A later message does not repeat what the harness has.
    known = set(chat.ADDRESS.findall((going.first or going).sent if going else ""))
    known.update(line["url"] for line in talk.company_lines)
    kept = going and SavedTalk(
        ws.db, key, message_id, {"from": number} | going.state, shown["continues"]
    )

    def check(conn, ready, *, sending=True):
        """Check the row on each poll, the material before disclosure and acceptance, and the
        yes before anything more goes."""
        chats.check_active(conn, key, message_id, body.expected_version + 1)
        app = conn.execute(
            "SELECT * FROM applications WHERE id=? AND applied_at IS NULL", (key,)
        ).fetchone()
        if not app:
            raise InterruptedError
        if ready and (
            _context(ws, conn, app, run.program, account)[1] != scope
            or ai_runs.choice(conn, "chat", run.program) != (run.model, run.effort)
        ):
            conflict("What goes changed. Try again.")
        if ready and sending and not answer.allowed(conn, run.program, account):
            raise permission.not_allowed()

    def searching(conn, ready):
        """Switching off ends only the search. Even a quick off and on cancels this one."""
        check(conn, ready)
        if chats.current(conn, key)["version"] != body.expected_version + 1:
            raise InterruptedError
        if ready:
            # The web child now has the lock and a matching account.
            conn.execute(
                "UPDATE chat_messages SET parts=? WHERE id=?",
                (encode([web | {"status": "searching"}]), message_id),
            )

    def release(conn, ready):
        """Only the interval between the release and the receipt is uncertain."""
        check(conn, ready)
        if ready:
            chats.release(conn, key, message_id)
            kept.keep(conn)

    def save(snapshot):
        """Save the final marks and reserve the look in a single transaction."""
        state, text, code = snapshot["state"], snapshot["text"], snapshot["code"]
        text = chat.reply_text(text, known, state == "writing")
        parts, checking, prompt = [], None, None
        if state == "complete":
            parts, checking, prompt = _drafts(talk, text, marker)
        cleaned = chat.as_sent(text, talk.private, reply=True)
        if text and code in (
            "automation_paused",
            "unauthorized",
            "unavailable",
            "account_changed",
            "signed_out",
        ):
            state = "stopped"
        with ws.db.transaction() as conn:
            try:
                check(conn, state != "writing", sending=False)
            except InterruptedError:
                return None
            except DomainError:
                state, code = "stopped", "material_changed"
            if state == "complete":
                kept.keep(conn, answered=True)
            if web["lines"] or web.get("status"):
                parts.append(web)
            chats.save(
                conn,
                key,
                message_id,
                state=state,
                code=code,
                text=text,
                as_sent=cleaned,
                parts=parts,
                checking=checking,
            )
        return prompt if state == "complete" else None

    def finish(reply, reason):
        """A stop, restore, or newer turn wins over a late result."""
        with ws.db.transaction() as conn:
            try:
                check(conn, True, sending=False)
            except InterruptedError:
                return
            except DomainError:
                reply, reason = None, "What goes changed. Try again."
            row = conn.execute("SELECT * FROM chat_messages WHERE id=?", (message_id,)).fetchone()
            _finish_look(conn, key, row, reply, reason, run.program)

    async def write(writer, sent):
        """Never stream a possible search request."""
        async with asyncio.TaskGroup() as group:
            group.create_task(
                kept.run(writer, ws, request, run, account=account, sent=sent, check=release)
            )
            async for line in writer.events():
                snapshot = json.loads(line)
                if snapshot["state"] == "writing" and not chat.SEARCH.startswith(
                    snapshot["text"].strip()
                ):
                    await asyncio.to_thread(save, snapshot)
        return snapshot

    if body.message_id:
        prompt = shown["second_look"]
    else:
        snapshot = await write(answering, going.sent)
        if kept.lost(answering):
            going = going.first
            talk = replace(talk, messages=talk.messages[-1:])
            kept.start_again({"from": number} | going.state)
            snapshot = await write(answer.Answer(), going.sent)
        if (
            talk.search
            and snapshot["state"] == "complete"
            and snapshot["text"].strip() == chat.SEARCH
        ):
            web["status"], found = await chat_web.search(
                ws, request, run, shown, searching, talk.private
            )
            known.update(line["url"] for line in found)
            web["lines"] = [*talk.company_lines, *found]
            await asyncio.to_thread(save, {"state": "writing", "text": "", "code": None})
            sent = SEARCHED.format(
                marker=kept.state["marker"],
                web=chat.company_text(found)
                or "Nothing was found on the web, so use only what is here and say what remains unknown.",
                number=going.number,
            )
            snapshot = await write(answer.Answer(), sent)
        if snapshot["text"].strip() == chat.SEARCH:
            snapshot.update(text="", state="failed", code="unusable_answer")
        prompt = await asyncio.to_thread(save, snapshot)
    if prompt:
        look = answer.Answer()
        reply = await look.run(
            ws,
            request,
            run,
            account=account,
            sent=prompt,
            check=check,
            background=True,
            checking=True,
        )
        await asyncio.to_thread(
            finish, reply, look.problem or "The agent returned no usable check."
        )


async def send(ws, key, body, request, *, recheck=False):
    """Leave the child and its count with the service when the owner reloads the page."""
    answer.local(request)
    if recheck != bool(body.message_id):
        raise DomainError(422, "draft", "Choose a draft to check or send a message.")
    answering = answer.Answer()
    message_id = body.message_id or answering.id
    work = await asyncio.to_thread(_reserve, ws, key, body, request, message_id)
    tasks = ws.helper.answers
    task = asyncio.create_task(_write(ws, request, answering, body, *work))
    tasks[answering.id] = task
    task.add_done_callback(lambda _: tasks.pop(answering.id))
    return {"message_id": message_id, "version": body.expected_version + 1}


def snapshot(ws, key, message_id, request, *, stop_version=None):
    """Stop only the answer named by the owner. Its last published words stay readable."""
    stop = stop_version is not None
    with ws.db.transaction() if stop else ws.db.connect() as conn:
        if not stop:
            conn.execute("BEGIN")
        conversation.application(ws, conn, request, key, writing=stop)
        return conversation.message(chats.snapshot(conn, key, message_id, stop_version))
