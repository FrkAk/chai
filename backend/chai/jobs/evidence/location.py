"""Places and countries in the location field."""

import re

from ...language_signals import fold
from ..collectors.company import PLACEHOLDERS
from ..duplicate_signals import CITY_COUNTRY, COUNTRY_CODES, EXONYMS, place_name, words
from .facts import text_fact

_LINK = r"[/+&]|\b(?:or|and|und|oder|ou|et)\b"

# Keep qualifiers that would otherwise be separators, including the river Oder
# in "Frankfurt an der Oder" but not the conjunction in "Frankfurt oder München".
_FIELD_BREAK = re.compile(
    r"(?P<name>\bfrankfurt(?:\s*\(\s*(?:oder|main|m|o)\.?\s*\)|\s*/\s*(?:oder|main)\b"
    r"|\s+an\s+der\s+oder\b)|\bhalle\s*\(\s*saale\s*\))"
    rf"|(?P<group>[;|•·\n]|\Z)|[,()\[\]]|\s[-–—]\s|{_LINK}",
    re.IGNORECASE,
)
DIRECTION = re.compile(r"\s(?:in|within|from(?!\s+home\b)|innerhalb|aus)\s", re.IGNORECASE)


def field_groups(text):
    """Yield the trimmed part spans of each location group."""
    group = []
    start = 0
    for match in _FIELD_BREAK.finditer(text):
        if match["name"]:
            continue
        end = match.start()
        part = text[start:end]
        if part.strip():
            group.append((end - len(part.lstrip()), start + len(part.rstrip())))
        if match["group"] is not None and group:
            yield group
            group = []
        start = match.end()


_ALIASES = EXONYMS | {
    "frankfurt a m": "frankfurt am main",
    "frankfurt am m": "frankfurt am main",
    "frankfurt main": "frankfurt am main",
    "frankfurt m": "frankfurt am main",
    "frankfurt an der oder": "frankfurt oder",
    "frankfurt o": "frankfurt oder",
}
_AMBIGUOUS = {"frankfurt", "munster", "halle", "neustadt"}
_REGIONS = {
    "baden wuerttemberg",
    "baden wurttemberg",
    "bavaria",
    "bayern",
    "brandenburg",
    "hesse",
    "hessen",
    "lower saxony",
    "mecklenburg vorpommern",
    "niedersachsen",
    "nordrhein westfalen",
    "north rhine westphalia",
    "nrw",
    "rheinland pfalz",
    "rhineland palatinate",
    "saarland",
    "sachsen",
    "sachsen anhalt",
    "saxony",
    "saxony anhalt",
    "schleswig holstein",
    "thueringen",
    "thuringen",
    "thuringia",
}
# US postal abbreviations that overlap the supported country codes.
_STATE_CODES = {"CA", "DE", "IN"}
_US_REGIONS = {
    "california",
    "connecticut",
    "delaware",
    "indiana",
    "new hampshire",
    "new york",
    "virginia",
}
_LOCATION_LABELS = words(
    "anywhere available bundesweit deutschlandweit europaweit flexible global location locations "
    "nationwide nur only specified standort standorte tba tbd teilzeit telework unbekannt unknown "
    "unspecified us various vollzeit worldwide"
)
_REMOTE = {
    "remote",
    "remote first",
    "remote-first",
    "homeoffice",
    "home office",
    "home-office",
    "work from home",
    "telearbeit",
    "mobiles arbeiten",
}
_ONSITE = {"on-site", "onsite", "on site", "in-office", "office-based", "vor ort", "in person"}
_MODE_WORDS = {word for label in _REMOTE | _ONSITE | {"hybrid"} for word in words(label)} - {
    "from",
    "in",
    "on",
    "vor",
    "first",
}
_DENIAL = {
    "no",
    "not",
    "neither",
    "without",
    "unavailable",
    "kein",
    "keine",
    "nicht",
    "weder",
    "ohne",
}
_COUNTRY_IDS = frozenset(COUNTRY_CODES.values())
# A trailing "Office" as in "Berlin Office" is removed by place_name.
_NOT_NAMES = set(_LOCATION_LABELS) | _DENIAL | (_MODE_WORDS - {"office"})


