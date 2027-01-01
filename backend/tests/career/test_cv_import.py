"""One confirmation for selected career entries, their lines and a profile patch."""

import json

import pytest

URL = "/api/v1/career/import"
ENTRY = {
    "title": "Nurse",
    "idempotency_key": "ward",
    "highlights": ["Managed night shifts.", "Trained new staff."],
}


def test_import_appends_in_order_at_the_last_position(app, client):
    """Equal positions use the time of each insertion within the batch."""
    titles = ["Nurse", "Planner", "Surveyor"]
    entries = [{"title": title} for title in titles]
    entries[0]["position"] = 2**63 - 1
    result = client.post(URL, json={"entries": entries}).raise_for_status().json()
    assert all(item["position"] == 2**63 - 1 for item in result["items"])
    assert len({item["created_at"] for item in result["items"]}) == len(titles)
    assert [item["title"] for item in app.state.career.list_entries()["items"]] == titles


def test_selected_lines_and_profile(app, client):
    """Keep accepted lines in order under their own entry, pending a separate review."""
    career = app.state.career
    version = career.get_profile()["version"]
    entries = [ENTRY, {"title": "Electrical engineer", "highlights": ["Designed circuits."]}]
    body = {
        "entries": entries,
        "profile": {"name": "İpek Işık"},
        "expected_profile_version": version,
    }
    result = client.post(URL, json=body)
    assert result.status_code == 201, result.text
    imported = result.json()
    assert imported["profile"]["version"] == version + 1
    assert imported["profile"]["name"] == "İpek Işık"
    for item, entry in zip(imported["items"], entries, strict=True):
        assert not item["verified"]
        lines = career.list_highlights(item["id"], summary=False)["items"]
        assert [line["text"] for line in lines] == entry["highlights"]
        assert all(not line["approved"] and not line["always_include"] for line in lines)
    changes = career.db.all("SELECT kind,actor,batch_id FROM events WHERE actor='owner'")
    assert len({change["batch_id"] for change in changes}) == 1
    assert sorted(change["kind"] for change in changes) == [
        "career_created",
        "career_created",
        "highlight_created",
        "highlight_created",
        "highlight_created",
        "profile_updated",
    ]
    assert client.post(URL, json=body).status_code == 409
    assert career.list_entries()["total"] == 2
    review = {
        "id": lines[0]["id"],
        "type": "highlight",
        "verified": True,
        "expected_version": 1,
    }
    client.patch("/api/v1/career/review", json={"items": [review]}).raise_for_status()
    assert career.get_highlight(review["id"])["approved"]


@pytest.mark.parametrize(
    "line",
    ["", "  ", "x" * 5001, {"text": "Claim", "approved": True}],
    ids=["empty", "blank", "long", "approval"],
)
def test_bad_line_names_the_entry_and_line(app, client, line):
    """A bad second line stops the entire request, including the profile."""
    career = app.state.career
    before = career.get_profile()
    body = {
        "entries": [ENTRY, {"title": "Electrician", "highlights": ["Wired panels.", line]}],
        "profile": {"location": "München"},
        "expected_profile_version": before["version"],
    }
    response = client.post(URL, json=body)
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == [
        "body",
        "entries",
        1,
        "highlights",
        1,
    ]
    assert career.get_profile() == before
    assert not career.list_entries()["total"] and not career.list_highlights()["total"]


def test_replay_and_rollback(app, client):
    """An entry key covers its lines. A late conflict rolls back earlier writes and events."""
    career = app.state.career
    body = {"entries": [ENTRY]}
    preview = (
        client.post(URL + "/preview", json={"text": json.dumps(body)}).raise_for_status().json()
    )
    assert set(preview) == {"entries", "warnings"}
    assert preview["entries"][0]["highlights"] == ENTRY["highlights"]
    first = client.post(URL, json=body).raise_for_status().json()
    assert client.post(URL, json=body).json() == first
    assert career.list_highlights()["total"] == 2
    before = career.get_profile()
    events = career.db.all("SELECT id FROM events")
    changed = {
        "profile": {"name": "Example"},
        "expected_profile_version": before["version"],
        "entries": [
            {"title": "Engineer", "highlights": ["Drew plans."]},
            ENTRY | {"highlights": ["Changed."]},
        ],
    }
    assert client.post(URL, json=changed).status_code == 409
    assert career.get_profile() == before
    assert career.list_entries()["total"] == 1
    assert career.list_highlights()["total"] == 2
    assert career.db.all("SELECT id FROM events") == events


def test_entry_key_compatibility(client):
    """No selected lines has the original entry fingerprint, including across endpoints."""
    item = {"title": "Engineer", "idempotency_key": "plans"}
    created = client.post("/api/v1/career/entries", json=item).raise_for_status().json()
    for entry in (item, item | {"highlights": []}):
        assert client.post(URL, json={"entries": [entry]}).json()["items"] == [created]


