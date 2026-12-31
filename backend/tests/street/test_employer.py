"""One employer, as far as the saved jobs tell."""

import json

import pytest

from chai.career.preferences import PreferencesService
from chai.jobs.discovery import SourceCreate
from chai.jobs.discovery.directory import DIRECTORY, read_boards
from chai.models import NoteInput
from chai.street.employer import at_employer
from chai.web.interfaces.operation import without_empty
from jobs.test_managed_sources import LINE
from jobs.test_verdicts import add_job, describe, stored
from street.test_outcomes import attempt, days_ago, move, reply


def ad(ws, company, title="Engineer", posting="Build tools.", **fields):
    """Save an invented job and return its id."""
    return ws.ingest_job(dict(company=company, title=title, posting=posting, **fields))["id"]


def test_only_legal_endings_join_and_only_a_current_fit_shows(workspace):
    """A changed search removes the fit, even on a different job's page."""
    preferences = PreferencesService(workspace)
    describe(preferences, "looking_for", 0, ["Pflege in Bonn"])
    job = add_job(workspace, company="X GmbH")
    other = ad(workspace, "X SE")
    for company in ("X Switzerland", "X Group", "X-Y", "Y X", "X International GmbH"):
        ad(workspace, company)
    stored(workspace, job)
    facts = at_employer(workspace.db, other)
    assert facts["names"] == ["X GmbH", "X SE"]
    assert facts["ads"] == 2
    [match] = facts["other_jobs"]
    assert match["id"] == job["id"]
    assert match["fit"] == {
        "reason": "Tagespflege in Bonn.",
        "judged_by": "agent:Synthetic agent",
        "model": "",
    }
    describe(preferences, "looking_for", 1, ["Pflege in Berlin"])
    assert "fit" not in at_employer(workspace.db, other)["other_jobs"][0]


def test_nothing_to_show_and_one_reviewed_employer(workspace, monkeypatch):
    """Use a synthetic directory entry. No search link alone warrants a block."""
    job = ad(workspace, "Example Works GmbH")
    assert at_employer(workspace.db, job) is None
    entry = next(item for item in DIRECTORY.items if item.industries).model_copy(
        update={
            "name": "Example Works",
            "industries": ["simulation"],
            "cities": ["Munich"],
            "provenance": "https://example.org/careers",
        }
    )
    monkeypatch.setattr(DIRECTORY, "items", [entry])
    facts = at_employer(workspace.db, job)
    assert facts["industries"] == ["simulation"]
    assert facts["cities"] == ["Munich"]
    assert facts["careers"] == "https://example.org/careers"
    assert facts["names"] == ["Example Works GmbH"]
    assert facts["reviewed_name"] == "Example Works" and facts["name_match_only"]


@pytest.mark.parametrize(
    "company",
    [
        "LinkedIn",
        "Indeed",
        "Indeed.com",
        "Arbeitnow Germany",
        "Example Jobbörse",
        "StepStone",
        "jobs.example.org",
        "Unknown company",
    ],
)
def test_a_site_gets_no_history_even_with_notes(workspace, company):
    """The host saved in place of a company is no employer."""
    job = ad(workspace, company, url="https://jobs.example.org/ad")
    workspace.add_note(job, NoteInput(body="Ask about hours."))
    assert at_employer(workspace.db, job) is None


def test_an_agency_in_another_ad_counts_but_a_denial_does_not(workspace):
    """One explicit agency statement stops the join in either direction."""
    job = ad(workspace, "Example", posting="We are not a recruitment agency.")
    ad(workspace, "Example SE", "Test engineer")
    assert at_employer(workspace.db, job)["ads"] == 2
    agency = ad(workspace, "Example GmbH", "Designer", "We are a recruitment agency.")
    assert at_employer(workspace.db, job)["ads"] == 3
    workspace.db.execute(
        "INSERT INTO job_verdicts(job_id,verdict,reason,basis,content_version,"
        "looking_for_version,ruled_out_version,judged_by,judged_at) "
        "VALUES(?,'maybe','Fair.',?,1,1,1,'owner','2026-12-20')",
        (agency, json.dumps({"ad": {"agency": {"value": "yes"}}})),
    )
    assert at_employer(workspace.db, job) is at_employer(workspace.db, agency) is None


