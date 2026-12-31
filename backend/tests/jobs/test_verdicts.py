"""Relevance verdicts: the checks before one is stored, the groups of new jobs, Keep."""

import json
import unicodedata
from contextlib import contextmanager

import pytest
from pydantic import ValidationError

from answers import answered, person_version
from chai.actors import OWNER, acting_as, token_actor
from chai.career.preferences import PreferencesService
from chai.demo.postings import NOTHING_STATED
from chai.errors import DomainError
from chai.jobs.groups import AD_DAY_SQL
from chai.jobs.verdicts import profile_demands
from chai.models import JobJudge, JobTriage
from chai.store.operations import restore_database
from chai.store.snapshots import export_records
from chai.workspace import Workspace

AGENT = token_actor("t_1", "Synthetic agent", "agent", "interactive")
LOOKING_FOR = ["Pflege in Bonn oder Umgebung, gern in Teilzeit", "Nurse"]
RULED_OUT = ["Nachtschichten", "Zeitarbeit und Personalvermittlung"]
POSTING = (
    "Wir suchen eine examinierte Pflegefachkraft für unsere Tagespflege.\n\n"
    "Sie arbeiten im Schichtdienst,   auch   nachts und am Wochenende.\n"
    "Die Vergütung erfolgt nach TVöD-P."
)


@pytest.fixture
def ws(workspace):
    """A workspace whose owner filled in both search sections once (version 1)."""
    preferences = PreferencesService(workspace)
    with acting_as(OWNER):
        for section, lines in (("looking_for", LOOKING_FOR), ("ruled_out", RULED_OUT)):
            describe(preferences, section, 0, lines)
    return workspace


def describe(preferences, section, version, lines):
    """Replace a Preferences section."""
    items = [{"text": line} for line in lines]
    preferences.update_preferences(section, {"expected_version": version, "items": items})


def add_job(ws, title="Pflegefachkraft (m/w/d)", **fields):
    """A new job with the synthetic posting."""
    job = {"title": title, "company": "Beispiel Pflege", "location": "Bonn", "posting": POSTING}
    return ws.ingest_job({**job, **fields})


def item(job, verdict="fits", *points, **fields):
    """One verdict, valid unless a point or a field says otherwise."""
    usual = {
        "fits": ("examinierte Pflegefachkraft", "yes"),
        "maybe": ("im Schichtdienst", "unknown"),
        "no_fit": ("auch nachts und", "no"),
    }
    broken = ("auch nachts", 3) if verdict == "no_fit" and not points else None
    answer = answered(
        verdict, *(points or [usual[verdict]]), broken=broken, reason="Tagespflege in Bonn."
    )
    return answer | {"job_id": job["id"], "content_version": job["content_version"], **fields}


def judge(ws, *items, read=None, model=""):
    """Judge as an agent that ``read`` the person, as they are now, and return the BatchResult."""
    value = JobJudge(person_version=read or person_version(ws), model=model, items=items)
    with acting_as(AGENT):
        return ws.judge_jobs(value)


def refusal(ws, *args, **fields):
    """The error of a single refused verdict; nothing was stored for its job."""
    entry = item(*args, **fields)
    result = judge(ws, entry)["items"][0]
    assert not result["ok"], result
    assert ws.get_job(entry["job_id"])["verdict"] is None
    return result["error"]


def stored(ws, *args, **fields):
    """The verdict of a job after one accepted judgment."""
    entry = item(*args, **fields)
    result = judge(ws, entry)
    assert result["succeeded"] == 1, result
    return ws.get_job(entry["job_id"])["verdict"]


def groups(ws, **filters):
    """The ids each verdict group lists, checked against the counts and against New."""
    listed = {
        name: [job["id"] for job in ws.list_jobs(verdict=name, **filters)["items"]]
        for name in ("relevant", "hidden", "unchecked", "unlisted")
    }
    counts = ws.list_jobs(include_counts=True, verdict="hidden", **filters)["counts"]
    assert {name: counts["verdicts"][name] for name in listed} == {
        name: len(ids) for name, ids in listed.items()
    }
    assert sum(len(listed[name]) for name in ("relevant", "hidden", "unchecked")) == counts["new"]
    return listed


# Storing


def test_a_verdict_is_stored_with_its_proof_and_replaced_by_the_next(ws):
    job = add_job(ws, url="https://jobs.example.org/1")
    assert ws.get_job(job["id"])["verdict"] is None
    first = judge(ws, item(job, "no_fit", reason="Nachtdienst."), model="Synthetic model 1")
    assert first["items"][0]["result"] == {"verdict": "no_fit"}
    verdict = ws.get_job(job["id"])["verdict"]
    first_at = verdict.pop("judged_at")
    assert first_at > job["created_at"]
    assert verdict == {
        "verdict": "no_fit",
        "reason": "Nachtdienst.",
        "outdated": False,
        "kept_at": None,
        "quotes": ["auch nachts", "auch nachts und"],
        "against": "Nachtschichten",
        "rules_out": [{"line": "Nachtschichten", "quote": "auch nachts"}],
        "highlights": [],
        "check": [],
        "ad": NOTHING_STATED,
        "points_met": 0,
        "points_total": 1,
        "rows": [
            {
                "asks": "auch nachts und",
                "quote": "auch nachts und",
                "found": True,
                "line": "",
                "note": "",
                "person": "no",
            }
        ],
        "judged_by": "agent:Synthetic agent",
        "model": "Synthetic model 1",
    }
    summary = ws.list_jobs(triage="new")["items"][0]["verdict"]
    assert summary == {
        "verdict": "no_fit",
        "reason": "Nachtdienst.",
        "outdated": False,
        "kept_at": None,
        "judged_at": first_at,
        "judged_by": "agent:Synthetic agent",
        "model": "Synthetic model 1",
        "points_met": 0,
        "points_total": 1,
    }
    assert ws.list_jobs(url=job["url"])["items"][0]["verdict"] == summary
    assert stored(ws, job, "maybe")["verdict"] == "maybe"
    assert ws.db.one("SELECT count(*) AS n FROM job_verdicts")["n"] == 1


def test_judging_records_only_the_verdict_and_leaves_the_job_alone(ws):
    job = add_job(ws)
    before = ws.get_job(job["id"])
    judge(ws, item(job, "no_fit"))
    after = ws.get_job(job["id"])
    assert after.pop("verdict") and before.pop("verdict") is None
    assert [job.pop("group")["name"] for job in (before, after)] == ["unchecked", "hidden"]
    assert after == before and after["application_count"] == 0
    event = ws.db.one("SELECT * FROM events WHERE kind='job_judged'")
    assert (event["payload"], event["job_id"]) == ('{"verdict":"no_fit"}', job["id"])
    assert event["actor"] == "agent:Synthetic agent"


# Checks of the call


