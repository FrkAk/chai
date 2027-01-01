"""One Profile conversation with local stand-ins for all three harnesses."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from assistant import test_answer
from assistant.test_cv_run import ACCOUNT, LOGIN
from assistant.test_helper import until
from chai.actors import OWNER, acting_as
from chai.assistant import answer
from chai.career.profile_changes import checked
from chai.desk import profile_chat
from chai.errors import DomainError
from chai.store import chats
from cli.test_match import antigravity, claude, clis, counted  # noqa: F401
from preparation_fixtures import career_entry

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


@pytest.mark.parametrize("end", ["stop", "pause", "timeout"])
async def test_a_waiting_run_stops_without_a_retry_or_a_late_change(page, end, monkeypatch):
    """Stop, pause and timeout each end the child without an answer."""
    page.clis("claude", {"hang": True})
    _, body = await shown(page)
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
            profile_chat.stop(page.ws, started["message_id"], 1, page.request)
    elif end == "pause":
        page.ws.discovery.set_automation(True)
    reply = await finished(page)
    assert reply["state"] == ("stopped" if end == "stop" else "failed")
    if end != "stop":
        assert reply["code"] == ("automation_paused" if end == "pause" else "timeout")
    assert len(page.clis.runs("claude")) == 1 and not reply["text"]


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


def test_only_new_facts_take_their_place_from_where():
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
    for bad in (CHANGE | {"where": "E1"}, change | {"where": "F1"}):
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
    page.clis("claude", claude(REPLY), **{"<search/>": claude(ask)})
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
