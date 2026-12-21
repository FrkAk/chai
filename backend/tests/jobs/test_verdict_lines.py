"""An answer about a job keeps no text of Profile, and shows it only to who may read Profile."""

import json
from datetime import date

import pytest

from answers import answered, person_version
from chai.actors import OWNER, acting_as
from chai.career import CareerImport, background as career_background
from chai.career.background import numbered, take_out, view
from chai.demo.postings import NOTHING_STATED
from chai.jobs.judging.person import person, search_lines, went
from chai.models import JobJudge

BILLING = "Built the billing of a bicycle shop."
NOTE = "Billing for a shop since 2024"
REASON = "You built billing before, and this is billing."
TOTAL = "Regular work, without internships and student jobs: "
WISH = "Payments work"
POSTING = "You build our billing. You talk to our customers."


@pytest.fixture
def cv(app):
    """The id of the line on billing in the profile of an owner who said what they look for."""
    entry = {
        "kind": "experience",
        "title": "Engineer",
        "organization": "Example Works",
        "dates": {"kind": "period", "start": "2024-01", "current": True},
        "highlights": [BILLING],
        "skills": ["Python"],
    }
    with acting_as(OWNER):
        app.state.career.import_entries(CareerImport(entries=[entry]))
        items = [{"text": WISH}]
        app.state.preferences.update_preferences(
            "looking_for", {"expected_version": 0, "items": items}
        )
    return app.state.workspace.db.one("SELECT id FROM claims")["id"]


@pytest.fixture
def job(app, cv, mcp):
    """The id of a job that a connected program judged with the billing line and the wish."""
    ws = app.state.workspace
    job = ws.ingest_job({"title": "Engineer", "company": "Shop", "posting": POSTING})
    context, _ = mcp.call("workspace_context", {"include": ["background"]})
    lines = numbered(context["background"])
    total = next(n for n, line in lines.items() if TOTAL in line)
    billing = next(n for n, line in lines.items() if line == BILLING)
    [wish] = context["job_lines"]
    assert wish == f"{max(lines) + 1} {WISH}"
    answer = answered(
        "fits",
        ("You build our billing", "yes", billing, NOTE),
        ("You talk to our customers", "yes", max(lines) + 1, "Said so themselves"),
        ("our customers", "yes"),
        ("Your bicycle shop", "yes", total, "Years of billing"),
        reason=REASON,
    )
    answer["check"] = [f"Ask about {WISH}."]
    answer["points"][1]["asks"] = WISH
    answer["points"][-1]["asks"] = "Years of experience"
    call = {
        "person_version": context["person_version"],
        "items": [answer | {"job_id": job["id"], "content_version": 1}],
    }
    result, error = mcp.call("jobs_judge", call)
    assert error is None and result["succeeded"] == 1
    return job["id"]


def answers(client, headers, job):
    """The answer about the job as each operation shows it: compact in the list, else whole."""
    paths = ("/jobs", f"/jobs/batch?ids={job}", f"/jobs/{job}", "/jobs/duplicates")
    replies = [client.get(f"/api/v1{path}", headers=headers) for path in paths]
    assert [reply.status_code for reply in replies] == [200] * len(paths)
    listed, batch, one = (reply.json() for reply in replies[:3])
    text = " ".join(reply.text for reply in replies)
    return text, listed["items"][0]["verdict"], batch["items"][0]["verdict"], one["verdict"]


def test_the_owner_and_a_key_for_my_cv_read_the_lines(mcp, job, token):
    for key in (token(kind="owner"), token()):
        _, listed, batch, one = answers(mcp.client, key["headers"], job)
        assert one == batch and listed["reason"] == one["reason"] == REASON
        assert (listed["points_met"], listed["points_total"]) == (4, 4)
        assert one["check"] == [f"Ask about {WISH}."]
        assert [row["asks"] for row in one["rows"]][2:] == ["our customers", "Years of experience"]
        assert [(row["line"], row["note"]) for row in one["rows"]] == [
            (BILLING, NOTE),
            (WISH, "Said so themselves"),
            ("", ""),
            (one["rows"][3]["line"], "Years of billing"),
        ]
        assert one["rows"][3]["line"].startswith(TOTAL)
        assert (one["rows"][3]["quote"], one["rows"][3]["found"]) == ("", False)


