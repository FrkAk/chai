"""Preferences: whole-section writes with versions, settings, and what reads them."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from pydantic import ValidationError

from chai.actors import OWNER, acting_as, token_actor
from chai.career.preferences import SECTIONS, PreferencesService
from chai.errors import DomainError

AGENT = token_actor("token-agent", "Synthetic agent", "agent")


@pytest.fixture
def services(workspace):
    return workspace, PreferencesService(workspace)


def section(preferences, name):
    return next(s for s in preferences.get_preferences()["sections"] if s["section"] == name)


def write(preferences, name, items, actor=OWNER):
    with acting_as(actor):
        return preferences.update_preferences(
            name, {"expected_version": section(preferences, name)["version"], "items": items}
        )


def stamp_ago(days):
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="microseconds")


def test_a_new_workspace_has_five_sections_and_the_default_settings(services):
    _, preferences = services
    read = preferences.get_preferences()
    assert [item["section"] for item in read["sections"]] == list(SECTIONS)
    assert [item["title"] for item in read["sections"]] == [
        "I look for",
        "I rule out",
        "Facts about me",
        "Writing rules",
        "Rules for agents",
    ]
    writing = read["sections"][3]
    assert writing["version"] == 0 and writing["items"][0]["scope"] == "all"
    assert writing["items"][0]["text"].startswith("Use only the supplied career evidence.")
    assert all(not s["items"] for s in read["sections"] if s["section"] != "writing")
    assert read["settings"] == {
        "ask_again_days": 14,
        "no_reply_days": 30,
        "spoken_languages": [],
        "country": "",
        "city": None,
        "version": 0,
        "updated_at": None,
    }


def test_a_write_replaces_the_section_records_who_wrote_it_and_checks_its_version(services):
    workspace, preferences = services
    first = write(preferences, "looking_for", [{"text": "  Backend roles.  "}, {"text": "Zurich."}])
    assert first["items"] == [{"text": "Backend roles."}, {"text": "Zurich."}]
    assert (first["version"], first["updated_by"]) == (1, "owner")
    # The same list again is no change: no version, no record.
    assert write(preferences, "looking_for", first["items"])["version"] == 1
    second = write(preferences, "looking_for", [{"text": "Zurich."}], actor=AGENT)
    assert second["items"] == [{"text": "Zurich."}]
    assert (second["version"], second["updated_by"]) == (2, "agent:Synthetic agent")
    events = workspace.db.all(
        "SELECT kind,payload,subject_type,subject_id,actor FROM events "
        "WHERE kind='preferences_updated' ORDER BY created_at"
    )
    assert [(e["subject_type"], e["subject_id"], e["actor"]) for e in events] == [
        ("preferences", "looking_for", "owner"),
        ("preferences", "looking_for", "agent:Synthetic agent"),
    ]
    # The change record names the section and its size, never the text.
    assert json.loads(events[1]["payload"]) == {"section": "looking_for", "version": 2, "items": 1}
    # Other sections are untouched.
    assert section(preferences, "ruled_out")["version"] == 0

    # A stale version is a conflict that names the current one.
    write(preferences, "facts", [{"text": "Notice period: one month."}])
    with pytest.raises(DomainError) as stale:
        preferences.update_preferences("facts", {"expected_version": 0, "items": []})
    assert (stale.value.status, stale.value.code) == (409, "conflict")
    assert stale.value.details == {"current_version": 1, "id": "facts", "section": "facts"}
    with pytest.raises(DomainError) as unknown:
        preferences.update_preferences("decision", {"expected_version": 0, "items": []})
    assert unknown.value.status == 404


def test_only_writing_rules_have_a_scope_and_statements_have_limits(services):
    _, preferences = services
    written = write(
        preferences,
        "writing",
        [{"text": "One page.", "scope": "cv"}, {"text": "British spelling."}],
    )
    assert written["items"] == [
        {"text": "One page.", "scope": "cv"},
        {"text": "British spelling.", "scope": "all"},
    ]
    with pytest.raises(DomainError) as scoped:
        write(preferences, "facts", [{"text": "Notice period.", "scope": "cv"}])
    assert scoped.value.code == "preferences_scope"
    with pytest.raises(ValidationError):
        write(preferences, "writing", [{"text": "Short.", "scope": "body"}])

    for items in (
        [{"text": "x" * 2001}],
        [{"text": "   "}],
        [{"text": f"Item {n}"} for n in range(201)],
        [{"text": "Fine.", "label": "Not a field"}],
    ):
        with pytest.raises(ValidationError):
            write(preferences, "ruled_out", items)
    assert section(preferences, "ruled_out")["version"] == 0
    # The limits themselves are allowed.
    write(preferences, "ruled_out", [{"text": "x" * 2000}] + [{"text": "y"}] * 199)
    assert len(section(preferences, "ruled_out")["items"]) == 200


def test_settings_change_with_their_version(services):
    workspace, preferences = services
    with acting_as(OWNER):
        changed = preferences.update_settings(
            {"expected_version": 0, "no_reply_days": 45, "spoken_languages": ["English", "it"]}
        )
    assert (changed["no_reply_days"], changed["spoken_languages"]) == (45, ["en", "it"])
    assert changed["version"] == 1
    # Omitted settings stay; an unchanged write is no new version.
    kept = preferences.update_settings({"expected_version": 1, "no_reply_days": 45})
    assert kept["version"] == 1 and kept["spoken_languages"] == ["en", "it"]
    with pytest.raises(DomainError) as stale:
        preferences.update_settings({"expected_version": 0, "no_reply_days": 10})
    assert stale.value.status == 409
    assert stale.value.details == {"current_version": 1, "id": "settings"}
    for wrong in (
        {"no_reply_days": 0},
        {"no_reply_days": 366},
        {"no_reply_days": "45"},
        {"no_reply_days": None},
        {"spoken_languages": ["Klingon"]},
        {"spoken_languages": None},
    ):
        with pytest.raises(ValidationError):
            preferences.update_settings({"expected_version": 1, **wrong})
    event = workspace.db.one("SELECT payload FROM events WHERE kind='settings_updated'")
    assert json.loads(event["payload"]) == {
        "fields": ["no_reply_days", "spoken_languages"],
        "version": 1,
    }


GERMAN = (
    "Wir suchen eine Person für unser Team in Bern. Deine Aufgaben: Du entwickelst neue "
    "Funktionen in Python. Dein Profil: fließend Deutsch und gute Englischkenntnisse."
)
FRENCH_OR_GERMAN = "Fluent French or German is required. You will build APIs in Python."
ENGLISH = "You will build services in Python with a small team. Fluent English is required."


def test_the_languages_filter_hides_jobs_and_never_dismisses_them(services):
    workspace, preferences = services
    jobs = {
        name: workspace.ingest_job(
            {"title": f"Engineer {name}", "company": name, "posting": posting}
        )
        for name, posting in (
            ("german", GERMAN),
            ("either", FRENCH_OR_GERMAN),
            ("english", ENGLISH),
            ("none", "Build APIs in Python with a friendly team."),
        )
    }
    from answers import answered, person_version
    from chai.demo.postings import NOTHING_STATED
    from chai.models import JobJudge
    from jobs.test_verdicts import describe

    describe(preferences, "looking_for", 0, ["Python"])
    ad = NOTHING_STATED | {
        "languages": [
            {
                "language": name,
                "tag": tag,
                "choice": choice,
                "need": "required",
                "level": None,
                "quote": "fließend Deutsch und gute Englischkenntnisse",
            }
            for choice, (name, tag) in enumerate((("German", "deu"), ("English", "eng")))
        ]
    }
    item = answered("maybe", ad=ad) | {"job_id": jobs["german"]["id"], "content_version": 1}
    assert (
        workspace.judge_jobs(JobJudge(person_version=person_version(workspace), items=[item]))[
            "succeeded"
        ]
        == 1
    )
    assert workspace.get_job(jobs["german"]["id"])["signals"]["required"] == [["de"], ["en"]]
    # Without spoken languages the filter hides nothing.
    listed = workspace.list_jobs(hide_unspoken_required=True)
    assert listed["total"] == 4
    assert listed["unspoken_required"] == {"spoken_languages": [], "count": 0, "hidden": False}
    preferences.update_settings({"expected_version": 0, "spoken_languages": ["en", "fr"]})
    shown = workspace.list_jobs(hide_unspoken_required=True, include_counts=True)
    # Only the checked ad has a known requirement.
    assert {item["company"] for item in shown["items"]} == {"either", "english", "none"}
    assert shown["unspoken_required"] == {
        "spoken_languages": ["en", "fr"],
        "count": 1,
        "hidden": True,
    }
    assert shown["counts"]["new"] == 3
    # Off: every job is listed, with how many the filter would hide.
    everything = workspace.list_jobs(hide_unspoken_required=False)
    assert everything["total"] == 4 and everything["unspoken_required"]["count"] == 1
    assert everything["unspoken_required"]["hidden"] is False
    assert "unspoken_required" not in workspace.list_jobs()
    # The count follows the other filters.
    assert (
        workspace.list_jobs(q="Engineer german", hide_unspoken_required=False)["unspoken_required"][
            "count"
        ]
        == 1
    )
    assert (
        workspace.list_jobs(company="english", hide_unspoken_required=True)["unspoken_required"][
            "count"
        ]
        == 0
    )
    # Nothing was dismissed.
    assert {job["triage"] for job in workspace.list_jobs()["items"]} == {"new"}


def test_an_english_speaker_sees_jobs_with_uncertain_german_requirements(services):
    """Without a check the words in the ad hide nothing."""
    workspace, preferences = services
    preferences.update_settings({"expected_version": 0, "spoken_languages": ["en"]})
    for text in (
        "You must speak English or be fluent in German.",
        "German B2 is only needed for our sales team.",
        "German B2 is required.",
    ):
        workspace.ingest_job({"posting": text})
    shown = workspace.list_jobs(hide_unspoken_required=True, include_counts=True)
    assert shown["total"] == shown["counts"]["new"] == 3
    assert shown["unspoken_required"]["count"] == 0
    assert workspace.list_jobs(hide_unspoken_required=False)["total"] == 3


def test_two_tabs_cannot_overwrite_each_others_settings(services):
    """Only one save based on the same initial read commits."""
    _, preferences = services
    ready = Barrier(2, timeout=5)

    def save(language):
        """Submit one tab's languages after both tabs have read their version."""
        with acting_as(OWNER):
            version = preferences.get_preferences()["settings"]["version"]
            ready.wait()
            try:
                return preferences.update_settings(
                    {"expected_version": version, "spoken_languages": [language]}
                )
            except DomainError as error:
                assert error.status == 409 and error.details["current_version"] == 1
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["de", "en"]))
    assert results.count(None) == 1
    assert preferences.get_preferences()["settings"] in results


