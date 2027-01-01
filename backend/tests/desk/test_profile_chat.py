"""One Profile conversation with local stand-ins for all three harnesses."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from assistant import test_answer
from assistant.test_cv_run import ACCOUNT, LOGIN
from assistant.test_helper import until
from career.test_profile_chat import turn
from career.test_profile_decisions import change as proposal, propose
from chai.actors import OWNER, acting_as
from chai.assistant import answer
from chai.career import EntryUpdate, HighlightUpdate
from chai.career.profile_changes import checked
from chai.desk import profile_chat
from chai.errors import DomainError
from chai.store import chats
from cli.test_match import antigravity, claude, clis, counted  # noqa: F401
from jobs.test_verdicts import LOOKING_FOR, RULED_OUT, add_job, describe, stored
from preparation_fixtures import career_entry, highlight, review

page = test_answer.page

ITEM = {
    "kind": "skill",
    "text": "SQL",
    "heading": None,
    "organization": None,
    "place": None,
    "start": None,
    "end": None,
    "ongoing": None,
}
CHANGE = {"quotes": [{"message": 1, "text": "SQL"}], "from": [], "into": [ITEM], "where": None}
REPLY = {"changes": [CHANGE], "reply": "Which project?", "question": None}


async def shown(page, provider="claude", version=0, text="I use SQL."):
    """Build the send request from exactly what the service displayed."""
    body = SimpleNamespace(provider=provider, text=text, expected_version=version)
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    body.account, body.digest, body.allow = seen["account"], seen["digest"], False
    return seen, body


async def send(page, body):
    """Send as the owner and leave the run to the service."""
    with acting_as(OWNER):
        return await profile_chat.send(page.ws, body, page.request)


async def finished(page):
    """Wait for all tasks and read only this conversation."""
    async with asyncio.timeout(15):
        await asyncio.gather(*page.ws.helper.answers.values())
    with page.ws.db.connect() as conn:
        return chats.messages(conn, None)[-1]


@pytest.mark.parametrize("program", ["claude", "antigravity", "codex"])
async def test_only_the_preview_goes_and_a_new_fact_does_not_need_another_yes(page, program):
    """Send privately, retain the exact proposal, count it and allow the next turn."""
    if program == "codex":
        test_answer.server(page, "profile")
        page.ws.db.execute("""INSERT OR REPLACE INTO settings VALUES('preparation',
            '{"models":{"codex":"sample"},"efforts":{"codex":"low"}}',1,'now')""")
    else:
        page.clis(program, (claude if program == "claude" else antigravity)(REPLY))
    seen, body = await shown(page, program)
    assert not seen["allowed"] and not seen["code"]
    with pytest.raises(DomainError, match="allow"):
        await send(page, body)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    parts = json.loads(reply["parts"])
    assert parts[0]["kind"] == "sources"
    if program != "codex":
        assert parts[1]["into"] == [ITEM]
        assert page.clis.runs(program)[0]["prompt"] == seen["sent"]
    assert counted(page.ws, "chat")[program]["runs"] == 1
    career_entry(page.ws.career, "Mechanic")
    again, _ = await shown(page, program, 2, "More?")
    assert (
        again["allowed"] and "Mechanic" in again["sent"] and "1 Person: I use SQL." in again["sent"]
    )


@pytest.mark.parametrize("labels", [[], ["S1"]])
async def test_an_invalid_change_gets_one_retry_then_only_the_reply(page, labels):
    """A missing destination cannot create an orphan or leak a rejected proposal."""
    career_entry(page.ws.career, "Developer", skills=["SQL"])
    change = CHANGE | {"from": labels, "into": [ITEM | {"kind": "fact"}]}
    page.clis("claude", claude(REPLY | {"changes": [change]}))
    seen, body = await shown(page)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert [r["prompt"] for r in page.clis.runs("claude")] == [seen["sent"]] * 2
    assert counted(page.ws, "chat")["claude"]["runs"] == 2
    assert reply["as_sent"] == REPLY["reply"] and "left out" in reply["text"]
    assert [p["kind"] for p in json.loads(reply["parts"])] == ["sources", "omitted"]


@pytest.mark.parametrize("change", ["title", "skill", "order", "check", "hide", "chat", "retry"])
async def test_an_answer_survives_changes_after_delivery(page, monkeypatch, change):
    """Keep the original reply, but only repeat it if its sources are still shared."""
    from chai.career.profile_decisions import compare, save

    ws = page.ws
    job = career_entry(ws.career, "Mechanic", skills=["Lathe", "Milling"])
    if change == "check":
        describe(ws.preferences, "looking_for", 0, LOOKING_FOR)
        describe(ws.preferences, "ruled_out", 0, RULED_OUT)
    propose(ws, proposal(["E1"]))
    delivered = chats.delivered

    def during_answer(*args):
        """Change the workspace at the receipt, before the service accepts the answer."""
        delivered(*args)
        if change == "check":
            stored(ws, add_job(ws, "Assistant"), "maybe")
        elif change == "hide":
            review(ws.career, "entry", ws.career.get_entry(job), "hidden", True)
        elif change == "chat":
            decision = ws, page.request, "a", 0
            save(*decision, compare(*decision)["digest"])
        else:
            edit = {
                "title": {"title": "Technician"},
                "retry": {"title": "Technician"},
                "skill": {"skills": ["Lathe", "Milling", "Turning"]},
                "order": {"skills": ["Milling", "Lathe"]},
            }[change]
            ws.career.update_entry(job, EntryUpdate(expected_version=2, **edit))

    monkeypatch.setattr(chats, "delivered", during_answer)
    changes = [CHANGE | {"from": ["S99"]}] if change == "retry" else []
    page.clis("claude", claude(REPLY | {"changes": changes}))
    seen, body = await shown(page, version=2)
    assert "2 Chai: Here." in seen["sent"]
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", reply["code"]
    assert reply["as_sent"] == REPLY["reply"] and REPLY["reply"] in reply["text"]
    assert len(page.clis.runs("claude")) == 1
    again, _ = await shown(page, version=5 if change == "chat" else 4, text="What do you mean?")
    for words in ("Help me.", "2 Chai: Here.", body.text, reply["as_sent"]):
        assert (words in again["sent"]) == (change != "hide")
    if change == "check":
        assert "Assistant" in again["sent"] and "Assistant" not in seen["sent"]


async def test_a_change_during_search_blocks_the_next_send_but_keeps_history(
    app, page, monkeypatch
):
    """Rebuilding after the web step still needs the exact material the owner allowed."""
    turn(app, "earlier")
    page.clis("claude", claude(REPLY | {"reply": "<search/>", "changes": []}))

    async def search(*args):
        """Change the material after the first delivery and return a public finding."""
        career_entry(page.ws.career, "Mechanic")
        return ["https://example.org/work\nWork on pumps."]

    monkeypatch.setattr(profile_chat.profile_web, "search", search)
    _, body = await shown(page, version=2)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["code"] == "material_changed" and len(page.clis.runs("claude")) == 1
    again, _ = await shown(page, version=4, text="What else?")
    assert "Answer earlier" in again["sent"] and "Mechanic" in again["sent"]


async def test_an_edit_during_the_answer_still_requires_a_fresh_comparison(app, page, monkeypatch):
    """Both kinds of proposal must be compared against the latest records before saving."""
    from chai.career import profile_decisions, profile_organization

    ws = page.ws
    job = career_entry(ws.career, "Mechanic")
    fact = highlight(ws.career, job, "Fixed pumps")
    turn(app, "earlier")
    delivered = chats.delivered

    def edit(*args):
        """Change both targets after the original prompt has gone."""
        delivered(*args)
        ws.career.update_entry(job, EntryUpdate(expected_version=2, title="Technician"))
        ws.career.update_highlight(fact, HighlightUpdate(expected_version=2, text="Fixed engines"))

    monkeypatch.setattr(chats, "delivered", edit)
    entry = CHANGE | {
        "quotes": [],
        "from": ["E1"],
        "into": [ITEM | {"kind": "entry", "text": "Engineer"}],
    }
    organization = {
        "entries": [],
        "skills": [],
        "hide": [],
        "quotes": [],
        "facts": [{"source": "F1", "to": "E1", "text": "Repaired pumps"}],
    }
    page.clis("claude", claude(REPLY | {"changes": [entry], "organization": organization}))
    _, body = await shown(page, version=2)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", reply["code"]
    talk = ws, page.request, reply["id"]
    with acting_as(OWNER):
        plan = profile_decisions.compare(*talk, 0)
        other = profile_organization.decide(*talk)
        assert plan["before"]["entries"][job]["title"] == "Technician"
        assert other["before"][job]["facts"][fact]["text"] == "Fixed engines"
        ws.career.update_entry(job, EntryUpdate(expected_version=3, title="Supervisor"))
        with pytest.raises(DomainError, match="changed"):
            profile_decisions.save(*talk, 0, plan["digest"])
        with pytest.raises(DomainError, match="changed"):
            profile_organization.decide(*talk, other["digest"])
        assert ws.career.get_entry(job)["title"] == "Supervisor"
        assert ws.career.get_highlight(fact)["text"] == "Fixed engines"


@pytest.mark.parametrize("end", ["stop", "pause", "timeout"])
async def test_a_waiting_run_stops_without_a_retry_or_a_late_change(app, page, end, monkeypatch):
    """Stop, pause and timeout each end the child without an answer."""
    page.clis("claude", {"hang": True})
    turn(app, "earlier")
    _, body = await shown(page, version=2)
    body.allow = True
    if end == "timeout":
        monkeypatch.setattr(answer, "TIMEOUT", 3)
    results = await asyncio.gather(send(page, body), send(page, body), return_exceptions=True)
    (failed,) = [r for r in results if isinstance(r, DomainError)]
    assert failed.status == 409
    (started,) = [r for r in results if isinstance(r, dict)]
    await asyncio.to_thread(until, lambda: bool(page.clis.runs("claude")))
    if end == "stop":
        with acting_as(OWNER):
            profile_chat.stop(page.ws, started["message_id"], 3, page.request)
    elif end == "pause":
        page.ws.discovery.set_automation(True)
    reply = await finished(page)
    assert reply["state"] == ("stopped" if end == "stop" else "failed")
    if end != "stop":
        assert reply["code"] == ("automation_paused" if end == "pause" else "timeout")
    assert len(page.clis.runs("claude")) == 1 and not reply["text"]
    again, _ = await shown(page, version=4, text="What else?")
    assert "Answer earlier" in again["sent"]


async def test_changed_material_and_account_cannot_use_an_old_preview(page):
    """The grant covers an account, but a send still covers just one copy."""
    page.clis("claude", claude(REPLY), login=LOGIN)
    _, body = await shown(page)
    career_entry(page.ws.career, "Mechanic")
    body.allow = True
    with pytest.raises(DomainError, match="changed"):
        await send(page, body)
    _, body = await shown(page)
    body.allow = True
    login = {"stdout": [LOGIN["stdout"][0].replace(ACCOUNT, "other@example.org")]}
    page.clis("claude", claude(REPLY), login=login)
    await send(page, body)
    assert (await finished(page))["code"] == "account_changed"
    assert not page.clis.runs("claude")
    assert not (await shown(page, version=2))[0]["allowed"]


@pytest.mark.parametrize(
    "bad",
    [
        {"quotes": [{"message": 2, "text": "SQL"}]},
        {"quotes": [{"message": 1, "text": "Python"}]},
        {"from": ["S1", "S1"]},
        {"from": ["E1"]},
        {"from": ["S9"]},
        {"into": []},
        *(
            {"into": [ITEM | {"kind": "entry", "start": date}]}
            for date in ("2024-02-01", "2024-13")
        ),
        {"into": [ITEM | {"place": "Bonn"}]},
        {"into": [ITEM | {"kind": "wish", "heading": "Tools"}]},
        {"into": [ITEM | {"heading": "  "}]},
        {"into": [ITEM | {"heading": "lea@example.org"}]},
        {"into": [ITEM | {"text": "lea@example.org"}]},
    ],
)
def test_unusable_changes_are_refused(bad):
    """Check structure and references without guessing what the person meant."""
    material = SimpleNamespace(
        messages={1: "SQL"},
        targets={"E1": SimpleNamespace(kind="entry"), "S1": SimpleNamespace(kind="skill")},
    )
    with pytest.raises(ValueError):
        checked(REPLY | {"changes": [CHANGE | bad]}, material, [])


def test_new_facts_and_skills_take_their_place_from_where():
    """The short label resolves to the original revision, even on an explicit removal."""
    from chai.career.profile_chat import Target

    entry = Target("entry", "old", 2)
    fact = Target("fact", "line", 4, parent_id="old", parent_version=2)
    material = SimpleNamespace(
        messages={1: "SQL"}, targets={"F1": fact, "E1": entry}, fact_parents=["E1"]
    )
    change = CHANGE | {"into": [ITEM | {"kind": "fact"}], "where": "E1"}
    (first,) = checked(REPLY | {"changes": [change]}, material, [])
    assert first["targets"] == {"E1": entry._asdict()}
    (second,) = checked(
        REPLY | {"changes": [change | {"from": ["F1"], "where": "E9"}]}, material, []
    )
    assert second["targets"] == {"F1": fact._asdict()} and second["where"] is None
    (removed,) = checked(REPLY | {"changes": [CHANGE | {"from": ["E1"], "into": []}]}, material, [])
    assert removed["targets"] == first["targets"]
    (skill,) = checked(REPLY | {"changes": [CHANGE | {"where": "E1"}]}, material, [])
    assert skill["targets"] == first["targets"]
    for bad in (CHANGE | {"where": "F1"}, change | {"where": "F1"}):
        with pytest.raises(ValueError):
            checked(REPLY | {"changes": [bad]}, material, [])


def test_permission_tracks_the_account_workspace_and_maker(page, monkeypatch):
    """Reuse a grant for another model from the same maker only."""
    from chai import ai_runs

    body = SimpleNamespace(provider="antigravity", text="I use SQL.", expected_version=0)
    account = {"email": ACCOUNT, "workspace_digest": "one"}
    with acting_as(OWNER), page.ws.db.transaction() as conn:

        def grant_for(model, identity=account):
            """Read the standing permission and its separate exact turn digest."""
            monkeypatch.setattr(ai_runs, "choice", lambda *_: (model, None))
            return profile_chat._material(conn, body, identity)

        shown_first, _, grant = grant_for("gemini-alpha")
        shown_second, _, same = grant_for("gemini-beta")
        assert same == grant and shown_first["digest"] != shown_second["digest"]
        assert grant_for("claude-alpha")[2] != grant
        assert grant_for("gemini-alpha", account | {"workspace_digest": "two"})[2] != grant
        assert grant_for("gemini-alpha", account | {"email": "other@example.org"})[2] != grant
        _, _, unknown = grant_for("unknown")
        chats.save_settings(conn, None, {"chat": unknown})
        body.expected_version = 1
        assert not profile_chat._prepare(page.ws, conn, page.request, body, account)[0]["allowed"]


def test_a_new_recipient_needs_permission_for_the_talk_after_an_edit(app, page):
    """The preview includes the talk, but a different account or program needs its own yes."""
    ws = page.ws
    job = career_entry(ws.career, "Mechanic")
    turn(app, "previous")
    body = SimpleNamespace(provider="claude", text="What next?", expected_version=2)
    with acting_as(OWNER), ws.db.transaction() as conn:
        _, _, grant = profile_chat._material(conn, body, ACCOUNT)
        chats.save_settings(conn, None, {"chat": grant})
    ws.career.update_entry(job, EntryUpdate(expected_version=2, narrative="Repair work"))
    body.expected_version = 3
    with acting_as(OWNER), ws.db.connect() as conn:
        for provider, account in (("claude", "other@example.org"), ("codex", ACCOUNT)):
            body.provider = provider
            seen, _, _ = profile_chat._prepare(ws, conn, page.request, body, account)
            assert not seen["code"] and not seen["allowed"]
            assert "Answer previous" in seen["sent"] and "Repair work" in seen["sent"]


async def test_a_completed_reply_can_save_only_its_chosen_change(page):
    """The guarded child, local revision map and owner's comparison work together."""
    from chai.career.profile_decisions import compare, save

    page.clis(
        "claude",
        claude(
            REPLY
            | {
                "changes": [
                    CHANGE,
                    CHANGE | {"into": [ITEM | {"kind": "wish", "text": "Work with SQL"}]},
                ]
            }
        ),
    )
    _, body = await shown(page)
    body.allow = True
    posted = await send(page, body)
    reply = await finished(page)
    assert reply["id"] == posted["message_id"]
    assert not page.ws.db.one("SELECT 1 FROM knowledge")
    with acting_as(OWNER):
        talk = (page.ws, page.request, reply["id"])
        skill = compare(*talk, 0)
        save(*talk, 0, skill["digest"])
        row = page.ws.db.one("SELECT skills,verified FROM knowledge")
        assert json.loads(row["skills"]) == ["SQL"] and row["verified"]
        wish = compare(*talk, 1)
        assert not wish["before"]["sections"]["looking_for"]["items"]
        save(*talk, 1, wish["digest"])
    again, _ = await shown(page, version=4, text="What else?")
    assert again["allowed"] and "Work with SQL" in again["sent"] and "S1:" in again["sent"]


