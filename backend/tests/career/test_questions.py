"""What chai asks about Profile: which gaps are worth it, and what becomes of an answer."""

import json

import pytest

from chai.career import EntryUpdate, HighlightUpdate
from preparation_fixtures import review
from web.test_owner_fields import forbidden, ok, rest

MIRA = [
    {
        "title": "Robotics Engineer",
        "kind": "experience",
        "highlights": ["Built a gripper.", "Improved the grasp.", "Tested it.", "Trained a team."],
        "questions": [
            {"order": 2, "why": "Show the team size.", "question": "Who worked with you?"},
            {"order": 0, "highlight": 1, "why": "Show the change.", "question": "What changed?"},
            {
                "order": 3,
                "highlight": 1,
                "why": "Explain the test.",
                "question": "How did you test it?",
            },
        ],
    },
    {
        "title": "Technician",
        "kind": "experience",
        "questions": [{"order": 1, "why": "Describe the role.", "question": "What did you build?"}],
    },
]


@pytest.fixture
def career(app):
    return app.state.career


def bring(client, entries):
    """The owner imports an old CV, and the entries are returned by their title."""
    items = client.post("/api/v1/career/import", json={"entries": entries}).json()["items"]
    return {item["title"]: item for item in items}


def asked(client):
    """What chai asks now."""
    path = "/api/v1/workspace/context?include=questions"
    return client.get(path).json()["questions"]


def saved(client, item):
    """What came of one item."""
    body = client.post("/api/v1/career/highlights/batch", json={"items": [item]}).json()
    return body["items"][0]


SEEN = ("career_id", "career_version", "highlight_id", "highlight_version")


def answer(client, question, said="line", at=None, **more):
    """The owner answers a question as they read it, for the entry ``at`` if it names none."""
    given = {"question": question["id"], "said": said}
    given |= {field: question.get(field) for field in SEEN}
    if at:
        given |= {"career_id": at["id"], "career_version": at["version"]}
    return saved(client, {"answer": given, **more})


@pytest.mark.parametrize("position", [None, 2**63 - 1])
def test_the_reading_sets_the_order_and_a_retry_keeps_each_question_once(client, career, position):
    """The same fact can have two questions, with another job between them."""
    body = {
        "entries": [
            item | {"idempotency_key": "import-key-" + str(i)} for i, item in enumerate(MIRA)
        ],
        "looking_for": ["Work in a lab."],
    }
    if position is not None:
        body["entries"][0]["position"] = position
    for _ in range(2):
        response = client.post("/api/v1/career/import", json=body)
        assert response.status_code < 300, response.text
    first, second, third, last = asked(client)
    assert [q["question"] for q in asked(client)] == [
        "What changed?",
        "What did you build?",
        "Who worked with you?",
        "How did you test it?",
    ]
    assert first["highlight_id"] == last["highlight_id"]
    assert first["career_id"] == third["career_id"] != second["career_id"]
    assert json.loads(
        career.db.one("SELECT items FROM preference_sections WHERE section='looking_for'")["items"]
    ) == [{"text": "Work in a lab."}]
    career.delete_highlight(first["highlight_id"], 1)
    assert asked(client) == [second, third]
    career.delete_entry(second["career_id"], 1)
    assert asked(client) == [third]
    assert (
        career.db.one("SELECT count(*) FROM settings WHERE key GLOB 'cv_questions:*'")["count(*)"]
        == 1
    )


def test_manual_entries_do_not_make_questions(client):
    """A short entry and a line without numbers stay as written."""
    bring(client, [{"kind": "experience", "title": "Nurse", "highlights": ["Made rounds."]}])
    assert not asked(client)


def test_an_answer_becomes_a_checked_line_at_its_job(client, career):
    """It says where it comes from, and chai asks no more."""
    job = bring(client, MIRA)["Robotics Engineer"]
    review(career, "entry", job, "visible", True)
    question = asked(client)[2]
    text = "Wrote the driver of the gripper in C++, used in every picking cell"
    kept = answer(client, question, text=text)
    assert kept["ok"], kept
    line = career.get_highlight(kept["id"])
    assert (line["text"], line["approved"]) == (text, True)
    assert line["career_id"] == job["id"] == question["career_id"]
    origin = line["metadata"]["origin"]
    assert origin == {
        "from": "question",
        "asked": "cv",
        "by": "owner",
        "on": line["created_at"][:10],
    }
    assert question["id"] not in [other["id"] for other in asked(client)]
    # The answer was lost on its way: the same line again is the same line.
    assert answer(client, question, text=text)["id"] == line["id"]
    refused = answer(client, question, text="Something else")["error"]
    assert refused["status"] == 409 and "answered already" in refused["message"]
    assert career.get_highlight(line["id"]) == line