def test_what_the_ad_states_is_kept_as_it_was_read(app, cv):
    """A quote stays only if the ad has it. The value stays, and goes once the ad is another."""
    ws = app.state.workspace
    posting = "Zwei Tage im Homeoffice. Ab 16,50 €/Std. Deutsch B2 nötig."
    job = ws.ingest_job({"title": "Koch", "company": "Shop", "posting": posting})
    ad = NOTHING_STATED | {
        "written_in": [
            {"tag": "de", "quote": "Zwei Tage im Homeoffice."},
            {"tag": "en", "quote": "Location: not given"},
        ],
        "home_office": {"value": "some_days", "quote": "zwei Tage im Homeoffice"},
        "contract": {"value": "permanent", "quote": "unbefristet"},
        "pay": {
            "from": 16.5,
            "to": None,
            "per": "hour",
            "currency": "EUR",
            "quote": "16,50 €/Std.",
        },
        "languages": [
            {
                "language": "German",
                "need": "required",
                "level": "B2, see www.example.org",
                "quote": "Deutsch B2",
            }
        ],
    }
    item = answered("maybe", ("Deutsch B2", "yes"), ad=ad)
    item |= {"job_id": job["id"], "content_version": 1}
    value = JobJudge.model_validate({"person_version": person_version(ws), "items": [item]})
    with acting_as(OWNER):
        assert ws.judge_jobs(value)["succeeded"] == 1
        told = ws.get_job(job["id"])["verdict"]
        assert told["ad"] == ad | {
            "written_in": ad["written_in"][:1],
            "contract": {"value": "permanent", "quote": ""},
            "languages": [ad["languages"][0] | {"level": None}],
        }
        [listed] = ws.list_jobs()["items"]
        assert listed["verdict"]["pay"] == ad["pay"] and "ad" not in listed["verdict"]
        ws.db.execute("UPDATE jobs SET content_version=2")
        told = ws.get_job(job["id"])["verdict"]
        assert told["outdated"] and told["ad"] is None and "pay" not in told


def test_only_a_key_that_can_read_the_reason_reads_the_ad_and_pay(app, mcp, cv, job, token):
    """The check can repeat a private line even where it should give a language or currency."""
    ws = app.state.workspace
    ad = NOTHING_STATED | {
        "written_in": [{"tag": "en", "quote": "You build our billing."}],
        "languages": [{"language": "German", "need": "required", "level": BILLING, "quote": ""}],
        "pay": NOTHING_STATED["pay"] | {"from": 12, "currency": "BICYCLE", "per": "hour"},
        "contract": {"value": "permanent", "quote": ""},
        "home_office": {"value": "full", "quote": ""},
    }
    item = answered("maybe", ad=ad) | {"job_id": job, "content_version": 1}
    result, error = mcp.call("jobs_judge", {"person_version": person_version(ws), "items": [item]})
    assert error is None and result["succeeded"] == 1
    interactive = token()["headers"]
    _, listed, _, one = answers(mcp.client, interactive, job)
    assert listed["pay"] == ad["pay"] and one["ad"] == ad

    def count(headers, **params):
        """Read the same filtered count a key sees on the list."""
        return (
            mcp.client.get("/api/v1/jobs", headers=headers, params=params)
            .raise_for_status()
            .json()["total"]
        )

    filters = {
        "requires": "de",
        "signal": "language_required",
        "only_with_pay": True,
        "employment": "permanent",
        "work_mode": "remote_or_hybrid",
    }
    assert count(interactive, **filters) == 1
    assert count(interactive, posting_language="fr") == 0
    page, error = mcp.call("jobs_list", {"include_facets": True, "posting_language": "en"})
    assert error is None and page["facets"]["posting_languages"] == ["en"]
    assert page["items"][0]["signals"]["languages"] == ["en"]
    for headers in (token(scope="discovery")["headers"], interactive):
        if headers == interactive:
            leave(app, cv, "taken out")
        text, listed, batch, one = answers(mcp.client, headers, job)
        assert "bicycle" not in text.lower()
        assert count(headers, posting_language="fr") == 1
        assert not listed.get("pay") and not batch.get("ad") and not one.get("ad")
        for field, value in filters.items():
            assert count(headers, **{field: value}) == 0, field
        assert (
            count(
                headers,
                requires="unknown",
                employment="unknown",
                work_mode="unknown",
                only_with_pay="unknown",
            )
            == 1
        )
        if headers == interactive:
            employer = (
                mcp.client.get(f"/api/v1/jobs/{job}/employer", headers=headers)
                .raise_for_status()
                .json()
            )
            assert employer["employer"] is None


