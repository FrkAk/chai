"""Source resolution: detecting a board from a URL and validating a source's configuration."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

from pydantic import ValidationError

from ...addresses import clean_address
from ...errors import DomainError
from .. import places
from ..collectors import (
    arbeitnow as arbeitnow_collector,
    company as company_collectors,
    google_careers,
    hnhiring as hnhiring_collector,
    sites as sites_collector,
)
from ..collectors.catalog import AVATURE_BOARD, COMPANY_ADAPTERS
from ..collectors.policy import address_kind, require_known_address, waits_for_owner
from .models import RSSConfig
from .network import feed_url, fetch_bytes, public_url

# Oracle's recruiting pages are at <customer>.fa.oraclecloud.com, or with a data center (us2,
# em3) or "ocs" after "fa". Anybody can put content on other hosts of Oracle's cloud.
ORACLE_HOST = r"[a-z0-9-]+\.fa(?:\.[a-z]{2,3}\d{0,2})?\.oraclecloud\.com"
DVINCI_HOST = re.compile(
    r"(?!(?:www|static|api|cdn)\.)[a-z0-9-]+\.dvinci(?:-hr\.com|-easy\.com|\.de)"
)

# Recruitee can name its file host inside a stylesheet embedded in the page.
RECRUITEE_FILES = re.compile(r"//(?:[a-z0-9-]+\.)*recruiteecdn\.com/", re.IGNORECASE)
SUCCESSFACTORS_FILES = re.compile(
    r"(?:https:)?//rmkcdn\.successfactors\.com/", re.IGNORECASE | re.ASCII
)


class _CareersPage(HTMLParser):
    """Collect board links and file hosts without opening them."""

    def __init__(self):
        """Start outside the page title."""
        super().__init__()
        self.links = []
        self.svg_depth = 0
        self.dvinci = self.successfactors = self.in_title = False
        self.login_title = self.access_check = self.jobs = False

    def handle_starttag(self, tag, attrs):
        """Check actual resource addresses and stop at a login form or CAPTCHA."""
        values = dict(reversed(attrs))
        if (tag == "meta" and values.get("name") == "dvinciVersion") or (
            values.get("ng-app") == "dvinci.apps.Dvinci"
        ):
            self.dvinci = True
        if tag == "svg":
            self.svg_depth += 1
        if tag == "title" and not self.svg_depth:
            self.in_title = True
        if tag in ("a", "iframe", "script"):
            target = values.get("href") or values.get("src")
            if target:
                self.links.append(target)
                if tag == "a" and "/job/" in target:
                    self.jobs = True
        # A company logo, favicon or ordinary link can appear on unrelated pages.
        asset = values.get("src") if tag == "script" else None
        if tag == "link" and "stylesheet" in (values.get("rel") or "").lower().split():
            asset = values.get("href")
        if asset and SUCCESSFACTORS_FILES.match(asset):
            self.successfactors = True
        if (
            (
                tag == "input"
                and "hidden" not in values
                and (values.get("type") or "").lower() == "password"
            )
            or (tag == "iframe" and "captcha" in (values.get("src") or "").lower())
            or {"g-recaptcha", "h-captcha", "cf-turnstile"}.intersection(
                (values.get("class") or "").split()
            )
        ):
            self.access_check = True

    def handle_endtag(self, tag):
        """A sign-in link outside the page title is common on public boards."""
        if tag == "svg" and self.svg_depth:
            self.svg_depth -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        """Recognize a refusal that arrived with HTTP 200."""
        if self.in_title and access_message(data[:512]):
            self.login_title = True


def access_message(text, *, redirect=False):
    """Recognize access checks, including sign-in endpoints only in redirects."""
    pattern = r"captcha|access denied|sign ?in|log in|login|verify you are human|just a moment"
    if redirect:
        pattern += r"|sso|oauth2?|openid|saml|auth"
    return re.search(rf"\b({pattern})\b", text, re.IGNORECASE)


def automatic_collection_supported(kind):
    adapter = COMPANY_ADAPTERS.get(kind)
    return adapter is None or adapter.description_mode != "metadata"


def require_automatic_collection(kind):
    if not automatic_collection_supported(kind):
        raise DomainError(
            422,
            "source_description_unavailable",
            f"{kind.title()} lists jobs without the full job descriptions. Choose another source for automatic checks or paste the full job description yourself.",
        )


def require_started(source) -> None:
    """Refuse an agent's check of a source whose typed address the owner has not started.

    Only the owner can enable such a source, so an enabled one has its owner's yes.
    """
    if not source["enabled"]:
        require_known_address(address_kind(source))


def _dvinci_board(site):
    """The public page may abbreviate a named /portal/ as /de/p/ or /p/."""
    match = re.match(r"^/(?:[a-z]{2}/)?(?:portal|p)(?:/([^/]*))?(?:/|$)", site.path)
    if not match:
        return f"{site.hostname}/"
    if not match[1]:
        raise unclear_page()
    return f"{site.hostname}/portal/{match[1]}/"


def detect_source(url: str) -> dict:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.split("/") if part]
    query = parse_qs(parsed.query)
    kind, board, region, facets = None, None, "global", {}
    if host == "www.google.com" and parsed.path.startswith(google_careers.APPLICATIONS):
        return {
            "kind": "google_careers",
            "config": {"board": "google"},
            "url": google_careers.search_url(url),
        }
    match = re.fullmatch(rf"({AVATURE_BOARD})SearchJobs(?:/[^/]+)?/?", host + parsed.path)
    if match and parsed.scheme == "https" and parsed.netloc == host and not parsed.fragment:
        return {"kind": "avature", "config": {"board": match[1]}, "url": url}
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        kind = "greenhouse"
        board = query.get("for", [None])[0] if "embed" in parts else (parts[0] if parts else None)
    elif host == "boards-api.greenhouse.io" and len(parts) >= 3 and parts[:2] == ["v1", "boards"]:
        kind, board = "greenhouse", parts[2]
    elif host in ("jobs.lever.co", "jobs.eu.lever.co"):
        kind, board = "lever", parts[0] if parts else None
        region = "eu" if ".eu." in host else "global"
    elif (
        host in ("api.lever.co", "api.eu.lever.co")
        and len(parts) >= 3
        and parts[:2] == ["v0", "postings"]
    ):
        kind, board = "lever", parts[2]
        region = "eu" if ".eu." in host else "global"
    elif host == "jobs.ashbyhq.com":
        kind, board = "ashby", parts[0] if parts else None
    elif (
        host == "api.ashbyhq.com" and len(parts) >= 3 and parts[:2] == ["posting-api", "job-board"]
    ):
        kind, board = "ashby", parts[2]
    elif re.fullmatch(r"[a-z0-9-]+\.recruitee\.com", host):
        kind, board = "recruitee", host.removesuffix(".recruitee.com")
    elif DVINCI_HOST.fullmatch(host) or parsed.path.endswith("/jobPublication/list.json"):
        kind, board = "dvinci", _dvinci_board(parsed)
    elif re.fullmatch(r"[a-z0-9-]+\.career\.softgarden\.de", host):
        kind, board = "softgarden", host
    elif re.fullmatch(r"[a-z0-9-]+\.softgarden\.io", host):
        kind, board = "softgarden", host.split(".")[0]
    elif host.endswith((".jobs.personio.de", ".jobs.personio.com")):
        kind, board = "personio", host.split(".jobs.personio.")[0]
    elif host.endswith(".teamtailor.com"):
        kind, board = "teamtailor", host.removesuffix(".teamtailor.com")
    elif host == "apply.workable.com" and parts:
        kind, board = "workable", parts[0]
    elif host.endswith(".breezy.hr"):
        kind, board = "breezy", host.removesuffix(".breezy.hr")
    elif host.endswith(".bamboohr.com"):
        kind, board = "bamboohr", host.removesuffix(".bamboohr.com")
    elif host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and parts:
        kind, board = "smartrecruiters", parts[0]
    elif host == "ats.rippling.com" and parts:
        kind, board = "rippling", parts[0]
    elif host == "join.com" and len(parts) >= 2 and parts[0] == "companies":
        kind, board = "joincom", parts[1]
    elif re.fullmatch(r"[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com", host) and parts:
        site = (
            parts[1]
            if re.fullmatch(r"[a-z]{2}-[A-Z]{2}", parts[0]) and len(parts) > 1
            else parts[0]
        )
        kind, board = "workday", host + "/" + site
        # A board URL filtered on the site carries its facets: ?locationHierarchy1=<id>.
        facets = {
            key: values
            for key, values in query.items()
            if re.fullmatch(r"[A-Za-z0-9_]{1,80}", key)
            and all(re.fullmatch(r"[A-Za-z0-9_-]{1,120}", value) for value in values)
        }
    elif re.fullmatch(ORACLE_HOST, host) and "sites" in parts:
        index = parts.index("sites") + 1
        if len(parts) > index:
            kind, board = "oracle", host + "/" + parts[index]
    # The product's own site is no customer's board: many pages link to it in their footer.
    if not kind or not board or board == "www":
        raise DomainError(
            422,
            "unsupported_source",
            "Chai could not recognize this job page. Paste the address of the company’s list of jobs or choose RSS.",
        )
    validate_board(board, kind)
    config = {"board": board}
    if COMPANY_ADAPTERS[kind].region:
        config["region"] = region
    if kind == "workday" and facets:
        config["facets"] = facets
    return {"kind": kind, "config": config, "url": url}


def validate_board(board: str, kind=None):
    pattern = r"[A-Za-z0-9_.-]{1,120}"
    if kind == "google_careers":
        pattern = r"google"
    elif kind == "softgarden":
        pattern = r"(?!www(?:\.|$))[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(?:\.career\.softgarden\.de)?"
    elif kind == "workday":
        pattern = r"[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com/[A-Za-z0-9_-]{1,120}"
    elif kind == "oracle":
        pattern = ORACLE_HOST + r"/[A-Za-z0-9_-]{1,120}"
    elif kind in ("suxess", "typo3"):
        from ..collectors.career_sitemap import SUXESS_BOARD, TYPO3_BOARD

        pattern = TYPO3_BOARD if kind == "typo3" else SUXESS_BOARD
    elif kind == "radancy":
        from ..collectors.radancy import BOARD

        pattern = BOARD
    elif kind == "phenom":
        from ..collectors.phenom import BOARD

        pattern = BOARD
    elif kind == "dvinci":
        pattern = r"(?=.{1,250}$)[a-z0-9-]+(?:\.[a-z0-9-]+)+/(?:portal/[a-zA-Z0-9_-]{1,120}/)?"
    elif kind == "successfactors":
        pattern = r"(?=.{1,250}$)[a-z0-9-]+(?:\.[a-z0-9-]+)+/"
    elif kind == "avature":
        pattern = rf"(?=.{{1,250}}$){AVATURE_BOARD}"
    elif kind == "recruitee":
        # A board's name, or the host of the company's own domain with a slash.
        pattern = r"[A-Za-z0-9_-]{1,120}|(?=.{1,250}$)[a-z0-9-]+(?:\.[a-z0-9-]+)+/"
        if isinstance(board, str) and re.fullmatch(r"[^/]*\.[^/]*", board):
            raise named_host()
    if not isinstance(board, str) or not re.fullmatch(pattern, board):
        raise DomainError(
            422,
            "invalid_board",
            "Check the job page address. The board name in config.board may be missing, too long or contain characters chai cannot use.",
        )


def named_host():
    """The refusal of a host as the name of a board."""
    return DomainError(
        422,
        "invalid_board",
        "Chai finds a list of jobs on a company's own domain by itself. Add a source with the address of its careers page (url) instead of the name of a board.",
    )


def unclear_page():
    """The refusal of a careers page that names no board, or several."""
    return DomainError(
        422,
        "unsupported_source",
        "This page does not lead to one list of jobs that chai can read. Open their list in your browser and paste its address.",
    )


def _page_board(url: str) -> dict:
    """The one board that the careers page at ``url`` links to, embeds or is itself."""
    landed = []
    page = fetch_bytes(url, cut=True, landed=landed).decode("utf-8", errors="replace")
    if landed[0] != feed_url(url):
        url = landed[0]
    site = urlsplit(feed_url(url))
    parser = _CareersPage()
    parser.feed(page)
    found = {}
    for target in dict.fromkeys(parser.links):
        try:
            board = detect_source(urljoin(url, target))
        except DomainError, ValueError:  # ValueError: a link that is no address
            continue
        if board["kind"] == "dvinci":
            host = board["config"]["board"].partition("/")[0]
            if host != site.hostname and not DVINCI_HOST.fullmatch(host):
                raise unclear_page()
        found[(board["kind"], board["config"]["board"], board["config"].get("region"))] = board
    protected = parser.successfactors or parser.dvinci or any(key[0] == "dvinci" for key in found)
    if protected and (parser.login_title or (parser.access_check and not parser.jobs)):
        raise DomainError(
            422, "provider_access", "This site asks for a sign-in or an access check."
        )
    signs = {"recruitee": RECRUITEE_FILES.search(page), "successfactors": parser.successfactors}
    for kind, recognized in signs.items():
        if not recognized or any(key[0] == kind for key in found):
            continue
        found[kind, site.hostname, None] = {
            "kind": kind,
            "config": {"board": f"{site.hostname}/"},
            "url": url,
        }
    if parser.dvinci:
        board = _dvinci_board(site)
        validate_board(board, "dvinci")
        found["dvinci", board, None] = {"kind": "dvinci", "config": {"board": board}, "url": url}
    if len(found) != 1:
        raise unclear_page()
    return next(iter(found.values()))


def source_circles(filters):
    """Resolve saved IDs against the installed data before making a request."""
    try:
        return [
            places.place(circle["id"]) | {"km": circle["km"]}
            for circle in filters.get("circles") or []
        ]
    except ValueError as error:
        raise DomainError(
            422, "city", "Chai could not find a chosen city. Choose it again in Sources."
        ) from error


def resolve_source(value: dict, unopened=False) -> dict:
    """The kind, configuration and address of a source.

    Reads a careers page that is on no known board to find its board, and looks a feed's
    host up. Both wait for an agent, and with ``unopened`` (a source that stays paused)
    for everybody: the page keeps the kind ``auto`` until the owner starts it.
    """
    kind, config, url = (
        value.get("kind", "auto"),
        dict(value.get("config") or {}),
        clean_address(value.get("url") or ""),
    )
    if kind in ("phenom", "radancy", "suxess", "typo3"):
        raise DomainError(422, "managed_source", "Choose this board under Reviewed sources.")
    filters = value.get("filters") or {}
    if source_circles(filters):
        filters = {**filters, "locations": []}
    if kind == "auto":
        try:
            resolved = detect_source(url)
        except DomainError as error:
            if (
                not url
                or urlsplit(url).path.endswith("/jobPublication/list.json")
                or error.code == "google_careers_address"
            ):
                raise
            resolved = None
        if not resolved or address_kind(resolved) == "manual":
            if unopened or waits_for_owner(kind):
                feed_url(url)
                return {"kind": kind, "config": {"url": url, "filters": filters}, "url": url}
            if not resolved:
                resolved = _page_board(url)
        kind, config = resolved["kind"], {**config, **resolved["config"]}
        url = resolved["url"]
    elif kind == "sites":
        cls = sites_collector.SitesConfig
        try:
            config = cls.model_validate(
                {key: val for key, val in config.items() if key not in ("url", "filters")}
            ).model_dump()
            if "arbeitsagentur" not in config["providers"]:
                del config["radius_km"]
        except ValidationError as error:
            raise DomainError(
                422,
                "source_config",
                "Check the search settings and correct any missing or invalid values.",
                error.errors(include_url=False, include_context=False),
            ) from error
    elif kind == "rss":
        url = url or config.get("url", "")
        try:
            config = RSSConfig.model_validate(
                {
                    **{key: val for key, val in config.items() if key not in ("url", "filters")},
                    "url": url,
                }
            ).model_dump()
        except ValidationError as error:
            raise DomainError(
                422,
                "source_config",
                "Check the RSS feed settings and correct any missing or invalid values.",
                error.errors(include_url=False, include_context=False),
            ) from error
        url = clean_address(url)
        (feed_url if unopened or waits_for_owner(kind) else public_url)(url)
    elif kind in ("hnhiring", "arbeitnow"):
        url = ""
        model, name = (
            (hnhiring_collector.HNHiringConfig, "HN Who is hiring")
            if kind == "hnhiring"
            else (arbeitnow_collector.ArbeitnowConfig, "Arbeitnow")
        )
        try:
            config = model.model_validate(
                {key: val for key, val in config.items() if key not in ("url", "filters")}
            ).model_dump()
        except ValidationError as error:
            raise DomainError(
                422,
                "source_config",
                f"Check the {name} settings and correct any missing or invalid values.",
                error.errors(include_url=False, include_context=False),
            ) from error
    else:
        if not config.get("board") and url:
            resolved = detect_source(url)
            if resolved["kind"] != kind:
                raise DomainError(
                    422,
                    "source_mismatch",
                    "This address does not match the source type you chose. Check the address or choose another type.",
                )
            config.update(resolved["config"])
    if kind == "google_careers":
        url = google_careers.search_url(url)
    if kind not in ("sites", "rss", "hnhiring", "arbeitnow"):
        validate_board(config.get("board", ""), kind)
        if kind in ("dvinci", "successfactors") and url:
            site = urlsplit(feed_url(url))
            board = _dvinci_board(site) if kind == "dvinci" else f"{site.hostname}/"
            if site.scheme != "https" or site.port not in (None, 443) or board != config["board"]:
                raise unclear_page()
        if config.get("region", "global") not in ("global", "eu"):
            raise DomainError(
                422,
                "invalid_region",
                "For the Lever region, use eu if the job page is on jobs.eu.lever.co. Otherwise use global.",
            )
        try:
            config = (
                company_collectors.config_model(kind)
                .model_validate(
                    {key: val for key, val in config.items() if key not in ("url", "filters")}
                )
                .model_dump()
            )
        except ValidationError as error:
            raise DomainError(
                422,
                "source_config",
                "Check the job page settings and correct any missing or invalid values.",
                error.errors(include_url=False, include_context=False),
            ) from error
    config["url"] = url
    config["filters"] = (
        filters
        or config.get("filters")
        or {"titles": [], "locations": [], "exclude_titles": [], "exclude_companies": []}
    )
    return {"kind": kind, "config": config, "url": url}
