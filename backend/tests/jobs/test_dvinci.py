"""Offline checks for the d.vinci public publication list."""

import json

import pytest

from chai.common import posting_complete
from chai.errors import DomainError
from chai.jobs.collectors import dvinci
from chai.jobs.discovery import feeds
from chai.jobs.source_keys import job_identities

BOARD = "https://care.example.org/portal/en"
ROLE = {
    "id": 7,
    "position": "Care assistant",
    "tasks": "<p>Support residents during evening shifts.</p>",
    "jobOpening": {"type": "DEFAULT"},
}


def parse(*rows, board=BOARD):
    """Read synthetic publications through the same HTML parser as company boards."""
    return describe(json.dumps(rows).encode(), board)


def describe(body, board=BOARD):
    """Select all test publications for text conversion."""
    listing = dvinci.parse(body, board, "Example Care", feeds.html_text)
    for item in listing.items:
        dvinci._describe(item, feeds.html_text)
    return listing


def complete(listing):
    """Check that the entire parsed list has usable descriptions."""
    return (
        not listing.invalid
        and not listing.conflicts
        and all(item["metadata"]["description_complete"] for item in listing.items)
    )


def test_a_malformed_row_keeps_its_neighbors_and_prevents_completion():
    """A failed row cannot prove that other jobs have disappeared."""
    listing = parse(None, ROLE, {"id": 8})
    assert not complete(listing)
    assert listing.invalid == 2
    assert [item["source_key"] for item in listing.items] == [f"dvinci:{BOARD}:7"]


def test_only_regular_publications_count():
    """Unsolicited applications are outside the regular listing."""
    assert complete(parse()) and parse().items == []
    listing = parse(ROLE, {**ROLE, "id": 8, "jobOpening": {"type": "UNSOLICITED"}})
    assert complete(listing) and len(listing.items) == 1
    assert listing.items[0]["posting"] == "Support residents during evening shifts."


def test_a_benefit_is_a_whole_label_and_closing_text_is_kept_once():
    """Pay is a separate benefit even when the work involves payroll."""
    row = {
        **ROLE,
        "tasks": "Payroll tasks",
        "benefits": [{"name": "Pay", "description": "Weekly"}],
        "closingText": "Weekly",
        "renderedContent": {"weOffer": {"body": "<p>Pay</p><p>Weekly</p>"}},
    }
    assert parse(row).items[0]["posting"] == "Payroll tasks\n\nPay\n\nWeekly"


def test_a_trial_period_cannot_supply_the_duration_of_parental_leave():
    """The same duration in an unrelated section describes a different condition."""
    row = {
        **ROLE,
        "renderedContent": {"tasks": {"body": "Trial period: 6 months"}},
        "benefits": [{"name": "Paid parental leave", "description": "6 months"}],
    }
    assert (
        parse(row).items[0]["posting"] == "Trial period: 6 months\n\nPaid parental leave\n6 months"
    )


def test_allowances_with_the_same_amount_keep_both_values():
    """The amount belongs to each allowance, even when both come from the benefits list."""
    row = {
        **ROLE,
        "benefits": [
            {"name": "Travel allowance", "description": "€50 per month"},
            {"name": "Meal allowance", "description": "€50 per month"},
        ],
    }
    assert parse(row).items[0]["posting"].replace("\n\n", "\n").splitlines()[-4:] == [
        "Travel allowance",
        "€50 per month",
        "Meal allowance",
        "€50 per month",
    ]


def test_separate_sections_cannot_supply_one_benefit_or_closing_condition():
    """Keep a whole pair and a whole closing paragraph even if their lines occur elsewhere."""
    row = {
        **ROLE,
        "renderedContent": {"tasks": {"body": "Travel"}, "profile": {"body": "By train"}},
        "benefits": [{"name": "Travel", "description": "By train"}],
        "closingText": "<p>By train</p><p>Travel</p>",
    }
    assert (
        parse(row).items[0]["posting"]
        == "Travel\n\nBy train\n\nTravel\nBy train\n\nBy train\n\nTravel"
    )


@pytest.mark.parametrize(
    "body",
    [
        b'[{"message":"SENTINEL"}',
        b'{"message":"SENTINEL"}',
        b"null",
        b"[NaN]",
        b'[{"id":7,"id":8}]',
        b'["\xff"]',
        "[]".encode("utf-16"),
    ],
)
def test_a_failed_response_is_neither_empty_nor_echoed(body):
    """No response data or decoding exception reaches the error."""
    with pytest.raises(DomainError) as caught:
        dvinci.parse(body, BOARD, "Example Care", feeds.html_text)
    assert caught.value.code == "source_format"
    assert caught.value.__context__ is None
    assert "SENTINEL" not in repr(vars(caught.value))


