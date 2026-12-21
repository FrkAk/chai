"""One owner-approved turn. The service keeps writing when the page closes."""

import asyncio
import json
from dataclasses import replace
from datetime import datetime

from .. import ai_runs
from ..access import GENERATION
from ..assistant import answer, detection
from ..assistant.cv_run import known_code
from ..career.outgoing import one_line, private_words, without
from ..common import check_version, encode, new_id, now
from ..dates import day_zone
from ..errors import DomainError, conflict, missing
from ..models import Question
from ..store import events
from ..store.db import STOP_CHAT
from ..store.idempotency import fingerprint
from . import chat, chat_web, conversation, inputs, second_look


def _context(ws, conn, app, provider, account):
    """Bind the permission to this application, account and material, independently of the turn."""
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
    permission = fingerprint(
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
    return talk, permission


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
    current = conversation.current(conn, key)
    check_version(current, body.expected_version)
    rows = conversation.messages(conn, key)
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
    talk, scope = _context(ws, conn, app, body.provider, account)
    model, effort = ai_runs.choice(conn, "chat", body.provider)
    permission = fingerprint(
        {"scope": scope, "company_lines": talk.company_lines, "model": model, "effort": effort}
    )
    retry = draft = None
    for person, reply in zip(rows[::2], rows[1::2], strict=True):
        delivered = conversation.delivery(person)
        if not delivered:
            if (
                not body.message_id
                and (person["text"], person["question_id"]) == (body.text, body.question_id)
                and (not body.retry_id or body.retry_id == person["id"])
            ):
                if delivered is False:
                    retry = person
                elif not code:
                    conflict("Chai does not know whether this message arrived.")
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
        if len(talk.messages) >= 60:
            code = code or "chat_full"
        text = chat.as_sent(retry["as_sent"] if retry else body.text, talk.private)
        talk.messages.append(chat.Message("person", text, body.question_id))
    setting = conversation.settings(current)
    talk = replace(talk, search=setting["on"] and not draft)
    search_text = "" if draft else chat_web.question(talk)
    notice = None
    if not draft and body.provider == "codex" and not ws.demo:
        try:
            notice = ws.ai.web_notice("codex")
        except OSError:
            if talk.search:
                code = code or "unavailable"
    search_model, search_effort = ai_runs.choice(conn, "web_search", body.provider)
    disclosure = {"permission": permission, "notice": notice, "question": chat_web.QUESTION}
    # Existing permissions already cover searches that use the writer's model and effort.
    if (search_model, search_effort) != (model, effort):
        disclosure.update(model=search_model, effort=search_effort)
    web = fingerprint(disclosure)
    allowed = setting["chat"] == permission and (not talk.search or setting.get("web") == web)
    marker = fingerprint(
        {
            "permission": permission,
            "version": current["version"],
            "messages": talk.messages,
            "answer": body.message_id,
            "part": body.part,
            "retry": body.retry_id,
        }
    )[:32]
    sent = chat.Sent("", 0, False) if draft else chat.question(talk, marker)
    look_marker = fingerprint({"look": marker})[:32]
    look, reason = _look(talk, draft["text"] if draft else "(the last complete draft)", look_marker)
    if draft and not look:
        conflict(reason)
    digest = fingerprint(
        {
            "permission": permission,
            "sent": sent.text,
            "web": web if talk.search else None,
            "search_text": search_text,
            "look": look,
            "code": code,
        }
    )
    shown = {
        "account": account,
        "code": code,
        "model": model,
        "effort": effort,
        "digest": digest,
        "sent": sent.text,
        "second_look": look,
        "as_sent": text,
        "ad_cut": sent.ad_cut,
        "left_out": sent.left_out,
        "allowed": not code and allowed,
        "search": talk.search,
        "search_model": search_model,
        "search_effort": search_effort,
        "search_text": search_text,
        "notice": notice,
    }
    # Stop follows each turn. A draft check shows only its own text and grants nothing for later.
    setting["turn"] = current["version"] + 1
    if sent.text:
        setting["chat"] = permission
        if talk.search:
            setting["web"] = web
    return shown, talk, setting, scope, (marker, look_marker if look else None), retry


async def preview(ws, key, body, request):
    """Show current material even when the program cannot take a message."""
    answer.local(request)
    account = code = None
    try:
        if body.provider == "codex":
            account = await answer.codex_account(ws, request)
        else:
            await asyncio.to_thread(answer._allowed, ws, request)
            login = await asyncio.to_thread(detection.probe, "claude", details=True)
            if login["state"] == "signed_in" and login.get("account"):
                account = login["account"]
            else:
                code = known_code(login["state"])
                if code == "unusable_answer":
                    code = "login_check_failed"
    except DomainError as error:
        if error.status != 409:
            raise
        code = error.code

    def build():
        """Close the read transaction before returning to the event loop."""
        with ws.db.connect() as conn:
            conn.execute("BEGIN")
            return _prepare(ws, conn, key, request, body, account, code)[0]

    return await asyncio.to_thread(build)


def _reserve(ws, key, body, request, message_id):
    """A second window cannot reuse the same preview or release a changed prompt."""
    with ws.db.transaction() as conn:
        shown, talk, permission, scope, marker, retry = _prepare(
            ws, conn, key, request, body, body.account
        )
        if code := shown["code"]:
            message = {
                "sent": "You can only read this conversation after sending.",
                "chat_full": "You wrote 30 messages. Delete the talk to ask another question.",
            }
            raise DomainError(409, code, message.get(code) or answer.MESSAGES[code])
        if shown["digest"] != body.digest:
            conflict("What goes changed. Read the text again.")
        if not shown["allowed"] and not body.allow:
            raise DomainError(
                409, "permission", "Read what goes and allow this conversation first."
            )
        conversation.save_settings(conn, key, permission)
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
            _refresh_kept(conn, key, message_id, body.part, draft)
        else:
            if not shown["as_sent"] and not body.question_id:
                raise DomainError(422, "empty", "Write a message or choose a question on the form.")
            if retry:
                conn.execute(
                    "DELETE FROM chat_messages WHERE application_id=? AND number IN (?,?)",
                    (key, retry["number"], retry["number"] + 1),
                )
            number = conn.execute(
                "SELECT coalesce(max(number),0)+1 FROM chat_messages WHERE application_id=?", (key,)
            ).fetchone()[0]
            common = (key, now(), body.provider, shown["model"], body.question_id)
            conn.executemany(
                "INSERT INTO chat_messages(id,number,by,text,as_sent,state,code,application_id,created_at,provider,model,question_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        retry["id"] if retry else new_id(),
                        number,
                        "person",
                        body.text,
                        shown["as_sent"],
                        "complete",
                        "not_delivered",
                        *common,
                    ),
                    (message_id, number + 1, "chai", "", "", "writing", None, *common),
                ],
            )
        events.record(
            conn,
            "chat_check_started" if body.message_id else "chat_started",
            application_id=key,
            job_id=events.application_job(conn, key),
            payload={"message_id": message_id},
        )
        run = ai_runs.AiRun(
            purpose="chat",
            program=body.provider,
            subject=key,
            model=shown["model"],
            effort=shown["effort"],
        )
        return run, shown, talk, scope, marker


