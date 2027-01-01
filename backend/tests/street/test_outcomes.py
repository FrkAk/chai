"""Employer replies through the one update path, no reply and its period."""

import json
import zoneinfo
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from chai.actors import OWNER, acting_as, token_actor
from chai.career.preferences import PreferencesService
from chai.dates import day_zone
from chai.errors import DomainError
from chai.models import ApplicationsUpdate
from chai.store import backups
from chai.store.operations import restore_database
from chai.street.outcomes import today
from chai.street.stats import StatsQuery, StatsService


def days_ago(days):
    return (datetime.now(UTC) - timedelta(days=days)).date().isoformat()


def stamp_ago(days):
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="microseconds")


def attempt(workspace, title="Synthetic data engineer", status=None, **fields):
    job = workspace.ingest_job({"title": title, "company": "Example", "posting": "Build APIs."})
    application = workspace.create_application({"job_id": job["id"]})
    if status:
        application = workspace.update_application(
            application["id"],
            {"expected_version": application["version"], "stage": status, **fields},
        )
    return application


def move(workspace, application, **fields):
    current = workspace.get_application(application["id"])
    return workspace.update_application(
        application["id"], {"expected_version": current["version"], **fields}
    )


def reply(workspace, application, **value):
    return move(workspace, application, reply=value)


def when(application):
    """The next interview without the reply that set it."""
    return {key: val for key, val in application["next_interview"].items() if key != "reply_id"}


def kinds(application):
    return [(item["kind"], item["date"]) for item in application["replies"]]


def events_of(workspace, application_id, since):
    return workspace.db.all(
        "SELECT kind,payload,subject_type FROM events WHERE application_id=? AND rowid>? "
        "ORDER BY rowid",
        (application_id, since),
    )


def last_rowid(workspace):
    return workspace.db.one("SELECT coalesce(max(rowid),0) AS n FROM events")["n"]


REPLY_STAGES = {
    "interview": ("interview", None),
    "offer": ("offer", None),
    "rejection": ("closed", "rejected"),
    "other": ("applied", None),
}


def test_recording_a_reply_moves_the_stage_by_its_kind_in_one_event(workspace):
    for kind, (status, outcome) in REPLY_STAGES.items():
        sent = attempt(workspace, f"Synthetic {kind} role", status="applied")
        before = last_rowid(workspace)
        recorded = reply(workspace, sent, kind=kind, note="Synthetic note.")
        assert (recorded["stage"], recorded["outcome"]) == (status, outcome)
        assert kinds(recorded) == [(kind, today())]  # The date defaults to today.
        assert recorded["last_reply"]["kind"] == kind
        assert recorded["version"] == sent["version"] + 1
        events = events_of(workspace, sent["id"], before)
        assert [(event["kind"], event["subject_type"]) for event in events] == [
            ("reply_added", "reply")
        ]
        payload = json.loads(events[0]["payload"])
        assert payload["kind"] == kind and "Synthetic note" not in json.dumps(payload)
        if kind == "other":
            assert "to" not in payload
        else:
            assert (payload["from"], payload["to"]) == ("applied", status)


def test_replies_need_a_sent_application_and_move_only_forward(workspace):
    shortlisted = attempt(workspace)
    with pytest.raises(DomainError) as error:
        reply(workspace, shortlisted, kind="interview")
    assert (error.value.status, error.value.code) == (409, "application_not_sent")
    sent = attempt(workspace, "Synthetic backend engineer", status="applied")
    # A reply sets the stage itself.
    with pytest.raises(DomainError) as error:
        move(workspace, sent, stage="interview", reply={"kind": "interview"})
    assert error.value.code == "reply_stage"
    with pytest.raises(ValidationError):
        reply(workspace, sent, date=today())
    with pytest.raises(ValidationError):
        reply(workspace, sent, kind="offer", date=days_ago(-3))
    offer = reply(workspace, sent, kind="offer", date=days_ago(3))
    # A later interview round does not move an Offer back.
    again = reply(workspace, offer, kind="interview", date=days_ago(1))
    assert again["stage"] == "offer"
    # One reply of a kind per day; other may repeat.
    with pytest.raises(DomainError) as error:
        reply(workspace, sent, kind="offer", date=days_ago(3))
    assert error.value.code == "reply_exists"
    reply(workspace, sent, kind="other")
    reply(workspace, sent, kind="other")
    assert len(workspace.get_application(sent["id"])["replies"]) == 4
    # A rejection after an offer closes it.
    closed = reply(workspace, sent, kind="rejection")
    assert (closed["stage"], closed["outcome"]) == ("closed", "rejected")
    # A late reply reopens an application closed as no reply.
    waited = attempt(workspace, "Synthetic analyst", status="applied")
    waited = move(workspace, waited, stage="closed", outcome="no_response")
    reopened = reply(workspace, waited, kind="interview")
    assert (reopened["stage"], reopened["outcome"], reopened["concluded_on"]) == (
        "interview",
        None,
        None,
    )


def test_replies_are_corrected_and_removed_through_the_same_update(workspace):
    sent = attempt(workspace, status="applied")
    agent = token_actor("token-1", "Synthetic agent", "agent")
    with acting_as(agent):
        recorded = reply(workspace, sent, kind="interview", date=days_ago(3), note="Call.")
    first = recorded["replies"][0]
    assert first["created_by"] == "agent:Synthetic agent" and first["version"] == 1
    before = last_rowid(workspace)
    corrected = reply(workspace, sent, id=first["id"], date=days_ago(4), note="Second round.")
    assert corrected["stage"] == "interview"
    item = corrected["replies"][0]
    assert (item["date"], item["version"], item["note"]) == (days_ago(4), 2, "Second round.")
    # A correction of the kind never moves the stage.
    assert reply(workspace, sent, id=first["id"], kind="offer")["stage"] == "interview"
    with pytest.raises(DomainError) as error:
        reply(workspace, sent, id="missing", note="x")
    assert error.value.status == 404
    with pytest.raises(ValidationError):
        reply(workspace, sent, id=first["id"], remove=True, note="x")
    removed = reply(workspace, sent, id=first["id"], remove=True)
    assert removed["replies"] == [] and removed["stage"] == "interview"
    events = events_of(workspace, sent["id"], before)
    assert [event["kind"] for event in events] == ["reply_edited", "reply_edited", "reply_removed"]
    assert json.loads(events[0]["payload"]) == {"fields": ["date", "note"], "version": 2}
    assert "Second round" not in json.dumps([event["payload"] for event in events])


