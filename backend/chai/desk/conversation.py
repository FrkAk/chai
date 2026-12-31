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


def application(ws, conn, request, key, *, writing=False):
    """Only the owner can read a talk. A sent application is closed for writing."""
    check_owner(ws, conn, request, "open this conversation")
    row = get_row(conn, "applications", key, "Application")
    if writing and row["applied_at"]:
        raise DomainError(409, "sent", "You can only read this conversation after sending.")
    return row


def settings(row):
    """The search switch starts on. Only a separate grant allows a request."""
    return json.loads(row["permission"]) if row["permission"] else {"chat": "", "on": True}


def switch(ws, key, body, request):
    """Change this talk only. A change during a search withdraws that run's permission."""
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
                "What goes changed. Read the text again."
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
    """Show a kept draft only while that exact answer stands on the form, including after Undo."""
    with ws.db.connect() as conn:
        conn.execute("BEGIN")
        app = application(ws, conn, request, key)
        talk = chats.current(conn, key)
        kept = json.loads(talk["kept"])
        answers = {}
        for question, text in json.loads(app["answers"]).items():
            digest = fingerprint({"question": question, "answer": text})
            if item := kept.get(digest):
                for mark in item["marks"]:
                    mark["text"] = text[mark["start"] : mark["end"]]
                answers[question] = item
        return {
            "version": talk["version"],
            "search": settings(talk)["on"],
            "read_only": bool(app["applied_at"]),
            "messages": [message(row) for row in chats.messages(conn, key)],
            "kept": answers,
        }


def clear(ws, key, version, request):
    """Forget the talk and its permission, leaving the form and its warnings alone."""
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


def warning(message_id, index, draft):
    """Undo can bring back an earlier answer. Retain its ranges without its words."""
    return {
        "message_id": message_id,
        "part": index,
        "looked": draft["looked"],
        "marks": [{k: v for k, v in mark.items() if k != "text"} for mark in draft["marks"]],
    }


def keep(ws, key, body, request):
    """Keep the stored words and their marks in the same versioned form change."""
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
        kept[digest] = warning(body.message_id, body.part, draft)
        conn.execute("UPDATE chats SET kept=? WHERE application_id=?", (encode(kept), key))
        return saved