def test_listing_size_is_bounded_before_decoding(monkeypatch):
    """The listing limit includes the whole wire payload."""
    monkeypatch.setattr(dvinci, "MAX_LISTING_BYTES", 2)
    assert complete(parse())
    with pytest.raises(DomainError) as caught:
        dvinci.parse(b"[] ", BOARD, "Example Care", feeds.html_text)
    assert caught.value.code == "source_too_large"


def test_invalid_publications_cannot_make_a_complete_empty_board():
    """Reject malformed opening types, titles and ids, including booleans."""
    rows = [
        [[ROLE]],
        *({**ROLE, "id": value} for value in (0, -1, True, 1.0, "7", None, [])),
        *({**ROLE, "position": value} for value in (None, {}, "  ", "\ud800")),
        *({**ROLE, "jobOpening": value} for value in (None, False, {}, {"type": []})),
    ]
    listing = parse(*rows)
    assert not complete(listing)
    assert listing.invalid == len(rows) and listing.items == []


def test_repeats_are_idempotent_and_conflicts_are_withheld():
    """A repeated id with different content has no safe winner."""
    other = {**ROLE, "id": 8, "position": "Public records clerk", "tasks": "Manage permits."}
    assert parse(ROLE, ROLE) == parse(ROLE)
    listing = parse(ROLE, other, {**ROLE, "tasks": "Conflicting text"}, ROLE)
    assert not complete(listing) and listing.conflicts == 1
    assert listing.items == parse(other).items


def test_a_trade_keeps_its_advertised_pay_and_places_without_private_fields():
    """Keep the public ad and configured company without internal fields."""
    publication = "https://care.example.org/de/jobs/7/elektriker"
    row = {
        "id": 7,
        "position": " Elektriker (m/w/d) ",
        "introduction": "<p>Stadtwerke &amp; Bäder</p>",
        "tasks": "Anlagen prüfen.<script>SENTINEL</script>",
        "profile": "<ul><li>Meisterbrief</li></ul>",
        "weOffer": "Schichtzulage",
        "jobOpening": {
            "type": "DEFAULT",
            "reference": "SENTINEL",
            "locations": [
                {"name": "Köln", "country": {"isoA2": "de", "name": "SENTINEL"}},
                {"name": "Wien", "country": {"isoA2": "AT"}},
            ],
            "salaryRange": "TVöD E 8 nach Erfahrung",
            "responsibleUser": {"email": "SENTINEL@example.org"},
        },
        "jobPublicationURL": publication + "?utm_source=SENTINEL#SENTINEL",
        "applicationFormURL": "https://care.example.org/de/jobs/7/apply?token=SENTINEL",
        "contact": "SENTINEL",
        "message": "SENTINEL",
    }
    listing = parse(row)
    assert complete(listing) and "SENTINEL" not in repr(listing)
    (item,) = listing.items
    assert "raw" not in item
    assert item["company"] == "Example Care" and item["title"] == "Elektriker (m/w/d)"
    assert (
        item["posting"]
        == "Stadtwerke & Bäder\n\nAnlagen prüfen.\n\n- Meisterbrief\n\nSchichtzulage"
    )
    assert item["location"] == "Köln, DE · Wien, AT"
    assert item["metadata"]["salary"] == "TVöD E 8 nach Erfahrung"
    assert item["metadata"]["publication_url"] == publication
    assert job_identities(item["url"], item["source_key"]) == [f"dvinci:{BOARD}:7"]
    (other,) = parse(row, board="https://care.example.org/portal/de").items
    assert other["source_key"] == "dvinci:https://care.example.org/portal/de:7"


@pytest.mark.parametrize(
    "link",
    [
        None,
        True,
        {},
        "javascript:alert(1)",
        "https://[invalid",
        "https://127.0.0.1/jobs/7",
        "https://care.example.org@evil.example.org/jobs/7",
        "https://evil.example.org/jobs/7",
        "https://care.example.org/de/jobs/7/apply",
        "https://user:pass@care.example.org/jobs/7",
    ],
)
def test_links_are_optional_and_never_fall_back_to_forms(link):
    """An unusable URL has no effect on a publication."""
    row = {**ROLE, "jobPublicationURL": link, "applicationFormURL": BOARD + "/jobs/7/apply"}
    assert parse(row) == parse(ROLE)