def test_pay_that_only_a_check_read_counts_too(workspace):
    """A current check supplies pay where the site has none. Currency stays unknown when missing."""
    texts = ("Good pay.", "Fair pay.", "Bis zu 25 € pro Stunde.", "Pay on request.")
    jobs = [ad(workspace, "Example", f"Job {n}", text) for n, text in enumerate(texts)]
    pay = {"from": 16.5, "to": None, "per": "hour", "currency": "EUR", "quote": ""}
    for job, currency in zip(jobs, ("EUR", None, "EUR", "EUR"), strict=True):
        basis = json.dumps({"ad": {"pay": pay | {"currency": currency}}})
        workspace.db.execute(
            "INSERT INTO job_verdicts(job_id,verdict,reason,basis,content_version,"
            "looking_for_version,ruled_out_version,judged_by,judged_at) "
            "VALUES(?,'maybe','Fair.',?,1,1,1,'owner','2026-12-20')",
            (job, basis),
        )
    workspace.db.execute("UPDATE jobs SET content_version=2 WHERE id=?", (jobs[3],))
    facts = at_employer(workspace.db, jobs[0])
    assert (facts["ads_with_pay"], facts["ads_with_unclear_pay"], facts["ads"]) == (2, 1, 4)
    assert facts["pay"] == [{"currency": "EUR", "period": "hour", "min": 16.5, "max": None}]


def test_pay_keeps_its_units_and_counts_ads_once(workspace):
    """The site supplies the units. The person's salary expectation stays out."""
    for title, (low, high, currency, interval) in enumerate(
        (
            (70000, 80000, "EUR", "per-year-salary"),
            (85000, 95000, "EUR", "per-year-salary"),
            (None, 25, "EUR", "per-hour-wage"),
            (50000, 70000, "USD", "per-year-salary"),
            (60000, None, None, "per-year-salary"),
        )
    ):
        salary = {"min": low, "max": high, "currency": currency, "interval": interval}
        job = workspace.ingest_job(
            {
                "company": "Example",
                "title": f"Job {title}",
                "posting": "Day shifts.",
                "metadata": {"ats": "lever", "salary": salary},
            },
            metadata_origin="provider",
        )["id"]
    move(workspace, attempt(workspace), salary="150,000 EUR")
    facts = at_employer(workspace.db, job)
    assert (facts["ads_with_pay"], facts["ads"]) == (4, 6)
    assert facts["ads_with_unclear_pay"] == 1
    assert {(p["currency"], p["period"], p["min"], p["max"]) for p in facts["pay"]} == {
        ("EUR", "year", 70000, 95000),
        ("EUR", "hour", None, 25),
        ("USD", "year", 50000, 70000),
    }


def test_history_and_notes_on_rest_and_interactive_mcp_only(app, mcp, token):
    """Read both attempts and both kinds of note. A discovery key gets neither."""
    ws = app.state.workspace
    job = ad(ws, "Example GmbH")
    sent = attempt(ws, status="applied", applied_at=days_ago(8))
    reply(ws, sent, kind="rejection", date=days_ago(4))
    again = ws.create_application({"job_id": sent["job_id"]})
    ws.add_note(job, NoteInput(body="Part time?"))
    ws.add_note(sent["job_id"], NoteInput(application_id=sent["id"], body="Ask about travel."))
    path = f"/api/v1/jobs/{job}/employer"
    result = mcp.client.get(path, headers=mcp.token["headers"]).raise_for_status().json()
    current, old = result["employer"]["applications"]
    assert current["id"] == again["id"] and current["applied_at"] is None
    assert old["recorded_outcome"] == "rejected" and old["first_recorded_reply"] == days_ago(4)
    assert {n["body"] for n in result["employer"]["notes"]} == {"Part time?", "Ask about travel."}
    assert mcp.call("jobs_employer", {"job_id": job}) == (without_empty(result), None)
    assert (
        mcp.client.get("/api/v1/jobs/missing/employer", headers=mcp.token["headers"]).status_code
        == 404
    )
    mcp.token = token(scope="discovery")
    assert mcp.client.get(path, headers=mcp.token["headers"]).status_code == 403
    _, error = mcp.call("jobs_employer", {"job_id": job})
    assert error["code"] == "scope"


