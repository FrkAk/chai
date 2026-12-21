"""The CV answer form, contact links and quotes from the job."""

import json

import pytest

from chai.desk.fresh import SCHEMA
from chai.desk.proposal import _links, words_in
from preparation_fixtures import PROFILE, facts


def test_the_schema_keeps_to_what_both_clis_accept():
    """Every object closed with all properties required, and only keywords both CLIs take."""
    keywords = {"type", "properties", "required", "additionalProperties", "items", "anyOf"}
    keywords |= {"$ref", "$defs", "description", "minItems", "enum"}

    def check(node):
        """Assert the rules on a schema node and on every node under it."""
        assert set(node) <= keywords
        assert node.get("minItems", 0) <= 1
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])
        children = [*node.get("properties", {}).values(), *node.get("$defs", {}).values()]
        children += node.get("anyOf", []) + ([node["items"]] if "items" in node else [])
        for child in children:
            check(child)

    check(json.loads(SCHEMA.read_text(encoding="utf-8")))


def test_the_contact_line_has_at_most_three_links():
    """LinkedIn and GitHub lead, the rest keeps its order. What is no web address stays away."""
    links = [
        "https://www.example.org/mara/",
        "javascript:alert(1)",
        "",
        "GitHub.com/example-mara/",
        "https://gitlab.example.net/mara",
        "https://de.linkedin.com/in/example-mara-40",
        "https://github.com/example-mara",
    ]
    run_facts = facts("en", profile=PROFILE | {"links": [{"label": "", "url": u} for u in links]})
    candidate = _links(run_facts.profile.links)
    assert "links" not in candidate
    assert [candidate[key] for key in ("linkedin", "github", "portfolio")] == [
        {
            "url": "https://de.linkedin.com/in/example-mara-40",
            "display": "de.linkedin.com/in/example-mara-40",
        },
        {"url": "https://GitHub.com/example-mara/", "display": "GitHub.com/example-mara"},
        {"url": "https://www.example.org/mara/", "display": "example.org/mara"},
    ]


@pytest.mark.parametrize("suffix", ["/Demo", "?work=Demo", "#Demo"])
def test_contact_links_ignore_case_only_in_the_host(suffix):
    """Two links can differ by one capital letter after the host."""
    links = [
        {"label": "", "url": "https://" + address}
        for address in (
            "Example.org" + suffix,
            "example.org" + suffix,
            "example.org" + suffix.lower(),
        )
    ]
    run_facts = facts("en", profile=PROFILE | {"links": links})
    candidate = _links(run_facts.profile.links)
    assert candidate["linkedin"]["display"] == "Example.org" + suffix
    assert candidate["github"]["display"] == "example.org" + suffix.lower()


def test_long_quotes_keep_the_words_that_tell_them_apart():
    """Two needs can start alike. A quote too long to keep goes whole."""
    start = "several " * 50
    first, second = start + "days", start + "years"
    long = "x" * 601
    find = words_in({"text": f"{first}, {second}, {long}"})
    assert find(first) != find(second) and not find(long)


@pytest.mark.parametrize(
    ("quote", "kept"),
    [
        ("class CE licence", True),
        ("CLASS  CE\nLICENCE", True),
        ('"hands-on" work - daily', True),
        ("SQL", True),
        ("C++", True),
        ("C#", True),
        ("Truck driver", True),
        ("Example Haulage", True),
        ("Excel", False),
        ("Java", False),
        ("C", False),
        ("forklift licence", False),
        ("", False),
    ],
)
def test_a_request_must_quote_the_job_in_whole_words(quote, kept):
    """Case, spacing and typographic marks aside, the quote is the job's own words."""
    job = {
        "title": "Truck driver",
        "company": "Example Haulage",
        "location": "",
        "text": "A Class CE\nlicence, SQL, C++ and C#. \u201eHands\u2011on\u201c work \u2013 daily. "
        "Excellent JavaScript.",
    }
    assert bool(words_in(job)(quote)) == kept
