"""The place of a proposed search, as the job sites take it."""

import re

from .._vendor.sites.model import Country, Location
from ..career.outgoing import one_line
from ..language_signals import fold
from .duplicate_signals import COUNTRY_CODES, words

# Names of a country that COUNTRY_CODES does not have.
_NAMES = {
    "argentina": "argentinien",
    "brazil": "brasil|brasilien",
    "colombia": "kolumbien",
    "egypt": "agypten",
    "greece": "griechenland",
    "hong kong": "hongkong",
    "hungary": "ungarn",
    "indonesia": "indonesien",
    "mexico": "mexiko",
    "morocco": "marokko|maroc",
    "new zealand": "neuseeland",
    "philippines": "philippinen",
    "qatar": "katar",
    "romania": "rumanien",
    "saudi arabia": "saudi arabien",
    "south africa": "sudafrika",
    "south korea": "korea|sudkorea",
    "türkiye": "turkey|turkei",
    "united arab emirates": "uae|vereinigte arabische emirate",
}
# What a model writes for all of a country.
_WHOLE = {"remote", "home office", "homeoffice", "bundesweit", "deutschlandweit", "nationwide"}
_REGIONS = {
    "europe",
    "europa",
    "emea",
    "eu",
    "european union",
    "europaische union",
    "worldwide",
    "weltweit",
    "global",
    "dach",
    "dach region",
}
_LAST = re.compile(r"(.+?)\s*(?:[,(]|\s[-–—]\s)\s*([^,()]+?)\s*\)?")


def _key(text):
    """``text`` as names are compared."""
    return " ".join(words(fold(text))).removeprefix("the ")


def _country_names(country):
    """Names of the selected country, including local spellings."""
    name = _key(country)
    names = {name, *_NAMES.get(country, "").split("|")}
    if code := COUNTRY_CODES.get(name):
        names |= {other for other, of in COUNTRY_CODES.items() if of == code}
    return names


_COUNTRIES = set(COUNTRY_CODES) | {
    name for country in Country for name in _country_names(country.value) if name
}


def linkedin_location(place, country):
    """Qualify a town for LinkedIn, leaving broad searches and named countries alone."""
    place = place.strip()
    if not place or not country:
        return place
    text = one_line(place.replace(".", ""))
    key = _key(text)
    region = re.sub(r"^(?:remote|hybrid) | (?:remote|hybrid)$", "", key)
    own = tuple(f" {name}" for name in _country_names(country) if name)
    if key in _WHOLE or region in _REGIONS or f" {region}".endswith(own):
        return place
    last = _LAST.fullmatch(text)
    part = _key(last[2]) if last else key
    if len(part) > 2 and part in _COUNTRIES:
        return place
    # CA can mean California in a US search and Canada in a Canadian one.
    suffix = key.rsplit(" ", 1)[-1].upper()
    code = {"UK": "GB", "USA": "US"}.get(suffix, suffix)
    regional = country in {"usa", "canada", "italy", "switzerland", "australia"}
    if code == COUNTRY_CODES.get(country) or (not regional and code in COUNTRY_CODES.values()):
        return place
    return Location(city=place, country=country).display_location()


def without_country(place, country):
    """The place without the name of ``country`` beside it, or an empty text for all of it."""
    names = _country_names(country) | _WHOLE
    place = one_line(place)
    while (match := _LAST.fullmatch(place)) and _key(match[2]) in names:
        place = match[1]
    return "" if _key(place) in names else place
