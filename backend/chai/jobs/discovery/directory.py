"""Reviewed source options shipped with chai. Reading them never probes a site."""

import hashlib
import json
import re
from datetime import date
from operator import not_
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ...errors import DomainError
from ..collectors.arbeitnow import ArbeitnowConfig
from ..collectors.career_sitemap import SUXESS_BOARD, TYPO3_BOARD
from ..collectors.catalog import AVATURE_BOARD
from ..collectors.map import MapSearch
from ..collectors.phenom import BOARD as PHENOM_BOARD
from ..collectors.policy import MAP_URL, PROVIDERS, TERMS, refuse_blocked_site
from ..collectors.radancy import BOARD as RADANCY_BOARD, OFFICE
from ..places import country_code, named_points
from ..posting import CITIES
from ..scheduling import IntervalSchedule
from .models import Input, SiteTerms
from .resolution import require_automatic_collection, resolve_source, validate_board
from .robots import LISTINGS

Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
Places = dict[str, list[str] | None]
DirectoryKey = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=80)]
DirectoryKind = Literal[
    "arbeitnow",
    "career_ops",
    "greenhouse",
    "personio",
    "phenom",
    "radancy",
    "suxess",
    "typo3",
    "dvinci",
    "successfactors",
    "lever",
    "ashby",
    "softgarden",
    "avature",
    "workable",
    "workday",
]
_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
_SLUG = r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}"
BoardName = Annotated[
    str,
    Field(
        max_length=250,
        pattern=rf"^((eu:)?{_SLUG}|({_LABEL}\.)+[a-z]+/(portal/[a-zA-Z0-9_-]{{1,120}}/|[A-Za-z0-9_-]{{1,120}})?|{AVATURE_BOARD}|{PHENOM_BOARD}|{TYPO3_BOARD})$",
    ),
]
# What a board calls a job that is open to all of Germany.
_ANYWHERE = [
    "Germany",
    "Deutschland",
    "DACH",
    "Europe",
    "EMEA",
    "Worldwide",
    "Global",
    "Remote, EU",
]


def board_identity(kind: DirectoryKind, board: str | None) -> tuple[str, str | None]:
    """Arbeitnow and the Map each have one fixed destination."""
    if (kind in ("arbeitnow", "career_ops")) != (board is None) or (
        board and board.startswith("xn--")
    ):
        raise ValueError("Missing or incompatible directory board.")
    if kind in ("lever", "ashby"):
        slug = board.removeprefix("eu:") if kind == "lever" else board
        if not re.fullmatch(_SLUG, slug):
            raise ValueError("Invalid board name.")
    elif kind == "softgarden":
        if not re.fullmatch(_LABEL, board.removesuffix(".career.softgarden.de")):
            raise ValueError("Invalid tenant.")
    elif kind == "avature" and not re.fullmatch(AVATURE_BOARD, board):
        raise ValueError("Invalid Avature portal.")
    elif kind in ("personio", "greenhouse", "workable") and not re.fullmatch(_LABEL, board):
        raise ValueError("Invalid tenant.")
    if kind == "typo3" and not re.fullmatch(TYPO3_BOARD, board):
        raise ValueError("Invalid careers sitemap board.")
    if kind == "suxess" and not re.fullmatch(SUXESS_BOARD, board):
        raise ValueError("Invalid 4suxess board.")
    if kind == "radancy" and (not board or not re.fullmatch(RADANCY_BOARD, board)):
        raise ValueError("Invalid Radancy board.")
    if kind == "phenom" and (not board or not re.fullmatch(PHENOM_BOARD, board)):
        raise ValueError("Invalid Phenom board.")
    if kind == "workday":
        try:
            validate_board(board, kind)
        except DomainError as error:
            raise ValueError("Invalid Workday board.") from error
    elif board and (
        (kind in LISTINGS or kind == "avature") != board.endswith("/")
        or (
            kind not in LISTINGS
            and kind not in ("avature", "phenom", "radancy", "suxess", "typo3")
            and "/" in board
        )
        or ".xn--" in board
        or (kind != "dvinci" and "/portal/" in board)
    ):
        raise ValueError("Board does not match the provider.")
    return kind, board


def destination_board(kind, board, region=None):
    """Distinguish Lever regions in reservations without changing the vendor's slug."""
    return f"eu:{board}" if kind == "lever" and region == "eu" else board


def site_terms() -> list[dict]:
    """Expose the same public policy fields in the directory and source schemas."""
    return [
        {"site": site, "name": name, "status": status, "note": note, "url": url}
        for site, name, status, note, url, _ in TERMS
    ]