async def test_typed_pages_are_read_once_and_only_a_request_searches(page, monkeypatch):
    """Neither profile facts nor the page go to the search, and the answer cannot search again."""
    from chai.desk import chat_web

    career_entry(page.ws.career, "Private trade")
    pages, searches = [], []

    def fetch(url, **kwargs):
        """Stand in for the gated fetch without contacting a site."""
        pages.append(url)
        if url.endswith("/missing"):
            raise DomainError(422, "missing", "Missing")
        return b"<p>Built a mill.</p><script>hidden</script><a href='https://example.net/another'>More</a>"

    async def search(ws, request, run, shown, check, private, *, form):
        """Capture the exact separate question."""
        searches.append(shown["search_text"])
        return "found", [{"url": "https://example.net/trade", "text": "Public detail."}]

    monkeypatch.setattr(page.ws.discovery, "fetch_bytes", fetch)
    monkeypatch.setattr(chat_web, "search", search)
    ask = {"reply": "<search/>", "changes": [], "organization": None, "question": None}
    organization = {
        "entries": [],
        "facts": [{"to": "E1", "text": "Built a mill."}],
        "skills": [],
        "quotes": [{"message": 1, "text": "SQL"}],
        "hide": [],
    }
    page.clis(
        "claude", claude(REPLY | {"organization": organization}), **{"<search/>": claude(ask)}
    )
    seen, body = await shown(page, text="SQL https://example.org/work https://example.org/missing")
    assert (
        not pages
        and not searches
        and "what chai found on the web for this talk" not in seen["sent"]
    )
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    assert pages == ["https://example.org/work", "https://example.org/missing"]
    (question,) = searches
    assert "SQL" in question and "Private trade" not in question and "Built a mill" not in question
    first, second = [r["prompt"] for r in page.clis.runs("claude")]
    assert "Built a mill." in first and "https://example.org/missing\ncould not be read" in first
    assert "Public detail." in second and "<search/>" not in second
    assert "Pages to check" in reply["text"] and "https://example.net/trade" in reply["text"]
    assert "https://example.org/missing" not in reply["text"]
    from chai.career.profile_organization import decide

    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
    (fact,) = plan["rows"][0]["after"]["facts"].values()
    assert fact["web"] and not fact["proof"]
    assert not plan["cv"]
    assert plan["pages"] == ["https://example.org/work", "https://example.net/trade"]


