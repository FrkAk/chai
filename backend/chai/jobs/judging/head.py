"""What the fields of a job site add to the head of an ad that an AI program checks."""

from ...career.outgoing import ad_text
from ...career.preferences import countries
from ...common import clean_line
from ..evidence import POSTING_CHARS, extract
from ..evidence.provider import stated_pay
from ..posting import stated_countries

# A site can put any text into a field.
FIELD_CHARS = 200


def released_ad(job, private):
    """The ad a runner may quote. Mask wrapped contacts before cutting the tail."""
    return {
        "title": ad_text(job["title"], private),
        "company": ad_text(job["company"], private),
        "location": ad_text(job["location"], private),
        "posting": ad_text(job["posting"], private)[:POSTING_CHARS],
    }


def open_to(job) -> str:
    """The countries that a field of the site names, or nothing."""
    names = countries()
    codes = {name.casefold(): code for code, name in names.items()}
    given = stated_countries(job["metadata"].get("eligible_countries")) or []
    # A long list goes on as codes, and never ends within a country.
    for told in (
        [names.get(country.upper(), country) for country in given],
        [codes.get(country.casefold(), country) for country in given],
    ):
        if len(text := ", ".join(told)) <= FIELD_CHARS:
            return text
    kept = []
    for country in told:
        if len(", ".join([*kept, country])) > FIELD_CHARS:
            break
        kept.append(country)
    return f"{', '.join(kept)} and {len(told) - len(kept)} more"


def head_lines(open_to: str, pay_field: str) -> list[str]:
    """The fields as an AI program reads them below the location."""
    return [
        *([f"Open to: {open_to} (field of the site, can be a default)"] if open_to else []),
        *([f"Pay field: {pay_field}"] if pay_field else []),
    ]


def pay_field(metadata, origin) -> str:
    """The pay as the site's field has it: "USD 150,000 to 190,000 a year", or nothing."""
    value = stated_pay(metadata, origin, extract("", metadata, origin))
    if isinstance(value, str):
        return clean_line(value)[:FIELD_CHARS]
    if not value:
        return ""
    low, high = (value[end] and f"{value[end]:,.10g}" for end in ("min", "max"))
    if low and high:
        amount = low if low == high else f"{low} to {high}"
    else:
        amount = f"from {low}" if low else f"up to {high}"
    unit = "an hour" if value["period"] == "hour" else f"a {value['period']}"
    return " ".join(filter(None, (value["currency"], amount, unit)))