def test_a_key_must_write_out_unknown_pay_and_language_level(app, mcp, job):
    """Omitting a field must fail before saving, just as on the automatic answer form."""
    for fields in (
        {"pay": {"quote": ""}},
        {"languages": [{"language": "German", "need": "required", "quote": ""}]},
    ):
        item = answered("maybe", ad=NOTHING_STATED | fields) | {"job_id": job, "content_version": 1}
        _, error = mcp.call(
            "jobs_judge", {"person_version": person_version(app.state.workspace), "items": [item]}
        )
        assert error["code"] == "validation"


def leave(app, cv, how):
    """Take the line on billing out of what goes, or out of Profile."""
    ws = app.state.workspace
    with acting_as(OWNER):
        if how == "taken out":
            with ws.db.transaction() as conn:
                take_out(conn, {cv})
        elif how:
            ws.db.execute(
                {
                    "hidden": "UPDATE claims SET visibility='hidden'",
                    "deleted": "DELETE FROM claims",
                    "other words": "UPDATE claims SET text='Built the billing of a shop.'",
                }[how]
            )


@pytest.mark.parametrize("how", [None, "taken out"])
def test_a_key_for_jobs_only_reads_nothing_of_my_cv(app, mcp, cv, job, token, how):
    """Neither in the reason or a note, nor where the program put it in place of the ad's words."""
    leave(app, cv, how)
    text, listed, batch, one = answers(mcp.client, token(scope="discovery")["headers"], job)
    for told in ("bicycle", "Billing for", "You built", "Said so", "Years of", "Regular work"):
        assert told not in text
    for verdict in (listed, batch, one):
        assert (verdict["verdict"], verdict["reason"]) == ("fits", "")
        assert (verdict["points_met"], verdict["points_total"]) == (4, 4)
    assert one["check"] == [] and {row["asks"] for row in one["rows"]} == {""}
    assert [(row["quote"], row["person"], row["line"], row["note"]) for row in one["rows"]] == [
        ("You build our billing", "yes", "", ""),
        ("You talk to our customers", "yes", "", ""),
        ("our customers", "yes", "", ""),
        ("", "yes", "", ""),
    ]


def test_an_unknown_answer_form_cannot_share_a_reason(app, mcp, job, token):
    """The owner can still read it, but a key must know the form it requests."""
    ws = app.state.workspace
    assert ws.db.one("SELECT form FROM job_verdicts")["form"] == 1
    ws.db.execute("UPDATE job_verdicts SET form=2")
    _, listed, _, one = answers(mcp.client, token()["headers"], job)
    assert listed["reason"] == one["reason"] == ""
    assert answers(mcp.client, token(kind="owner")["headers"], job)[3]["reason"] == REASON


@pytest.mark.parametrize("how", ["taken out", "hidden", "deleted", "other words"])
def test_a_line_that_is_gone_from_my_cv_is_gone_from_old_answers(app, mcp, cv, job, token, how):
    """The owner still reads what does not name it. A key reads nothing that could retell it."""
    leave(app, cv, how)
    for key, reason in ((token(kind="owner"), REASON), (token(), "")):
        text, listed, _, one = answers(mcp.client, key["headers"], job)
        assert "bicycle" not in text and NOTE not in text and "Years of" not in text
        assert listed["reason"] == one["reason"] == reason
        assert one["rows"][0]["quote"] == "You build our billing"
        # Without the ad's words a point could repeat what is gone.
        assert one["rows"][0]["asks"] == ("You build our billing" if reason else "")
        assert one["rows"][3]["asks"] == ""
        assert [(row["line"], row["note"]) for row in one["rows"]] == [
            ("", ""),
            # Both can retell the line that is gone.
            (WISH if reason else "", ""),
            ("", ""),
            (one["rows"][3]["line"], ""),
        ]
        assert one["rows"][3]["line"].startswith(TOTAL) == bool(reason)