async def test_reply_links_and_independent_changes_survive_bad_words(page):
    """An empty organization and a refused change leave the other proposal intact."""
    bad = CHANGE | {"into": [ITEM | {"text": "https://example.org/private"}]}
    page.clis(
        "claude",
        claude(
            REPLY
            | {
                "reply": "See https://example.org/work",
                "changes": [bad, CHANGE],
                "organization": {
                    "entries": [],
                    "hide": [],
                    "skills": [],
                    "facts": [],
                    "quotes": [],
                },
            }
        ),
    )
    _, body = await shown(page)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert "https://example.org/work" in reply["text"] and "left out" in reply["text"]
    assert [part["kind"] for part in json.loads(reply["parts"])] == ["sources", "change", "omitted"]


def test_only_whole_typed_web_links_can_be_opened(monkeypatch):
    """Do not reinterpret a file path or a login as a public web address."""
    from chai.career.outgoing import chat_line
    from chai.desk import profile_web

    visited = []

    def fetch(url, **kwargs):
        """Record addresses without using the network."""
        visited.append(url)
        return b"<p>Read.</p>"

    discovery = SimpleNamespace(
        provider_for_url=lambda url: "manual", http_budget=lambda *a, **k: None, fetch_bytes=fetch
    )
    monkeypatch.setattr(profile_web.answer, "_allowed", lambda *args: None)
    urls = [
        "https://example.org/a_(b)",
        "https://example.org/~me?a=1,2",
        "https://example.org/u/@handle",
        "https://example.org/me/",
    ]
    text = (
        "file:///www.example.net/cv ftp://www.example.org/x https://user:pass@example.org/ "
        + " ".join(urls)
        + "\nI use SQL. lea@example.org Birkenweg 71 +49 151 23456789"
    )
    sent = chat_line(text, [], links=True)
    assert sent == " ".join(urls) + " I use SQL."
    profile_web.pages(SimpleNamespace(discovery=discovery), None, None, sent, [])
    assert visited == urls