def test_only_the_owner_sees_the_source_and_each_fact_needs_its_own_yes(app, mcp, owner_token):
    """Retry, confirm parent, confirm line, then remove the originals with their facts."""
    from chai.career.background import view
    from chai.desk.inputs import _facts, chat_facts

    client = mcp.client
    client.headers.update(owner_token["headers"])
    private = "Scheduling note XQ81"
    body = {
        "entries": [
            ENTRY
            | {
                "organization": "Example Ward",
                "cv_sources": [{"9": private}, {"11": "Induction"}],
            }
        ]
    }
    first = client.post(URL, json=body).raise_for_status().json()
    assert client.post(URL, json=body).json() == first
    [entry] = first["items"]
    assert entry["needs_check"]
    url = "/api/v1/career/highlights"
    a, b = client.get(url, params={"summary": False}).json()["items"]
    assert a["cv_source"] == {"9": private} and b["cv_source"] == {"11": "Induction"}
    assert a["needs_check"] and b["needs_check"]
    assert private not in str(app.state.career.db.all("SELECT payload FROM events"))
    assert private not in str(app.state.career.db.all("SELECT metadata FROM claims"))
    assert (
        private
        not in client.get(url, params={"summary": False}, headers=mcp.token["headers"])
        .raise_for_status()
        .text
    )
    for name, args in [
        ("career_get", {"ids": [entry["id"]]}),
        ("workspace_context", {"include": ["career_full"]}),
    ]:
        data, error = mcp.call(name, args)
        assert not error and private not in str(data) and "cv_source" not in str(data)

    def verify(kind, row):
        """Check only the named record."""
        item = {
            "type": kind,
            "id": row["id"],
            "verified": True,
            "expected_version": 1,
        }
        client.patch("/api/v1/career/review", json={"items": [item]}).raise_for_status()

    def outgoing():
        """The three consumers of confirmed facts."""
        with app.state.career.db.connect() as conn:
            return [view(conn)["text"], str(_facts(conn, "en", [])[0]), str(chat_facts(conn, []))]

    assert all("Nurse" not in text and "Managed" not in text for text in outgoing())
    verify("entry", entry)
    for text in outgoing():
        assert "Nurse" in text and "Managed" not in text
    verify("highlight", a)
    for text in outgoing():
        assert "Managed night shifts" in text and private not in text and "Trained" not in text
    assert client.get(url, params={"summary": False}).json()["items"][0]["cv_source"] == {
        "9": private
    }
    app.state.career.delete_highlight(a["id"], 2)
    assert app.state.career.db.all("SELECT key FROM settings WHERE key LIKE 'cv_source:%'") == [
        {"key": "cv_source:" + b["id"]}
    ]
    app.state.career.delete_entry(entry["id"], 2)
    assert not app.state.career.db.all("SELECT key FROM settings WHERE key LIKE 'cv_source:%'")


def test_source_limits_and_empty_evidence_do_not_bypass_confirmation(client):
    """False citations yield empty evidence, distinct from an older or offline import."""
    for sources in ([], [{}, {}], [{"0": "not a line"}], [{"1": "a" * 100001}]):
        assert (
            client.post(
                URL,
                json={
                    "entries": [
                        {"title": "Nurse", "highlights": ["Worked nights."], "cv_sources": sources}
                    ]
                },
            ).status_code
            == 422
        )
    body = {
        "entries": [
            {
                "title": "Nurse",
                "organization": "Example Ward",
                "highlights": ["Worked nights."],
                "cv_sources": [{}],
            }
        ]
    }
    entry = client.post(URL, json=body).raise_for_status().json()["items"][0]
    [line] = client.get("/api/v1/career/highlights?summary=false").json()["items"]
    assert line["cv_source"] == {} and entry["needs_check"] and line["needs_check"]


@pytest.mark.parametrize("source", [{"3": "Night shifts", "6": "Ward rota"}, {}])
def test_only_the_owner_can_restore_a_fact_with_its_source(app, mcp, owner_token, source):
    """An Undo with a new ID restores even an empty citation and leaves no orphan on delete."""
    client = mcp.client
    owner = owner_token["headers"]
    entry = ENTRY | {"highlights": ["Scheduled night shifts."], "cv_sources": [source]}
    client.post(URL, json={"entries": [entry]}, headers=owner).raise_for_status()
    url = "/api/v1/career/highlights"
    [line] = client.get(url, params={"summary": False}, headers=owner).json()["items"]
    client.delete(f"{url}/{line['id']}?expected_version=1", headers=owner).raise_for_status()
    body = {key: line[key] for key in ("career_id", "position", "text", "cv_source")}
    body["idempotency_key"] = "undo"
    restored = client.post(url, json=body, headers=owner).raise_for_status().json()
    assert restored["id"] != line["id"] and restored["cv_source"] == source
    assert client.post(url, json=body, headers=owner).json() == restored
    assert client.post(url, json=body, headers=mcp.token["headers"]).status_code == 403
    assert (
        "cv_source"
        not in client.get(url, params={"summary": False}, headers=mcp.token["headers"])
        .raise_for_status()
        .text
    )
    assert (
        client.post(url, json=body | {"cv_source": {"1": "a" * 100001}}, headers=owner).status_code
        == 422
    )
    client.delete(f"{url}/{restored['id']}?expected_version=1", headers=owner).raise_for_status()
    assert not app.state.career.db.all("SELECT key FROM settings WHERE key LIKE 'cv_source:%'")
