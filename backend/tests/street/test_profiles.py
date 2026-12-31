"""One record per employer, read on the dashboard and over MCP."""

import json

import pytest

from chai.common import now
from chai.jobs.discovery.directory import DIRECTORY, read_boards
from chai.jobs.judging import after
from chai.store.operations import restore_database
from chai.street import profiles
from chai.street.employer import at_employer
from jobs.test_managed_sources import LINE
from jobs.test_verdicts import add_job

URL = "https://www.example.org/history"


def finding(name="River", city="Bonn", careers=""):
    """An invented company with six sourced lines."""
    facts = {
        "product": "Weighing scales.",
        "experience": "Two reviews praise the training.",
        "pay": "Technicians in Bonn earn 50,000 euros a year.",
        "size": "The team has 25 people.",
        "office": "Two days a week on site.",
        "question": "How long is the training?",
    }
    return {
        "name": name,
        "city": city,
        "careers": careers,
        "identity_url": URL,
        "lines": [
            {"kind": kind, "text": text, "url": URL, "date": None} for kind, text in facts.items()
        ],
    }


def test_one_missing_source_costs_just_that_line_and_uncertainty_costs_the_profile():
    """Neither a near match nor a second copy can stand for this company."""
    answer = finding()
    batch = {"key": {key: answer[key] for key in ("name", "city", "careers")}}
    reply = {"urls": [URL], "proposal": {"companies": [answer]}}
    answer["lines"][0]["url"] = URL + "?fake"
    lines, dropped_lines = profiles.checked(reply, batch)["key"]
    assert dropped_lines and len(lines) == 5
    answer["lines"].pop()
    lines, dropped_lines = profiles.checked(reply, batch)["key"]
    assert dropped_lines and len(lines) == 4
    for changes in (
        {"city": "Bremen"},
        {"identity_url": None},
        {"name": "River AG"},
    ):
        reply["proposal"]["companies"] = [answer | changes]
        assert profiles.checked(reply, batch) == {}
    reply["proposal"]["companies"] = [answer, answer]
    with pytest.raises(ValueError):
        profiles.checked(reply, batch)
    reply["proposal"]["companies"] = [answer | {"lines": [], "identity_url": None}]
    assert profiles.checked(reply, batch) == {}
    reply["searches_complete"] = True
    assert profiles.checked(reply, batch) == {"key": ([], False)}


def test_the_employer_tool_and_rest_read_the_same_clean_profile(app, mcp, owner_token):
    """Share a legal ending, never a conflicting destination or a stand-in."""
    ws = app.state.workspace
    job = add_job(ws, company="River", url="https://boards.greenhouse.io/river/jobs/1")
    other = add_job(ws, company="River AG", url="https://boards.greenhouse.io/river/jobs/2")
    different = add_job(ws, company="River", url="https://boards.greenhouse.io/brook/jobs/3")
    with ws.db.transaction() as conn:
        key, clues = profiles.company(conn, job["id"])
        answer = finding()
        answer["lines"][0]["text"] = "Weigh\u200bing scales."
        found = profiles.checked({"urls": [URL], "proposal": {"companies": [answer]}}, {key: clues})
        lines, dropped_lines = found[key]
        profiles.save(conn, key, "claude", lines, dropped_lines=dropped_lines)
    assert profiles.profile(ws.db, different["id"]) is None
    read, error = mcp.call("jobs_employer", {"job_id": other["id"]})
    assert error is None
    path = "/api/v1/jobs/" + job["id"] + "/employer"
    view = mcp.client.get(path, headers=owner_token["headers"]).json()["profile"]
    assert view["program"] == "claude" and not view["outdated"]
    assert read["profile"]["lines"][0]["text"] == view["lines"][0]["text"] == "Weighing scales."
    assert view["lines"][0]["site"] == "example.org" and view["lines"][0]["date"] is None