async def test_old_cv_uses_only_approved_lines_and_checks_each_quote(page):
    """The owner compares against checked entries without adding the CV to later questions."""
    from chai.career.profile_organization import decide
    from chai.web.interfaces.profile_chat import ComparisonCV

    career_entry(page.ws.career, "Mechanic")
    career_entry(page.ws.career, "Secret", visibility="hidden")
    cv = ComparisonCV(
        text="Example Person\nSQL\nLocal", name="Example Person", sent="[name]\nSQL\n[removed]"
    )
    body = SimpleNamespace(provider="claude", text="Compare", expected_version=0, cv=cv)
    good = CHANGE | {"quotes": [{"message": 2, "text": "SQL"}]}
    organization = {
        "entries": [],
        "facts": [{"to": "E1", "text": "Used SQL.", "proof": good["quotes"][0]}],
        "skills": [],
        "hide": [],
        "quotes": good["quotes"],
    }
    page.clis("claude", claude(REPLY | {"changes": [CHANGE, good], "organization": organization}))
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    assert "Mechanic" in seen["sent"] and "2: SQL" in seen["sent"]
    assert all(word not in seen["sent"] for word in ("Secret", "Example Person", "Local"))
    body.account, body.digest, body.allow = seen["account"], seen["digest"], False
    with pytest.raises(DomainError, match="allow"):
        await send(page, body)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    parts = json.loads(reply["parts"])
    assert [part["kind"] for part in parts] == ["comparison", "change", "organization", "omitted"]
    assert parts[1]["quotes"] == good["quotes"]
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
    assert plan["cv"] and not plan["pages"]
    after, _ = await shown(page, version=2, text="More?")
    assert not after["allowed"] and "SQL" not in after["sent"]