def test_mark_applied_and_its_undo_while_no_reply_exists(workspace):
    application = attempt(workspace)
    applied = move(workspace, application, stage="applied")
    assert applied["applied_at"] and applied["ready"] is False
    edited = move(workspace, applied, applied_at="2026-01-05")
    assert edited["applied_at"].startswith("2026-01-05")
    undone = move(workspace, edited, stage="shortlisted")
    assert (undone["stage"], undone["applied_at"]) == ("shortlisted", None)
    applied = move(workspace, undone, stage="applied")
    reply(workspace, applied, kind="other")
    with pytest.raises(DomainError) as error:
        move(workspace, applied, stage="shortlisted")
    assert (error.value.status, error.value.code) == (409, "application_has_replies")


def test_no_reply_closes_only_sent_applications_by_hand(workspace):
    shortlisted = attempt(workspace)
    with pytest.raises(DomainError) as error:
        move(workspace, shortlisted, stage="closed", outcome="no_response")
    assert (error.value.status, error.value.code) == (409, "application_not_sent")

    sent = attempt(workspace, "Synthetic backend engineer", status="applied")
    closed = move(workspace, sent, stage="closed", outcome="no_response")
    assert (closed["outcome"], closed["concluded_on"]) == ("no_response", today())
    assert closed["replies"] == []
    corrected = move(workspace, sent, concluded_on=days_ago(2))
    assert corrected["concluded_on"] == days_ago(2)
    with pytest.raises(DomainError) as error:
        move(workspace, sent, outcome="not_pursued", concluded_on=days_ago(2))
    assert error.value.code == "application_concluded_on"
    reopened = move(workspace, sent, stage="applied")
    assert (reopened["outcome"], reopened["concluded_on"]) == (None, None)

    bulk = attempt(workspace, "Synthetic analyst", status="applied")
    unsent = attempt(workspace, "Synthetic tester")
    result = workspace.bulk_applications(
        {
            "action": "close",
            "outcome": "no_response",
            "items": [
                {
                    "id": item["id"],
                    "expected_version": workspace.get_application(item["id"])["version"],
                }
                for item in (bulk, unsent)
            ],
        }
    )
    assert [item["ok"] for item in result["items"]] == [True, False]
    assert result["items"][1]["error"]["code"] == "application_not_sent"
    listed = workspace.list_applications(outcome="no_response")
    assert [item["id"] for item in listed["items"]] == [bulk["id"]]
    assert listed["items"][0]["concluded_on"] == today()
    assert StatsService(workspace).stats(StatsQuery(period="all"))["applied"] == 2


def test_the_no_reply_period_lists_overdue_applications_and_closes_nothing(workspace):
    assert workspace.list_applications()["no_reply"] == {
        "days": 30,
        "source": "default",
        "overdue": 0,
    }
    old = attempt(workspace, "Synthetic old", status="applied", applied_at=stamp_ago(40))
    answered = attempt(workspace, "Synthetic answered", status="applied", applied_at=stamp_ago(50))
    reply(workspace, answered, kind="other")
    recent = attempt(workspace, "Synthetic recent", status="applied", applied_at=stamp_ago(10))
    attempt(workspace, "Synthetic interview", status="interview", applied_at=stamp_ago(60))
    overdue = workspace.list_applications(needs="reply_overdue")
    # Applied, without a reply, past the period; listing closes nothing.
    assert [item["id"] for item in overdue["items"]] == [old["id"]]
    assert overdue["no_reply"] == {"days": 30, "source": "default", "overdue": 1}
    assert workspace.get_application(old["id"])["stage"] == "applied"
    with acting_as(OWNER):
        PreferencesService(workspace).update_settings({"expected_version": 0, "no_reply_days": 7})
    listed = workspace.list_applications(needs="reply_overdue")
    assert {item["id"] for item in listed["items"]} == {old["id"], recent["id"]}
    assert listed["no_reply"] == {"days": 7, "source": "settings", "overdue": 2}
    # A preference that names a period does nothing: only the setting counts.
    preferences = PreferencesService(workspace)
    facts = next(s for s in preferences.get_preferences()["sections"] if s["section"] == "facts")
    with acting_as(OWNER):
        preferences.update_preferences(
            "facts",
            {"expected_version": facts["version"], "items": [{"text": "No reply: 45 days."}]},
        )
    assert workspace.list_applications()["no_reply"]["days"] == 7