def test_waiting_times_share_a_version_and_keep_short_periods(services):
    """An absent ask threshold fits the close period. Explicit choices must agree."""
    workspace, preferences = services
    workspace.set_settings("workspace", {"no_reply_days": 1})
    original = preferences.get_preferences()["settings"]
    assert original["ask_again_days"] == original["no_reply_days"] == 1
    saved = preferences.update_settings(
        {"expected_version": 1, "ask_again_days": 8, "no_reply_days": 12}
    )
    assert saved["version"] == 2
    for changes in ({"ask_again_days": 13}, {"no_reply_days": 7}):
        with pytest.raises(DomainError) as error:
            preferences.update_settings({"expected_version": 2, **changes})
        assert error.value.status == 422
    with pytest.raises(DomainError) as stale:
        preferences.update_settings({"expected_version": 1, "ask_again_days": 7})
    assert stale.value.status == 409
    for invalid in (None, 0, 366, True, "7"):
        with pytest.raises(ValidationError):
            preferences.update_settings({"expected_version": 2, "ask_again_days": invalid})
    changed = preferences.update_settings({"expected_version": 2, "ask_again_days": 12})
    assert changed["ask_again_days"] == changed["no_reply_days"] == 12
    assert changed["version"] == 3


def test_language_changes_leave_the_ask_default_implicit(services):
    """Clients that only know the closing period can still shorten it."""
    _, preferences = services
    preferences.update_settings({"expected_version": 0, "spoken_languages": ["de"]})
    changed = preferences.update_settings({"expected_version": 1, "no_reply_days": 7})
    assert changed["ask_again_days"] == changed["no_reply_days"] == 7