async def test_group_skills_compares_once_and_keeps_job_evidence(page):
    """Only the requested skill grouping may be saved by this turn."""
    from chai.career.profile_organization import decide

    job = career_entry(page.ws.career, "Mechanic", skills=["Lathe"])
    body = SimpleNamespace(
        provider="claude", text="Group my skills.", expected_version=0, group_skills=True
    )
    grouping = {
        "entries": [{"ref": "new:tools", "kind": "skill", "title": "Tools"}],
        "skills": [{"source": "S1", "to": "new:tools"}],
        "hide": [],
        "facts": [],
        "quotes": [],
    }
    page.clis("claude", claude(REPLY | {"changes": [], "organization": grouping}))
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    assert "Group my skills." in seen["sent"] and "Lathe" in seen["sent"]
    assert "<search/>" not in seen["sent"] and not seen["allowed"]
    body.account, body.digest, body.allow = seen["account"], seen["digest"], True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete", dict(reply)
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
        assert [row["after"]["title"] for row in plan["rows"]] == ["Tools"]
        decide(page.ws, page.request, reply["id"], plan["digest"])
        assert page.ws.career.get_entry(job)["skills"] == ["Lathe"]


def test_grouping_cannot_change_a_job_or_use_an_unchecked_skill(page):
    """The job helps the model understand a skill but is never a grouping destination."""
    from chai.career.profile_chat import comparison

    career_entry(page.ws.career, "Draft", verified=False, skills=["Paper"])
    with (
        acting_as(OWNER),
        page.ws.db.connect() as conn,
        pytest.raises(DomainError, match="Check a skill"),
    ):
        comparison(conn, "{profile}", "example")
    career_entry(page.ws.career, "Designer", skills=["Drawing"])
    with acting_as(OWNER), page.ws.db.connect() as conn:
        material = comparison(conn, "{profile}", "example")
    assert "Drawing" in material.sent and "Paper" not in material.sent
    assert list(material.targets) == ["S1"]
    proposal = {"entries": [], "facts": [], "skills": [], "hide": ["E1"], "quotes": []}
    with pytest.raises(ValueError):
        checked(REPLY | {"changes": [], "organization": proposal}, material, [])