def test_lever_regions_separate_notes_and_the_reviewed_board(workspace, monkeypatch):
    """The same slug on two hosts does not identify the same employer."""
    [entry] = read_boards(json.dumps([LINE | {"kind": "lever", "region": "eu"}]))
    monkeypatch.setattr(DIRECTORY, "items", [entry])
    eu = ad(workspace, entry.name, url="https://jobs.eu.lever.co/example-care/one")
    second = ad(workspace, entry.name, url="https://jobs.eu.lever.co/example-care/two")
    other = ad(workspace, entry.name, url="https://jobs.lever.co/example-care/three")
    workspace.add_note(other, NoteInput(body="Another office."))
    facts = at_employer(workspace.db, eu)
    assert not facts["notes"]
    assert [row["id"] for row in facts["other_jobs"]] == [second]
    assert facts["careers"] == entry.provenance
    assert not facts["name_match_only"]
    assert at_employer(workspace.db, other)["careers"] is None
    unknown = ad(workspace, entry.name)
    assert at_employer(workspace.db, unknown) is None


def test_a_country_job_site_does_not_count_as_another_careers_page(workspace):
    """A note from the job site also belongs beside the employer's own ad."""
    first = ad(workspace, "River", url="https://careers.example.org/a")
    other = ad(workspace, "River GmbH", url="https://www.glassdoor.de/job-listing/j?jl=1")
    workspace.add_note(other, NoteInput(body="Ask about hours."))
    assert [note["body"] for note in at_employer(workspace.db, first)["notes"]] == [
        "Ask about hours."
    ]


def test_separate_careers_addresses_and_direct_links(workspace):
    """A second address can be the direct link saved from a job site."""
    first = ad(workspace, "North", url="https://careers.example.org/a")
    ad(workspace, "North", url="https://careers.example.net/b")
    ad(
        workspace,
        "North",
        url="https://board.example.org/c",
        raw={"job_url_direct": "https://careers.example.com/c"},
    )
    assert at_employer(workspace.db, first) is None


def test_board_known_only_from_saved_source(collection):
    """An ad without an address can still have a board."""
    ws, service = collection
    ads = []
    for board in ("river", "valley"):
        source = service.create_source(
            SourceCreate(name="Example", kind="greenhouse", config={"board": board})
        )
        ads.append(ad(ws, "Example", source_id=source["id"]))
    assert at_employer(ws.db, ads[0]) is None


def test_name_matches_show_the_saved_names_and_flag_copies(workspace):
    """Possible copies count as saved ads and never as separate openings."""
    first = ad(workspace, "Lake GmbH")
    second = ad(workspace, "Lake SE")
    workspace.db.execute("UPDATE job_signals SET duplicate_of=? WHERE job_id=?", (first, second))
    facts = at_employer(workspace.db, first)
    assert facts["name_match_only"]
    [other] = facts["other_jobs"]
    assert other["company"] == "Lake SE" and other["likely_duplicate"]


def test_pay_in_prose_alone_stays_unknown(workspace):
    """No numeric range is inferred from a sentence."""
    job = ad(workspace, "River", posting="Gehalt von 3.000 € bis zu 4.000 €")
    ad(workspace, "River", "Other", "Gehalt: 80.000 €")
    ad(workspace, "River", "Third", "Jahresgehalt: 70.000")
    facts = at_employer(workspace.db, job)
    assert not facts["pay"]
    assert facts["ads_with_unclear_pay"] == 0
    assert facts["ads_with_pay"] == 0


def test_mcp_keeps_the_recorded_interview_and_closing_choice_separate(app, mcp):
    """No reply is the chosen outcome, even after an interview."""
    ws = app.state.workspace
    sent = attempt(ws, status="applied", applied_at=days_ago(20))
    reply(ws, sent, kind="interview", date=days_ago(15))
    move(ws, sent, stage="closed", outcome="no_response")
    result, error = mcp.call("jobs_employer", {"job_id": sent["job_id"]})
    assert error is None
    [record] = result["employer"]["applications"]
    assert record["first_recorded_reply"] == days_ago(15)
    assert record["recorded_outcome"] == "no_response"
    assert record["closed_on"] == days_ago(0)


def test_missing_lever_region_cannot_confirm_a_global_directory_match(workspace, monkeypatch):
    """The board slug survives without its region when a source has gone."""
    [entry] = read_boards(json.dumps([LINE | {"kind": "lever", "region": "global"}]))
    monkeypatch.setattr(DIRECTORY, "items", [entry])
    job = ad(workspace, entry.name, metadata={"ats": "lever", "board": LINE["board"]})
    assert at_employer(workspace.db, job) is None