def test_the_country_is_one_of_a_list(services):
    """No other word can stand where the counted facts name the country."""
    _, preferences = services
    saved = preferences.update_settings({"expected_version": 0, "country": "at"})
    assert saved["country"] == "AT"
    with pytest.raises(ValidationError):
        preferences.update_settings({"expected_version": 1, "country": "XX"})
    assert preferences.update_settings({"expected_version": 1, "country": ""})["country"] == ""


def test_only_the_owner_can_clear_the_first_list_an_agent_changed(services):
    """Additions need no copy. Scope and repeated lines matter when comparing lists."""
    _, preferences = services
    rule = {"text": "No photo.", "scope": "cv"}
    both = {"text": "Plain words.", "scope": "all"}
    with acting_as(OWNER):
        write(preferences, "writing", [rule, rule])
        original = [rule, both, rule]
        write(preferences, "writing", original, AGENT)
        assert "before" not in section(preferences, "writing")
        first = write(preferences, "writing", [rule, both], AGENT)
        assert "before" not in first
        kept = section(preferences, "writing")["before"]
        assert kept == {"by": AGENT.label, "at": first["updated_at"], "items": original}
        # A regular edit, retry or move can match either list without answering.
        for saved in ([rule, both], original, [rule]):
            write(preferences, "writing", saved)
            assert section(preferences, "writing")["before"] == kept
        another = token_actor("other", "Other laptop", "agent")
        write(preferences, "writing", [], another)
        current = write(preferences, "writing", [both], another)
        assert section(preferences, "writing")["before"] == kept

        with pytest.raises(DomainError) as stale:
            preferences.update_preferences(
                "writing", {"expected_version": first["version"], "items": original}
            )
        assert stale.value.status == 409
        assert section(preferences, "writing")["before"] == kept
        # Keeping today's list is a decision, even though its words stay the same.
        answer = {"expected_version": current["version"], "decision": "keep"}
        with pytest.raises(DomainError) as wrong:
            preferences.update_preferences("writing", answer | {"items": [rule]})
        assert wrong.value.status == 422
        assert section(preferences, "writing")["before"] == kept
        accepted = preferences.update_preferences("writing", answer | {"items": [both]})
        assert accepted["version"] == current["version"] + 1
        assert "before" not in section(preferences, "writing")
        write(preferences, "writing", [both | {"scope": "letter"}], AGENT)
        assert section(preferences, "writing")["before"]["items"] == [both]
        edited = write(preferences, "writing", [rule])
        restored = preferences.update_preferences(
            "writing",
            {"expected_version": edited["version"], "items": [both], "decision": "put_back"},
        )
        assert restored["items"] == [both]
        assert "before" not in section(preferences, "writing")


def test_an_agent_and_the_owner_save_the_same_version(services):
    """Only one save wins, and a losing decision leaves the earlier list in place."""
    _, preferences = services
    old = [{"text": "Two weeks' notice."}]
    write(preferences, "facts", old)
    changed = write(preferences, "facts", [], AGENT)
    ready = Barrier(2, timeout=5)

    def save(actor):
        """Try to put the list back or replace it from the same read."""
        items = old if actor == OWNER else [{"text": "Available in June."}]
        with acting_as(actor):
            ready.wait()
            try:
                body = {"expected_version": changed["version"], "items": items}
                if actor == OWNER:
                    body["decision"] = "put_back"
                return preferences.update_preferences("facts", body)
            except DomainError as error:
                assert error.status == 409 and error.details["current_version"] == 3
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        owner, agent = pool.map(save, [OWNER, AGENT])
    assert (owner is None) != (agent is None)
    with acting_as(OWNER):
        current = section(preferences, "facts")
        if owner:
            assert current["items"] == old and "before" not in current
        else:
            assert current["items"] == agent["items"] and current["before"]["items"] == old