@pytest.mark.parametrize("section", ["looking_for", "ruled_out"])
def test_an_answer_to_older_lines_fails_the_whole_call(ws, section):
    """It says how to go on, and hands out no version without the text it names."""
    job, read = add_job(ws), person_version(ws)
    describe(PreferencesService(ws), section, 1, ["Etwas anderes"])
    with pytest.raises(DomainError) as refused:
        judge(ws, item(job), read=read)
    assert (refused.value.status, refused.value.code) == (409, "person_changed")
    assert "workspace_context" in refused.value.message and refused.value.details is None
    assert ws.get_job(job["id"])["verdict"] is None


def test_a_section_edited_during_a_batch_fails_the_items_after_it(ws, monkeypatch):
    jobs = [add_job(ws, f"Pflegefachkraft {index}") for index in range(3)]
    judged = []
    transaction = ws.db.transaction

    def edit_after_the_first():
        """Edit a section as the second item starts."""
        judged.append(1)
        if len(judged) == 2:
            describe(PreferencesService(ws), "ruled_out", 1, ["Schichtdienst"])
        return transaction()

    monkeypatch.setattr(ws.db, "transaction", edit_after_the_first)
    result = judge(ws, *(item(job) for job in jobs))
    assert [entry["ok"] for entry in result["items"]] == [True, False, False]
    for entry in result["items"][1:]:
        assert entry["error"]["code"] == "person_changed"


def test_an_owner_who_described_no_search_is_asked_first(workspace):
    job = add_job(workspace)
    with pytest.raises(DomainError) as refused:
        judge(workspace, item(job))
    assert (refused.value.status, refused.value.code) == (422, "search_not_described")
    # One section with one line is enough.
    describe(PreferencesService(workspace), "looking_for", 0, ["Pflege"])
    assert judge(workspace, item(job))["succeeded"] == 1


# Checks of an item


def test_one_bad_item_fails_alone(ws):
    good, moved, other = (add_job(ws, f"Pflegefachkraft {index}") for index in range(3))
    ws.set_triage(moved["id"], "dismissed", None)
    result = judge(
        ws,
        item(good),
        item(moved),
        item(good, job_id="missing"),
        item(good, content_version=7),
        item(other, "no_fit", ("steht nicht in der Anzeige", "no")),
        item(other, "maybe"),
    )
    errors = [entry["ok"] or entry["error"]["code"] for entry in result["items"]]
    assert errors == [True, "job_not_new", "not_found", "conflict", "quote_not_found", True]
    stale = result["items"][3]["error"]
    assert stale["status"] == 409
    assert stale["details"] == {"current_version": good["content_version"], "id": good["id"]}
    # An error repeats no posting text, quote or reason.
    assert "steht nicht" not in str(result)


@pytest.mark.parametrize(
    "quote",
    [
        "Pflegefachkraft (m/w/d)",
        "Bonn",  # a whole field may be short
        "beispiel  PFLEGE",
        "auch nachts und am Wochenende. Die Vergütung",  # over a line break and other spacing
        "für unsere Tagespflege",
        unicodedata.normalize("NFD", "für unsere Tagespflege"),  # decomposed umlauts
        "exami\u00adnierte \u200bPflege\u200bfachkraft",  # soft hyphen, zero width space
        "\u202eexaminierte Pflegefachkraft\u202c",  # direction overrides
        "examinierte\ufe0f Pflege\U000e0101fachkraft",  # variation selectors
        "TVöD-P.",
    ],
)
def test_a_quote_is_found_whatever_its_spacing_case_and_invisible_characters(ws, quote):
    job = add_job(ws, "TVöD-P.") if quote == "TVöD-P." else add_job(ws)
    kept = stored(ws, job, "fits", (quote, "yes"))["quotes"][0]
    assert not {unicodedata.category(char) for char in kept} & {"Cf", "Cc"}
    assert kept == " ".join(kept.split())


def test_only_the_three_prompt_labels_can_be_taken_off_a_quote(ws):
    """The remaining words still have to stand in the ad."""
    job = add_job(ws, "Nurse")
    for quote in ("Place: Bonn", "location: Bonn", "Title: Invented job", "Title: Location: Bonn"):
        assert refusal(ws, job, "no_fit", (quote, "no"))["code"] == "quote_not_found"
    points = [
        (f"{label}: {words}", "yes")
        for label, words in (
            ("Title", "Nurse"),
            ("Company", "Beispiel Pflege"),
            ("Location", "Fürth"),
        )
    ]
    job = add_job(ws, "Nurse", location="Fürth")
    assert stored(ws, job, "fits", *points)["quotes"] == ["Nurse", "Beispiel Pflege", "Fürth"]
    literal = "Location: Kiel Nord"
    job = add_job(ws, location="Kiel", posting=f"{literal}\nDay shifts only.")
    assert stored(ws, job, "fits", (literal, "yes"))["quotes"] == [literal]


def test_invisible_characters_of_the_posting_do_not_hide_its_words(ws):
    job = add_job(
        ws,
        posting="Wir suchen eine Kranken\u00adpflege\u200bkra\u0007ft in \u2067Voll\u2069zeit fu\u0308r Bonn.",
    )
    assert stored(ws, job, "fits", ("Krankenpflegekraft in Vollzeit für", "yes"))["quotes"]


@pytest.mark.parametrize(
    "quote", ["", "\u200b\u202e", "Bo", "Die Vergütung erfolgt nicht nach TVöD-P.", "Bonn und Köln"]
)
def test_words_that_the_ad_does_not_have_carry_no_mark(ws, quote):
    """The point stays with the answer of the program, but it proves nothing."""
    # An empty location is no field an empty quote could equal.
    job = add_job(ws, location="" if len(quote) < 3 else "Bonn")
    refused = refusal(ws, job, "no_fit", (quote, "no"))
    assert (refused["status"], refused["code"]) == (422, "quote_not_found")
    verdict = stored(ws, job, "fits", (quote, "yes"), ("im Schichtdienst", "yes"))
    assert [row["found"] for row in verdict["rows"]] == [False, True]
    assert verdict["quotes"] == ["im Schichtdienst"]


def test_quotes_are_read_from_the_whole_stored_posting_up_to_600_characters(ws):
    end = "Bewerbungsschluss ist der letzte Tag im Monat " + "x" * 554 + " am Abend"
    job = add_job(ws, posting="Lange Anzeige. " * 12_000 + end)
    assert stored(ws, job, "fits", (end[:600], "yes"))["quotes"] == [end[:600]]


@pytest.mark.parametrize("person", ["no", "partly"])
def test_no_fit_rests_on_a_point_of_the_ad_without_a_line_of_the_owner(ws, person):
    verdict = stored(ws, add_job(ws), "no_fit", ("examinierte Pflegefachkraft", person))
    assert verdict["quotes"] == ["examinierte Pflegefachkraft"] and verdict["against"] == ""


