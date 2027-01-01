"""Offline suggestions and distance from a place the person has chosen."""

import math
import re
import sqlite3
import struct
import threading
import unicodedata
import weakref
from collections import Counter
from functools import lru_cache
from heapq import nlargest
from pathlib import Path
from typing import Literal, NamedTuple

# The data test checks the snapshot that reviewed distances refer to.
REVISION = "df5cb31bf39cb10f9e47543327334524a2a0445c5e6328d8c184e43767393689"
_SMALL = 5000
_local = threading.local()


class _Place(NamedTuple):
    """One GeoNames point, in hundred-thousandths of a degree."""

    id: int
    name: str
    region: str
    lat: int
    lon: int
    population: int

    def in_areas(self, codes):
        """A qualifier can name the subdivision or the country."""
        return self.region in codes or self.region[:2] in codes


def _db():
    """Keep SQLite's statement cache private to each worker."""
    if not hasattr(_local, "db"):
        path = Path(__file__).with_suffix(".sqlite")
        # A thread can be finalized by a different thread after it exits.
        _local.db = sqlite3.connect(
            path.as_uri() + "?mode=ro&immutable=1", uri=True, check_same_thread=False
        )
        weakref.finalize(threading.current_thread(), _local.db.close)
    return _local.db


def _key(name):
    """Use the same word boundaries and folding as scripts/build_places.py."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    plain = "".join(c for c in letters if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


def _ids(key, *, prefix=False):
    """Read the packed IDs for a whole name or a typed prefix."""
    # The normalized key contains only letters, numbers and spaces.
    query = (
        "SELECT ids FROM alias WHERE name GLOB ?"
        if prefix
        else "SELECT ids FROM alias WHERE name=?"
    )
    for (packed,) in _db().execute(query, (key + "*" if prefix else key,)):
        for (identifier,) in struct.iter_unpack("<I", packed):
            yield identifier


@lru_cache(maxsize=2048)
def _place(identifier):
    """Find a point by its stable GeoNames ID."""
    row = _db().execute("SELECT * FROM place WHERE id=?", (identifier,)).fetchone()
    if not row:
        raise ValueError("Unknown place ID")
    return _Place(*row)


def _label(code):
    """An absent subdivision has no display label."""
    row = _db().execute("SELECT name FROM area WHERE code=?", (code,)).fetchone()
    return row[0] if row else ""


@lru_cache(maxsize=512)
def _hints(name, region):
    """Use the same landmarks however many namesakes fit in the suggestions."""
    towns = [p for p in map(_place, _ids(_key(name))) if p.region == region and p.name == name]
    if len(towns) < 2:
        return {}
    others = [
        _Place(*row)
        for row in _db().execute("SELECT * FROM place WHERE region=? AND name<>?", (region, name))
    ]
    if not others:
        # Some subdivisions contain only the namesakes.
        others = [
            _Place(*row)
            for row in _db().execute(
                "SELECT * FROM place WHERE region GLOB ? AND name<>?", (region[:2] + ".*", name)
            )
        ]
    hints = {}
    for town in towns:
        if not others:
            break
        larger = [other for other in others if other.population > town.population]
        km, landmark = min(
            (_distance(town, other.lat, other.lon), other.name) for other in larger or others
        )
        hints[town.id] = f"{km:.1f} km from {landmark}" if km >= 0.1 else f"near {landmark}"
    counts = Counter(hints.values())
    for town in towns:
        hint = hints.get(town.id)
        if not hint or counts[hint] > 1:
            point = f"{town.lat / 100000:.5f}°, {town.lon / 100000:.5f}°"
            hints[town.id] = f"{hint}, {point}" if hint else point
    return hints


def place(identifier: int, *, distinguish=True) -> dict:
    """The city, state and country with the hint shown when choosing a namesake."""
    p = _place(identifier)
    row = {"id": p.id, "name": p.name, "state": _label(p.region), "country": _label(p.region[:2])}
    if distinguish and (hint := _hints(p.name, p.region).get(identifier)):
        row["hint"] = hint
    return row


def country_code(identifier):
    """The country of the confirmed point, independent of namesakes."""
    return _place(identifier).region[:2]


def named_points(name, countries=()):
    """Resolve a complete place name to its points in the selected countries."""
    return [
        identifier
        for identifier in _ids(_key(name))
        if not countries or country_code(identifier) in countries
    ]


def suggest(text: str, limit: int = 10) -> list[dict]:
    """Rank by population, giving whole names priority after two typed characters."""
    key = _key(text)
    if not key or limit <= 0:
        return []
    exact = set(_ids(key)) if len(key) > 2 else set()
    ids = exact if len(exact) >= limit else set(_ids(key, prefix=True))
    points = nlargest(limit, map(_place, ids), key=lambda p: (p.id in exact, p.population, -p.id))
    labels = Counter((p.name, p.region) for p in points)
    return [place(p.id, distinguish=labels[p.name, p.region] > 1) for p in points]


@lru_cache(maxsize=2048)
def _qualifiers(key):
    """Extra subdivision spellings qualify towns without reinterpreting standalone labels."""
    return _areas(key) | {
        code for (code,) in _db().execute("SELECT code FROM qualifier WHERE name=?", (key,))
    }


def _areas(key):
    """A code or name can denote several countries and subdivisions."""
    return {code for (code,) in _db().execute("SELECT code FROM area_alias WHERE name=?", (key,))}


def _distance(centre, lat, lon):
    """Great-circle distance in kilometres."""
    y = math.radians(centre.lat / 100000)
    x = math.radians(lat / 100000)
    delta = math.radians((lon - centre.lon) / 100000)
    a = math.sin((x - y) / 2) ** 2 + math.cos(x) * math.cos(y) * math.sin(delta / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1, a)))


@lru_cache(maxsize=32)
def _inside(centre, km):
    """Approximate area overlap by populated points in the circle's latitude band."""
    band = math.ceil(math.degrees(km / 6371) * 100000)
    rows = _db().execute(
        "SELECT region, lat_e5, lon_e5 FROM place WHERE lat_e5 BETWEEN ? AND ?",
        (centre.lat - band, centre.lat + band),
    )
    # A territory without any indexed points cannot establish distance.
    areas = {
        code
        for (code,) in _db().execute(
            "SELECT code FROM area WHERE length(code)=2 EXCEPT SELECT substr(region,1,2) FROM place"
        )
    }
    for region, lat, lon in rows:
        if _distance(centre, lat, lon) <= km:
            areas.update((region, region[:2]))
    return areas