class DirectoryBoard(Input):
    """A reviewed company board and its limit after filtering."""

    board: BoardName
    max_results: int = Field(default=100, ge=1, le=2000)


class SitemapBoard(DirectoryBoard):
    """The reviewed jobs sitemap and the HTML sections that supply the full ad."""

    sitemap: Annotated[str, Field(pattern=r"^/sitemap\.xml\?sitemap=jobs&cHash=[a-f0-9]{32}$")]
    sections: list[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]] = Field(
        min_length=1, max_length=10
    )


class LeverBoard(DirectoryBoard):
    """The same slug may belong to a different employer in Europe."""

    region: Literal["eu", "global"]


class WorkdayBoard(DirectoryBoard):
    """Verified offices in one vendor location facet, whose values combine with OR."""

    facet: Annotated[str, Field(pattern=r"^[Ll]ocation[A-Za-z0-9_]{0,72}$")]
    offices: dict[str, Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,120}$")]] = Field(
        max_length=20
    )


class PhenomBoard(DirectoryBoard):
    """The reviewed city labels sent to one public, localized search page."""

    board: Annotated[str, Field(max_length=250, pattern=f"^{PHENOM_BOARD}$")]
    offices: dict[
        str,
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=100)]],
            Field(min_length=1, max_length=6),
        ],
    ] = Field(max_length=20)


class RadancyBoard(DirectoryBoard):
    """Reviewed city routes from a Radancy board's sitemap."""

    board: Annotated[str, Field(max_length=250, pattern=f"^{RADANCY_BOARD}$")]
    offices: dict[str, Annotated[str, Field(max_length=200, pattern=f"^{OFFICE}$")]] = Field(
        max_length=20
    )
    copyright: str = Field(min_length=1, max_length=200)