@pytest.mark.parametrize("line", [5, 800])
def test_a_broken_line_must_be_one_the_person_sent(ws, line):
    """The real quote survives without a claim about a wish nobody expressed."""
    verdict = stored(
        ws, add_job(ws), "no_fit", points=[], rules_out=[{"quote": "auch nachts", "line": line}]
    )
    assert verdict["quotes"] == ["auch nachts"]
    assert verdict["against"] == "" and verdict["rules_out"] == []


@pytest.mark.parametrize("meets", ["yes", "unknown"])
def test_a_real_quote_counts_whatever_the_model_says_about_it(ws, meets):
    job = add_job(ws)
    assert stored(ws, job, "no_fit", ("examinierte Pflegefachkraft", meets))["quotes"]
    assert stored(ws, job, "fits", points=[])["rows"] == []


@pytest.mark.parametrize("score", [0, 57, 100])
def test_the_whole_answer_is_stored_but_the_score_is_private(ws, score):
    """A rule-out, point and mark can each cite any part of the ad."""
    job = add_job(ws)
    entry = item(
        job,
        "maybe",
        ("auch nachts", "partly", 1, "Sometimes"),
        score=score,
        highlights=["Beispiel Pflege", "Bonn", "other words"],
        check=["How often?"],
        rules_out=[{"line": 3, "quote": "auch nachts"}],
    )
    entry["points"][0].update(asks="Night shifts", facts=[1, 3])
    assert judge(ws, entry)["items"][0]["result"] == {"verdict": "maybe"}
    basis = json.loads(ws.db.one("SELECT basis FROM job_verdicts")["basis"])
    assert basis["score"] == score and basis["check"] == ["How often?"]
    assert basis["highlights"] == ["Beispiel Pflege", "Bonn"]
    [point] = basis["points"]
    assert len(point["facts"]) == 2 and point["asks"] == "Night shifts"
    assert basis["rules_out"] == [{"line": point["facts"][1], "quote": "auch nachts"}]
    assert "score" not in ws.get_job(job["id"])["verdict"]
    assert "score" not in ws.list_jobs()["items"][0]["verdict"]
    assert "score" not in json.loads("".join(export_records(ws.db)))["job_verdicts"][0]["basis"]


@pytest.mark.parametrize("score", [-1, 101, 2.5, True, "50"])
def test_scores_are_whole_numbers_from_zero_to_a_hundred(ws, score):
    """Only the model decides what the number means."""
    with pytest.raises(ValidationError):
        judge(ws, item(add_job(ws), score=score))


def test_a_long_reason_goes_whole_to_each_reader_and_fails_only_its_item_if_too_long(app, mcp):
    """A connected agent can read every character, including the last word of the reason."""
    ws = app.state.workspace
    describe(app.state.preferences, "looking_for", 0, LOOKING_FOR)
    first, second = add_job(ws), add_job(ws, "Pflegehelfer")
    reason = "The schedule is unclear. " * 23 + "Ask about hours and days."
    call = {
        "person_version": person_version(ws),
        "items": [item(first, reason=reason), item(second, reason=reason + "a")],
    }
    result, error = mcp.call("jobs_judge", call)
    assert error is None and result["succeeded"] == result["failed"] == 1
    assert "600 characters" in result["items"][1]["error"]["message"]
    assert ws.get_job(second["id"])["verdict"] is None
    for tool, args in (
        ("jobs_get", {"ids": [first["id"]]}),
        ("jobs_list", {"verdict": "relevant"}),
    ):
        page, error = mcp.call(tool, args)
        assert error is None and page["items"][0]["verdict"]["reason"] == reason


def test_an_incomplete_posting_never_fits(ws):
    job = add_job(ws, metadata={"description_complete": False})
    assert not job["complete"]
    assert refusal(ws, job)["code"] == "posting_incomplete"
    assert stored(ws, job, "maybe")
    assert stored(ws, job, "no_fit")


@pytest.mark.parametrize(
    "reason",
    [
        "",
        " \u200b ",
        "– …",
        "\ud83d",
        "Zwei\nZeilen.",
        "x" * 601,
        "Siehe https://example.org",
        "Siehe WWW.example.org",
        "Siehe https:\u200b//example.org",
        "An jobs\uff20example.org",
    ],
)
def test_a_reason_is_one_line_without_a_link_or_address(ws, reason):
    error = refusal(ws, add_job(ws), reason=reason)
    assert (error["status"], error["code"]) == (422, "verdict_reason")
    assert "example" not in str(error)


def test_stored_text_carries_no_invisible_characters(ws):
    verdict = stored(
        ws,
        add_job(ws),
        "no_fit",
        ("auch\tnachts\u2066 und am", "no", 3, "Nur\u202e tags\u0007"),
        reason="Nacht\u202edienst \u0007im Haus",
    )
    assert verdict["reason"] == "Nachtdienst im Haus"
    [row] = verdict["rows"]
    assert (row["quote"], row["line"], row["note"]) == (
        "auch nachts und am",
        "Nachtschichten",
        "Nur tags",
    )


def test_profile_chat_gets_only_current_requests_from_possible_or_circled_jobs(ws):
    """Keep the request apart from its proof, and a partial match apart from a gap."""
    with ws.db.connect() as conn:
        assert profile_demands(conn) == ""
    jobs = [
        add_job(ws, title)
        for title in (
            "Nurse at Beispiel Pflege",
            "Assistant",
            "Hidden",
            "Circled",
            "Dismissed",
            "Stale",
            "Met",
        )
    ]
    nurse = item(
        jobs[0],
        "fits",
        ("examinierte Pflegefachkraft", "yes"),
        ("im Schichtdienst", "partly", 1, "Private explanation"),
        ("auch nachts", "no"),
        ("Wochenende", "unknown"),
        ("Bonn", "no"),
    )
    nurse["points"][1]["asks"] = "Shifts"
    nurse["points"][2]["asks"] = "Night duty"
    nurse["points"][3]["asks"] = "Weekend\nwork\u200b 0151 23456789"
    nurse["points"][4]["asks"] = "Beispiel Pflege duties"
    assert judge(
        ws,
        nurse,
        item(jobs[1], "maybe"),
        item(jobs[2], "no_fit"),
        item(jobs[3], "no_fit"),
        item(jobs[4], "maybe"),
        item(jobs[5], "maybe"),
        item(jobs[6], "fits"),
    )["succeeded"] == len(jobs)
    ws.set_triage(jobs[3]["id"], "shortlisted", None)
    ws.set_triage(jobs[4]["id"], "dismissed", None)
    ws.update_job(jobs[5]["id"], {"expected_version": 1, "posting": "A different ad."})
    with ws.db.connect() as conn:
        assert profile_demands(conn).splitlines() == [
            "Circled",
            "- not shown: auch nachts und",
            "Assistant",
            "- unclear: im Schichtdienst",
            "- only partly shown: Shifts",
            "- not shown: Night duty",
            "- unclear: Weekend work",
        ]
    describe(PreferencesService(ws), "ruled_out", 1, ["A different wish"])
    with ws.db.connect() as conn:
        assert profile_demands(conn) == ""