def test_quiet_days_are_utc_calendar_days_across_reads_and_counts(app, mcp):
    """Inclusive thresholds, even for an application sent in the last instant of its day."""
    workspace = app.state.workspace
    ids = {}
    for days, title, reminder in (
        (30, "Baker", "close"),
        (29, "Surveyor", "ask_again"),
        (14, "Librarian", "ask_again"),
        (13, "Plumber", None),
    ):
        sent = attempt(workspace, title, "applied", applied_at=days_ago(days) + "T23:59:59.999999Z")
        ids[days] = sent["id"]
        assert sent["quiet_since"] == days_ago(days)
        assert sent["quiet_days"] == days
        assert sent["ask_again_on"] == days_ago(days - 14)
        assert sent["close_on"] == days_ago(days - 30)
        assert sent["reminder"] == reminder
    for stage in ("interview", "offer"):
        other = attempt(workspace, stage, stage, applied_at=days_ago(40))
        assert other["quiet_days"] is other["reminder"] is None
    closed = move(workspace, other, stage="closed", outcome="accepted")
    assert closed["quiet_since"] is closed["reminder"] is None
    page = workspace.list_applications(sort="needs", limit=3)
    assert [row["quiet_days"] for row in page["items"]] == [30, 29, 14]
    assert (page["ask_again_due"], page["close_due"]) == (2, 1)
    assert page["no_reply"]["overdue"] == 0
    asks = workspace.list_applications(needs="ask_again", sort="needs", limit=1, offset=1)
    assert asks["stage_counts"]["applied"] == asks["total"] == 2
    assert asks["items"][0]["id"] == ids[14]
    assert workspace.list_applications(needs="close")["items"][0]["id"] == ids[30]
    context, error = mcp.call("workspace_context", {})
    assert error is None
    assert context["settings"]["ask_again_days"] == 14
    assert (context["counts"]["ask_again_due"], context["counts"]["close_due"]) == (2, 1)
    workspace.preferences.update_settings({"expected_version": 0, "no_reply_days": 14})
    equal = workspace.list_applications()
    assert (equal["ask_again_due"], equal["close_due"]) == (0, 3)


def test_reminders_are_versioned_owner_changes_and_never_replies(workspace, tmp_path):
    """Independent undo, backup and restore, and taking back the sending."""
    sent = attempt(workspace, "Florist", "applied", applied_at=days_ago(48))
    stats = StatsService(workspace)
    before = stats.stats(StatsQuery(period="all"))
    item = {"application_id": sent["id"], "asked_again_on": days_ago(16)}
    with pytest.raises(ValidationError):
        ApplicationsUpdate(items=[item])
    batch = ApplicationsUpdate(items=[dict(item, expected_version=sent["version"])])
    with acting_as(token_actor("t", "Example", "agent")):
        assert workspace.update_applications(batch)["items"][0]["error"]["status"] == 403
    with acting_as(OWNER):
        assert workspace.update_applications(batch)["items"][0]["ok"]
        assert workspace.update_applications(batch)["items"][0]["error"]["status"] == 409
    asked = workspace.get_application(sent["id"])
    assert (asked["quiet_days"], asked["reminder"]) == (16, "ask_again")
    paused = move(workspace, sent, snoozed_until=days_ago(-14))
    assert paused["quiet_days"] == 16 and paused["reminder"] is None
    assert paused["last_reply"] is None and not paused["replies"]
    assert stats.stats(StatsQuery(period="all")) == before
    assert workspace.list_applications(needs="reply_overdue")["total"] == 1
    assert workspace.list_applications(needs="ask_again")["total"] == 0
    directory = tmp_path / "backups"
    backup = backups.run_backup(workspace.db, directory, 2)
    assert move(workspace, sent, asked_again_on=None)["snoozed_until"] == days_ago(-14)
    assert move(workspace, sent, snoozed_until=None)["reminder"] == "close"
    restore_database(workspace, directory / backup["name"])
    restored = workspace.get_application(sent["id"])
    assert (restored["asked_again_on"], restored["snoozed_until"]) == (days_ago(16), days_ago(-14))
    undone = move(workspace, sent, stage="shortlisted")
    assert undone["asked_again_on"] is undone["snoozed_until"] is undone["quiet_days"] is None


def test_new_activity_restarts_quiet_and_expires_a_pause(workspace, monkeypatch):
    """Only activity changes the quiet day. A pause ends on its stated day."""
    job = attempt(workspace, "Gardener")
    with pytest.raises(DomainError):
        move(workspace, job, asked_again_on=today())
    sent = move(workspace, job, stage="applied", applied_at=days_ago(49))
    for changes in (
        {"asked_again_on": days_ago(50)},
        {"asked_again_on": days_ago(-2)},
    ):
        with pytest.raises((DomainError, ValidationError)):
            move(workspace, sent, **changes)
    move(workspace, sent, snoozed_until=days_ago(-1))
    with monkeypatch.context() as patch:
        patch.setattr("chai.street.outcomes.today", lambda: days_ago(-1))
        assert workspace.list_applications(needs="close")["total"] == 1
    answered = reply(workspace, sent, kind="other", date=days_ago(20))
    assert answered["snoozed_until"] is None
    assert (answered["quiet_days"], answered["reminder"]) == (20, "ask_again")
    move(workspace, sent, snoozed_until=days_ago(-14))
    corrected = reply(
        workspace, sent, id=answered["last_reply"]["id"], date=days_ago(20), note="Schedule"
    )
    assert corrected["snoozed_until"] == days_ago(-14)
    advanced = reply(workspace, sent, id=answered["last_reply"]["id"], date=days_ago(19))
    assert advanced["snoozed_until"] is None
    move(workspace, sent, snoozed_until=days_ago(-14))
    asked = move(workspace, sent, asked_again_on=days_ago(17))
    assert asked["snoozed_until"] is None
    recent = reply(workspace, sent, kind="other", date=days_ago(2))
    assert recent["quiet_days"] == 2 and recent["reminder"] is None
    assert workspace.list_applications(needs="reply_overdue")["total"] == 0
    assert reply(workspace, sent, id=recent["last_reply"]["id"], remove=True)["quiet_days"] == 17
    today_asked = move(workspace, sent, asked_again_on=today())
    assert today_asked["quiet_days"] == 0 and today_asked["reminder"] is None


