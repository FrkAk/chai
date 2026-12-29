"""The model and the effort of an AI run, and what chai keeps of its tokens."""

from zoneinfo import ZoneInfo

import pytest

from chai import ai_runs
from chai.ai_runs import Usage
from chai.dates import day_zone
from doubles import Clock

USED = {"input_tokens": 900, "cached_input_tokens": 100, "output_tokens": 60}


@pytest.fixture
def clock(monkeypatch):
    """The clock by which a run gets its hour."""
    clock = Clock()
    monkeypatch.setattr(ai_runs, "now", clock.stamp)
    return clock


def count(ws, purpose="make_cv", program="claude", usage=USED):
    """Count one run."""
    with ws.db.transaction() as conn:
        ai_runs.count(conn, purpose, program, usage and Usage(**usage))


def hours(ws):
    """What is kept, by hour."""
    return ws.get_settings("ai_usage")["data"]["hours"]


def choice(ws, purpose, program):
    """The model and the effort of a run that starts now."""
    with ws.db.connect() as conn:
        return ai_runs.choice(conn, purpose, program)


@pytest.mark.parametrize(
    ("program", "checks", "other"),
    [("claude", "sonnet", "opus"), ("codex", "gpt-6.1-terra", "gpt-6.2-sol")],
)
def test_defaults_for_job_checks_and_writing(workspace, program, checks, other):
    """Chat and writing share the same choice."""
    assert choice(workspace, "check_job", program) == (checks, "medium")
    for purpose in ("read_cv", "propose_searches", "make_cv", "chat"):
        assert choice(workspace, purpose, program) == (other, "medium")


def test_antigravity_uses_the_model_alone_for_every_purpose(workspace):
    """The effort is part of the model name."""
    for purpose in ("check_job", "read_cv", "propose_searches", "make_cv", "chat", "web_search"):
        assert choice(workspace, purpose, "antigravity") == ("gemini-helium-medium", None)


def test_each_model_and_effort_can_be_chosen_independently(workspace):
    """Choosing a model alone keeps the default effort and vice versa."""
    workspace.set_settings(
        "matching", {"efforts": {}, "models": {"claude": "haiku", "codex": "gpt-6-luna"}}
    )
    workspace.set_settings(
        "preparation", {"models": {"claude": "sonnet"}, "efforts": {"codex": "low"}}
    )
    assert choice(workspace, "check_job", "claude") == ("haiku", "medium")
    assert choice(workspace, "check_job", "codex") == ("gpt-6-luna", "medium")
    for purpose in ("read_cv", "propose_searches", "make_cv", "chat"):
        assert choice(workspace, purpose, "claude") == ("sonnet", "medium")
        assert choice(workspace, purpose, "codex") == ("gpt-6.2-sol", "low")


def test_codex_search_uses_the_measured_web_model_even_with_a_chosen_writer(workspace):
    """The search contract was measured with Luna and no effort override."""
    assert choice(workspace, "web_search", "codex") == ("gpt-6-luna", None)
    workspace.set_settings(
        "preparation",
        {"models": {"claude": "sonnet", "codex": "sample"}, "efforts": {"codex": "low"}},
    )
    assert choice(workspace, "web_search", "codex") == ("gpt-6-luna", None)
    assert choice(workspace, "chat", "codex") == ("sample", "low")
    assert choice(workspace, "web_search", "claude") == ("sonnet", "medium")


def test_runs_of_an_hour_add_up_by_purpose_and_program(workspace, clock):
    """Two kinds of work and two programs stay apart."""
    count(workspace)
    count(workspace)
    count(workspace, program="codex")
    count(workspace, purpose="read_cv")
    one = {"runs": 1, "unreported": 0, **USED}
    assert hours(workspace) == {
        clock.stamp()[:13]: {
            "make_cv": {"claude": {name: 2 * number for name, number in one.items()}, "codex": one},
            "read_cv": {"claude": one},
        }
    }


def test_a_run_without_numbers_adds_no_tokens(workspace, clock):
    """It counts as a run that did not say what it used."""
    count(workspace)
    count(workspace, usage=None)
    [kinds] = hours(workspace).values()
    assert kinds == {"make_cv": {"claude": {"runs": 2, "unreported": 1, **USED}}}


def test_other_numbers_in_the_row_stay(workspace, clock):
    """The row can hold more than the hours, and none of them yet."""
    workspace.set_settings("ai_usage", {"other": 1})
    count(workspace)
    data = workspace.get_settings("ai_usage")["data"]
    assert data["other"] == 1 and len(data["hours"]) == 1


def test_hours_go_after_eight_days(workspace, clock):
    """The hour of exactly 8 days ago is the last one that stays."""
    first = clock.stamp()[:13]
    count(workspace)
    clock.advance(3600)
    second = clock.stamp()[:13]
    count(workspace)
    clock.advance(8 * 24 * 3600 - 3600)
    count(workspace)
    assert list(hours(workspace)) == [first, second, clock.stamp()[:13]]
    clock.advance(3600)
    count(workspace)
    assert first not in hours(workspace) and second in hours(workspace)


def test_usage_groups_seven_local_days_and_includes_today_once(workspace, clock):
    """Midnight in Los Angeles is 08:00 UTC in early March, then 07:00 after the change."""
    with workspace.db.connect() as conn, day_zone.set(ZoneInfo("America/Los_Angeles")):
        assert ai_runs.used(conn, clock.stamp()).model_dump() == {"programs": []}
        clock.advance(-60)
        count(workspace, "check_job", "codex")  # March 1, 23:59
        clock.advance(60)
        count(workspace, "read_cv")  # March 2, midnight
        clock.advance(6 * 86400 - 60)
        count(workspace)  # March 7, 23:59
        clock.advance(60)
        count(workspace)
        count(workspace, usage=None)
        result = ai_runs.used(conn, clock.stamp())
        [claude] = result.programs
        assert claude.program == "claude"
        assert claude.total.today == claude.work["make_cv"].today
        assert claude.total.today.model_dump() == {
            "runs": 2,
            "unreported": 1,
            "tokens": 960,
            "cached_input_tokens": 100,
        }
        assert claude.total.week.model_dump() == {
            "runs": 4,
            "unreported": 1,
            "tokens": 2880,
            "cached_input_tokens": 300,
        }
        assert claude.work["read_cv"].today.runs == 0
        assert claude.work["make_cv"].week.runs == 3
        clock.advance(23 * 3600)
        count(workspace, program="codex")
        programs = {p.program: p for p in ai_runs.used(conn, clock.stamp()).programs}
        assert programs["codex"].total.today.tokens == 960
        assert programs["claude"].total.today.runs == 0
        assert set(programs["claude"].work) == {"make_cv"}
        clock.advance(7 * 86400)
        assert not ai_runs.used(conn, clock.stamp()).programs


def test_usage_lists_claude_before_codex_even_when_codex_ran_first(workspace, clock):
    """Use the same order as the model choices."""
    count(workspace, program="codex")
    clock.advance(3600)
    count(workspace)
    with workspace.db.connect() as conn:
        assert [p.program for p in ai_runs.used(conn, clock.stamp()).programs] == [
            "claude",
            "codex",
        ]