def test_profile_chat_omits_the_employer_but_keeps_a_requirement_about_the_trade(ws):
    """A later word of the name can itself be what the job asks for."""
    job = add_job(ws, "Nurse at Beispiel", company="Beispiel Pflege GmbH")
    check = item(job, "maybe", ("im Schichtdienst", "unknown"), ("auch nachts", "no"))
    check["points"][0]["asks"] = "Work with the Beispiel team"
    check["points"][1]["asks"] = "Experience in Pflege"
    assert judge(ws, check)["succeeded"] == 1
    with ws.db.connect() as conn:
        assert profile_demands(conn) == "- not shown: Experience in Pflege"


def test_profile_chat_limits_jobs_and_stops_before_a_point_would_be_cut(ws):
    """Newest first, at most twenty titles, and no title without its first request."""
    jobs = [add_job(ws, f"Role {index}") for index in range(22)]
    assert judge(ws, *(item(job, "maybe") for job in jobs))["succeeded"] == 22
    with ws.db.connect() as conn:
        lines = profile_demands(conn).splitlines()
    assert lines[::2] == [f"Role {index}" for index in range(21, 1, -1)]
    point = "Shifts " * 80
    many = item(jobs[-1], "maybe", *((point, "unknown") for _ in range(10)))
    assert judge(ws, many)["succeeded"] == 1
    with ws.db.connect() as conn:
        block = profile_demands(conn)
    assert 3400 < len(block) <= 4000
    assert block.splitlines() == ["Role 21"] + [f"- unclear: {point.strip()}"] * 6


# Outdated


@pytest.mark.parametrize("change", ["posting", "looking_for", "ruled_out"])
def test_a_verdict_is_outdated_after_an_edit_and_stays_in_its_group(ws, change):
    fits, hidden = add_job(ws), add_job(ws, "Pflegehelfer")
    judge(ws, item(fits), item(hidden, "no_fit"))
    before = groups(ws)
    assert (before["relevant"], before["hidden"]) == ([fits["id"]], [hidden["id"]])
    assert ws.list_jobs(include_counts=True)["counts"]["verdicts"]["hidden_outdated"] == 0
    if change == "posting":
        for job in (fits, hidden):
            text = {"expected_version": job["version"], "posting": "Neuer Text der Anzeige."}
            ws.update_job(job["id"], text)
    else:
        describe(PreferencesService(ws), change, 1, ["Etwas anderes"])
    assert groups(ws) == before
    assert {job["verdict"]["outdated"] for job in ws.list_jobs()["items"]} == {True}
    assert ws.get_job(fits["id"])["verdict"]["outdated"] is True
    assert ws.list_jobs(include_counts=True)["counts"]["verdicts"]["hidden_outdated"] == 1


# Keep


def test_the_owner_keeps_a_hidden_job_and_undoes_it(ws):
    job = add_job(ws)
    judge(ws, item(job, "no_fit"))
    with acting_as(OWNER):
        kept = ws.keep_job(job["id"], True)
        assert kept["verdict"]["kept_at"] and kept["version"] == job["version"]
        assert groups(ws)["relevant"] == [job["id"]]
        # Repeating it changes nothing, not even the time.
        assert ws.keep_job(job["id"], True) == kept
        error = judge(ws, item(job))["items"][0]["error"]
        assert (error["status"], error["code"]) == (409, "job_kept")
        kept_at = kept["verdict"]["kept_at"]
        assert ws.keep_job(job["id"], False, kept_at)["verdict"]["kept_at"] is None
        ws.keep_job(job["id"], False, kept_at)
    assert groups(ws)["hidden"] == [job["id"]]
    events = ws.db.all("SELECT kind,payload FROM events WHERE kind LIKE 'verdict_%' ORDER BY rowid")
    assert [(event["kind"], json.loads(event["payload"])) for event in events] == [
        ("verdict_kept", {"judged_by": "agent:Synthetic agent"}),
        ("verdict_unkept", {}),
    ]
    assert judge(ws, item(job))["succeeded"] == 1


def test_an_undo_never_clears_a_newer_keep(ws):
    job = add_job(ws)
    judge(ws, item(job, "no_fit"))
    first = ws.keep_job(job["id"], True)["verdict"]["kept_at"]
    ws.keep_job(job["id"], False, first)
    second = ws.keep_job(job["id"], True)["verdict"]["kept_at"]
    for stale in (first, None):
        with pytest.raises(DomainError) as refused:
            ws.keep_job(job["id"], False, stale)
        assert (refused.value.status, refused.value.code) == (409, "conflict")
        assert refused.value.details == {"current_kept_at": second, "id": job["id"]}
    assert groups(ws)["relevant"] == [job["id"]]
    kinds = ws.db.all("SELECT kind FROM events WHERE kind LIKE 'verdict_%' ORDER BY rowid")
    assert [event["kind"] for event in kinds] == ["verdict_kept", "verdict_unkept", "verdict_kept"]


def test_a_keep_answers_with_its_own_time(ws, monkeypatch):
    """Another request that undoes the Keep and keeps again right after it is not reported."""
    job = add_job(ws)
    judge(ws, item(job, "no_fit"))
    transaction, newer = ws.db.transaction, []

    @contextmanager
    def interleaved():
        """Commit, then let the other request in before the caller goes on."""
        with transaction() as conn:
            yield conn
        monkeypatch.setattr(ws.db, "transaction", transaction)
        first = ws.db.one("SELECT kept_at FROM job_verdicts")["kept_at"]
        ws.keep_job(job["id"], False, first)
        newer.extend([first, ws.keep_job(job["id"], True)["verdict"]["kept_at"]])

    monkeypatch.setattr(ws.db, "transaction", interleaved)
    kept = ws.keep_job(job["id"], True)["verdict"]["kept_at"]
    assert kept == newer[0] != newer[1]


def test_only_a_hidden_job_can_be_kept_and_only_by_the_owner(ws):
    fits, unchecked, dismissed = (add_job(ws, f"Pflegefachkraft {index}") for index in range(3))
    judge(ws, item(fits), item(dismissed, "no_fit"))
    ws.set_triage(dismissed["id"], "dismissed", None)
    for job in (fits, unchecked, dismissed):
        with pytest.raises(DomainError) as refused:
            ws.keep_job(job["id"], True)
        assert (refused.value.status, refused.value.code) == (409, "job_not_hidden")
    with pytest.raises(DomainError) as unknown:
        ws.keep_job("missing", True)
    assert unknown.value.status == 404
    with acting_as(AGENT), pytest.raises(DomainError) as agent:
        ws.keep_job(dismissed["id"], True)
    assert agent.value.code == "forbidden"


# Lists