def _count(talk, item):
    """Count against the limit of the linked question in this approved preview."""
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


def _refresh_kept(conn, key, message_id, index, item):
    """Leave other drafts and answers edited since Keep alone."""
    kept = json.loads(conversation.current(conn, key)["kept"])
    answers = conn.execute("SELECT answers FROM applications WHERE id=?", (key,)).fetchone()[0]
    for question, text in json.loads(answers).items():
        digest = fingerprint({"question": question, "answer": text})
        saved = kept.get(digest)
        if (
            saved
            and saved["message_id"] == message_id
            and saved["part"] == index
            and text == item["text"]
        ):
            kept[digest] = conversation.warning(message_id, index, item)
    conn.execute("UPDATE chats SET kept=? WHERE application_id=?", (encode(kept), key))


def _finish_look(conn, key, row, reply, reason, provider):
    """Save the check with the draft and only with still-matching kept answers."""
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
    if result.looked:
        _refresh_kept(conn, key, row["id"], index, item)
    events.record(
        conn,
        "chat_checked" if result.looked else "chat_unchecked",
        application_id=key,
        job_id=events.application_job(conn, key),
        payload={"message_id": row["id"]},
    )


async def _write(ws, request, answering, body, run, shown, talk, scope, markers):
    """Save each phase independently. A later retry of the same draft has another version."""
    key, account = run.subject, shown["account"]
    chat_marker, marker = markers
    message_id = body.message_id or answering.id
    web = {"kind": "web", "lines": talk.company_lines}
    known = set(chat.ADDRESS.findall(shown["sent"]))
    known.update(line["url"] for line in talk.company_lines)

    def check(conn, ready):
        """Check the row on each poll and the material before disclosure and acceptance."""
        app = conn.execute(
            "SELECT a.* FROM applications a JOIN chat_messages m ON a.id=m.application_id "
            "JOIN chats c ON c.application_id=a.id WHERE m.id=? AND json_extract(c.permission,'$.turn')=? "
            "AND (m.state='writing' OR m.checking IS NOT NULL) AND a.applied_at IS NULL",
            (message_id, body.expected_version + 1),
        ).fetchone()
        if not app:
            raise InterruptedError
        if ready and (
            _context(ws, conn, app, run.program, account)[1] != scope
            or ai_runs.choice(conn, "chat", run.program) != (run.model, run.effort)
        ):
            conflict("What goes changed. Read the text again.")

    def searching(conn, ready):
        """Switching off ends only the search. Even a quick off and on cancels this one."""
        check(conn, ready)
        if conversation.current(conn, key)["version"] != body.expected_version + 1:
            raise InterruptedError
        if ready:
            # The web child now has the lock, a matching account and permission to send.
            conn.execute(
                "UPDATE chat_messages SET parts=? WHERE id=?",
                (encode([web | {"status": "searching"}]), message_id),
            )

    def release(conn, ready):
        """Only the interval between permission to send and the receipt is uncertain."""
        check(conn, ready)
        if ready:
            conn.execute(
                "UPDATE chat_messages SET code=NULL WHERE application_id=? "
                "AND number=(SELECT number-1 FROM chat_messages WHERE id=?)",
                (key, message_id),
            )

    def delivered():
        """Only the child's completed write makes this pair part of later prompts."""
        ws.db.execute(
            "UPDATE chat_messages SET delivered=1 WHERE application_id=? "
            "AND number=(SELECT number-1 FROM chat_messages WHERE id=?)",
            (key, message_id),
        )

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
                check(conn, state != "writing")
            except InterruptedError:
                return None
            except DomainError:
                state, code = "stopped", "material_changed"
            if state == "stopped":
                # Keep only the last published snapshot, including any sources.
                prompt = None
                conn.execute(
                    "UPDATE chat_messages SET state='stopped',code=? WHERE id=?", (code, message_id)
                )
            else:
                if web["lines"] or web.get("status"):
                    parts.append(web)
                conn.execute(
                    "UPDATE chat_messages SET text=?,as_sent=?,state=?,code=?,parts=?,checking=? WHERE id=?",
                    (text, cleaned, state, code, encode(parts), checking, message_id),
                )
            if state != "writing":
                events.record(
                    conn,
                    "chat_" + state,
                    application_id=key,
                    job_id=events.application_job(conn, key),
                    payload={"message_id": message_id},
                )
        return prompt

    def finish(reply, reason):
        """A stop, restore, or newer turn wins over a late result."""
        with ws.db.transaction() as conn:
            try:
                check(conn, True)
            except InterruptedError:
                return
            except DomainError:
                reply, reason = None, "What goes changed. Read the text again."
            row = conn.execute("SELECT * FROM chat_messages WHERE id=?", (message_id,)).fetchone()
            _finish_look(conn, key, row, reply, reason, run.program)

    async def write(writer, sent, first):
        """Only the first answer delivers a message. Never stream a possible search request."""
        async with asyncio.TaskGroup() as group:
            group.create_task(
                writer.run(
                    ws,
                    request,
                    run,
                    account=account,
                    sent=sent,
                    check=release if first else check,
                    background=True,
                    on_sent=delivered if first else None,
                )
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
        snapshot = await write(answering, shown["sent"], True)
        if (
            talk.search
            and snapshot["state"] == "complete"
            and snapshot["text"].strip() == chat.SEARCH
        ):
            web["status"], found = await chat_web.search(
                ws, request, run, shown, searching, talk.private
            )
            # Keep the approved omissions even though the search instruction now drops out.
            sent = shown["sent"].replace(chat.SEARCH_RULE, "", 1)
            extra = chat.company_text(found, chat_marker)
            if len(sent) + len(extra) > chat.MOST:
                web["status"] = "failed"
                found = []
            if found:
                form = f"{chat_marker} questions on the form"
                sent = sent.replace(form, extra + form, 1)
                known.update(line["url"] for line in found)
                talk = replace(talk, company_lines=[*talk.company_lines, *found])
            else:
                sent = shown["sent"].replace(
                    chat.SEARCH_RULE,
                    "Nothing was found on the web, so use only what is here and say what remains unknown.\n",
                    1,
                )
            web["lines"] = talk.company_lines
            await asyncio.to_thread(save, {"state": "writing", "text": "", "code": None})
            snapshot = await write(answer.Answer(), sent, False)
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
        app = conversation.application(ws, conn, request, key, writing=stop)
        if stop:
            check_version(conversation.current(conn, key), stop_version)
        if (
            stop
            and conn.execute(
                STOP_CHAT + " AND id=? AND application_id=?",
                (message_id, key),
            ).rowcount
        ):
            events.record(
                conn,
                "chat_stopped",
                application_id=key,
                job_id=app["job_id"],
                payload={"message_id": message_id},
            )
        row = conn.execute(
            "SELECT * FROM chat_messages WHERE id=? AND application_id=? AND by='chai'",
            (message_id, key),
        ).fetchone()
        if not row:
            missing("Answer")
        return conversation.message(row)