def _mode(part):
    """Match a complete mode label, including explicit full-remote modifiers."""
    label = " ".join(part.casefold().split())
    if label == "hybrid":
        return "hybrid"
    if label in _ONSITE:
        return "onsite"
    for prefix in ("", "fully ", "100% ", "100 % "):
        if label.startswith(prefix) and label[len(prefix) :] in _REMOTE:
            return "remote"


def _country(part):
    """Match a whole country name or a supported uppercase country code."""
    if part in _COUNTRY_IDS:
        return part
    label = " ".join(fold(part).split()).removeprefix("the ")
    if label == "us" and not part.endswith("US"):
        return None
    return COUNTRY_CODES.get(label)


def _place(part):
    """Keep local names outside the city table without assigning them a country."""
    if part.casefold() in PLACEHOLDERS:
        return None
    tokens = words(part)
    if _NOT_NAMES.intersection(tokens):
        return None
    if any(word.startswith(("remote", "hybrid", "homeoffice", "telearbeit")) for word in tokens):
        return None
    name = place_name(part)
    alias = _ALIASES.get(name)
    if len(name.replace(" ", "")) < 3 or (alias or name) in _AMBIGUOUS or name in _REGIONS:
        return None
    return {"name": name, "alias_of": alias}


def _labels(text, group):
    """Split a direction only between a remote label and a known destination."""
    for start, end in group:
        if split := DIRECTION.search(text, start, end):
            prefix = text[start : split.start()].rstrip()
            suffix = text[split.end() : end].lstrip()
            if _mode(prefix) == "remote":
                city = place_name(suffix)
                if (
                    _country(suffix)
                    or suffix.casefold().removeprefix("the ") in {"eu", "europe", "europa"}
                    or _ALIASES.get(city, city) in CITY_COUNTRY
                ):
                    yield start, start + len(prefix)
                    yield end - len(suffix), end
                    continue
        yield start, end


def _regions(text, labels):
    """Reserve regional qualifiers, including the state in a collector's address."""
    regions = set()
    for index, (start, end) in enumerate(labels):
        gap = ""
        after_mode = False
        if index:
            previous = labels[index - 1]
            gap = text[previous[1] : start].strip()
            if previous in regions or gap not in {",", "(", "["}:
                continue
            prefix = text[previous[0] : previous[1]]
            after_mode = bool(_mode(prefix))
            if _country(prefix) or (gap != "," and after_mode):
                continue
        following = None
        if index + 1 < len(labels):
            left, right = labels[index + 1]
            if text[end:left].strip() == ",":
                following = _country(text[left:right])
        part = text[start:end]
        # A missing city leaves the state first, as in "CA, United States".
        if following == "US" and (part in _STATE_CODES or part.casefold() in _US_REGIONS):
            regions.add(labels[index])
        elif index and len(part) == 2 and part.isalpha():
            if not _country(part) or (part in _STATE_CODES and not following):
                regions.add(labels[index])
        elif gap == "," and following and not after_mode and not _country(part) and not _mode(part):
            # With a mode before the name, the name can still occupy the city slot.
            city = place_name(part)
            if _ALIASES.get(city, city) not in CITY_COUNTRY:
                regions.add(labels[index])
    return regions


def field_facts(text):
    """Read places and countries, keeping each city with its own address."""
    for group in field_groups(text):
        labels = list(_labels(text, group))
        regions = _regions(text, labels)
        countries, places = [], []
        for start, end in labels:
            if (start, end) in regions:
                continue
            part = text[start:end]
            if code := _country(part):
                countries.append(text_fact("country", code, "location", text, start, end))
            elif place := _place(part):
                places.append(text_fact("place", place, "location", text, start, end))
        if not countries and not regions:
            for item in places:
                place = item["value"]
                if code := CITY_COUNTRY.get(place["alias_of"] or place["name"]):
                    countries.append(text_fact("country", code, "location", text, *item["span"]))
        yield from sorted(places + countries, key=lambda item: item["span"])
