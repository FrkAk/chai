"""The fixed cost of the agent interface: tools/list, descriptions, instructions, the start read.

tools/list is what every agent session pays before its first call. For each token
scope MCP serves (a matching token works over REST only) it fails above 45 tools or
40,100 characters and warns above 36,000; each tool description is at most 250
characters; the server instructions at most 1,500; workspace_context on a realistic
synthetic workspace at most 16,000.
"""

import json
import re
import warnings

import pytest

from chai.cli.match import SCHEMA
from chai.web.mcp_server import INSTRUCTIONS
from context_fixtures import realistic
from web.test_outside_text import text_of

TOOLS_LIMIT = 45
TOOLS_LIST_LIMIT = 40_100
TOOLS_LIST_TARGET = 36_000
DESCRIPTION_LIMIT = 250
INSTRUCTIONS_LIMIT = 1_500
CONTEXT_LIMIT = 16_000
# Bytes of one answer that Codex passes on whole: 10,000 tokens, counted as 4 bytes each.
RESULT_LIMIT = 40_000


def tools_list(mcp):
    response = mcp.client.post(
        "/mcp/",
        headers={"Accept": "application/json, text/event-stream", **mcp.token["headers"]},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert response.status_code == 200
    return response


@pytest.mark.parametrize("scope", ["interactive", "discovery"])
def test_the_tools_list_of_each_scope_stays_within_its_budget(app, mcp, token, scope):
    mcp.token = token(scope=scope)
    response = tools_list(mcp)
    size = len(response.text)
    assert len(response.json()["result"]["tools"]) <= TOOLS_LIMIT
    assert size <= TOOLS_LIST_LIMIT, f"tools/list is {size} characters"
    if size > TOOLS_LIST_TARGET:
        warnings.warn(f"tools/list is {size} characters (target {TOOLS_LIST_TARGET})", stacklevel=1)


def test_jobs_judge_asks_for_the_same_fields_as_the_prompt(mcp):
    """The model sees the same answer order as for automatic checks."""
    tools = tools_list(mcp).json()["result"]["tools"]
    judge = next(tool for tool in tools if tool["name"] == "jobs_judge")
    item = judge["inputSchema"]["properties"]["items"]["items"]
    assert "600 characters" in item["properties"]["reason"]["description"]

    def compare(actual, expected):
        """Compare every object, including those inside lists."""
        if isinstance(expected.get("type"), list):
            assert [option["type"] for option in actual["anyOf"]] == expected["type"]
            if "enum" in expected:
                assert [*actual["anyOf"][0]["enum"], None] == expected["enum"]
        if "items" in expected:
            compare(actual["items"], expected["items"])
        if "properties" in expected:
            assert list(actual["properties"]) == list(expected["properties"])
            assert actual["required"] == expected["required"]
            for name, field in expected["properties"].items():
                compare(actual["properties"][name], field)

    form = json.loads(SCHEMA.read_text())
    form["properties"] = {"job_id": {}, "content_version": {}, **form["properties"]}
    form["required"] = ["job_id", "content_version", *form["required"]]
    # Automatic checks fill the whole form. Older skills may omit later fields.
    ad = form["properties"]["ad"]
    ad["required"].remove("hours")
    ad["required"].remove("written_in")
    expected = ad["properties"]
    actual = item["properties"]["ad"]["properties"]
    for field in ("tag", "choice"):
        expected["languages"]["items"]["required"].remove(field)
        assert (
            actual["languages"]["items"]["properties"][field]
            == expected["languages"]["items"]["properties"][field]
        )
    del expected["written_in"]["items"]["additionalProperties"]
    assert actual["written_in"] == expected["written_in"]
    assert (
        actual["hours"]["properties"]["value"]["enum"]
        == expected["hours"]["properties"]["value"]["enum"]
    )
    compare(item, form)


def test_descriptions_and_instructions_stay_within_their_budget(app, mcp):
    """Every tool is among the interactive tools."""
    tools = tools_list(mcp).json()["result"]["tools"]
    for tool in tools:
        assert len(tool["description"]) <= DESCRIPTION_LIMIT, tool["name"]
    assert len(INSTRUCTIONS) <= INSTRUCTIONS_LIMIT
    # Every scope gets the same instructions: they name only the entry points, on condition.
    named = {tool["name"] for tool in tools if re.search(rf"\b{tool['name']}\b", INSTRUCTIONS)}
    assert named == {"workspace_context", "skills_get"}
    assert "When your tools include workspace_context and skills_get," in INSTRUCTIONS
    assert "Never submit an application" in INSTRUCTIONS
    # Every default a description states is the schema's.
    stated = 0
    for tool in tools:
        properties = tool["inputSchema"]["properties"]
        for name, value in re.findall(r"\b(\w+) defaults? (?:to )?([\w.:-]+)", tool["description"]):
            if name in properties:
                stated += 1
                assert str(properties[name].get("default")) == value, (tool["name"], name)
        pending = list(properties.items())
        while pending:
            name, schema = pending.pop()
            pending += list(schema.get("properties", {}).items())
            pending += list(schema.get("items", {}).get("properties", {}).items())
            for value in _defaults(schema.get("description", "")):
                stated += 1
                default = schema.get("default", schema.get("items", {}).get("default"))
                assert default is not None and value in json.dumps(default), (tool["name"], name)
    assert stated


def _defaults(text):
    """Defaults a description states: "x defaults to y", "default y", "y (default)"."""
    found = re.findall(r"\bdefaults? (?:to )?([\w.:-]+)", text)
    found += re.findall(r"([\w.:-]+) \(default\)", text)
    return found


def test_workspace_context_of_a_realistic_workspace_fits(app, mcp):
    realistic(app)
    response = mcp.client.post(
        "/mcp/",
        headers={"Accept": "application/json, text/event-stream", **mcp.token["headers"]},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "workspace_context", "arguments": {}},
        },
    )
    text = response.json()["result"]["content"][0]["text"]
    assert len(json.loads(text)["career"]) == 18
    assert len(text) <= CONTEXT_LIMIT, len(text)


def test_a_page_of_each_list_and_four_ads_reach_a_program_whole(app, mcp):
    """A default page of jobs or applications and four ads in full stay below what programs cut."""
    duties = "You build services in Python on Linux and work with a team in Munich. " * 60
    asks = "German at level B2 is required. Three years with Kubernetes are a plus. "
    for number in range(21):
        ad = {"title": f"Engineer {number}", "company": "Example GmbH", "posting": asks + duties}
        job = app.state.workspace.ingest_job(ad | {"location": "Munich, Germany"})
        app.state.workspace.create_application({"job_id": job["id"]})

    page = text_of(mcp, "jobs_list")
    ids = [job["id"] for job in json.loads(page)["items"]]
    assert len(ids) == 20
    ads = text_of(mcp, "jobs_get", {"ids": ids[:4]})
    assert all(len(ad["posting"]) > 4_000 for ad in json.loads(ads)["items"])
    street = text_of(mcp, "applications_list")
    assert len(json.loads(street)["items"]) == 20
    sizes = [len(answer.encode()) for answer in (page, ads, street)]
    assert max(sizes) <= RESULT_LIMIT, sizes