@pytest.mark.parametrize(
    ("prior", "stamp"),
    [
        ("shortlisted", {"stage": "applied"}),
        ("applied", {"reply": {"kind": "interview"}}),
        ("undated", {"reply": {"kind": "offer"}}),
        ("resumed", {"reply": {"kind": "offer"}}),
        ("interview", {"reply": {"kind": "interview"}}),
        ("interview", {"reply": {"kind": "offer"}}),
        ("offer", {"reply": {"kind": "rejection"}}),
        ("applied", {"stage": "closed", "outcome": "no_response"}),
        ("offer", {"stage": "closed", "outcome": "accepted"}),
        ("offer", {"stage": "closed", "outcome": "not_pursued"}),
        ("closed", {"reply": {"kind": "interview"}}),
        ("closed", {"reply": {"kind": "rejection"}}),
    ],
)
def test_one_versioned_change_takes_back_the_last_stamp(workspace, prior, stamp, monkeypatch):
    """Restore the desk, urgency, needs order and funnel, including a backdated round."""
    before = attempt(workspace, "Baker")
    if prior != "shortlisted":
        before = move(workspace, before, stage="applied", applied_at=stamp_ago(40))
    if prior not in {"shortlisted", "undated"}:
        before = move(workspace, before, asked_again_on=days_ago(20), snoozed_until=days_ago(-4))
    if prior == "resumed":
        monkeypatch.setattr("chai.street.outcomes.today", lambda: days_ago(-4))
        monkeypatch.setattr("chai.street.application_changes.today", lambda: days_ago(-4))
        before = workspace.get_application(before["id"])
        assert before["reminder"] == "ask_again"
    if prior == "undated":
        before = move(workspace, before, applied_at=None)
    if prior in {"interview", "offer"}:
        before = reply(workspace, before, kind=prior, date=days_ago(2))
    if prior == "closed":
        before = move(
            workspace,
            before,
            stage="closed",
            outcome="no_response",
            concluded_on=days_ago(4),
            closing_note="No news",
        )
    attempt(workspace, "Nurse", status="applied", applied_at=stamp_ago(35))
    attempt(workspace, "Surveyor")

    def snapshot():
        """Compare business state without audit timestamps and versions."""
        desk = workspace.get_application(before["id"])
        fields = (
            "stage",
            "outcome",
            "applied_at",
            "concluded_on",
            "closed_on",
            "closing_note",
            "on_street",
            "empty",
            "building",
            "asked_again_on",
            "snoozed_until",
            "quiet_since",
            "quiet_days",
            "ask_again_on",
            "close_on",
            "reminder",
            "replies",
            "last_reply",
            "next_interview",
            "answer_by",
            "ready",
        )
        order = workspace.list_applications(sort="needs")
        overdue = workspace.list_applications(needs="reply_overdue", sort="needs")
        return (
            {key: desk[key] for key in fields},
            [item["id"] for item in order["items"]],
            order["ask_again_due"],
            order["close_due"],
            [item["id"] for item in overdue["items"]],
            StatsService(workspace).stats(),
        )

    original = snapshot()
    if "reply" in stamp:
        stamp = {"reply": {**stamp["reply"], "date": days_ago(3)}}
        if stamp["reply"]["kind"] == "interview":
            stamp["reply"]["interview"] = {"day": days_ago(-5)}
        if stamp["reply"]["kind"] == "offer":
            stamp["reply"]["answer_by"] = days_ago(-7)
    after = move(workspace, before, **stamp)
    inverse = {
        key: before[key]
        for key in ("stage", "outcome", "concluded_on", "closed_on", "closing_note", "applied_at")
    }
    assert after["building"] == before["building"]
    assert after["reminder"] is None
    for field in ("asked_again_on", "snoozed_until"):
        if before[field] != after[field]:
            inverse[field] = before[field]
    inverse["expected_version"] = after["version"]
    if "reply" in stamp:
        previous = {item["id"] for item in before["replies"]}
        (added,) = [item["id"] for item in after["replies"] if item["id"] not in previous]
        inverse["reply"] = {"id": added, "remove": True}
    workspace.update_application(before["id"], inverse)
    assert snapshot() == original
    with pytest.raises(DomainError) as stale:
        workspace.update_application(before["id"], inverse)
    assert stale.value.status == 409


def test_only_stage_changes_leave_historical_milestones(workspace):
    """A same-stage edit cannot preserve a mistaken invitation after its removal."""
    sent = attempt(workspace, "Carpenter", status="applied")
    invited = reply(workspace, sent, kind="interview")
    edited = move(workspace, invited, priority=1)
    restored = move(
        workspace,
        edited,
        stage="applied",
        reply={"id": invited["last_reply"]["id"], "remove": True},
    )
    stats = StatsService(workspace)
    assert stats.stats()["replied"] == 0
    offered = move(workspace, restored, stage="offer")
    move(workspace, offered, stage="closed", outcome="not_pursued")
    assert [step["count"] for step in stats.stats()["funnel"]] == [1, 1, 1, 1]


def test_closing_day_drives_street_visibility_without_removing_list_rows(workspace):
    """Count seven UTC days from the decision, independent of later edits."""
    sent = attempt(workspace, "Plumber", status="applied")
    closed = move(
        workspace,
        sent,
        stage="closed",
        outcome="not_pursued",
        closed_on=days_ago(6),
        closing_note="Hours",
    )
    assert closed["on_street"] and closed["concluded_on"] is None
    older = move(workspace, closed, closed_on=days_ago(7))
    assert not older["on_street"]
    edited = move(workspace, older, priority=2)
    assert edited["closing_note"] == "Hours"
    row = workspace.list_applications()["items"][0]
    assert row["closed_on"] == days_ago(7) and not row["on_street"]
    assert "closing_note" not in row
    reopened = move(workspace, edited, stage="offer")
    assert reopened["on_street"] and reopened["closed_on"] is reopened["closing_note"] is None
    accepted = move(workspace, reopened, stage="closed", outcome="accepted", closed_on=days_ago(8))
    assert accepted["on_street"] and accepted["closing_note"] is None