def test_unlisted_jobs_stay_in_their_verdict_group(ws):
    """Listing status overlaps every verdict group until the source lists the job again."""
    names = ("fits", "maybe", "kept", "hidden", "hidden and gone", "unchecked", "gone", "taken")
    jobs = {name: add_job(ws, name, company=f"{name} GmbH") for name in names}
    ws.db.execute(
        "UPDATE postings SET unlisted_at=last_seen_at WHERE job_id IN "
        "(SELECT id FROM jobs WHERE title IN ('gone','hidden and gone','kept','taken'))"
    )
    judge(
        ws,
        item(jobs["fits"]),
        item(jobs["maybe"], "maybe"),
        *(item(jobs[name], "no_fit") for name in ("kept", "hidden", "hidden and gone", "taken")),
    )
    ws.keep_job(jobs["kept"]["id"], True)
    ws.set_triage(jobs["taken"]["id"], "shortlisted", None)
    listed = {name: {*ids} for name, ids in groups(ws).items()}
    assert listed == {
        "relevant": {jobs[name]["id"] for name in ("fits", "maybe", "kept")},
        "hidden": {jobs[name]["id"] for name in ("hidden", "hidden and gone")},
        "unchecked": {jobs[name]["id"] for name in ("unchecked", "gone")},
        "unlisted": {jobs[name]["id"] for name in ("gone", "hidden and gone", "kept")},
    }
    gone = groups(ws, signal="no_longer_listed")
    assert gone["unchecked"] == [jobs["gone"]["id"]]
    assert set(gone["unlisted"]) == listed["unlisted"]
    ws.db.execute("UPDATE postings SET unlisted_at=NULL WHERE job_id=?", (jobs["gone"]["id"],))
    relisted = groups(ws, company="gone GmbH")
    assert relisted["unchecked"] == [jobs["gone"]["id"]]
    assert relisted["unlisted"] == []
    # The filter applies before the page.
    page = ws.list_jobs(verdict="relevant", limit=1, offset=2)
    assert page["total"] == 3 and len(page["items"]) == 1


def test_the_best_match_lists_fits_and_kept_then_maybe_last_found_first(ws):
    names = ("unchecked", "fits 1", "maybe 1", "kept", "no_fit", "maybe 2", "fits 2")
    jobs = {name: add_job(ws, name, company=f"{name} GmbH") for name in names}
    judged = {name: name.split()[0] for name in names if name != "unchecked"}
    judged["kept"] = "no_fit"
    judge(ws, *(item(jobs[name], verdict) for name, verdict in judged.items()))
    ws.keep_job(jobs["kept"]["id"], True)
    order = [job["title"] for job in ws.list_jobs(sort="best")["items"]]
    assert order == ["fits 2", "kept", "fits 1", "maybe 2", "maybe 1", "unchecked", "no_fit"]
    pages = [ws.list_jobs(sort="best", limit=1, offset=at)["items"][0]["title"] for at in range(7)]
    assert pages == order


def test_best_match_orders_each_verdict_before_paging_and_leaves_kept_in_place(
    app, mcp, owner_token
):
    """Street reads the first two over REST. A caller paging over MCP sees the same jobs."""
    ws = app.state.workspace
    describe(app.state.preferences, "looking_for", 0, LOOKING_FOR)
    expected = []
    for verdict in ("fits", "maybe"):
        for score in (95, 70, 30, 0):
            job = add_job(ws, f"{verdict} {score}")
            stored(ws, job, verdict, score=score)
            expected.append(job["id"])
            if verdict == "fits" and score == 70:
                kept = add_job(ws, "kept", company="Kept GmbH")
                stored(ws, kept, "no_fit", ("auch nachts", "no"))
                ws.keep_job(kept["id"], True)

    expected.insert(2, kept["id"])
    query = {"triage": "new", "verdict": "relevant", "sort": "best", "limit": 2}
    first = mcp.client.get(
        "/api/v1/jobs", headers=owner_token["headers"], params={**query, "include_counts": True}
    ).json()
    assert [job["id"] for job in first["items"]] == expected[:2]
    assert all("score" not in job["verdict"] for job in first["items"])
    pages = []
    for offset in range(0, len(expected), 2):
        page, error = mcp.call("jobs_list", {**query, "offset": offset})
        assert error is None
        assert all("score" not in job["verdict"] for job in page["items"])
        pages.extend(job["id"] for job in page["items"])
    assert pages == expected


FOUND = "2026-12-10T00:30:00.000000+00:00"


@pytest.mark.parametrize(
    ("metadata", "day"),
    [
        ({"date_posted": "2026-12-03"}, "2026-12-03"),
        ({"published_at": "2026-12-03"}, "2026-12-03"),
        # A moment counts by its UTC day.
        ({"published_at": "2026-12-03T23:30:00Z"}, "2026-12-03"),
        ({"published_at": "2026-12-03T23:30:00-05:00"}, "2026-12-04"),
        ({"published_at": "2026-12-03T00:30:00+01:00"}, "2026-12-02"),
        ({"date_posted": "2026-12-03 23:30:00-05:00"}, "2026-12-04"),
        ({"published_at": "2026-12-03T00:30:00.5+0100"}, "2026-12-02"),
        ({"published_at": "2026-12-03T24:00:00Z"}, "2026-12-04"),
        # Without a zone, the day as written.
        ({"published_at": "2026-12-03T23:30"}, "2026-12-03"),
        # The moment before the day the source names, the day when the moment is none.
        ({"published_at": "2026-12-03T23:30:00Z", "date_posted": "2026-12-04"}, "2026-12-03"),
        *(
            ({"published_at": unreal, "date_posted": "2026-12-04"}, "2026-12-04")
            for unreal in (
                "2026-02-30",
                "2026-02-30T10:00:00Z",
                "2026-12-02T24:15:00Z",
                "2026-12-02T10:60:00Z",
                "2026-12-02T10:00:00+01:75",
                "2026-12-02T",
                "yesterday",
            )
        ),
        # No calendar date at all: the day the job was found.
        ({"date_posted": "2026-02-30"}, "2026-12-10"),
        ({"date_posted": "2026-13-01"}, "2026-12-10"),
        ({"date_posted": "now"}, "2026-12-10"),
        ({"date_posted": "12:00"}, "2026-12-10"),
        ({"date_posted": 2460000}, "2026-12-10"),
        ({"date_posted": ["2026-12-03"]}, "2026-12-10"),
        ({"date_posted": None}, "2026-12-10"),
        ({}, "2026-12-10"),
        # Never fresher than the day the job was found.
        ({"date_posted": "2026-12-10"}, "2026-12-10"),
        ({"date_posted": "2027-12-03"}, "2026-12-10"),
        ({"published_at": "2026-12-10T23:30:00-05:00"}, "2026-12-10"),
    ],
)
def test_the_day_of_an_ad(ws, metadata, day):
    """The first real date the source gave, in UTC and at most the day the job was found."""
    job = add_job(ws)
    ws.update_job(job["id"], {"expected_version": job["version"], "metadata": metadata})
    ws.db.execute("UPDATE jobs SET created_at=? WHERE id=?", (FOUND, job["id"]))
    assert ws.db.one(f"SELECT {AD_DAY_SQL} AS day FROM jobs j")["day"] == day