@pytest.mark.parametrize(
    ("start", "day", "moment"),
    [
        ("2026-03-01T00:15:00+01:00", "2026-03-01", "2026-02-28T23:15:00Z"),
        ("2026-03-01T15:40:00", "2026-03-01", None),
        ("2026-03-01", "2026-03-01", None),
        ("2026-03-01T15:40:00+01:60", None, None),
        ("2026-02-29", None, None),
        ("2026-02-28X12:00", None, None),
        (True, None, None),
        (12345, None, None),
        (None, None, None),
    ],
)
def test_normalization_keeps_only_the_day_and_precision_the_source_gives(start, day, moment):
    """The opening creation date is not a fallback for an unknown publication date."""
    opening = {"type": "DEFAULT", "createdDate": "2025-01-01"}
    (item,) = parse({**ROLE, "startDate": start, "jobOpening": opening}).items
    normalized = feeds.normalize_posting(item)
    assert normalized == feeds.normalize_posting(normalized)
    metadata = normalized["metadata"]
    assert (metadata["date_posted"], metadata.get("published_at")) == (day, moment)
    if not day:
        assert "published_raw" not in metadata and "published_precision" not in metadata


def test_nontext_and_html_only_fields_cannot_supply_a_description():
    """Do not stringify fields or accept invisible HTML as usable text."""
    opening = {"type": "DEFAULT", "salaryRange": True, "locations": [None, {"name": []}]}
    row = {**ROLE, "introduction": True, "tasks": "<style>body{}</style>&nbsp;!", "profile": {}}
    listing = parse({**row, "jobOpening": opening})
    (item,) = listing.items
    assert not complete(listing) and not item["posting"] and not item["location"]
    assert item["metadata"]["description_status"] == "unavailable"
    assert "salary" not in item["metadata"]
    partial = parse({**ROLE, "profile": ["malformed"]})
    assert not complete(partial) and partial.items[0]["posting"] == parse(ROLE).items[0]["posting"]


@pytest.mark.parametrize(("length", "status"), [(200_000, "complete"), (200_001, "truncated")])
def test_the_posting_limit_counts_visible_characters(length, status):
    """Only complete text is admissible through the shared collection check."""
    listing = parse({**ROLE, "tasks": "<p>" + "ä" * length + "</p>"})
    (item,) = listing.items
    assert item["posting"] == "ä" * 200_000
    assert item["metadata"]["description_status"] == status
    assert complete(listing) == posting_complete(item["posting"], item["metadata"], {})
    assert complete(listing) == (length == 200_000)


def test_unreadable_publication_fields_cannot_drop_other_rows_or_claim_completion():
    """An oversized key or unreadable title fails admission before text conversion."""
    rows = [
        {**ROLE, "id": 10**1000},
        {**ROLE, "id": 9, "position": "<br>"},
    ]
    listing = parse(*rows, ROLE)
    assert not complete(listing) and listing.invalid == len(rows)
    assert listing.items == parse(ROLE).items


def test_a_conflicting_publication_type_is_not_a_known_vacancy():
    """A regular role and an unsolicited entry may not share a publication id."""
    listing = parse(ROLE, {**ROLE, "jobOpening": {"type": "UNSOLICITED"}})
    assert listing.conflicts == 1 and not complete(listing) and not listing.items


def test_long_titles_and_locations_cannot_hide_conflicts():
    """Reject differing suffixes beyond archive limits and keep exact fits."""
    title = "A" * 400
    location = "B" * 500
    rows = []
    for suffix in ("x", "y"):
        rows.append({**ROLE, "position": title + suffix})
        opening = {"type": "DEFAULT", "locations": [{"name": location + suffix}]}
        rows.append({**ROLE, "id": 8, "jobOpening": opening})
    valid = {
        **ROLE,
        "id": 9,
        "position": title,
        "jobOpening": {"type": "DEFAULT", "locations": [{"name": location}]},
    }
    listing = parse(*rows, valid)
    assert not complete(listing) and listing.invalid == 4
    (item,) = listing.items
    assert (item["title"], item["location"]) == (title, location)
    assert complete(parse(valid))


@pytest.mark.parametrize("digits", [4300, 4301])
def test_an_unarchivable_integer_id_only_invalidates_its_row(digits):
    """Large integer tokens must not abort decoding of the whole board."""
    body = json.dumps([{**ROLE, "id": "oversized"}, ROLE]).replace('"oversized"', "9" * digits)
    listing = describe(body.encode())
    assert not complete(listing) and listing.invalid == 1
    assert listing.items == parse(ROLE).items


def test_oversized_numbers_are_not_missing_optional_text():
    """A malformed section must not be mistaken for an absent one."""
    row = {**ROLE, "profile": "oversized"}
    body = json.dumps([row]).replace('"oversized"', "9" * 4301)
    listing = describe(body.encode())
    assert not complete(listing)
    assert complete(parse({**ROLE, "profile": None}))


def test_a_named_publication_url_must_belong_to_the_configured_portal():
    """The same host may reuse publication ids on independent portals."""
    url = BOARD + "/jobs/7"
    row = {**ROLE, "jobPublicationURL": url}
    assert parse(row).items[0]["metadata"]["publication_url"] == url
    for board in ("https://care.example.org/portal/other", "https://care.example.org"):
        assert parse(row, board=board) == parse(ROLE, board=board)