class DirectoryEntry(Input):
    """A suggested source. Coverage describes the board as a whole."""

    key: DirectoryKey
    name: str = Field(min_length=1, max_length=200)
    kind: DirectoryKind
    config: (
        ArbeitnowConfig
        | LeverBoard
        | WorkdayBoard
        | PhenomBoard
        | RadancyBoard
        | SitemapBoard
        | DirectoryBoard
        | MapSearch
    )
    country: Country
    other_countries: dict[Country, list[str]] = Field(default_factory=dict, exclude_if=not_)
    cities: list[str] = Field(
        default=[],
        description="Where it hires. Empty for all over the country, also when chai does not know.",
    )
    office_ids: dict[str, int] = Field(default_factory=dict, exclude_if=not_)
    abroad: bool = Field(default=False, description="It also lists jobs outside the country.")
    local_board: bool = Field(default=False, exclude=True)
    also: list[str] = Field(default=[], description="Other words for a place that chai keeps.")
    industries: list[str]
    schedule: IntervalSchedule
    reviewed_on: date
    provenance: str = Field(min_length=1)
    terms: SiteTerms
    limitations: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_board(self):
        """Refuse a mismatched destination or a full feed with no city to filter on."""
        if self.country in self.other_countries or (
            self.kind == "arbeitnow" and self.other_countries
        ):
            raise ValueError("Invalid country coverage.")
        if (self.kind == "career_ops") != isinstance(self.config, MapSearch):
            raise ValueError("Only the Map takes searches.")
        if self.kind == "career_ops" and self.config.searches:
            raise ValueError("The directory cannot supply search words.")
        if self.other_countries:
            self.abroad = True
        if (self.kind in LISTINGS or self.kind in ("avature", "suxess", "typo3")) and not all(
            self.coverage.values()
        ):
            raise ValueError("Choose the cities to keep from the full feed.")
        if self.kind == "avature" and (
            set(self.office_ids) != {city for cities in self.coverage.values() for city in cities}
            or any(
                country_code(self.office_ids[city]) != code
                for code, cities in self.coverage.items()
                for city in cities
            )
        ):
            raise ValueError(
                "Avature needs a place ID in the right country for each reviewed city."
            )
        if (self.kind == "typo3") != isinstance(self.config, SitemapBoard):
            raise ValueError("Use the reviewed sitemap and ad sections for this board.")
        if (self.kind == "lever") != isinstance(self.config, LeverBoard):
            raise ValueError("Only Lever needs a region.")
        if (self.kind == "workday") != isinstance(self.config, WorkdayBoard) or (
            isinstance(self.config, WorkdayBoard)
            and (
                not all(self.coverage.values())
                or set(self.config.offices)
                != {city for cities in self.coverage.values() for city in cities}
            )
        ):
            raise ValueError("Workday needs one location facet value for each reviewed city.")
        if (self.kind == "radancy") != isinstance(self.config, RadancyBoard):
            raise ValueError("Invalid Radancy configuration.")
        if (self.kind == "phenom") != isinstance(self.config, PhenomBoard) or (
            isinstance(self.config, (PhenomBoard, RadancyBoard))
            and (
                self.other_countries
                or not self.cities
                or set(self.config.offices) != set(self.cities)
            )
        ):
            raise ValueError("Choose a search for every reviewed city in one country.")
        if isinstance(self.config, DirectoryBoard) and ":" in self.config.board:
            raise ValueError("Use a plain board name.")
        board_identity(*self.identity)
        return self

    @property
    def coverage(self):
        """The offices of one board, grouped by country."""
        return {self.country: self.cities, **self.other_countries}

    def selected(self, places: Places) -> Places:
        """Keep only countries where this board covers the requested area."""
        return {
            code: places[code]
            for code, offices in self.coverage.items()
            if code in places
            and (places[code] is None or not offices or not set(offices).isdisjoint(places[code]))
        }

    def _filters(self, country, cities):
        """Keep the original German settings when a board adds offices elsewhere."""
        offices = self.coverage[country]
        # Without a country, "cities" lets every town pass that is not among the large ones.
        if country != "DE" or (cities is not None and not set(offices) <= set(CITIES)):
            return {
                "countries": [country],
                "cities": sorted(offices if cities is None else cities),
                "locations": self.also,
            }
        if self.abroad:
            return {"locations": [*_ANYWHERE, *self.also], "cities": cities}
        # A single matching office already limits the board. No named offices means nationwide.
        if self.kind in ("ashby", "lever") or (cities is not None and len(offices) != 1):
            return {"cities": cities}
        return {}

    def resolve(self, places: Places, circles=()) -> dict:
        """Resolve the same reviewed settings for validation, creation and later releases."""
        selected = self.selected(places) if len(places) > 1 else places
        if isinstance(self.config, WorkdayBoard):
            offices = self.coverage
            cities = sorted(
                {
                    city
                    for code, wanted in self.selected(places).items()
                    for city in offices[code]
                    if wanted is None or city in wanted
                }
            )
            filters = {
                "only_cities": cities,
                "circles": [c.model_dump() for c in circles if country_code(c.id) in selected],
            }
            config = self.config.model_dump(include={"board", "max_results"})
            if cities:
                config["facets"] = {
                    self.config.facet: sorted({self.config.offices[city] for city in cities})
                }
            return resolve_source({"kind": self.kind, "config": config, "filters": filters})
        if self.kind == "avature":
            locations = [
                city
                for code, wanted in selected.items()
                for city in self.coverage[code]
                if wanted is None or city in wanted
            ]
            filters = {
                "countries": list(selected),
                "locations": locations,
                "office_ids": [self.office_ids[city] for city in locations],
            }
        elif self.kind in LISTINGS or self.kind in ("phenom", "radancy", "suxess", "typo3"):
            offices = self.coverage
            filters = {
                "only_cities": [
                    city
                    for code, wanted in selected.items()
                    for city in offices[code]
                    if wanted is None or city in wanted
                ]
            }
        else:
            choices = [self._filters(code, cities) for code, cities in selected.items()]
            filters = choices[0] if len(choices) == 1 else {"any_of": choices}
        if circles:
            if self.kind not in LISTINGS and self.kind not in (
                "avature",
                "phenom",
                "radancy",
                "suxess",
                "typo3",
            ):
                filters = {}
            filters["circles"] = [c.model_dump() for c in circles if country_code(c.id) in selected]
        if self.kind == "career_ops":
            return {"kind": self.kind, "config": {"filters": filters}}
        if self.kind in ("phenom", "radancy", "suxess", "typo3"):
            return {
                "kind": self.kind,
                "config": self.config.model_dump() | {"country": self.country, "filters": filters},
                "url": "",
            }
        return resolve_source(
            self.model_dump(include={"kind", "config"}) | {"filters": filters or None}
        )

    def collection_filters(self, filters: dict) -> dict:
        """Allow uncertainty when the watch covers all offices of a local board."""
        cities = filters.get("only_cities")
        if self.local_board and cities is not None and set(cities) == set(self.cities):
            return filters | {
                "office_points": [
                    point for city in self.cities for point in named_points(city, [self.country])
                ]
            }
        return filters

    @property
    def identity(self) -> tuple[str, str | None]:
        """Identify the destination independently of the release's label and defaults."""
        board = self.config.board if isinstance(self.config, DirectoryBoard) else None
        return self.kind, destination_board(self.kind, board, getattr(self.config, "region", None))