def test_the_best_match_lists_the_last_found_of_each_step_first(ws):
    """Whatever the day of the ad: the old ones are found last, as after adding a source."""
    days = {"fresh": "2026-12-09", "undated": None, "future": "2027-06-01", "old": "2026-11-01"}
    found = {"fresh": "09", "undated": "08", "future": "07", "old": "10"}
    given = {"fits": "fits", "maybe": "maybe", "unchecked": None, "no_fit": "no_fit"}
    for group, verdict in given.items():
        for name, day in days.items():
            title = f"{group} {name}"
            job = add_job(ws, title, company=f"{title} GmbH", metadata={"date_posted": day})
            ws.db.execute(
                "UPDATE jobs SET created_at=? WHERE id=?",
                (f"2026-12-{found[name]}T10:00:00.000000+00:00", job["id"]),
            )
            if verdict:
                judge(ws, item(job, verdict))
    order = [job["title"] for job in ws.list_jobs(sort="best")["items"]]
    names = sorted(days, key=found.get, reverse=True)
    assert order == [f"{group} {name}" for group in given for name in names]
    last = [job["title"].split()[1] for job in ws.list_jobs(sort="found")["items"]]
    assert last == [name for name in names for _ in given]
    newest = [job["title"].split()[1] for job in ws.list_jobs(sort="newest")["items"]]
    assert newest == [name for name in days for _ in given]


def test_the_day_found_is_that_of_the_first_posting(ws):
    """A job that was merged keeps the day its earliest posting was found, as the page says it."""
    jobs = [add_job(ws, name, company=f"{name} GmbH") for name in ("one", "two", "three")]
    earlier = "2026-01-05T10:00:00.000000+00:00"
    query = "UPDATE postings SET first_seen_at=? WHERE job_id=?"
    ws.db.execute(query, (earlier, jobs[2]["id"]))
    listed = ws.list_jobs(sort="found")["items"]
    assert [job["title"] for job in listed] == ["two", "one", "three"]
    assert listed[-1]["ad_age"]["found_at"] == earlier


# Restoring what an agent dismissed


def restore_one(ws, ids):
    """Restore each job on its own."""
    for job_id in ids:
        ws.set_triage(job_id, "new", None)


def restore_in_bulk(ws, ids):
    """Restore the jobs as the dashboard does with a selection."""
    items = [{"id": job_id, "expected_version": ws.get_job(job_id)["version"]} for job_id in ids]
    assert ws.bulk_jobs({"action": "new", "items": items})["failed"] == 0


def restore_as_a_batch(ws, ids):
    """Restore the jobs of the agent's one call, found by who dismissed them."""
    listed = ws.list_jobs(triage="dismissed", dismissed_by="agent")["items"]
    assert {job["id"] for job in listed} == set(ids)
    items = [{"job_id": job["id"], "to": "new"} for job in listed]
    assert ws.triage_jobs(JobTriage(items=items))["failed"] == 0


@pytest.mark.parametrize("restore", [restore_one, restore_in_bulk, restore_as_a_batch])
def test_restoring_what_an_agent_dismissed_keeps_a_hidden_job(ws, restore):
    no_fit, maybe, unjudged = (add_job(ws, f"Pflegefachkraft {index}") for index in range(3))
    judge(ws, item(no_fit, "no_fit"), item(maybe, "maybe"))
    ids = [job["id"] for job in (no_fit, maybe, unjudged)]
    with acting_as(AGENT):
        for job_id in ids:
            ws.set_triage(job_id, "dismissed", None, "Nachtdienst.")
    with acting_as(OWNER):
        restore(ws, ids)
    listed = groups(ws)
    assert set(listed["relevant"]) == {no_fit["id"], maybe["id"]}
    assert listed["unchecked"] == [unjudged["id"]]
    assert ws.get_job(no_fit["id"])["verdict"]["kept_at"]
    assert ws.get_job(maybe["id"])["verdict"]["kept_at"] is None
    kept = ws.db.all("SELECT job_id,actor FROM events WHERE kind='verdict_kept'")
    assert kept == [{"job_id": no_fit["id"], "actor": "owner"}]


@pytest.mark.parametrize(
    ("dismisses", "restores"), [(OWNER, OWNER), (AGENT, AGENT), (OWNER, AGENT)]
)
def test_only_the_owner_overruling_an_agent_keeps_a_restored_job(ws, dismisses, restores):
    job = add_job(ws)
    judge(ws, item(job, "no_fit"))
    with acting_as(dismisses):
        ws.set_triage(job["id"], "dismissed", None)
    with acting_as(restores):
        ws.set_triage(job["id"], "new", None)
    assert groups(ws)["hidden"] == [job["id"]]
    assert ws.db.one("SELECT 1 FROM events WHERE kind='verdict_kept'") is None


def test_a_keep_outlives_dismissing_and_restoring_the_job_again(ws):
    job = add_job(ws)
    judge(ws, item(job, "no_fit"))
    with acting_as(AGENT):
        ws.set_triage(job["id"], "dismissed", None)
    with acting_as(OWNER):
        ws.set_triage(job["id"], "new", None)
        kept_at = ws.get_job(job["id"])["verdict"]["kept_at"]
        ws.set_triage(job["id"], "dismissed", None)  # the undo of the restore
    assert not any(groups(ws).values())
    for dismisses in (None, AGENT):
        if dismisses:
            with acting_as(dismisses):
                ws.set_triage(job["id"], "dismissed", None)
        with acting_as(OWNER):
            ws.set_triage(job["id"], "new", None)
        assert groups(ws)["relevant"] == [job["id"]]
        assert ws.get_job(job["id"])["verdict"]["kept_at"] == kept_at
    assert ws.db.one("SELECT count(*) AS n FROM events WHERE kind='verdict_kept'")["n"] == 1
    # Taking the Keep back hides it, as for any other kept job.
    with acting_as(OWNER):
        ws.keep_job(job["id"], False, kept_at)
    assert groups(ws)["hidden"] == [job["id"]]


# Life of the record


def merge(ws, source, target):
    """Merge a job into another at their current versions."""
    versions = [ws.get_job(job["id"])["version"] for job in (source, target)]
    return ws.merge_jobs(source["id"], target["id"], *versions)


def test_a_verdict_goes_with_its_job_and_a_merge_keeps_the_targets(ws):
    target, bare, forgotten = (add_job(ws, f"Pflegefachkraft {index}") for index in range(3))
    sources = [add_job(ws, f"Kopie {index}") for index in range(2)]
    judge(ws, item(target), *(item(job, "no_fit") for job in (*sources, forgotten)))
    assert merge(ws, sources[0], target)["verdict"]["verdict"] == "fits"
    assert merge(ws, sources[1], bare)["verdict"] is None
    ws.forget_job(forgotten["id"], forgotten["version"])
    assert ws.db.all("SELECT job_id FROM job_verdicts") == [{"job_id": target["id"]}]


