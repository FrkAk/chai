"""One application's messages and the drafts the owner chose to keep on its form."""

import json

from pydantic import ValidationError

from ..access import check_owner
from ..assistant.answer import failure
from ..common import check_version, encode, get_row, new_id
from ..errors import DomainError, conflict, invalid
from ..models import ApplicationPatch, Question
from ..store import chats, events
from ..store.idempotency import fingerprint
from ..web_lines import source_url
from . import chat
from .saved_talk import new_talk


def application(ws, conn, request, key, *, writing=False):
    """Only the owner can read a talk. A sent application is closed for writing."""
    check_owner(ws, conn, request, "open this conversation")
    row = get_row(conn, "applications", key, "Application")
    if writing and row["applied_at"]:
        raise DomainError(409, "sent", "You can only read this conversation after sending.")
    return row


def settings(row):
    """The search switch starts on."""
    return json.loads(row["permission"]) if row["permission"] else {"on": True}


def switch(ws, key, body, request):
    """Change this talk only. A change during a search ends that search."""
    with ws.db.transaction() as conn:
        app = application(ws, conn, request, key, writing=True)
        row = chats.current(conn, key)
        check_version(row, body.expected_version)
        chats.save_settings(conn, key, settings(row) | {"on": body.search})
        events.record(conn, "chat_search_changed", job_id=app["job_id"], application_id=key)
    return read(ws, key, request)


def evidence(parts):
    """The last record holds web lines outside the numbered drafts."""
    return parts[-1] if parts and parts[-1]["kind"] == "web" else {}


def message(row):
    """Show only the words between draft marks, even during a partial answer."""
    data = dict(row)
    del data["chat_key"]
    data["parts"] = json.loads(row["parts"])
    checking = data.pop("checking")
    web = evidence(data["parts"])
    if web:
        data["parts"].pop()
    data["search_state"] = web.get("status")
    if data["state"] != "writing" and data["search_state"] == "searching":
        data["search_state"] = None
    data["sources"] = list(
        dict.fromkeys(line["url"] for line in web.get("lines", []) if source_url(line["url"]))
    )
    if row["by"] == "person":
        data["delivered"] = chats.delivery(row)
        data["code"] = None
    else:
        data["delivered"] = None
        data["as_sent"] = None
        text = data.pop("text")
        if code := data["code"]:
            reason = (
                "What goes changed. Try again."
                if code == "material_changed"
                else failure(data["provider"], code)
            )
            data["message"] = f"Stopped. {reason}" if data["state"] == "stopped" else reason
        if not data["parts"]:
            data["parts"] = [part._asdict() for part in chat.parts(text)]
        for index, part in enumerate(data["parts"]):
            part.pop("private", None)
            part["checking"] = index == checking
            if part["checking"]:
                part.pop("look_reason", None)
            part.setdefault("looked", False)
    return data


def read(ws, key, request):
    """Name a kept draft only while that exact answer stands on the form, including after Undo."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        app = application(ws, conn, request, key)
        talk = chats.current(conn, key)
        rows = chats.messages(conn, key)
        kept = json.loads(talk["kept"])
        answers = {}
        for question, text in json.loads(app["answers"]).items():
            digest = fingerprint({"question": question, "answer": text})
            if item := kept.get(digest):
                answers[question] = {"message_id": item["message_id"], "part": item["part"]}
        return {
            "version": talk["version"],
            "search": settings(talk)["on"],
            "read_only": bool(app["applied_at"]),
            "messages": [message(row) for row in rows],
            "new_talk": new_talk(settings(talk).get("talk"), rows),
            "kept": answers,
        }


def clear(ws, key, version, request):
    """Forget the talk, leaving the answers on the form alone."""
    with ws.db.transaction() as conn:
        application(ws, conn, request, key, writing=True)
        chats.clear(conn, key, version)
    return {"deleted": True}


def draft_at(row, index):
    """Keep or check only a closed draft of a finished answer."""
    parts = json.loads(row["parts"]) if row and row["state"] == "complete" else []
    if (
        not 0 <= index < len(parts)
        or parts[index]["kind"] != "draft"
        or not parts[index]["complete"]
    ):
        conflict("Choose a finished draft.")
    if row["checking"] == index:
        conflict("Wait for the check or stop it first.")
    return parts[index]


def keep(ws, key, body, request):
    """Put the stored words on the form and remember their draft in the same versioned change."""
    with ws.db.transaction() as conn:
        app = application(ws, conn, request, key, writing=True)
        check_version(app, body.expected_version)
        row = conn.execute(
            "SELECT * FROM chat_messages WHERE application_id=? AND id=? AND by='chai'",
            (key, body.message_id),
        ).fetchone()
        draft = draft_at(row, body.part)
        answers = json.loads(app["answers"])
        questions = json.loads(app["questions"])
        question = body.question_id
        if bool(question) == bool(body.label):
            raise DomainError(422, "question", "Choose a question or write a new one.")
        if body.label:
            question = new_id()
            questions.append(Question(id=question, label=body.label).model_dump())
        if answers.get(question) is not None and not body.replace:
            raise DomainError(409, "has_answer", "This question has an answer. Replace it?")
        answers[question] = draft["text"]
        try:
            change = ApplicationPatch(
                expected_version=app["version"], questions=questions, answers=answers
            )
        except ValidationError as error:
            raise invalid(error) from None
        saved = ws.update_application(key, change, connection=conn)
        kept = json.loads(chats.current(conn, key)["kept"])
        digest = fingerprint({"question": question, "answer": draft["text"]})
        kept[digest] = {"message_id": body.message_id, "part": body.part}
        conn.execute("UPDATE chats SET kept=? WHERE application_id=?", (encode(kept), key))
        return saved