class SourceDirectory(Input):
    """Offline choices and their shared release revision."""

    revision: int = Field(ge=1)
    items: list[DirectoryEntry]
    uncovered: dict[Country, list[str]] = Field(default_factory=dict, exclude_if=not_)

    def cities(self) -> dict[str, set[str]]:
        """The cities that can be chosen, also those where only national employers hire."""
        result = {code: set(names) for code, names in self.uncovered.items()}
        for item in self.items:
            for code, names in item.coverage.items():
                result.setdefault(code, set()).update(names)
        if "DE" in result:
            result["DE"].update(CITIES)
        return result


def checked_directory(
    revision: int, items: list[dict | DirectoryEntry], *, uncovered=None
) -> SourceDirectory:
    """Check release identities and terms before using the explicit, offline adapter paths."""
    directory = SourceDirectory(revision=revision, items=items, uncovered=uncovered or {})
    keys, identities = set(), set()
    statuses = {
        "workday": "risk",
        "avature": "risk",
        "softgarden": "unverified",
        "workable": "unverified",
        "phenom": "unverified",
        "radancy": "unverified",
        "suxess": "unverified",
        "typo3": "risk",
    }
    for item in directory.items:
        terms = item.terms
        if (
            terms.site != item.kind
            or terms.status != statuses.get(item.kind, "ok")
            or terms.model_extra
            or not re.fullmatch(
                r"https://(?:[a-z0-9-]+\.)+[a-z]+/[a-zA-Z0-9./_-]+", terms.url or ""
            )
        ):
            raise ValueError(f"Missing or incompatible terms for {item.key}.")
        refuse_blocked_site(terms.url)
        if item.kind == "arbeitnow" and item.country != "DE":
            raise ValueError("Arbeitnow requires the Germany feed configuration.")
        identity = item.identity
        if item.key in keys or identity in identities:
            raise ValueError(f"Duplicate directory key or board for {item.key}.")
        keys.add(item.key)
        identities.add(identity)
        require_automatic_collection(item.kind)
        item.resolve(dict.fromkeys(item.coverage))
    return directory


# What all boards of a provider share. The boards themselves are in directory.json.
_PROVIDERS = {
    "radancy": {
        "schedule": {"minutes": 1440},
        "terms": next(row for row in site_terms() if row["site"] == "radancy"),
    },
    "typo3": {
        "schedule": {"minutes": 1440},
        "terms": next(row for row in site_terms() if row["site"] == "typo3"),
    },
    "suxess": {
        "schedule": {"minutes": 1440},
        "terms": next(row for row in site_terms() if row["site"] == "suxess"),
    },
    "workday": {
        "schedule": {"minutes": 1440},
        "terms": {
            "site": "workday",
            "name": "Workday",
            "status": "risk",
            "note": "Workday’s terms restrict automated reading. The site may block Chai.",
            "url": "https://www.workday.com/en-us/legal/site-terms.html",
        },
    },
    "avature": {
        "schedule": {"minutes": 60},
        "terms": next(row for row in site_terms() if row["site"] == "avature"),
    },
    "workable": {
        "schedule": {"minutes": 60},
        "terms": next(row for row in site_terms() if row["site"] == "workable"),
    },
    "softgarden": {
        "schedule": {"minutes": 60},
        "terms": next(row for row in site_terms() if row["site"] == "softgarden"),
    },
    "greenhouse": {
        "schedule": {"minutes": 30},
        "terms": {
            "site": "greenhouse",
            "name": "Greenhouse Job Board API",
            "status": "ok",
            "note": "Published jobs and offices are available without signing in. Rate limits apply.",
            "url": "https://docs.greenhouse.io/job-board.html",
        },
    },
    "personio": {
        "schedule": {"minutes": 30},
        "terms": {
            "site": "personio",
            "name": "Personio XML feed",
            "status": "ok",
            "note": "If the employer enables the XML feed, reading jobs requires no sign-in.",
            "url": "https://developer.personio.de/docs/retrieving-open-job-positions",
        },
    },
}