@pytest.mark.parametrize("web,cv,kept", [(False, True, 1), (False, False, 1), (True, False, 2)])
def test_each_fact_needs_its_own_words(web, cv, kept):
    """An unrelated quote cannot admit another fact, even next to a valid one."""
    from chai.career.profile_chat import Target

    material = SimpleNamespace(
        messages={1: "SQL"},
        targets={"E1": Target("entry", "job", 1)},
        sources={"kind": "comparison" if cv else "chat", "web": web},
    )
    proof = {"message": 1, "text": "SQL"}
    fact = {"text": "Used SQL.", "to": "E1"}
    proposal = {
        "entries": [],
        "skills": [],
        "hide": [],
        "quotes": [proof],
        "facts": [fact | {"proof": proof}, fact, fact | {"proof": {"message": 2, "text": "SQL"}}],
    }
    parts = checked(REPLY | {"changes": [], "organization": proposal}, material, [])
    assert len(parts[0]["proposal"]["facts"]) == kept
    assert parts[-1]["kind"] == "omitted"


@pytest.mark.parametrize("rest", ["skill", "fact", "description"])
async def test_grouping_keeps_the_rest_of_a_group(page, rest):
    """The owner can still move a skill if the proposed hide would conceal evidence."""
    from chai.career.profile_organization import decide

    job = career_entry(
        page.ws.career,
        "Workshop",
        kind="skill",
        skills=["Lathe", "Mill"] if rest == "skill" else ["Lathe"],
        narrative="The workshop." if rest == "description" else "",
    )
    if rest == "fact":
        highlight(page.ws.career, job, "Used tools.")
    body = SimpleNamespace(
        provider="claude", text="Group my skills.", expected_version=0, group_skills=True
    )
    grouping = {
        "entries": [{"ref": "new:tools", "kind": "skill", "title": "Tools"}],
        "skills": [{"source": "S1", "to": "new:tools"}],
        "hide": ["E1"],
        "facts": [],
        "quotes": [],
    }
    page.clis("claude", claude(REPLY | {"changes": [], "organization": grouping}))
    with acting_as(OWNER):
        seen = await profile_chat.preview(page.ws, body, page.request)
    body.account, body.digest, body.allow = seen["account"], seen["digest"], True
    await send(page, body)
    reply = await finished(page)
    with acting_as(OWNER):
        plan = decide(page.ws, page.request, reply["id"])
        assert any(row["after"]["title"] == "Tools" for row in plan["rows"])
        decide(page.ws, page.request, reply["id"], plan["digest"])
        entry = page.ws.career.get_entry(job)
        assert entry["visibility"] == "visible"
        if rest == "skill":
            assert entry["skills"] == ["Mill"]