def test_a_backup_keeps_old_lines_and_dates(workspace, tmp_path):
    """A restored profile remains old and a stored site cannot override its URL."""
    job = add_job(workspace, company="River")
    with workspace.db.transaction() as conn:
        key, _ = profiles.company(conn, job["id"])
        profiles.save(conn, key, "codex", finding()["lines"])
        data = json.loads(
            conn.execute("SELECT data FROM settings WHERE key=?", (key,)).fetchone()[0]
        )
        data["checked_at"] = after(now(), -91 * 1440)
        data["lines"][0]["url"] = "javascript:alert(1)"
        conn.execute("UPDATE settings SET data=? WHERE key=?", (json.dumps(data), key))
    copy = tmp_path / "saved.sqlite"
    workspace.db.backup(copy)
    workspace.set_settings(key, {})
    restore_database(workspace, copy)
    view = profiles.profile(workspace.db, job["id"])
    assert view["outdated"] and len(view["lines"]) == 5
    assert view["checked_at"] == data["checked_at"]


def test_one_answer_cannot_identify_two_separate_employers_with_the_same_clues():
    """Different boards can have the same name and city without a reviewed address."""
    clues = {"name": "River", "city": "Bonn", "careers": ""}
    reply = {"urls": [URL], "proposal": {"companies": [finding()]}}
    assert profiles.checked(reply, {"first": clues, "second": clues}) == {}


def test_the_public_clues_cannot_mention_a_file_or_skill(workspace, monkeypatch):
    """Use a board with a marked address and the same syntax in an ad."""
    name = "River$team:local_7-a [$more](/private folder/skill) @file"
    board = next(item for item in DIRECTORY.items if item.industries).model_copy(
        update={
            "name": name,
            "industries": ["manufacturing"],
            "provenance": "https://example.org/@path/$more",
        }
    )
    monkeypatch.setattr(DIRECTORY, "items", [board])
    job = add_job(
        workspace,
        company=name,
        location="Bonn $team @file",
        metadata={"ats": board.kind, "board": board.config.board},
    )
    empty = add_job(workspace, company="$team_2:local")
    with workspace.db.connect() as conn:
        assert profiles.company(conn, job["id"])[1] == {
            "name": "River",
            "city": "Bonn",
            "careers": "",
        }
        assert profiles.company(conn, empty["id"]) is None
    assert workspace.get_job(job["id"])["company"] == name


def test_new_boards_and_forgotten_ads_cannot_reassign_pay(workspace):
    """The original ad and two later destinations each have their own result."""
    job = add_job(workspace, company="River")
    with workspace.db.transaction() as conn:
        key, _ = profiles.company(conn, job["id"])
        profiles.save(conn, key, "claude", finding()["lines"])
    board = add_job(workspace, company="River AG", url="https://boards.greenhouse.io/river/jobs/1")
    assert profiles.profile(workspace.db, job["id"])["lines"]
    assert profiles.profile(workspace.db, board["id"]) is None
    with workspace.db.transaction() as conn:
        key, _ = profiles.company(conn, board["id"])
        profiles.save(conn, key, "codex", finding()["lines"])
    other = add_job(workspace, company="River", url="https://boards.greenhouse.io/brook/jobs/2")
    assert profiles.profile(workspace.db, other["id"]) is None
    assert profiles.profile(workspace.db, job["id"])["program"] == "claude"
    workspace.forget_job(job["id"], job["version"])
    assert profiles.profile(workspace.db, board["id"])["program"] == "codex"
    workspace.forget_job(board["id"], board["version"])
    assert profiles.profile(workspace.db, other["id"]) is None


@pytest.mark.parametrize(
    "first,second,expected",
    [
        ("Bonn", "Berlin", False),
        ("Bonn", "Bonn", True),
        ("Munich", "Munich, Germany", True),
        ("Little Brook", "Great Brook", False),
        ("Little Brook", "Little Brook", True),
    ],
)
def test_without_a_board_only_the_name_and_place_count(workspace, first, second, expected):
    """A same-city namesake can match even after the last ad is forgotten."""
    job = add_job(workspace, company="River", location=first)
    with workspace.db.transaction() as conn:
        key, _ = profiles.company(conn, job["id"])
        profiles.save(conn, key, "claude", finding()["lines"])
    workspace.forget_job(job["id"], job["version"])
    other = add_job(workspace, company="River AG", location=second)
    assert bool(profiles.profile(workspace.db, other["id"])) is expected