@pytest.mark.parametrize("verdict", ["no_fit", "fits", "maybe"])
def test_a_merge_carries_a_keep_to_a_target_marked_no_fit(ws, verdict):
    source, target = add_job(ws, "Kopie"), add_job(ws)
    judge(ws, item(source, "no_fit"), item(target, verdict))
    kept_at = ws.keep_job(source["id"], True)["verdict"]["kept_at"]
    merged = merge(ws, source, target)["verdict"]
    assert (merged["verdict"], merged["kept_at"]) == (
        verdict,
        kept_at if verdict == "no_fit" else None,
    )
    assert groups(ws)["relevant"] == [target["id"]]


def test_a_merge_leaves_the_targets_own_keep(ws):
    source, target = add_job(ws, "Kopie"), add_job(ws)
    judge(ws, item(source, "no_fit"), item(target, "no_fit"))
    kept_at = ws.keep_job(target["id"], True)["verdict"]["kept_at"]
    assert merge(ws, source, target)["verdict"]["kept_at"] == kept_at


def test_only_a_readable_check_filters_and_labels_the_current_ad(ws):
    """Both languages match. Missing evidence and guesses cannot hide an ad."""
    german = {"tag": "de-CH", "quote": "Wir suchen"}
    english = {"tag": "en", "quote": "Day shifts only."}
    both = add_job(ws, "Both", posting=POSTING + " Day shifts only.")
    one = add_job(ws, "One")
    old = add_job(ws, "Old")
    unchecked = add_job(ws, "Unchecked")
    missing = add_job(ws, "Missing")
    ws.db.execute("""UPDATE job_signals SET language='fr', languages='["fr"]'""")

    def check(job, languages):
        """Return the answer, including a requirement unrelated to the ad's language."""
        ad = NOTHING_STATED | {
            "written_in": languages,
            "languages": [
                {
                    "language": "Yoruba",
                    "tag": "yo",
                    "choice": 1,
                    "need": "required",
                    "level": None,
                    "quote": "",
                }
            ],
        }
        return item(job, ad=ad)

    result = judge(
        ws,
        check(both, [german, english]),
        check(one, [german, german]),
        item(old),
        check(missing, [english]),
    )
    assert result["succeeded"] == 4

    def listed(**filters):
        """Check the count and list on the same read."""
        page = ws.list_jobs(include_counts=True, **filters)
        assert page["total"] == len(page["items"]) == page["counts"]["new"]
        return {job["title"]: job["signals"]["languages"] for job in page["items"]}

    unknown = {job["title"]: [] for job in (old, unchecked, missing)}
    matched = unknown | {"Both": ["de", "en"]}
    assert listed(posting_language="en-US") == listed(posting_language_not="de") == matched
    assert listed(posting_language="German") == matched | {"One": ["de"]}
    assert listed(posting_language="fr") == unknown
    assert ws.get_job(one["id"])["signals"]["language"] == "de"
    facets = ws.list_jobs(include_facets=True, posting_language="en")["facets"]
    assert facets["posting_languages"] == ["de", "en"] and facets["required_languages"] == ["yo"]
    with acting_as(token_actor("t_2", "Discovery", "agent", "discovery")):
        hidden = ws.list_jobs(include_facets=True, posting_language="fr")
        assert hidden["total"] == 5 and not any(
            job["signals"]["languages"] for job in hidden["items"]
        )
        assert (
            not hidden["facets"]["posting_languages"] and not hidden["facets"]["required_languages"]
        )
    ws.update_job(both["id"], {"expected_version": both["version"], "posting": "Another ad."})
    assert listed(posting_language="fr") == unknown | {"Both": []}
    assert ws.list_jobs(include_facets=True)["facets"]["posting_languages"] == ["de"]


def test_verdicts_are_exported_and_survive_a_backup_and_restore(ws, tmp_path):
    written = [{"tag": "de", "quote": "Wir suchen"}]
    judge(ws, item(add_job(ws), "no_fit", ad=NOTHING_STATED | {"written_in": written}))
    backup = tmp_path / "backup.sqlite"
    ws.db.backup(backup)
    before = ws.db.all("SELECT * FROM job_verdicts")
    other = Workspace(tmp_path / "other" / "chai.sqlite")
    assert restore_database(other, backup)["restored"]
    assert other.db.all("SELECT * FROM job_verdicts") == before and len(before) == 1
    exported = json.loads("".join(export_records(ws.db)))
    assert [verdict["quotes"] for verdict in exported["job_verdicts"]] == [
        ["auch nachts", "auch nachts und"]
    ]
    assert exported["job_verdicts"][0]["basis"]["ad"]["written_in"] == written
    assert exported["job_signals"][0]["languages"] == []


# Surfaces


def test_an_agent_judges_over_mcp_and_the_owner_keeps_over_rest(app, mcp, owner_token):
    """An agent can judge a named job even when it is too old for automatic checks."""
    workspace = app.state.workspace
    describe(app.state.preferences, "ruled_out", 0, RULED_OUT)
    job = add_job(workspace, metadata={"date_posted": "2020-01-01"})
    call = {
        "person_version": person_version(workspace),
        "items": [item(job, "no_fit", rules_out=[{"quote": "auch nachts", "line": 1}])],
    }
    result, error = mcp.call("jobs_judge", call)
    assert error is None and result["succeeded"] == 1
    listed, _ = mcp.call("jobs_list", {"verdict": "hidden", "include_counts": True})
    assert listed["items"][0]["verdict"]["reason"] == "Tagespflege in Bonn."
    assert listed["counts"]["verdicts"]["hidden"] == 1
    client, path = mcp.client, f"/api/v1/jobs/{job['id']}"
    client.headers.update(owner_token["headers"])
    kept = client.post(path + "/keep", json={"kept": True})
    assert kept.status_code == 200 and kept.json()["verdict"]["kept_at"]
    for body in ({"kept": False}, {"kept": True, "expected_kept_at": "2026-12-01T08:00:00+00:00"}):
        assert client.post(path + "/keep", json=body).status_code == 422
    kept_at = kept.json()["verdict"]["kept_at"]
    stale = {"kept": False, "expected_kept_at": "2026-12-01T08:00:00+00:00"}
    refused = client.post(path + "/keep", json=stale)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "conflict"
    assert refused.json()["error"]["details"] == {"current_kept_at": kept_at, "id": job["id"]}
    undone = client.post(path + "/keep", json={"kept": False, "expected_kept_at": kept_at})
    assert undone.status_code == 200 and undone.json()["verdict"]["kept_at"] is None
    assert client.post(path + "/keep", json={"kept": True}).status_code == 200
    detail = client.get(path).json()["verdict"]
    assert detail["quotes"][0] == "auch nachts" and detail["against"] == "Nachtschichten"
    page = client.get("/api/v1/jobs", params={"verdict": "relevant", "sort": "best"}).json()
    assert [entry["id"] for entry in page["items"]] == [job["id"]]
    assert client.get("/api/v1/jobs", params={"verdict": "other"}).status_code == 422