@pytest.mark.parametrize("items", [[], [{"text": "Retail work"}]])
def test_only_the_owner_reads_a_check_that_repeats_a_removed_wish(app, mcp, job, token, items):
    """Both the question and the label of a marked point can repeat a wish."""
    with acting_as(OWNER):
        app.state.preferences.update_preferences(
            "looking_for", {"expected_version": 1, "items": items}
        )
    text, _, _, _ = answers(mcp.client, token()["headers"], job)
    assert WISH not in text
    _, _, _, one = answers(mcp.client, token(kind="owner")["headers"], job)
    assert one["check"] == [f"Ask about {WISH}."]
    assert one["rows"][1]["asks"] == WISH


def test_an_older_total_stands_beside_no_newer_number(app, mcp, cv, job, token, monkeypatch):
    """Months later the total is another line. That alone asks for no new check."""
    keys = (token(kind="owner"), token())
    before = [answers(mcp.client, key["headers"], job)[3] for key in keys]
    monkeypatch.setattr(career_background, "_today", later)
    after = [answers(mcp.client, key["headers"], job)[3] for key in keys]
    for old, new in zip(before, after, strict=True):
        assert (new["rows"][3]["line"], new["rows"][3]["note"]) == ("", "")
        assert new["rows"][:3] == old["rows"][:3]
        assert (new["reason"], new["outdated"]) == (REASON, False)


def test_an_unmarked_point_keeps_its_label_and_explanation(app, job):
    """Only the unsupported quote falls away, even if it copied words from Profile."""
    basis = json.loads(app.state.workspace.db.one("SELECT basis FROM job_verdicts")["basis"])
    point = basis["points"][-1]
    assert (point["asks"], point["how"], point["quote"]) == (
        "Years of experience",
        "Years of billing",
        "",
    )


def test_an_answer_stores_a_reference_and_what_it_was_made_with(app, job, monkeypatch):
    """A new month makes no other version, another line does."""
    ws = app.state.workspace
    row = ws.db.one("SELECT basis,background FROM job_verdicts")
    assert "bicycle" not in row["basis"]
    assert went(person_version(ws)) == row["background"]
    with ws.db.connect() as conn:
        before = view(conn)["text"]
        monkeypatch.setattr(career_background, "_today", later)
        assert view(conn)["text"] != before
    assert went(person_version(ws)) == row["background"]
    ws.db.execute("DELETE FROM claims")
    assert went(person_version(ws)) != row["background"]


def later(conn):
    """The background some months on."""
    return career_background.background(conn, date(2027, 9, 1))


def judged(app, *points):
    """The rows, for the owner, of an answer about another job."""
    ws = app.state.workspace
    job = ws.ingest_job({"title": "Tester", "company": "Shop", "posting": POSTING})
    with ws.db.connect() as conn:
        lines = numbered(view(conn)["text"])
        told = person(conn)
        lines.update(search_lines(lines, told["looking_for"], told["ruled_out"]))
    numbers = {text: number for number, text in lines.items()}
    points = [
        (q, meets, numbers[line] if line else None, *more) for q, meets, line, *more in points
    ]
    item = answered("maybe", *points) | {"job_id": job["id"], "content_version": 1}
    value = JobJudge(person_version=person_version(ws), items=[item])
    assert ws.judge_jobs(value)["succeeded"] == 1
    return lambda: ws.get_job(job["id"])["verdict"]["rows"]


def test_only_a_number_of_a_line_that_went_can_be_cited(app, cv):
    """Omit a heading, unknown number and excluded fact without dropping their point."""
    ws = app.state.workspace
    with ws.db.transaction() as conn:
        lines = numbered(view(conn)["text"])
        number = next(n for n, text in lines.items() if text == BILLING)
        take_out(conn, {cv})
    job = ws.ingest_job({"title": "Engineer", "company": "Shop", "posting": POSTING})
    items = [
        answered("maybe", ("our billing", "yes", n)) | {"job_id": job["id"], "content_version": 1}
        for n in (1, 999, number)
    ]
    result = ws.judge_jobs(JobJudge(person_version=person_version(ws), items=items))
    assert result["succeeded"] == 3
    [row] = ws.get_job(job["id"])["verdict"]["rows"]
    assert (row["quote"], row["line"]) == ("our billing", "")