def _board(*, kind, board, reviewed_on, max_results=None, **shown):
    """Join one line of directory.json with what the boards of its provider share."""
    if isinstance(shown.get("cities"), dict):
        [(shown["country"], shown["cities"])] = shown["cities"].items()
    options = {} if max_results is None else {"max_results": max_results}
    if kind == "radancy":
        config = RadancyBoard(
            board=board, offices=shown.pop("offices"), copyright=shown.pop("copyright"), **options
        )
    elif kind == "typo3":
        config = SitemapBoard(
            board=board, sitemap=shown.pop("sitemap"), sections=shown.pop("sections"), **options
        )
    elif kind == "phenom":
        config = PhenomBoard(board=board, offices=shown.pop("offices"), **options)
    elif kind == "lever":
        config = LeverBoard(board=board, region=shown.pop("region"), **options)
    elif kind == "workday":
        config = WorkdayBoard(
            board=board, facet=shown.pop("facet"), offices=shown.pop("offices"), **options
        )
    else:
        config = DirectoryBoard(board=board, **options)
    key = f"{kind}-{board}"
    if kind in ("avature", "workday", "phenom", "radancy", "suxess", "typo3") or (
        kind == "softgarden" and board.endswith(".career.softgarden.de")
    ):
        key = f"{kind}-{hashlib.sha256(board.encode()).hexdigest()}"
    if kind == "phenom":
        provider = {
            "schedule": {"minutes": 1440},
            "terms": {
                "site": kind,
                "name": "Phenom",
                "status": "unverified",
                "note": "The employer’s robots.txt controls which pages Chai reads. Permission for automatic checks is unverified.",
                "url": f"https://{board.partition('/')[0]}/robots.txt",
            },
        }
    elif kind in ("lever", "ashby"):
        destination = destination_board(kind, board, getattr(config, "region", None))
        key = f"{kind}-{hashlib.sha256(destination.encode()).hexdigest()}"
        provider = {
            "schedule": {"minutes": 30},
            "terms": {
                "site": kind,
                "name": PROVIDERS[kind][0],
                "status": "ok",
                "note": PROVIDERS[kind][2],
                "url": "https://github.com/lever/postings-api"
                if kind == "lever"
                else "https://developers.ashbyhq.com/docs/public-job-posting-api",
            },
        }
    elif kind in LISTINGS:
        # A portal path is case-sensitive and may itself exceed the 80-character key limit.
        key = f"{kind}-{hashlib.sha256(board.encode()).hexdigest()}"
        provider = {
            "schedule": shown.pop("schedule", {"minutes": 30}),
            "terms": {
                "site": kind,
                "name": "d.vinci" if kind == "dvinci" else "SuccessFactors",
                "status": "ok",
                "note": "chai checks the site’s robots.txt before reading the public list of jobs.",
                "url": f"https://{board.partition('/')[0]}/robots.txt",
            },
        }
    else:
        provider = _PROVIDERS[kind]
    return DirectoryEntry(
        key=key,
        kind=kind,
        config=config,
        reviewed_on=date.fromisoformat(reviewed_on),
        country=shown.pop("country", "DE"),
        **provider,
        **shown,
    )


def read_boards(text: str) -> list[DirectoryEntry]:
    """Read the lines of directory.json. A wrong one is shown whole."""
    boards = []
    for line in json.loads(text):
        try:
            boards.append(_board(**line))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Wrong line in directory.json: {line}") from error
    return boards


_boards = read_boards(Path(__file__).with_name("directory.json").read_text(encoding="utf-8"))

# Increment the revision whenever the options or their defaults change, here or in
# directory.json. chai compares each running source with this list and stops one that differs.
DIRECTORY = checked_directory(
    revision=22,
    items=[
        {
            "key": "arbeitnow-de",
            "name": "Arbeitnow Germany",
            "kind": "arbeitnow",
            "config": {"max_pages": 2},
            "country": "DE",
            "industries": [],
            "schedule": {"minutes": 60},
            "reviewed_on": date(2026, 12, 21),
            "provenance": "Offline review of chai's Arbeitnow collector and site policy.",
            "terms": next(row for row in site_terms() if row["site"] == "arbeitnow"),
            "limitations": (
                "Only the newest two pages are checked. Older jobs can be missed. "
                "Remote jobs and jobs with an unknown location may be outside Germany."
            ),
        },
        {
            "key": "career-ops",
            "name": "career-ops Map",
            "kind": "career_ops",
            "config": MapSearch(destination=MAP_URL, days=14, searches=[]),
            "country": "DE",
            "other_countries": {
                code: [] for board in _boards for code in board.coverage if code != "DE"
            },
            "industries": [],
            "schedule": {"minutes": 1440},
            "reviewed_on": date(2026, 12, 31),
            "provenance": "https://career-ops.org/map",
            "terms": {
                "site": "career_ops",
                "name": "career-ops Map",
                "status": "ok",
                "note": "The Map receives search words, work country, date and ad numbers.",
                "url": "https://career-ops.org/privacy",
            },
            "limitations": "Sends your search words and city to mcp.career-ops.org.",
        },
        *_boards,
    ],
)