def test_rejection_uses_the_closing_reply_and_its_corrections(workspace):
    """A later unrelated answer cannot replace the decision day or note."""
    sent = attempt(workspace, "Florist", status="applied")
    move(workspace, sent, stage="closed", outcome="no_response")
    rejected = reply(workspace, sent, kind="rejection", date=days_ago(9), note="Position filled")
    assert rejected["closed_on"] == days_ago(9) and not rejected["on_street"]
    assert rejected["closing_note"] == "Position filled"
    reply(workspace, rejected, kind="other")
    fixed = reply(
        workspace, rejected, id=rejected["last_reply"]["id"], date=days_ago(3), note="Paused"
    )
    assert fixed["closed_on"] == days_ago(3) and fixed["on_street"]
    assert fixed["closing_note"] == "Paused"


def test_bulk_closing_mirrors_the_no_reply_day(workspace):
    """Use either spelling of the day and refuse contradictory values."""
    sent = attempt(workspace, "Librarian", status="applied")
    result = workspace.bulk_applications(
        {
            "action": "close",
            "outcome": "no_response",
            "closed_on": days_ago(8),
            "closing_note": "Stopped waiting",
            "items": [{"id": sent["id"], "expected_version": sent["version"]}],
        }
    )
    assert result["items"][0]["ok"]
    closed = workspace.get_application(sent["id"])
    assert closed["closed_on"] == closed["concluded_on"] == days_ago(8)
    assert closed["closing_note"] == "Stopped waiting"
    assert move(workspace, closed, concluded_on=days_ago(4))["closed_on"] == days_ago(4)
    with pytest.raises(DomainError):
        move(workspace, closed, closed_on=days_ago(1), concluded_on=days_ago(2))
    with pytest.raises(ValidationError):
        move(workspace, closed, closed_on=days_ago(-3))


def test_schedules_follow_each_kind_without_changing_arrival_or_statistics(workspace, tmp_path):
    """Keep earlier rounds and edit a schedule without adding another reply."""
    sent = attempt(workspace, "Dentist", status="applied", applied_at=stamp_ago(10))
    day = {"day": days_ago(-10)}
    first = reply(workspace, sent, kind="interview", date=days_ago(4), interview=day)
    assert when(first) == day
    second = reply(workspace, first, kind="interview", date=days_ago(3))
    assert when(second) == day
    stats = StatsService(workspace).stats()
    appointment = {"day": days_ago(-3), "time": "00:30", "timezone": "Pacific/Kiritimati"}
    fixed = reply(workspace, second, id=second["last_reply"]["id"], interview=appointment)
    assert when(fixed) == {**appointment, "offset": "+14:00"}
    assert fixed["replies"][1]["interview"] == day
    assert kinds(fixed) == kinds(second) and StatsService(workspace).stats() == stats
    offer = reply(workspace, fixed, kind="offer", date=days_ago(2), answer_by=days_ago(-7))
    reply(workspace, offer, kind="other")
    row = workspace.list_applications()["items"][0]
    assert row["last_reply"]["kind"] == "other"
    assert row["answer_by"] == days_ago(-7) and row["next_interview"] == fixed["next_interview"]
    backup = tmp_path / "scheduled.sqlite"
    workspace.db.backup(backup)
    cleared = reply(workspace, offer, id=offer["last_reply"]["id"], answer_by=None)
    assert cleared["answer_by"] is None
    removed = reply(workspace, cleared, id=second["last_reply"]["id"], remove=True)
    assert when(removed) == day
    changed = reply(workspace, removed, id=first["last_reply"]["id"], kind="other")
    assert changed["next_interview"] is None and changed["replies"][-1]["interview"] is None
    restore_database(workspace, backup)
    restored = workspace.get_application(sent["id"])
    assert restored["next_interview"] == row["next_interview"]
    assert restored["answer_by"] == row["answer_by"]


def test_interview_time_must_identify_one_instant(workspace):
    """Reject missing times and impossible offsets and disambiguate both sides of a fold."""
    sent = attempt(workspace, "Chef", status="applied")
    fold = {"day": "2027-10-31", "time": "02:30", "timezone": "Europe/Berlin"}
    for invalid in (
        fold,
        {**fold, "day": "2027-03-28"},
        {**fold, "offset": "+03:00"},
        {**fold, "timezone": "Unknown/City"},
        {**fold, "timezone": None},
        {**fold, "time": None},
        {**fold, "time": "24:15"},
    ):
        with pytest.raises(ValidationError):
            reply(workspace, sent, kind="interview", interview=invalid)
    for index, offset in enumerate(("+01:00", "+02:00")):
        schedule = {**fold, "offset": offset}
        recorded = reply(
            workspace, sent, kind="interview", date=days_ago(index), interview=schedule
        )
        assert recorded["replies"][index]["interview"] == schedule


def test_reply_schedule_matches_kind_in_batch_and_detail(workspace):
    """Reject misplaced fields even when a correction omits the kind."""
    sent = attempt(workspace, "Teacher", status="applied")
    item = {"application_id": sent["id"], "reply": {"kind": "offer", "answer_by": "2030-01-01"}}
    assert workspace.update_applications(ApplicationsUpdate(items=[item]))["succeeded"] == 1
    offer = workspace.get_application(sent["id"])
    assert offer["answer_by"] == "2030-01-01"
    fix = {
        "application_id": sent["id"],
        "expected_version": offer["version"],
        "reply_fix": {"reply_id": offer["last_reply"]["id"], "answer_by": "2030-01-03"},
    }
    assert workspace.update_applications(ApplicationsUpdate(items=[fix]))["succeeded"] == 1
    assert workspace.get_application(sent["id"])["answer_by"] == "2030-01-03"
    with pytest.raises(DomainError):
        reply(workspace, offer, id=offer["last_reply"]["id"], interview={"day": today()})
    with pytest.raises(DomainError):
        reply(workspace, offer, kind="other", answer_by=today())
    with pytest.raises(ValidationError):
        reply(workspace, offer, id=offer["last_reply"]["id"], remove=True, answer_by=None)


