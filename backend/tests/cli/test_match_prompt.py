"""What one check of a job sends, from what the service handed out."""

from chai.assistant.skills import skills_directory
from chai.cli.match_prompt import GUIDE, build, person_lines
from chai.web.responses import MatchingInput

BACKGROUND = "1 Regular work: 4.1 years\n\n2 Engineer\n3 - Built the billing"


def task(background=BACKGROUND, looking_for=("Billing",), ruled_out=(), examples=(), **job):
    """A job as the service hands it out."""
    return MatchingInput.model_validate(
        {
            "handout": "test",
            "wait": None,
            "resume_at": None,
            "harness": "claude",
            "model": None,
            "effort": None,
            "remaining_today": 1,
            "person_version": "",
            "job": {
                "id": "job",
                "content_version": 1,
                "title": "Cook",
                "company": "Canteen",
                "location": "Bonn",
                "posting": "Cook for us.",
                "open_to": "",
                "pay_field": "",
                "complete": True,
                "recheck": False,
            }
            | job,
            "looking_for": looking_for,
            "ruled_out": ruled_out,
            "background": background,
            "examples": examples,
        }
    )


def test_every_line_of_the_person_has_one_number():
    """The background goes as the person saw it, and the lines on the search count on."""
    given = task(ruled_out=("Nights", "On-call"))
    text = build(given)
    assert (
        "look for, and what holds for them:\n4 Billing\nWhat they rule out:\n5 Nights\n6 On-call\n"
        in text
    )
    assert f"What they have done:\n{BACKGROUND}\n</person>" in text
    assert person_lines(given) == {
        1: "Regular work: 4.1 years",
        2: "Engineer",
        3: "Built the billing",
        4: "Billing",
        5: "Nights",
        6: "On-call",
    }


def test_an_empty_background_is_said():
    text = build(task(background=""))
    assert (
        "look for, and what holds for them:\n1 Billing\nWhat they rule out:\n(nothing written)\n"
        in text
    )
    assert "What they have done:\n(nothing written)\n" in text


def test_the_head_of_the_ad_names_what_the_site_gives():
    """A field that the site leaves out has no line."""
    assert "Company: Canteen\nLocation: Bonn\n\nCook for us.\n" in build(task())
    text = build(task(location="", open_to="Germany, Austria", pay_field="EUR 3,000 a month"))
    assert (
        "Location: not given\n"
        "Open to: Germany, Austria (field of the site, can be a default)\n"
        "Pay field: EUR 3,000 a month\n\nCook for us.\n"
    ) in text
    assert "The ad (incomplete, only a part of it is known)" in build(task(complete=False))


def test_an_example_names_the_owners_decision():
    """An earlier decision is one line, its reason only when there is one."""
    example = {"title": "Role", "verdict": "fits", "decision": "dismissed", "reason": "Too\nfar"}
    kept = example | {"verdict": "no_fit", "decision": "kept", "reason": ""}
    text = build(task(examples=[example, kept]))
    assert (
        "\n- Role: judged fits, dismissed by the person: Too far\n"
        "- Role: judged no_fit, kept by the person\n"
    ) in text


def test_a_program_of_the_terminal_judges_by_the_same_words():
    guide = (skills_directory() / GUIDE).read_text(encoding="utf-8")
    heading, rules = guide.split("\n\n", 1)
    assert heading == "# How to judge"
    assert f"\n{rules.strip()}\n" in build(task())