def test_only_the_ads_own_reviewed_board_supplies_a_careers_address(workspace, monkeypatch):
    """The same slug can be used in both regions, and the same board in several cities."""
    [entry] = read_boards(json.dumps([LINE | {"kind": "lever", "region": "eu"}]))
    monkeypatch.setattr(DIRECTORY, "items", [entry])
    eu = add_job(workspace, company=entry.name, url="https://jobs.eu.lever.co/example-care/one")
    second = add_job(
        workspace,
        company=entry.name,
        location="Berlin",
        url="https://jobs.eu.lever.co/example-care/two",
    )
    other = add_job(workspace, company=entry.name, url="https://jobs.lever.co/example-care/three")
    unknown = add_job(workspace, company=entry.name)
    with workspace.db.connect() as conn:
        key, clues = profiles.company(conn, eu["id"])
        assert clues["careers"] == entry.provenance
        assert profiles.company(conn, second["id"])[0] == key
        for ad in (other, unknown):
            different, clues = profiles.company(conn, ad["id"])
            assert different != key and not clues["careers"]


@pytest.mark.parametrize(
    "address",
    [
        "https://www.glassdoor.de/job-listing/j?jl=",
        "https://www.stepstone.de/stellenangebote--",
        "https://www.arbeitsagentur.de/jobsuche/jobdetail/",
        "https://careers.example.org/jobs/",
    ],
)
def test_an_unrecognized_address_is_no_board(workspace, address):
    """Neither a shared site nor a private domain identifies an employer's board."""
    munich = add_job(workspace, company="Cloud Mill", location="Munich", url=address + "100")
    berlin = add_job(workspace, company="Cloud Mill GmbH", location="Berlin", url=address + "200")
    same = add_job(workspace, company="Cloud Mill", location="München")
    history = at_employer(workspace.db, munich["id"])
    assert history["name_match_only"] and not history["careers"]
    assert history["ads"] == 3
    with workspace.db.connect() as conn:
        key, clues = profiles.company(conn, munich["id"])
        assert profiles.company(conn, berlin["id"])[0] != key
        assert profiles.company(conn, same["id"])[0] == key
        assert not clues["careers"]


def test_a_direct_board_survives_an_unrecognized_job_site(workspace):
    """Only the employer's board identifies both ads across cities."""
    direct = "https://boards.greenhouse.io/cloud-mill/jobs/1"
    listing = add_job(
        workspace,
        company="Cloud Mill",
        url="https://www.glassdoor.de/job-listing/j?jl=100",
        raw={"job_url_direct": direct},
    )
    other = add_job(workspace, company="Cloud Mill", location="Berlin", url=direct + "2")
    history = at_employer(workspace.db, listing["id"])
    assert not history["name_match_only"] and history["ads"] == 2
    with workspace.db.connect() as conn:
        assert profiles.company(conn, listing["id"])[0] == profiles.company(conn, other["id"])[0]


def test_a_reviewed_careers_domain_can_identify_its_own_board(workspace, monkeypatch):
    """A reviewed root board can have job links that lack the provider's name."""
    line = LINE | {"kind": "successfactors", "board": "careers.example.org/"}
    [board] = read_boards(json.dumps([line]))
    monkeypatch.setattr(DIRECTORY, "items", [board])
    job = add_job(workspace, company=board.name, url="https://careers.example.org/job/1")
    assert not at_employer(workspace.db, job["id"])["name_match_only"]
    with workspace.db.connect() as conn:
        assert profiles.company(conn, job["id"])[1]["careers"] == board.provenance


def test_an_empty_refresh_dates_the_attempt_and_keeps_the_older_facts(workspace, monkeypatch):
    """Distinguish a search with no new facts from the search that supplied them."""
    job = add_job(workspace, company="River")
    with workspace.db.transaction() as conn:
        key, _ = profiles.company(conn, job["id"])
        profiles.save(conn, key, "claude", finding()["lines"])
        first = profiles.read(conn, key)
        later = after(first["checked_at"], 5)
        monkeypatch.setattr(profiles, "now", lambda: later)
        profiles.save(conn, key, "codex", [])
        assert profiles.read(conn, key) == first | {"attempted_at": later, "version": 2}
        profiles.save(conn, key, "codex", finding()["lines"])
        assert profiles.read(conn, key)["attempted_at"] is None