async def test_no_proposal_for_an_existing_skill(page):
    """An identical spelling apart from case needs no comparison."""
    career_entry(page.ws.career, "Mechanic", skills=["SQL"])
    proposal = {
        "entries": [],
        "skills": [{"to": "E1", "text": "sql"}],
        "facts": [],
        "quotes": [],
        "hide": [],
    }
    page.clis("claude", claude(REPLY | {"changes": [], "organization": proposal}))
    _, body = await shown(page)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    assert reply["state"] == "complete"
    assert len(json.loads(reply["parts"])) == 1


async def test_identical_replacements_leave_the_original_alone(page):
    """Keep the useful neighbour without offering another copy of a checked fact."""
    job = career_entry(page.ws.career, "Designer", skills=["SQL"])
    highlight(page.ws.career, job, "Trained three people.")
    career_entry(page.ws.career, "Planner")
    changes = [
        CHANGE | {"from": [label], "into": [ITEM | {"kind": kind, "text": text}]}
        for label, kind, text in [
            ("F1", "fact", "Trained three people."),
            ("S1", "skill", "SQL"),
            ("E1", "entry", "Designer"),
        ]
    ]
    revised = CHANGE | {
        "from": ["E2"],
        "into": [ITEM | {"kind": "entry", "text": "Planner", "place": "Bonn"}],
    }
    page.clis("claude", claude(REPLY | {"changes": [*changes, revised]}))
    _, body = await shown(page)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    parts = json.loads(reply["parts"])
    assert [part["kind"] for part in parts] == ["sources", "change"]
    assert parts[1]["from"] == ["E2"]