def stamp_sequences():
    """Enumerate pairs and triples through the desk, including late replies and repeat rounds."""
    following = {
        "sent": ("interview", "offer", "rejection", "no_response", "not_pursued"),
        "interview": ("interview", "offer", "rejection", "no_response", "not_pursued"),
        "offer": ("interview", "offer", "rejection", "no_response", "accepted", "not_pursued"),
        "no_response": ("interview", "offer", "rejection"),
    }
    for first, choices in following.items():
        for second in choices:
            yield first, second
            for third in following.get(second, ()):
                yield first, second, third


@pytest.mark.parametrize("sequence", list(stamp_sequences()), ids="-".join)
def test_undo_each_stamp_in_reverse_order(workspace, sequence):
    """Each inverse must restore the funnel at that point, even after reopening."""
    stats = StatsService(workspace)
    current = attempt(workspace, "Tailor")
    if sequence[0] != "sent":
        current = move(workspace, current, stage="applied", applied_at=stamp_ago(20))
    history = []
    for index, stamp in enumerate(sequence):
        before = current
        counts = stats.stats()
        if stamp == "sent":
            current = move(workspace, before, stage="applied", applied_at=stamp_ago(20))
        elif stamp in {"interview", "offer", "rejection"}:
            current = reply(workspace, before, kind=stamp, date=days_ago(5 - index))
        else:
            current = move(workspace, before, stage="closed", outcome=stamp)
        history.append((before, counts))
    for before, counts in reversed(history):
        inverse = {
            key: before[key]
            for key in ("stage", "outcome", "closed_on", "closing_note", "applied_at")
        }
        prior = {item["id"] for item in before["replies"]}
        for item in current["replies"]:
            if item["id"] not in prior:
                inverse["reply"] = {"id": item["id"], "remove": True}
        current = workspace.update_application(
            current["id"], {"expected_version": current["version"], **inverse}
        )
        assert current["replies"] == before["replies"]
        assert current["stage"] == before["stage"]
        assert stats.stats() == counts


def test_restore_elapsed_pause_after_follow_up(workspace):
    """An old pause can be restored without hiding a due reminder."""
    sent = attempt(workspace, "Painter", status="applied", applied_at=days_ago(40))
    paused = move(workspace, sent, snoozed_until=days_ago(2))
    asked = move(workspace, paused, asked_again_on=today())
    restored = move(workspace, asked, asked_again_on=None, snoozed_until=paused["snoozed_until"])
    assert restored["reminder"] == "close"
    assert restored["snoozed_until"] == days_ago(2)


def test_outcome_correction_keeps_closing_details(workspace):
    """Keep prior values unless explicitly changed, including an unknown day."""
    sent = attempt(workspace, "Carpenter", status="applied")
    closed = move(
        workspace,
        sent,
        stage="closed",
        outcome="not_pursued",
        closed_on=days_ago(20),
        closing_note="Hours",
    )
    fixed = move(workspace, closed, outcome="no_response")
    assert fixed["closed_on"] == fixed["concluded_on"] == days_ago(20)
    assert fixed["closing_note"] == "Hours" and not fixed["on_street"]
    unknown = move(workspace, fixed, closed_on=None)
    assert unknown["closed_on"] is unknown["concluded_on"] is None


@pytest.mark.parametrize("edited", [False, True])
def test_undo_late_invitation_restores_new_job_and_unknown_day(workspace, edited):
    """A closed attempt can belong to a job already returned to New."""
    sent = attempt(workspace, "Nurse", status="applied")
    closed = move(workspace, sent, stage="closed", outcome="no_response", closed_on=None)
    workspace.set_triage(sent["job_id"], "new", closed["job"]["version"])
    invited = reply(workspace, closed, kind="interview")
    assert invited["job"]["triage"] == "shortlisted"
    if edited:
        workspace.update_job(
            sent["job_id"], {"expected_version": invited["job"]["version"], "title": "Ward nurse"}
        )
    restored = move(
        workspace,
        invited,
        stage="closed",
        outcome="no_response",
        closed_on=None,
        reply={"id": invited["last_reply"]["id"], "remove": True},
    )
    assert restored["job"]["triage"] == ("shortlisted" if edited else "new")
    assert restored["closed_on"] is restored["concluded_on"] is None


def test_explicit_decision_wins_over_rejection_changes(workspace):
    """Keep the supplied decision even if the closing reply is corrected or removed."""
    sent = attempt(workspace, "Cook", status="applied")
    rejected = reply(workspace, sent, kind="rejection")
    key = rejected["last_reply"]["id"]
    for change in ({"date": days_ago(2), "note": "Reply"}, {"remove": True}):
        fixed = move(
            workspace,
            rejected,
            reply={"id": key, **change},
            closed_on=days_ago(4),
            closing_note="My note",
        )
        assert (fixed["closed_on"], fixed["closing_note"]) == (days_ago(4), "My note")


def test_next_interview_uses_the_earliest_remaining_appointment(workspace):
    """An undated invitation cannot hide another round. Today is still visible."""
    sent = attempt(workspace, "Teacher", status="applied")
    reply(workspace, sent, kind="interview", date=days_ago(4), interview={"day": days_ago(1)})
    assert workspace.list_applications()["items"][0]["next_interview"] is None
    for index, days in enumerate((0, -3, -20)):
        reply(
            workspace,
            sent,
            kind="interview",
            date=days_ago(3 - index),
            interview={"day": days_ago(days)},
        )
    final = reply(workspace, sent, kind="interview")
    assert (
        final["next_interview"]
        == workspace.list_applications()["items"][0]["next_interview"]
        == {"day": today(), "reply_id": final["replies"][3]["id"]}
    )