def test_reordering_wishes_cannot_change_what_a_number_means(app, cv):
    """The sent line is still there but its number refers to another one now."""
    ws = app.state.workspace
    texts = ["3 days at home", "5 days at home"]
    for version, lines in enumerate((texts, texts[::-1])):
        ws.preferences.update_preferences(
            "ruled_out", {"expected_version": version, "items": [{"text": t} for t in lines]}
        )
        if not version:
            read = person_version(ws)
            with ws.db.connect() as conn:
                n = max(numbered(view(conn)["text"])) + 2
    job = ws.ingest_job({"title": "Engineer", "company": "Shop", "posting": POSTING})
    item = answered("maybe", ("our billing", "yes", n)) | {
        "job_id": job["id"],
        "content_version": 1,
    }
    result = ws.judge_jobs(JobJudge(person_version=read, items=[item]))
    assert result["items"][0]["error"]["code"] == "person_changed"
    [row] = judged(app, ("our billing", "yes", texts[1], "Said so"))()
    assert (row["line"], row["note"]) == ("5 days at home", "Said so")


def test_a_note_on_no_line_or_a_wish_goes_with_what_it_can_retell(app, cv):
    """Notes with a line of Profile that still stands stay."""
    ws = app.state.workspace
    with acting_as(OWNER):
        rows = judged(
            app,
            ("our billing", "yes", "", "Billing for a shop"),
            ("our customers", "yes", WISH, "Billing for a shop"),
            ("You build", "yes", "Skills: Python", "Python every day"),
        )
        assert [row["note"] for row in rows()] == ["Billing for a shop"] * 2 + ["Python every day"]
        leave(app, cv, "taken out")
        assert [(row["line"], row["note"]) for row in rows()] == [
            ("", ""),
            (WISH, ""),
            ("Skills: Python", "Python every day"),
        ]
        ws.preferences.update_preferences("looking_for", {"expected_version": 1, "items": []})
        assert rows()[1]["line"] == ""


def test_a_note_without_a_line_goes_with_the_wishes(app, cv):
    ws = app.state.workspace
    with acting_as(OWNER):
        rows = judged(app, ("our billing", "yes", "", "You want payments"))
        items = [{"text": "Data work"}]
        ws.preferences.update_preferences("looking_for", {"expected_version": 1, "items": items})
        assert [row["note"] for row in rows()] == [""]


def test_an_answer_to_an_older_background_replaces_nothing(app, mcp, cv, job, token):
    """The owner took a line out while a program was judging, and a newer answer is there."""
    ws = app.state.workspace
    context, _ = mcp.call("workspace_context", {"include": ["background"]})
    leave(app, cv, "taken out")
    call = {
        "items": [
            answered("no_fit", ("You talk to our customers", "no"))
            | {"job_id": job, "content_version": 1}
        ],
    }
    before = ws.db.one("SELECT * FROM job_verdicts")
    for read, code in (
        ({"person_version": context["person_version"]}, "person_changed"),
        (
            {},
            "validation",
        ),
    ):
        _, error = mcp.call("jobs_judge", call | read)
        assert error["code"] == code
        assert ws.db.one("SELECT * FROM job_verdicts") == before
    context, _ = mcp.call("workspace_context", {"include": ["background"]})
    result, error = mcp.call("jobs_judge", call | {"person_version": context["person_version"]})
    assert error is None and result["succeeded"] == 1


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("No jobs at Example.org", "No jobs at Example.net"),
        # Only a program with a key of its own reads a full address.
        ("No jobs at https://example.org/en", "No jobs at https://example.net/en"),
    ],
)
def test_a_refused_recheck_is_saved_at_the_second_try(app, mcp, cv, job, before, after):
    """The refusal names the jobs to judge again, and this one has an answer already."""
    ws = app.state.workspace

    def rule_out(line, version):
        """The owner replaces what they rule out."""
        value = {"expected_version": version, "items": [{"text": line}]}
        with acting_as(OWNER):
            ws.preferences.update_preferences("ruled_out", value)

    def judge(context):
        """Answer that the ad breaks this line."""
        item = answered(
            "no_fit",
            ("our billing", "no"),
            broken=("our billing", int(context["job_lines"][-1].split()[0])),
        )
        items = [item | {"job_id": job, "content_version": 1}]
        call = {"person_version": context["person_version"], "items": items}
        return mcp.call("jobs_judge", call)

    rule_out(before, 0)
    read, _ = mcp.call("workspace_context", {"include": ["background"]})
    assert before in str(read["preferences"])
    rule_out(after, 1)
    _, error = judge(read)
    assert error["code"] == "person_changed"
    assert "judge again the jobs that were not saved" in error["message"]
    verdict = ws.get_job(job)["verdict"]
    assert (verdict["verdict"], verdict["outdated"]) == ("fits", True)
    read, _ = mcp.call("workspace_context", {"include": ["background"]})
    result, _ = judge(read)
    assert result["succeeded"] == 1, result
    verdict = ws.get_job(job)["verdict"]
    assert (verdict["verdict"], verdict["outdated"]) == ("no_fit", False)