def _mentions(name):
    """Find whole city names inside a label, preferring longer names at each word."""
    words = name.split()
    start = 0
    while start < len(words):
        end = start + 1
        match = ()
        for stop in range(start + 1, len(words) + 1):
            key = " ".join(words[start:stop])
            if (len(key) > 2 or not key.isascii()) and (ids := tuple(_ids(key))):
                match, end = ids, stop
            if stop == len(words) or not any(_ids(key + " ", prefix=True)):
                break
        if match:
            codes = _qualifiers(" ".join(words[end:])) if end < len(words) else set()
            for identifier in match:
                if not codes or _place(identifier).in_areas(codes):
                    yield identifier
        start = end


def _reading(parts, centre, km, *, city_reading=False):
    """Apply qualifiers only to the city and area readings of this alternative."""
    name, *qualifiers = parts
    if not name:
        return "unclear"
    areas = _areas(name)
    points = (
        [] if areas and len(name) <= 2 and not city_reading else [_place(i) for i in _ids(name)]
    )
    # A district may be absent from the index even when its city is explicit.
    named = not points and not areas and " " in name and centre.id in _mentions(name)
    compatible = True
    unknown = False
    qualified = False
    for word in qualifiers:
        codes = _qualifiers(word)
        # A state qualifies a town. Keep the explicit city reading for a missing
        # district when its only candidates are several small namesakes.
        if (not codes and centre.id in _ids(word)) or (
            centre.region in codes
            and word == _key(centre.name)
            and len(points) > 1
            and all(p.population < _SMALL for p in points)
        ):
            named = True
            continue
        if not codes:
            unknown = True
            continue
        qualified = True
        points = [p for p in points if p.in_areas(codes)]
        areas = {a for a in areas if a in codes or a[:2] in codes}
        if not centre.in_areas(codes):
            compatible = False
    if named:
        return "near" if compatible and not unknown else "unclear"
    if unknown:
        return "near" if qualified and centre in points else "unclear"
    if any(_distance(centre, p.lat, p.lon) <= km for p in points):
        return "near"
    if areas and areas & _inside(centre, km):
        return "unclear"
    if points and max(p.population for p in points) < _SMALL:
        return "unclear"
    return "away" if points or areas else "unclear"