def test_a_better_line_takes_the_place_of_the_vague_one(client, career):
    """The answer is meant for the words that the question quotes, and for no others."""
    job = bring(client, MIRA)["Robotics Engineer"]
    question = asked(client)[0]
    old = career.get_highlight(question["highlight_id"])
    text = "Improved the grasp success rate with a new model of the gripper"
    kept = career.get_highlight(answer(client, question, text=text)["id"])
    assert (kept["id"], kept["text"], kept["approved"]) == (old["id"], text, True)
    # The new line has no number either, but chai asks once.
    assert question["id"] not in [one["id"] for one in asked(client)]
    lines = career.list_highlights(career_id=job["id"], summary=False)["items"]
    assert len(lines) == 4 and text in [line["text"] for line in lines]


def renamed(career, question):
    """The job is at another employer now."""
    entry = career.get_entry(question["career_id"])
    value = EntryUpdate(expected_version=entry["version"], organization="Nebelhorn")
    career.update_entry(entry["id"], value)


def reworded(career, question):
    """The line that the question quotes says something else now."""
    career.update_highlight(
        question["highlight_id"], HighlightUpdate(expected_version=1, text="Newer words")
    )


def moved(career, question):
    """The line stands at the other job now."""
    (other,) = (
        entry["id"]
        for entry in career.list_entries(kind="experience")["items"]
        if entry["id"] != question["career_id"]
    )
    value = HighlightUpdate(expected_version=1, career_id=other)
    career.update_highlight(question["highlight_id"], value)


@pytest.mark.parametrize("change", [renamed, reworded, moved])
@pytest.mark.parametrize("said", ["line", "no"])
def test_an_answer_is_kept_only_for_what_the_person_read(client, career, change, said):
    """Another employer, other words or another job: it counts once that was read."""
    bring(client, MIRA)
    question = asked(client)[0]
    change(career, question)
    before = career.list_highlights(summary=False)["items"]
    words = {"text": "Rebuilt the gripper"} if said == "line" else {}
    refused = answer(client, question, said, **words)["error"]
    assert refused["status"] == 409, refused
    assert career.list_highlights(summary=False)["items"] == before
    line = career.get_highlight(question["highlight_id"])
    entry = career.get_entry(line["career_id"])
    seen = (entry["id"], entry["version"], line["id"], line["version"])
    now = question | dict(zip(SEEN, seen, strict=True))
    assert now != question
    assert answer(client, now, said, **words)["ok"]


@pytest.mark.parametrize("said", ["no", "dont_know"])
def test_no_and_i_do_not_know_are_remembered_and_can_be_taken_back(client, app, career, said):
    """Neither changes Profile, and the change log omits the question."""
    bring(client, MIRA)
    question = asked(client)[2]
    lines = career.list_highlights()["total"]
    assert answer(client, question, said)["ok"]
    assert answer(client, question, said)["ok"]
    assert career.list_highlights()["total"] == lines
    assert question not in asked(client)
    payload = app.state.workspace.db.one(
        "SELECT payload FROM events WHERE kind='career_question_answered'"
    )["payload"]
    assert json.loads(payload) == {"asked": "cv", "said": said}
    assert answer(client, question, "ask_again")["ok"]
    assert question in asked(client)


def test_a_line_that_was_taken_out_is_no_answer(client, career):
    """chai may ask again once the line is gone."""
    bring(client, MIRA)
    question = asked(client)[2]
    line = answer(client, question, text="Wrote a driver")
    assert question not in asked(client)
    career.delete_highlight(line["id"], line["version"])
    assert question in asked(client)


def test_a_text_and_an_answer_have_to_fit(client):
    """A line needs its words, and a no has none."""
    bring(client, MIRA)
    question = asked(client)[2]
    for said, more in (
        ("line", {}),
        ("line", {"text": " "}),
        ("no", {"text": "Words"}),
        ("line", {"text": "Words", "always_include": True}),
        ("line", {"text": "Words", "career_id": question["career_id"]}),
    ):
        assert answer(client, question, said, **more)["error"]["code"] == "answer"
    assert answer(client, question, text="Sürücüyü yazdım.")["ok"]


@pytest.fixture
def owner(mcp, owner_token):
    """The owner's client beside a program: an app runs its MCP server once."""
    mcp.client.headers.update(owner_token["headers"])
    return mcp.client


def test_a_program_adds_an_unchecked_answer_and_cannot_see_a_hidden_fact(owner, mcp, career):
    """An agent never replaces the owner's line or sees a question about a hidden line."""
    bring(owner, MIRA)
    question = asked(owner)[0]
    given = {field: question[field] for field in SEEN}
    item = {"answer": {"question": question["id"], **given}, "text": "Tested a new gripper."}
    obsolete = item | {"answer": item["answer"] | {"language": "en"}}
    _, error = mcp.call("highlights_save", {"items": [obsolete]})
    assert error and question in asked(owner)
    (kept,) = ok(mcp.call("highlights_save", {"items": [item]}))["items"]
    assert not career.get_highlight(kept["id"])["approved"]
    line = career.get_highlight(question["highlight_id"])
    assert line["text"] == "Improved the grasp."
    review(career, "highlight", line, "hidden", True)
    result = ok(mcp.call("workspace_context", {"include": ["questions"]}))
    assert "How did you test it?" not in json.dumps(result)


