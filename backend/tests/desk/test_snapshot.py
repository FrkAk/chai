"""Frozen facts and the dates printed in German and English."""

import pytest
from pydantic import ValidationError

from chai.career import CareerDates
from chai.desk.headings import format_dates
from preparation_fixtures import (
    PROFILE,
    entry,
    facts,
    highlights,
)


@pytest.mark.parametrize(
    ("dates", "language", "shown"),
    [
        (None, "de", ""),
        ({"kind": "single", "start": "2023"}, "de", "2023"),
        ({"kind": "single", "start": "2022-05"}, "en", "May 2022"),
        ({"kind": "period", "start": "2013", "end": "2016"}, "en", "2013 to 2016"),
        ({"kind": "period", "start": "2019-01", "end": "2021"}, "de", "Januar 2019 bis 2021"),
        ({"kind": "period", "start": "2021-03", "current": True}, "de", "März 2021 bis heute"),
        ({"kind": "period", "start": "2021", "current": True}, "en", "2021 to now"),
    ],
)
def test_dates_read_as_the_cv_shows_them(dates, language, shown):
    """Month precision only where the owner gave it; an open end in the CV's language."""
    value = CareerDates.model_validate(dates) if dates else None
    assert format_dates(value, language) == shown


def test_snapshot_text_stays_on_one_line_and_never_opens_a_comment():
    """Line breaks collapse, blank wording is missing, and a comment opening is refused.

    The page budget is always strict, so a snapshot cannot ask for a lenient one.
    """
    value = facts("en", skills=[{"id": "skill", "name": "Backend\n\n engineer.\t"}])
    assert value.skills[0].name == "Backend engineer."
    assert facts("en", skills=[{"id": "skill", "name": " \n"}]).skills[0].name is None
    with pytest.raises(ValidationError, match="<!--"):
        facts("en", skills=[{"id": "skill", "name": "Hidden <!-- text"}])
    with pytest.raises(ValidationError, match="<!--"):
        facts("en", profile=PROFILE | {"location": "<!--"})
    with pytest.raises(ValidationError, match="strict"):
        facts("en", page_budget={"max_pages": 2, "strict": False})


@pytest.mark.parametrize(
    ("broken", "message"),
    [
        ({"entries": [entry("en", "e1", highlight_ids=["h1", "h2"])]}, "highlight_ids"),
        ({"entries": [entry("en", "e1", highlight_ids=["h1", "h2", "h3", "h9"])]}, "highlight_ids"),
        ({"entries": [entry("en", "e1", highlight_ids=["h1", "h1", "h2", "h3"])]}, "highlight_ids"),
        (
            {
                "entries": [
                    entry("en", "e1", highlight_ids=["h1", "h2"]),
                    entry("en", "e2", highlight_ids=["h3"]),
                ]
            },
            "highlight_ids",
        ),
        ({"entries": [entry("en", "e1"), entry("en", "e1")]}, "own id"),
        (
            {
                "entries": [entry("en", "e1")],
                "skills": [{"id": "s0", "name": "Go"}, {"id": "s0", "name": "SQL"}],
            },
            "own id",
        ),
    ],
)
def test_ids_are_unique_and_each_highlight_is_listed_once_by_its_own_entry(broken, message):
    """A repeated id, or an unlisted, unknown, repeated or misplaced highlight, is refused."""
    with pytest.raises(ValidationError, match=message):
        facts("en", highlights=highlights("en", "e1"), **broken)