def post_judgment(client, call):
    """POST a judgment whose text may hold lone surrogates, which only JSON escapes carry."""
    return client.post(
        "/api/v1/jobs/judge",
        content=json.dumps(call),
        headers={"Content-Type": "application/json"},
    )


def test_a_reason_that_cannot_be_stored_fails_its_item_alone(app, client):
    workspace = app.state.workspace
    describe(app.state.preferences, "ruled_out", 0, RULED_OUT)
    jobs = [add_job(workspace, f"Pflegefachkraft {index}") for index in range(3)]
    items = [item(jobs[0]), item(jobs[1], reason="Tag \ud83d in Bonn."), item(jobs[2])]
    call = {"person_version": person_version(workspace), "items": items}
    response = post_judgment(client, call)
    assert response.status_code == 200
    results = response.json()["items"]
    assert [entry["ok"] for entry in results] == [True, False, True]
    assert (results[1]["error"]["status"], results[1]["error"]["code"]) == (422, "verdict_reason")


@pytest.mark.parametrize("field", ["model", "job_id", "quote", "how"])
def test_a_call_with_text_that_cannot_be_stored_stores_nothing(app, client, field):
    workspace = app.state.workspace
    describe(app.state.preferences, "ruled_out", 0, RULED_OUT)
    items = [item(add_job(workspace, f"Pflegefachkraft {index}")) for index in range(2)]
    call = {"person_version": person_version(workspace), "items": items}
    where = {
        "model": call,
        "job_id": items[1],
        "quote": items[1]["points"][0],
        "how": items[1]["points"][0],
    }
    where[field][field] = "x\ud83d"
    response = post_judgment(client, call)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation"
    assert workspace.db.all("SELECT * FROM job_verdicts") == []


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        ("Java", False),
        ("Script tools", False),
        ("JavaScript", True),
        ("C++/Rust", True),
        ("(m/w/d)", True),
        ("tools.", True),
        ("5 years", False),
        ("Open to: United States", True),
        ("united states", True),
        ("Pay field: USD 25", True),
        ("Pay field: USD 2", False),
    ],
)
def test_a_quote_is_whole_words_of_what_the_program_read(ws, quote, found):
    """Of the ad, or of the fields of the site that stand at its head."""
    posting = "Engineer(m/w/d): build JavaScript tools. C++/Rust, 15 years."
    fields = {
        "is_remote": True,
        "eligible_countries": ["US"],
        "ats": "lever",
        "salary": {"min": 25, "max": 25, "currency": "USD", "interval": "per-hour-wage"},
    }
    job = ws.ingest_job({"posting": posting, "metadata": fields}, metadata_origin="provider")
    answer = item(job, "no_fit", (quote, "no"))
    result = judge(ws, answer)["items"][0]
    assert result["ok"] is found
    if found:
        assert ws.get_job(job["id"])["verdict"]["quotes"] == [quote]
    else:
        assert result["error"]["code"] == "quote_not_found"


def test_best_match_orders_scores_including_zero(ws):
    """Sort within each verdict, leaving kept jobs in place and ties in found order."""
    for verdict in ("fits", "maybe"):
        for title, score in (("high", 95), ("zero", 0), ("tie", 95), ("middle", 60)):
            stored(ws, add_job(ws, f"{verdict} {title}"), verdict, score=score)
    kept = add_job(ws, "Kept")
    stored(ws, kept, "no_fit")
    ws.keep_job(kept["id"], True)
    stored(ws, add_job(ws, "Another fit"), "fits", score=1)
    expected = [
        "fits tie",
        "Kept",
        "fits high",
        "fits middle",
        "Another fit",
        "fits zero",
        "maybe tie",
        "maybe high",
        "maybe middle",
        "maybe zero",
    ]
    assert [row["title"] for row in ws.list_jobs(sort="best")["items"]] == expected


def test_a_point_can_cite_one_known_line_beside_wrong_numbers(ws):
    """Invalid references cannot replace a known one or discard the reason."""
    job = add_job(ws)
    entry = item(job)
    entry["points"][0]["facts"] = [0, 77, 1, -2]
    entry["rules_out"] = [{"line": 77, "quote": "Bonn"}, {"line": 3, "quote": "auch nachts"}]
    assert judge(ws, entry)["succeeded"] == 1
    verdict = ws.get_job(job["id"])["verdict"]
    assert verdict["rows"][0]["line"] == LOOKING_FOR[0]
    assert [rule["quote"] for rule in verdict["rules_out"]] == ["auch nachts"]
    basis = json.loads(ws.db.one("SELECT basis FROM job_verdicts")["basis"])
    assert len(basis["points"][0]["facts"]) == len(basis["rules_out"]) == 1


def test_a_travel_conflict_does_not_pair_the_persons_wish_with_a_company_car(ws):
    """The check cites experience for the point and a separate wish for the conflict."""
    wish = "No jobs with a lot of travel. A few days a quarter at a customer is my limit."
    describe(PreferencesService(ws), "ruled_out", 1, [wish])
    visits = "Vorführung unserer Greifer bei Kunden, an drei bis vier Tagen pro Woche"
    car = "Wir bieten Fixum und Provision, Firmenwagen auch zur privaten Nutzung."
    job = add_job(ws, "Vertriebsingenieur", posting=f"{visits}. {car}")
    detail = stored(
        ws,
        job,
        "no_fit",
        (visits, "partly", 1),
        rules_out=[{"line": 3, "quote": visits}],
        highlights=[car],
    )
    assert detail["against"] == wish
    assert detail["rules_out"] == [{"line": wish, "quote": visits}]
    assert detail["highlights"] == [car]
    assert car not in detail["quotes"]
    assert json.loads(ws.db.one("SELECT basis FROM job_verdicts")["basis"])["highlights"] == [car]
    only = stored(ws, job, "no_fit", points=[], rules_out=[], highlights=[car])
    assert only["quotes"] == [car] and only["rules_out"] == []


def test_a_partial_employer_name_keeps_the_title_out_but_not_the_request(ws):
    """Match whole words, ignoring case and the employer's legal form."""
    for title in ("Nurse at Beispiel", "BEISPIEL assistant", "Beispielstadt GmbH"):
        stored(ws, add_job(ws, title, company="Beispiel Pflege GmbH"), "maybe")
    with ws.db.connect() as conn:
        assert profile_demands(conn).splitlines() == [
            "Beispielstadt GmbH",
            *["- unclear: im Schichtdienst"] * 3,
        ]