@pytest.mark.parametrize("kind", ["experience", "project", "education", "skill", "language"])
async def test_new_skills_on_a_named_entry_keep_their_quotes_and_choices(page, kind):
    """The short form with where has the same comparison, save and Undo as organization."""
    from chai.career.profile_organization import decide, undo

    entry = career_entry(page.ws.career, "Workshop", kind=kind, skills=["Lathe"])
    where = "L1" if kind == "language" else "E1"
    change = CHANGE | {"where": where, "into": [ITEM, ITEM | {"text": "Go"}]}
    page.clis("claude", claude(REPLY | {"changes": [change]}))
    _, body = await shown(page)
    body.allow = True
    await send(page, body)
    reply = await finished(page)
    parts = json.loads(reply["parts"])
    assert parts[1]["kind"] == "organization"
    assert parts[1]["proposal"]["quotes"] == CHANGE["quotes"]
    with acting_as(OWNER):
        talk = page.ws, page.request, reply["id"]
        plan = decide(*talk)
        assert [r["key"] for r in plan["rows"]] == ["skill:0", "skill:1"]
        decide(*talk, plan["digest"], ["skill:1"])
        assert page.ws.career.get_entry(entry)["skills"] == ["Lathe", "SQL"]
        undo(*talk)
        assert page.ws.career.get_entry(entry)["skills"] == ["Lathe"]