def _office_name(field):
    """Resolve whole names and qualifications without dropping unknown parts."""
    key = _key(field)
    label = field.strip()
    whole = any(_ids(key)) or bool(_qualifiers(key))
    dash = re.search(r"(?<=\s)[-–—](?=\s)", label)
    if whole and not dash:
        return key, None, False, ()
    if not whole and (postal := re.fullmatch(r"\d+(?:-\d+)?\s+([^\s–—-].*)", label)):
        town = _key(postal[1])
        if any(_ids(town)):
            return town, None, False, ()
    mark = dash or re.search(r"[(–—]|\s-", label) or re.search("-", label)
    if mark:
        raw_left, raw_right = label[: mark.start()], label[mark.end() :]
        left, right = _key(raw_left), _key(raw_right)
        following = _qualifiers(right)
        if dash:
            readings = []
            qualified = []
            tentative = not whole
            for town, area in ((left, right), (right, left)):
                if not (ids := tuple(_ids(town))):
                    continue
                codes = _qualifiers(area)
                fits = any(_place(i).in_areas(codes) for i in ids) if codes else False
                # A matching code qualifies the town even if it is also a distant alias.
                if fits:
                    tentative = False
                    if any(area == code.rpartition(".")[2].casefold() for code in codes):
                        qualified.append((town, area))
                        continue
                # Keep both offices for a subdivision name, and for a country named
                # like its own town. Another country still constrains the town.
                if namesakes := tuple(_ids(area)):
                    country = any("." not in code for code in codes)
                    own = any(
                        _key(p.name) == area and p.in_areas(codes) for p in map(_place, namesakes)
                    )
                    readings.append((town, area) if country and not own else (town,))
                elif fits or (codes and all("." not in code for code in codes)):
                    readings.append((town, area))
            options = qualified or readings
            if whole:
                options.append((key,))
            if options:
                return key, None, tentative, options
        points = tuple(map(_place, _ids(left))) if following else ()
        # A joined word can collide with a subdivision in an unrelated country.
        if (
            points
            and mark[0] == "-"
            and raw_left == raw_left.rstrip()
            and raw_right == raw_right.lstrip()
            and all("." in code for code in following)
            and {p.region[:2] for p in points}.isdisjoint(code[:2] for code in following)
            and not any(_place(i).in_areas(following) for i in _ids(right))
        ):
            return left, None, True, ()
        if points:
            return left, right, False, ()
    return key, None, False, ()


def _offices(text):
    """A city starts another office unless it qualifies the preceding place."""
    parts = []
    initialism = False
    tentative = False
    alternatives = ()

    def readings():
        """Keep later qualifiers on each reading of the same dash-separated field."""
        for reading in alternatives or (parts[:1],):
            yield (
                [*reading, *parts[1:]],
                tentative or (initialism and len(parts) == 1),
                bool(alternatives),
            )

    for match in re.finditer(r"(^|[,/])([^,/]*)", text):
        separator, field = match.groups()
        key, suffix, hint, options = _office_name(field)
        codes = _qualifiers(key) if parts else set()
        # A slash normally separates offices, including two qualified addresses.
        if (
            parts
            and separator == "/"
            and not (
                len(parts) == 1 and codes and any(_place(i).in_areas(codes) for i in _ids(parts[0]))
            )
        ):
            yield from readings()
            parts = []
        if parts and parts[-1] == key and not suffix and not hint and not tentative:
            # In country, state, city the repeated name can be the town itself.
            if len(parts) == 2 and any(
                town.region in codes and town.region[:2] in _areas(parts[0])
                for town in map(_place, _ids(key))
            ):
                parts = [key, key, parts[0]]
            continue
        if parts and (options or hint or len(key) > 2 or not key.isascii()):
            ids = tuple(_ids(key))
            if hint or options:
                separate = True
            elif codes:
                # A matching country completes the address. A repeated state can
                # start a second qualified office, as in Amherst, NY, New York, NY.
                previous = [_place(i) for i in _ids(parts[0])]
                repeated = any(codes & _qualifiers(word) for word in parts[1:])
                separate = (
                    bool(previous)
                    and any(_place(i).region in codes for i in ids)
                    and not any(town.region[:2] in codes for town in previous)
                    and (repeated or not any(town.region in codes for town in previous))
                )
            elif not ids and " " in key and any(_mentions(key)):
                # A qualifier with extra text like "Texas (hybrid)" is still ambiguous.
                prefixes = _db().execute(
                    "SELECT name FROM area_alias WHERE name GLOB ?", (key.partition(" ")[0] + "*",)
                )
                separate = not any(key.startswith(area + " ") for (area,) in prefixes)
            else:
                separate = bool(ids)
            if separate:
                yield from readings()
                parts = []
        if not parts:
            label = field.strip()
            initialism = label.isalpha() and label.isupper() and not _areas(key)
            tentative = hint
            alternatives = options
        parts.append(key)
        if suffix:
            parts.append(suffix)
    yield from readings()


def judge(text: str | None, centre_id: int, km: float = 30) -> Literal["near", "away", "unclear"]:
    """Keep an ad uncertain until all alternatives are known to be outside."""
    if not math.isfinite(km) or km < 0:
        raise ValueError("The radius must be a non-negative distance in kilometres.")
    centre = _place(centre_id)
    uncertain = False
    for alternative in re.split(r"[·|;]", text or ""):
        for parts, tentative, city_reading in _offices(alternative):
            result = _reading(parts, centre, km, city_reading=city_reading)
            if result == "near":
                return "near"
            # A standalone initialism may name a wider region than a town of that name.
            uncertain |= result == "unclear" or tentative
    return "unclear" if uncertain else "away"
