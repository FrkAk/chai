"""The numbered facts that go with a CV request."""

import json
from datetime import date

from chai.desk.chat import Talk, facts_of
from chai.desk.choosing import question
from preparation_fixtures import entry, facts, highlights

TODAY = date(2026, 12, 27)
JOB = {"title": "Engineer {facts}", "company": "Example Rail", "text": "Run Kafka.\n\nWrite Go."}


def told(run_facts, wish="", rules=()):
    """The question without the instructions, and the facts in it."""
    private = [("name", "Mara Grünwald")]
    text = question(run_facts, JOB, private, wish, rules, "f" * 32, TODAY)
    return text, text.partition("\n<facts>\n")[2].partition("\n</facts>")[0]


def agree(form, model):
    """Whether the form that the programs get is what chai takes in, in any order."""

    def plain(node):
        """The node with references resolved, without words and without an order of fields."""
        if isinstance(node, list):
            return [plain(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return plain(schema["$defs"][node["$ref"].removeprefix("#/$defs/")])
        return {
            key: sorted(value) if key == "required" else plain(value)
            for key, value in node.items()
            if key not in {"title", "description", "$defs"} or isinstance(value, dict)
        }

    def shape(given):
        """The properties and all below them."""
        return plain({key: given[key] for key in ("type", "properties", "required")})

    schema = model.model_json_schema()
    return shape(json.loads(form.read_text("utf-8"))) == shape(schema)


def test_volunteering_is_named_in_both_the_cv_request_and_the_chat():
    """Both prompts keep the kind of work the person chose."""
    volunteer = entry("en", "e1", employment="volunteer")
    profile = facts("en", entries=[volunteer], highlights=highlights("en", "e1"))
    assert "volunteering, 2021-03 until now" in told(profile)[1]
    assert "volunteering, 2021-03 until now" in facts_of(Talk(JOB, profile, [], [], [], TODAY))


def test_each_job_stands_with_its_own_lines_tools_and_story():
    """A number says where a fact belongs, and code does the counting."""
    entries = [entry("en", key) for key in ("e2", "e1", "e3", "e5", "e4", "e6")]
    entries[0] |= {"employment": "work", "in_short": "Moved the billing."}
    entries[1] |= {"employment": "student_job", "skills": ["go", "Kafka"]}
    text, lines = told(facts("en", entries=entries), "Mara likes trains")
    assert lines.startswith("Regular work so far: 2 years and 2 months.\n\n1 ")
    assert (
        "1 Backend Engineer, Zahlwerk Süd AG\n"
        "job, regular work, 2019-01 until 2021-02\n"
        "1.1 Implemented SEPA direct debit workflows in Python with FastAPI\n"
        "1.2 Cut the billing run from 6 hours to 45 minutes\n"
        "1.0 in their own words, as good a source as the lines: Moved the billing.\n\n"
        "2 Senior Backend Engineer, Rheinfracht Logistik GmbH\n"
        "job, student job, 2021-03 until now\n"
    ) in lines
    assert "2.1 always: Built a shipment tracking API" in lines and "tools: go, Kafka\n" in lines
    assert "education, course or certificate, 2022-05" in lines
    assert "S2 Go: 2\n" in lines and "S1 Python: none, only named\n" in lines
    assert lines.endswith("\n\nSpoken languages\nL1 German (native)")
    # Words in braces of an ad bring nothing in, and the ad has its own two marks.
    assert "Title: Engineer {facts}\nCompany: Example Rail\n\nRun Kafka.\n\nWrite Go.\n" in text
    assert text.count("f" * 32) == 2
    assert "What they want for this CV: likes trains\n" in text and "Mara" not in text


def test_the_question_has_the_words_a_connected_agent_writes_by():
    """The skill's text on writing stands in it whole, and names the language of the CV."""
    from chai.assistant.skills import skills_directory

    guide = skills_directory() / "prepare-applications/references/writing.md"
    run_facts = facts("de")
    run_facts.language = "Brazilian Portuguese"
    for one in run_facts.entries:
        if one.kind == "experience":
            one.employment = "work"
    text, _ = told(run_facts, rules=["No “passionate”.", "Mara"])
    assert guide.read_text("utf-8").removeprefix("# Writing\n").strip() in text
    assert "written about: \n- No “passionate”.\nLanguage of the CV: Brazilian Portuguese\n" in text