def test_a_program_gets_out_of_a_refused_batch_by_itself(app, mcp, cv, job, monkeypatch):
    """A decision about another job stops nothing. A line taken out does, and the refusal names what
    gives the changed text with its version."""
    ws = app.state.workspace
    jobs = [ws.ingest_job({"title": f"Role {n}", "posting": POSTING}) for n in range(3)]
    items = [
        answered("maybe", ("our billing", "unknown")) | {"job_id": item["id"], "content_version": 1}
        for item in jobs
    ]
    context, _ = mcp.call("workspace_context", {"include": ["background"]})
    with acting_as(OWNER):
        ws.set_triage(job, "dismissed", None, "Too far")
    result, _ = mcp.call(
        "jobs_judge", {"person_version": context["person_version"], "items": items[:1]}
    )
    assert result["succeeded"] == 1
    leave(app, cv, "taken out")
    rest = {"person_version": context["person_version"], "items": items[1:]}
    _, error = mcp.call("jobs_judge", rest)
    assert error["code"] == "person_changed"
    assert "workspace_context" in error["message"] and '["background"]' in error["message"]
    assert context["person_version"] not in str(error)
    context, _ = mcp.call("workspace_context", {"include": ["background"]})
    assert [decision["reason"] for decision in context["decisions"]] == ["Too far"]
    result, _ = mcp.call("jobs_judge", rest | {"person_version": context["person_version"]})
    assert result["succeeded"] == 2
    left, _ = mcp.call("jobs_list", {"verdict": "unchecked"})
    assert left["total"] == 0


def test_a_line_taken_out_during_a_batch_stops_the_items_after_it(app, cv, monkeypatch):
    ws = app.state.workspace
    jobs = [ws.ingest_job({"title": f"Role {n}", "posting": POSTING}) for n in range(2)]
    read = person_version(ws)
    transaction, starts = ws.db.transaction, []

    def edit_before_the_second():
        """Take the line out as the second item starts."""
        starts.append(1)
        if len(starts) == 2:
            leave(app, cv, "deleted")
        return transaction()

    monkeypatch.setattr(ws.db, "transaction", edit_before_the_second)
    items = [
        answered("maybe", ("our billing", "unknown")) | {"job_id": job["id"], "content_version": 1}
        for job in jobs
    ]
    result = ws.judge_jobs(JobJudge(person_version=read, items=items))["items"]
    assert [item["ok"] for item in result] == [True, False]
    assert result[1]["error"]["code"] == "person_changed"


def test_other_languages_ask_for_a_new_check(app, cv):
    """The languages stand in the background too, so an answer can rest on that line."""
    ws = app.state.workspace
    with acting_as(OWNER):
        ws.preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
        judged(app, ("our customers", "yes", "Languages: English"))
        ws.preferences.update_settings({"expected_version": 1, "spoken_languages": ["en", "fr"]})
        [job] = ws.list_jobs()["items"]
    assert job["verdict"]["outdated"]