def test_interview_order_compares_instants_across_zones(workspace):
    """The earlier local clock can represent the later instant."""
    sent = attempt(workspace, "Dentist", status="applied")
    early = {"day": days_ago(-4), "time": "14:00", "timezone": "Asia/Tokyo"}
    late = {"day": days_ago(-4), "time": "08:00", "timezone": "UTC"}
    reply(workspace, sent, kind="interview", date=days_ago(2), interview=early)
    updated = reply(workspace, sent, kind="interview", date=days_ago(1), interview=late)
    assert when(updated) == {**early, "offset": "+09:00"}
    assert updated["next_interview"]["reply_id"] == updated["replies"][1]["id"]


def test_the_moment_of_an_interview_decides_what_is_over_and_what_comes_first(
    app, client, monkeypatch
):
    """At 09:42 UTC it is the 23rd in Kiritimati, and still the 22nd in Pago Pago."""
    set_clock(monkeypatch, datetime(2026, 12, 23, 9, 42, tzinfo=UTC))
    client.headers["X-Chai-Time-Zone"] = "Pacific/Kiritimati"
    workspace = app.state.workspace
    unfinished = attempt(workspace, "Baker")
    move(workspace, unfinished, deadline="2026-12-24")
    waits = attempt(workspace, "Gardener", status="applied", applied_at="2026-12-20")
    late = {"day": "2026-12-22", "time": "23:55", "timezone": "Pacific/Pago_Pago"}
    reply(workspace, waits, kind="interview", date="2026-12-20", interview=late)
    offered = attempt(workspace, "Tiler", status="applied", applied_at="2026-12-20")
    reply(workspace, offered, kind="offer", date="2026-12-21", answer_by="2026-12-24")

    def listed():
        page = client.get("/api/v1/applications", params={"sort": "needs"}).json()
        return [item["id"] for item in page["items"]]

    path = f"/api/v1/applications/{waits['id']}"
    # Midnight of the 24th in Kiritimati is 10:00 UTC, before the interview at 10:55.
    assert listed() == [offered["id"], waits["id"], unfinished["id"]]
    assert when(client.get(path).json()) == {**late, "offset": "-11:00"}

    set_clock(monkeypatch, datetime(2026, 12, 23, 10, 55, tzinfo=UTC))
    assert client.get(path).json()["next_interview"] is None
    assert listed() == [offered["id"], unfinished["id"], waits["id"]]


def test_the_second_interview_of_a_day_follows_the_first(workspace, monkeypatch):
    """One that is over does not hide the next one until midnight."""
    set_clock(monkeypatch, datetime(2026, 7, 1, 10, tzinfo=UTC))
    sent = attempt(workspace, "Usher", status="applied", applied_at="2026-06-20")
    for day, time in (("2026-06-29", "09:00"), ("2026-06-30", "15:00")):
        updated = reply(
            workspace,
            sent,
            kind="interview",
            date=day,
            interview={"day": "2026-07-01", "time": time, "timezone": "UTC"},
        )
    assert updated["next_interview"]["time"] == "15:00"


def test_an_answer_due_on_the_first_day_of_the_calendar_can_be_listed(workspace):
    """East of Greenwich that day begins before the first one UTC can name."""
    offer = attempt(workspace, "Curator", status="applied")
    with day_zone.set(ZoneInfo("Pacific/Kiritimati")):
        reply(workspace, offer, kind="offer", answer_by="0001-01-01")
        page = workspace.list_applications(sort="needs")
    assert page["items"][0]["answer_by"] == "0001-01-01"


def set_clock(monkeypatch, instant):
    """Keep the request's date and the worldwide date limit on the same clock."""

    class Clock(datetime):
        """A fixed instant in each caller's time zone."""

        @classmethod
        def now(cls, tz=None):
            """Read the fixed instant."""
            return instant.astimezone(tz)

    monkeypatch.setattr("chai.street.outcomes.datetime", Clock)
    monkeypatch.setattr("chai.models.datetime", Clock)
    monkeypatch.setattr("chai.dates.datetime", Clock)


@pytest.mark.parametrize("hour", [0, 1])
def test_dashboard_days_across_the_clock_change(app, client, monkeypatch, hour):
    """Both ends of a quiet period use Berlin's offset on that particular day."""
    set_clock(monkeypatch, datetime.fromisoformat(f"2026-10-27T0{hour}:30:00+01:00"))
    headers = {"X-Chai-Time-Zone": "Europe/Berlin"}
    sent = attempt(
        app.state.workspace, "Tailor", "applied", applied_at=f"2026-08-28T0{hour}:30:00+02:00"
    )
    path = f"/api/v1/applications/{sent['id']}"
    local = client.get(path, headers=headers).json()
    assert (local["quiet_since"], local["quiet_days"]) == ("2026-08-28", 60)
    assert (
        client.get("/api/v1/applications", headers=headers).json()["items"][0]["quiet_days"] == 60
    )
    assert client.get(path).json()["quiet_since"] == "2026-08-27"
    asked = client.patch(
        path,
        headers=headers,
        json={"expected_version": sent["version"], "asked_again_on": "2026-10-27"},
    ).json()
    assert asked["quiet_days"] == 0
    closed = client.patch(
        path,
        headers=headers,
        json={"expected_version": asked["version"], "stage": "closed", "outcome": "no_response"},
    ).json()
    assert closed["closed_on"] == closed["concluded_on"] == "2026-10-27"
    assert (
        client.patch(
            path,
            headers=headers,
            json={"expected_version": closed["version"], "closed_on": "2026-10-28"},
        ).status_code
        == 422
    )


