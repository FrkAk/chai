"""The owner chooses a CLI, its model and its effort independently of any CV run."""

import pytest

PATH = "/api/v1/preparation"
NONE = {"claude": None, "codex": None, "antigravity": None}
DEFAULTS = {
    "models": {"claude": "opus", "codex": "gpt-6.2-sol", "antigravity": "gemini-helium-medium"},
    "effort": "medium",
}


def test_the_owner_chooses_the_cli_with_its_version(app, client):
    """None until chosen; a choice is versioned, recorded once and checked against stale ones."""
    initial = client.get(PATH).json()
    assert initial == {
        "harness": None,
        "version": 0,
        "defaults": DEFAULTS,
        "models": NONE,
        "efforts": NONE,
    }
    chosen = client.patch(PATH, json={"expected_version": 0, "harness": "codex"})
    assert chosen.json() == {**initial, "harness": "codex", "version": 1}
    # The same choice again is no new version; a stale version is refused.
    again = client.patch(PATH, json={"harness": "codex"})
    assert again.json() == {**initial, "harness": "codex", "version": 1}
    stale = client.patch(PATH, json={"expected_version": 0, "harness": "claude"})
    assert stale.status_code == 409
    assert stale.json()["error"]["details"] == {"current_version": 1, "id": "preparation"}
    none = client.patch(PATH, json={"expected_version": 1, "harness": None})
    assert none.json() == {**initial, "version": 2}
    assert client.get(PATH).json() == {**initial, "version": 2}
    for wrong in ({"harness": "gemini"}, {}, {"harness": "claude", "api_key": "synthetic"}):
        refused = client.patch(PATH, json=wrong)
        assert refused.json()["error"]["code"] == "validation", wrong
        assert len(refused.json()["error"]["details"]) == 1
    recorded = app.state.events.list_events({"kind": "preparation_updated"})["items"]
    assert [(event["payload"], event["actor"]) for event in recorded] == [
        ({"fields": ["harness"], "harness": None, "provider": None, "version": 2}, "owner"),
        ({"fields": ["harness"], "harness": "codex", "provider": None, "version": 1}, "owner"),
    ]


def test_the_owner_chooses_a_model_and_an_effort_for_one_program(app, client):
    """The CLI and the other program stay as they are, and an empty text goes back."""
    client.patch(PATH, json={"harness": "claude"})
    body = {"provider": "codex", "model": "example-1.2", "effort": "high"}
    chosen = client.patch(PATH, json=body | {"expected_version": 1}).json()
    assert chosen == {
        "harness": "claude",
        "version": 2,
        "defaults": DEFAULTS,
        "models": NONE | {"codex": "example-1.2"},
        "efforts": NONE | {"codex": "high"},
    }
    assert client.patch(PATH, json=body).json() == client.get(PATH).json() == chosen
    client.patch(PATH, json={"provider": "claude", "effort": "low"})
    back = client.patch(PATH, json={"provider": "codex", "model": "", "effort": ""}).json()
    assert (back["models"], back["efforts"]) == (NONE, NONE | {"claude": "low"})
    assert client.patch(PATH, json={"harness": None}).json()["efforts"]["claude"] == "low"
    recorded = app.state.events.list_events({"kind": "preparation_updated"})["items"]
    assert [(event["payload"]["fields"], event["payload"]["provider"]) for event in recorded] == [
        (["harness"], None),
        (["effort", "model"], "codex"),
        (["effort"], "claude"),
        (["effort", "model"], "codex"),
        (["harness"], None),
    ]


@pytest.mark.parametrize(
    "wrong",
    [
        {"model": "opus"},
        {"effort": "low"},
        {"provider": "antigravity", "effort": "high"},
        {"provider": "claude"},
        {"provider": "claude", "model": None},
        {"provider": "claude", "effort": None},
        {"provider": "claude", "effort": "xhigh"},
        {"provider": "claude", "model": "--flag"},
    ],
)
def test_an_unclear_choice_is_refused(client, wrong):
    """A choice names its program, and null is not the way back to the default."""
    assert client.patch(PATH, json=wrong).status_code == 422
    assert client.get(PATH).json()["version"] == 0