def test_a_program_cannot_tell_a_hidden_answer_from_none(owner, mcp, career):
    """The owner answered about a job and its line, and hid the job. For a program
    each of these keys is as good as one that never was, and it changes none."""
    job = bring(owner, MIRA[:1])["Robotics Engineer"]
    answered = asked(owner)
    for question in answered:
        assert answer(owner, question, "no")["ok"]
    review(career, "entry", job, "hidden", True)

    def told(key, given):
        """What the program hears about a question."""
        item = {"answer": {"question": key, **given}}
        if given["said"] == "line":
            item["text"] = "Words"
        return ok(mcp.call("highlights_save", {"items": [item]}))["items"]

    for question in answered:
        never = question["id"].partition(":")[0] + ":never"
        for said in ("no", "dont_know", "line", "ask_again"):
            for seen in ({}, {field: question[field] for field in SEEN}):
                given = {"said": said, **seen}
                heard = told(question["id"], given)
                assert heard == told(never, given)
                assert heard[0]["ok"] is (said == "ask_again")
    log = ok(mcp.call("changes_list", {"limit": 200}))
    assert "career_question_answered" not in json.dumps(log)
    review(career, "entry", career.get_entry(job["id"]), "visible", True)
    for question in answered:
        assert answer(owner, question, "no")["ok"]
        assert answer(owner, question, "dont_know")["error"]["status"] == 409


def test_a_program_answers_beside_a_hidden_line(owner, mcp, career):
    """The owner's line is hidden, so the program may ask. It hears nothing of the line, chai
    remembers what it said, and the owner's answer stays."""
    job = bring(owner, MIRA)["Robotics Engineer"]
    question = asked(owner)[2]
    line = answer(owner, question, at=job, text="Wrote a parser")
    review(career, "highlight", career.get_highlight(line["id"]), "hidden", True)

    def program(said):
        given = {"question": question["id"], "said": said, **{key: question[key] for key in SEEN}}
        return ok(mcp.call("highlights_save", {"items": [{"answer": given}]}))["items"][0]["ok"]

    def is_open():
        context = ok(mcp.call("workspace_context", {"include": ["questions"]}))
        return question["id"] in [one["id"] for one in context["questions"]]

    assert is_open()
    assert program("no") and not is_open()
    assert not program("dont_know")
    assert program("ask_again") and is_open()
    assert program("no")
    # For the owner it is answered by their own line.
    refused = answer(owner, question, "no")["error"]
    assert refused["status"] == 409 and "answered already" in refused["message"]


def test_only_chai_and_the_owner_say_where_a_line_comes_from(owner, mcp, career):
    """A program that writes other metadata keeps what stands there."""
    job = bring(owner, MIRA)["Robotics Engineer"]
    made_up = {"from": "question", "by": "owner"}
    new = {"career_id": job["id"], "text": "Made up", "metadata": {"origin": made_up}}
    response = rest(mcp, mcp.token, "POST", "/career/highlights", new)
    forbidden(response.json()["error"])
    kept = answer(owner, asked(owner)[2], text="Wrote a driver")
    line = career.get_highlight(kept["id"])
    item = {"highlight_id": line["id"], "expected_version": line["version"]}
    (refused,) = ok(
        mcp.call("highlights_save", {"items": [item | {"metadata": {"origin": made_up}}]})
    )["items"]
    forbidden(refused["error"])
    (saved,) = ok(mcp.call("highlights_save", {"items": [item | {"metadata": {"rank": 1}}]}))[
        "items"
    ]
    assert saved["ok"]
    assert career.get_highlight(line["id"])["metadata"] == line["metadata"] | {"rank": 1}


def test_undo_restores_only_open_questions_in_reading_order(client):
    """A second fact keeps its place between the restored questions."""
    first = MIRA[0]
    other = {"order": 1, "question": "Which team?", "why": "Name it.", "highlight": 3}
    bring(
        client,
        [first | {"questions": [*first["questions"], other, other | {"highlight": 1, "order": 4}]}],
    )
    before = asked(client)
    assert answer(client, before[-1], "no")["ok"]
    line = before[0]
    path = "/api/v1/career/highlights"
    removed = client.delete(f"{path}/{line['highlight_id']}?expected_version=1").json()
    assert asked(client) == before[1:3]
    restored = (
        client.post(
            path,
            json={
                "career_id": line["career_id"],
                "text": "Improved the grasp.",
                "cv_questions": removed.get("cv_questions", []),
            },
        )
        .raise_for_status()
        .json()
    )
    assert [q["question"] for q in asked(client)] == [q["question"] for q in before[:-1]]
    assert asked(client)[0]["highlight_id"] == restored["id"]