def test_follow_up_can_be_on_the_latest_day_anywhere(workspace, monkeypatch):
    """At 10:00 UTC, the next day has started at UTC+14."""
    set_clock(monkeypatch, datetime(2026, 12, 31, 10, tzinfo=UTC))
    sent = attempt(workspace, status="applied", applied_at="2026-12-30")
    assert move(workspace, sent, asked_again_on="2027-01-01")["asked_again_on"] == "2027-01-01"
    with pytest.raises(ValidationError):
        move(workspace, sent, asked_again_on="2027-01-02")
    with pytest.raises(ValidationError):
        move(workspace, sent, applied_at="2027-01-02T00:00:00Z")


def test_sending_and_day_only_interviews_west_of_utc(app, client, monkeypatch):
    """In Toronto it is still the day of the interview, one day after sending."""
    set_clock(monkeypatch, datetime(2026, 7, 3, 2, tzinfo=UTC))
    client.headers["X-Chai-Time-Zone"] = "America/Toronto"
    job = attempt(app.state.workspace)
    path = f"/api/v1/applications/{job['id']}"
    sent = client.patch(
        path,
        json={"expected_version": job["version"], "stage": "applied", "applied_at": "2026-07-01"},
    ).json()
    assert sent["quiet_since"] == "2026-07-01"
    invited = client.patch(
        path,
        json={
            "expected_version": sent["version"],
            "reply": {"kind": "interview", "interview": {"day": "2026-07-02"}},
        },
    ).json()
    assert invited["last_reply"]["date"] == invited["next_interview"]["day"] == "2026-07-02"
    assert client.get("/api/v1/stats").json()["median_days_to_reply"] == 1


def test_browser_zone_alias_without_system_data(app, client, monkeypatch):
    """A browser can use the older name for Kolkata even without system zone files."""
    name = "Asia/Calcutta"
    sent = attempt(app.state.workspace, status="applied", applied_at="2025-01-01T19:00:00Z")
    path = f"/api/v1/applications/{sent['id']}"
    monkeypatch.setenv("PYTHONTZPATH", "")
    previous = zoneinfo.TZPATH
    zoneinfo.ZoneInfo.clear_cache(only_keys=[name])
    zoneinfo.reset_tzpath()
    try:
        local = client.get(path, headers={"X-Chai-Time-Zone": name}).json()
        assert local["quiet_since"] == "2025-01-02"
    finally:
        zoneinfo.reset_tzpath(previous)
        zoneinfo.ZoneInfo.clear_cache(only_keys=[name])
    assert (
        client.get(path, headers={"X-Chai-Time-Zone": "Etc/Unknown"}).json()["quiet_since"]
        == "2025-01-01"
    )


@pytest.mark.parametrize(
    ("zone", "when", "stamp"),
    [
        ("Europe/Berlin", "2025-07-01", "2025-06-30T22:00:00"),
        ("America/Toronto", "2025-07-01T00:30", "2025-07-01T04:30:00"),
        ("America/Toronto", "2025-07-01T23:30-04:00", "2025-07-02T03:30:00"),
    ],
)
def test_sending_and_filters_use_the_same_day(app, client, zone, when, stamp):
    """Include the whole local sending day and neither adjacent day."""
    client.headers["X-Chai-Time-Zone"] = zone
    job = attempt(app.state.workspace)
    path = "/api/v1/applications"
    sent = client.patch(
        f"{path}/{job['id']}",
        json={"expected_version": job["version"], "stage": "applied", "applied_at": when},
    ).json()
    assert sent["applied_at"].startswith(stamp)
    assert sent["quiet_since"] == "2025-07-01"
    for query, count in (
        ({"applied_since": "2025-07-01", "applied_until": "2025-07-01"}, 1),
        ({"applied_until": "2025-06-30"}, 0),
        ({"applied_since": "2025-07-02"}, 0),
        ({"applied_since": when, "applied_until": when}, 1),
    ):
        assert client.get(path, params=query).json()["total"] == count


@pytest.mark.parametrize(
    "when", ["1999-12-31T23:59:59Z", "0001-01-01T00:00:00Z", "0001-01-01T00:00+02:00"]
)
def test_sending_time_before_2000_is_refused_before_conversion(app, client, when):
    """A date outside the range must never reach local time conversion."""
    job = attempt(app.state.workspace)
    response = client.patch(
        f"/api/v1/applications/{job['id']}",
        headers={"X-Chai-Time-Zone": "America/Toronto"},
        json={"expected_version": job["version"], "stage": "applied", "applied_at": when},
    )
    assert response.status_code == 422
    assert "Use a day from 2000 on." in response.text


def test_weekly_news_does_not_pause_quiet_reminders(workspace, monkeypatch):
    """A week across January ends on the same weekday in February."""
    day = "2026-01-30"
    monkeypatch.setattr("chai.street.outcomes.today", lambda: day)
    sent = attempt(workspace, status="applied", applied_at="2026-01-24")
    assert not sent["news_due"]
    day = "2026-01-31"
    assert workspace.list_applications()["items"][0]["news_due"]
    item = {"application_id": sent["id"], "news_on": "2026-02-07"}
    with pytest.raises(ValidationError):
        ApplicationsUpdate(items=[item])
    with acting_as(token_actor("a", "Example", "agent")), pytest.raises(DomainError, match="owner"):
        move(workspace, sent, news_on=item["news_on"])
    paused = move(workspace, sent, news_on=item["news_on"])
    assert not paused["news_due"] and paused["quiet_days"] == 7
    day = "2026-02-06"
    assert not workspace.get_application(sent["id"])["news_due"]
    day = "2026-02-07"
    due = workspace.get_application(sent["id"])
    assert due["news_due"] and due["reminder"] == "ask_again" and due["quiet_days"] == 14
    again = move(workspace, sent, news_on="2026-02-14")
    assert not again["news_due"] and again["reminder"] == "ask_again"
    day = "2026-02-23"
    close = workspace.get_application(sent["id"])
    assert close["news_due"] and close["reminder"] == "close" and close["quiet_days"] == 30
    assert not move(workspace, sent, stage="shortlisted")["news_on"]