def test_nine_lines_keep_the_first_eight():
    """A ninth line cannot erase the rest of the answer."""
    answer = finding()
    answer["lines"] = [answer["lines"][0] | {"text": f"Line {n}."} for n in range(9)]
    batch = {"key": {key: answer[key] for key in ("name", "city", "careers")}}
    reply = {"urls": [URL], "proposal": {"companies": [answer]}}
    lines, lost = profiles.checked(reply, batch)["key"]
    assert not lost
    assert [line["text"] for line in lines] == [f"Line {n}." for n in range(8)]


def test_a_copied_careers_address_only_breaks_a_tie_between_companies():
    """Name and city can identify an entry even when the program fills an empty field."""
    clues = {"name": "River", "city": "Bonn", "careers": ""}
    careers = "https://example.org/jobs"
    answer = finding(careers=careers)
    reply = {"urls": [URL], "proposal": {"companies": [answer]}}
    assert set(profiles.checked(reply, {"one": clues})) == {"one"}
    other = clues | {"careers": "https://example.net/jobs"}
    assert not profiles.checked(reply, {"one": clues, "two": other})
    assert set(profiles.checked(reply, {"one": clues | {"careers": careers}, "two": other})) == {
        "one"
    }


def test_only_the_sent_careers_address_can_identify_a_company_without_a_result():
    """The reviewed address can establish identity but cannot supply an unreported line."""
    careers = "https://example.org/jobs"
    clues = {"name": "River", "city": "Bonn", "careers": careers}
    answer = finding(careers=careers) | {"identity_url": careers}
    answer["lines"][0]["url"] = careers
    reply = {"urls": [URL], "proposal": {"companies": [answer]}}
    assert not profiles.checked(reply, {"one": clues | {"careers": ""}})
    lines, dropped = profiles.checked(reply, {"one": clues})["one"]
    assert dropped and len(lines) == 5 and all(line["url"] == URL for line in lines)


def test_missing_parameters_can_only_come_from_one_reported_page():
    """Keep the original address from the results and refuse conflicting parameters."""
    clues = {"name": "River", "city": "Bonn", "careers": ""}
    answer = finding()
    page = "https://example.org/news"
    full = page + "?article=3&from=search"
    reply = {"urls": [URL, full], "proposal": {"companies": [answer]}}
    for short in (page, page + "?article=3"):
        answer["lines"][0]["url"] = short
        lines, dropped = profiles.checked(reply, {"one": clues})["one"]
        assert not dropped and lines[0]["url"] == full
    for wrong in (page + "?article=4", page + "/", page + "#other", "http://example.org/news"):
        answer["lines"][0]["url"] = wrong
        lines, dropped = profiles.checked(reply, {"one": clues})["one"]
        assert dropped and len(lines) == 5
    reply["urls"].append(page + "?article=4")
    answer["lines"][0]["url"] = page + "?article=3"
    lines, dropped = profiles.checked(reply, {"one": clues})["one"]
    assert dropped and len(lines) == 5
    answer["lines"][0]["url"] = full
    lines, dropped = profiles.checked(reply, {"one": clues})["one"]
    assert not dropped and lines[0]["url"] == full


def test_a_careers_address_cannot_belong_to_another_company_in_the_batch():
    """A copied address or identity cannot point to another member of this batch."""
    careers = "https://example.net/jobs"
    batch = {
        "one": {"name": "River", "city": "Bonn", "careers": ""},
        "two": {"name": "Meadow", "city": "Bonn", "careers": careers},
    }
    reply = {"urls": [URL, careers], "proposal": {"companies": []}}
    for field in ("careers", "identity_url"):
        reply["proposal"]["companies"] = [finding() | {field: careers}]
        assert profiles.checked(reply, batch) == {}

    # Even a complete copy with its own name and city cannot share an identity.
    other = finding("Meadow", careers=careers)
    reply["proposal"]["companies"] = [other, other | {"name": "River"}]
    assert profiles.checked(reply, batch) == {}
