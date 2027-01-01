"""One transactional HTTP gate for scheduled, manual and preview acquisition.

Requests share one configurable spacing and durable server cooldowns.
Attempts count even when transport fails. Internal batches yield the worker;
Arbeitsagentur also has a daily limit. A demo workspace
closes the gate (``ProviderStore.closed``), recovery holds it (settings ``recovery``)
and the owner can pause it (settings ``automation``): every request is then refused
with the reason before its address is checked or resolved. Recovery after an unproven
stop (``COLLECTING``) leaves public collection running: the worker's and the owner's own
requests. It holds an agent token's requests and the workers that ask ``hold()`` without
collection (CV preparation).

An agent token never makes chai open an address somebody typed (``require_known_address``).
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from ...actors import current_actor, require_owner
from ...common import check_version, encode, now
from ...errors import DomainError, missing, providers_closed
from ...store import events
from ...store.operations import COLLECTING, withdrawal
from .catalog import COMPANY_KINDS
from .pinning import TRANSFER_SECONDS, feed_url, no_route, pin_session, remaining

REQUEST_BATCH_SIZE = 40
MAP_URL = "https://mcp.career-ops.org/mcp"
# The longest pause a server's Retry-After imposes; a longer one is read as a day.
MAX_RETRY_AFTER = 86400

PROVIDERS = {
    **{
        kind: (
            {
                "successfactors": "SuccessFactors",
                "dvinci": "d.vinci",
                "google_careers": "Google Careers",
                "suxess": "4suxess",
                "typo3": "Career sitemap",
            }.get(kind, kind.title()),
            "company",
            "Public company board; bounded listing and detail requests.",
        )
        for kind in COMPANY_KINDS
    },
    "eleman": ("Eleman.net", "search", "Public search and job pages in Türkiye."),
    "kariyer": ("Kariyer.net", "search", "Public search and job pages in Türkiye."),
    "arbeitsagentur": (
        "Arbeitsagentur",
        "search",
        "Public search and job pages, up to 25 visits a day.",
    ),
    "linkedin": ("LinkedIn", "search", "Public search and full job details."),
    "indeed": ("Indeed", "search", "Public search in supported countries."),
    "glassdoor": (
        "Glassdoor",
        "search",
        "Search, location lookup and job details in batches.",
    ),
    "rss": ("RSS / Atom", "feed", "Explicit feed URL; locations absent from feeds remain unknown."),
    "hnhiring": (
        "HN Who is hiring",
        "feed",
        "Latest monthly Hacker News thread through the HN Algolia API; one job per top comment.",
    ),
    "arbeitnow": (
        "Arbeitnow",
        "feed",
        "Newest pages of the Arbeitnow job board API; German jobs, personal use with attribution.",
    ),
    "sitemap": (
        "Careers sitemap",
        "preview",
        "Preview only. Check robots.txt, one sitemap and up to three job pages.",
    ),
    "manual": (
        "Manual URL / board detection",
        "manual",
        "Public URL import and explicit ATS board detection.",
    ),
}

# What the terms of a job site allow, where they were read: ok (on conditions), risk,
# unverified, or blocked (no provider, and the gate refuses its host). Each with one
# sentence, where known the terms' address, and for a blocked site its host.
TERMS = [
    (
        "radancy",
        "Radancy",
        "unverified",
        "Munich Re allows personal, noncommercial use with a copyright notice. Permission for automatic checks is unverified.",
        "https://www.munichre.com/en/general/legal-notice.html",
        None,
    ),
    (
        "typo3",
        "BWI careers",
        "risk",
        "BWI’s career site restricts copying. Automatic checks save a copy of each matching ad.",
        "https://www.bwi.de/nutzungsbedingungen",
        None,
    ),
    (
        "suxess",
        "4suxess",
        "unverified",
        "Chai could not read the employer’s terms. Permission for automatic checks is unverified.",
        "https://www.eon.com/de/agb.html",
        None,
    ),
    (
        "google_careers",
        "Google Careers",
        "ok",
        "Google’s terms forbid automated access that goes against its robots.txt rules.",
        "https://policies.google.com/terms",
        None,
    ),
    (
        "workable",
        "Workable",
        "unverified",
        "Workable lets applicants read ads, but its terms do not say whether automatic checks are allowed.",
        "https://jobs.workable.com/terms",
        None,
    ),
    (
        "softgarden",
        "Softgarden",
        "unverified",
        "Softgarden lets applicants read ads, but its terms do not say whether every employer allows automatic checks.",
        "https://softgarden.com/en/terms/",
        None,
    ),
    (
        "avature",
        "Avature",
        "risk",
        "Some Avature sites, including Siemens, restrict automated reading.",
        "https://www.siemens.com/en-us/terms-of-use/",
        None,
    ),
    (
        "linkedin",
        "LinkedIn",
        "risk",
        "LinkedIn's User Agreement forbids scraping, and LinkedIn may block these searches.",
        "https://www.linkedin.com/legal/user-agreement",
        None,
    ),
    (
        "indeed",
        "Indeed",
        "risk",
        (
            "Indeed's terms do not allow programs to read its site without permission, and it "
            "may block these searches."
        ),
        None,
        None,
    ),
    (
        "glassdoor",
        "Glassdoor",
        "risk",
        "Glassdoor is read by a scraper its terms may not allow, and it may block these searches.",
        None,
        None,
    ),
    (
        "arbeitnow",
        "Arbeitnow",
        "ok",
        "Free for personal, non-commercial use with a link back to Arbeitnow.",
        "https://www.arbeitnow.com/terms",
        None,
    ),
    (
        "eleman",
        "Eleman.net",
        "risk",
        "Chai reads public ads without signing in. The site may limit or block these checks.",
        "https://www.eleman.net/site_kullanim_sartlari.php",
        None,
    ),
    (
        "kariyer",
        "Kariyer.net",
        "risk",
        "Chai reads public ads without signing in. The site may limit or block these checks.",
        "https://www.kariyer.net/veri-politikamiz/hizmet-sozlesmesi",
        None,
    ),
    (
        "arbeitsagentur",
        "Arbeitsagentur",
        "risk",
        "Arbeitsagentur forbids automatic reading and may block your internet address, in which case chai stops.",
        "https://www.arbeitsagentur.de/nutzungsbedingungen",
        None,
    ),
    (
        None,
        "StepStone",
        "blocked",
        "Its terms forbid scraping, bots and scripts, so chai never opens its pages.",
        "https://www.stepstone.de/wp-content/uploads/2025/11/Nutzungsbedingungen_Stepstone_06.11.2025.pdf",
        "stepstone.de",
    ),
]


def refuse_blocked_site(url: str) -> None:
    """Refuse ``url`` when it is on a job site whose terms forbid automated reading.

    The host or one of its subdomains matches: ``www.stepstone.de`` is StepStone,
    ``stepstone.de.example.com`` is not.
    """
    host = (urlsplit(url).hostname or "").rstrip(".")
    for _, name, status, _, _, blocked in TERMS:
        if status == "blocked" and (host == blocked or host.endswith("." + blocked)):
            raise DomainError(
                422,
                "blocked_site",
                f"The terms of {name} forbid automated reading, so chai does not open "
                "its pages. Paste the posting text instead.",
                {"site": name},
            )


# Source kinds and providers whose address somebody typed: a feed, a careers page not yet
# recognized (``auto``), a sitemap, any other page. chai builds the others' addresses itself.
TYPED_ADDRESS = ("auto", "manual", "rss", "sitemap", "google_careers")
STARTED_BY_OWNER = "it waits, paused, until the owner starts it under Jobs, Where jobs come from."


def address_kind(source) -> str:
    """The kind that decides whether only the owner may start this source.

    A company board that ends in a slash is a host, the company's own domain. A dot alone is
    no sign of it: such a name can be saved from a time when it was read at recruitee.com.
    """
    if source["kind"] == "sites":
        for site in ("arbeitsagentur", "eleman", "kariyer"):
            if site in source["config"].get("providers", []):
                return site
    typed = source["kind"] in COMPANY_KINDS and source["config"].get("board", "").endswith("/")
    return "manual" if typed else source["kind"]


def waits_for_owner(kind: str) -> bool:
    """Whether the current caller is an agent and may not have chai open this kind's address.

    An agent reads ads of strangers. One that fools it can put what it knows of the
    person into an address.
    """
    return (
        kind in TYPED_ADDRESS or kind in ("arbeitsagentur", "eleman", "kariyer")
    ) and current_actor().is_agent


def require_known_address(kind: str) -> None:
    """Require the owner for a typed address or a search with an access warning."""
    if kind == "eleman":
        require_owner("start an Eleman.net search")
    if kind == "kariyer":
        require_owner("start a Kariyer.net search")
    if kind == "arbeitsagentur":
        require_owner("start an Arbeitsagentur search")
    if waits_for_owner(kind):
        raise DomainError(
            403,
            "address_waits",
            "Chai opens a typed address only for the owner. Save it as a source: "
            + STARTED_BY_OWNER,
            {"kind": kind},
        )


def check_redirect(current: str, target: str, *, allow_move=False) -> bool:
    """Report a change of origin for plain reads. Keep searches on their original site."""
    if urlsplit(current)[:2] == urlsplit(target)[:2]:
        return False
    if not allow_move:
        raise DomainError(
            422, "provider_redirect", "This search leads to another site. Check the address."
        )
    return True


def provider_for_url(value: str) -> str:
    """Choose the same provider gate for a known public board/posting host."""
    page = urlsplit(value)
    host = (page.hostname or "").rstrip(".")
    if host == "www.google.com" and page.path.rstrip("/") in (
        "/about/careers/applications/jobs",
        "/about/careers/applications/jobs/results",
    ):
        return "google_careers"
    # Country sites use addresses like .de, .co.uk and .com.au.
    site = re.search(
        r"(?:^|\.)(linkedin|indeed|glassdoor|arbeitnow)\.(?:com|(?:com?\.)?[a-z]{2})$", host
    )
    if site:
        return site[1]
    suffixes = {
        "softgarden.io": "softgarden",
        "avature.net": "avature",
        "career.softgarden.de": "softgarden",
        "greenhouse.io": "greenhouse",
        "lever.co": "lever",
        "ashbyhq.com": "ashby",
        "dvinci-hr.com": "dvinci",
        "dvinci.de": "dvinci",
        "dvinci-easy.com": "dvinci",
        "recruitee.com": "recruitee",
        "jobs.personio.de": "personio",
        "jobs.personio.com": "personio",
        "teamtailor.com": "teamtailor",
        "workable.com": "workable",
        "breezy.hr": "breezy",
        "bamboohr.com": "bamboohr",
        "eleman.net": "eleman",
        "kariyer.net": "kariyer",
        "arbeitsagentur.de": "arbeitsagentur",
        "smartrecruiters.com": "smartrecruiters",
        "rippling.com": "rippling",
        "myworkdayjobs.com": "workday",
        "oraclecloud.com": "oracle",
        "join.com": "joincom",
    }
    return next(
        (
            provider
            for suffix, provider in suffixes.items()
            if host == suffix or host.endswith("." + suffix)
        ),
        "manual",
    )


class ProviderPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    min_interval_seconds: float = Field(default=5.0, ge=0, le=3600)


class ProviderPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=1)
    enabled: bool | None = None
    min_interval_seconds: float | None = Field(default=None, ge=0, le=3600)


def iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, UTC).isoformat(timespec="microseconds")


def epoch(value) -> float:
    return datetime.fromisoformat(value).timestamp() if value else 0.0


def daily_limit_until(provider, runtime):
    """The Map uses a UTC day. Arbeitsagentur counts the last 24 hours."""
    visits = runtime.get("events", [])
    if provider == "career_ops" and len(visits) >= 7:
        return (visits[-7] // 86400 + 1) * 86400
    return visits[-25] + 86400 if provider == "arbeitsagentur" and len(visits) >= 25 else 0


def end_map_day(conn, moment):
    """Keep a Map pause or a spent lookup beyond the lifetime of the checkpoint."""
    tomorrow = iso((moment // 86400 + 1) * 86400)
    conn.execute(
        "UPDATE providers SET runtime=json_set(runtime,'$.cooldown_until',"
        "max(?,coalesce(json_extract(runtime,'$.cooldown_until'),''))) WHERE id='career_ops'",
        (tomorrow,),
    )


def retry_after(value: str | None, moment: float) -> float | None:
    """When a server's ``Retry-After`` lets the next request go, at most a day ahead."""
    if not value:
        return None
    try:
        seconds = float(value)
        if not 0 <= seconds < float("inf"):
            return None
    except TypeError, ValueError:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            seconds = max(0.0, parsed.timestamp() - moment)
        except ValueError, TypeError, OverflowError:
            return None
    return moment + min(seconds, MAX_RETRY_AFTER)


def deferred_message(provider, reason, next_run_at=None):
    """Why a provider's request waits, in words a person reads (on Where jobs come from, and to agents).

    A time is given as HH:MM UTC; the dashboard shows it in the viewer's time zone.
    """
    if provider == "career_ops":
        return "The career-ops Map is waiting. Chai will try again later."
    name, kind, _ = PROVIDERS[provider]
    until = (
        f"until {datetime.fromisoformat(next_run_at).astimezone(UTC):%H:%M} UTC "
        if next_run_at
        else ""
    )
    if reason == "daily_limit":
        return f"{name} has had 25 visits in a day. Chai waits {until}before the next one."
    if reason == "network_unavailable":
        return (
            "Chai could not reach this source. The site or your internet connection may be "
            "down. Chai tries again."
        )
    if reason == "provider_cooldown":
        if kind == "search":
            return (
                f"{name} refused this request from your network; chai waits {until}"
                "and tries again. Careers pages are not affected."
            )
        return f"{name} asked chai to slow down; it waits {until}and tries again."
    if reason == "provider_interval":
        return f"{name} was asked a moment ago; chai waits {until}to space its requests."
    if reason == "collection_batch":
        return f"{name}: this check continues in its next batch of requests."
    # provider_paused keeps its words: queued work is found again by them (runs.py).
    return f"{name}: {reason.replace('_', ' ')}."


def access_error(reason):
    """Tell the person how to lift the site's pause."""
    return DomainError(
        422, "provider_access", reason + " Press Resume in Settings, Job sites and version."
    )


class ProviderDeferred(DomainError):
    def __init__(self, provider, reason, next_run_at=None):
        super().__init__(
            429,
            reason,
            deferred_message(provider, reason, next_run_at),
            {"provider": provider, "next_run_at": next_run_at},
        )
        self.provider = provider
        self.next_run_at = next_run_at


class ProviderStore:
    def __init__(self, db):
        self.db = db
        # Set only by demo mode: no request leaves, whatever the policy says.
        self.closed = False
        with db.transaction() as connection:
            # The Map has its own cooldown but no public provider controls.
            for provider in (*PROVIDERS, "career_ops"):
                policy = ProviderPolicy().model_dump()
                connection.execute(
                    "INSERT OR IGNORE INTO providers(id,policy,runtime,updated_at) VALUES(?,?,?,?)",
                    (provider, encode(policy), "{}", now()),
                )

    def hold(self, collection=False, *, connection=None):
        """Why no outbound work may start now, or None when it may.

        In this order: ``providers_closed`` (a demo workspace), ``recovery_required``
        (recovery until the owner completes it) and ``automation_paused`` (the owner's
        pause). Every worker that contacts a job site or starts agent work asks before it
        claims; the settings are read again on each call. Public collection passes
        ``collection=True``: recovery with a cause in ``COLLECTING`` does not hold it.
        """
        if self.closed:
            return "providers_closed"
        read = connection.execute if connection is not None else self.db.all
        settings = {
            row["key"]: json.loads(row["data"])
            for row in read("SELECT key,data FROM settings WHERE key IN ('recovery','automation')")
        }
        recovery = settings.get("recovery")
        if recovery and not (collection and recovery["cause"] in COLLECTING):
            return "recovery_required"
        if settings.get("automation", {}).get("paused"):
            return "automation_paused"
        return None

    def require_open(self):
        """Refuse every provider request while the gate holds, before any name lookup.

        The worker's and the owner's requests are public collection, which recovery
        after an unproven stop leaves running; an agent token's are held by every
        recovery.
        """
        reason = self.hold(collection=not current_actor().is_agent)
        if reason == "providers_closed":
            raise providers_closed()
        if reason == "recovery_required":
            raise DomainError(
                409,
                "recovery_required",
                "This has to wait until the owner has checked the data and chosen to go on with it.",
            )
        if reason == "automation_paused":
            raise DomainError(
                409,
                "automation_paused",
                "Chai is paused. The owner can resume it to open job sites again.",
            )

    def _row(self, provider):
        if provider not in PROVIDERS:
            missing("Provider")
        return self.db.one("SELECT * FROM providers WHERE id=?", (provider,))

    def get(self, provider):
        """Describe a configurable site."""
        return self._describe(self._row(provider), PROVIDERS[provider])

    @staticmethod
    def _describe(row, details):
        """Show the gate's pace and counters without its private request history."""
        provider = row["id"]
        policy, runtime = json.loads(row["policy"]), json.loads(row["runtime"])
        moment = time.time()
        events = runtime.get("events", [])
        name, kind, description = details
        public_runtime = {
            key: runtime.get(key)
            for key in (
                "next_allowed_at",
                "cooldown_until",
                "last_request_at",
                "last_status",
                "last_error",
            )
        }
        public_runtime.update(
            {
                "requests_hour": sum(moment - 3600 < value <= moment for value in events),
                "requests_day": sum(moment - 86400 < value <= moment for value in events),
                "total_requests": runtime.get("total_requests", 0),
            }
        )
        if runtime.get("access_stop"):
            policy["enabled"] = False
            public_runtime["last_error"] = runtime["access_stop"]
        targets = [epoch(runtime.get(key)) for key in ("next_allowed_at", "cooldown_until")]
        targets.append(daily_limit_until(provider, runtime))
        if max(targets, default=0):
            public_runtime["next_allowed_at"] = iso(max(targets))
        return {
            "id": provider,
            "name": name,
            "capability": {
                "supported": True,
                "kind": kind,
                "description": description,
                "transport_version": "sites1.4.1-chai1"
                if provider in ("linkedin", "indeed", "glassdoor")
                else "chai1",
                "credentials_required": False,
            },
            "policy": policy,
            "runtime": public_runtime,
            "version": row["version"],
            "updated_at": row["updated_at"],
        }

    def list(self):
        """Include the confirmed Map without making its gate configurable."""
        items = [self.get(provider) for provider in PROVIDERS]
        if row := self.db.one(
            "SELECT * FROM providers WHERE id='career_ops' AND EXISTS "
            "(SELECT 1 FROM sources WHERE kind='career_ops' AND enabled)"
        ):
            items.append(
                self._describe(row, ("career-ops Map", "search", "Once a day. Fixed pace."))
            )
        return {"items": items, "total": len(items)}

    def update(self, provider, value: ProviderPatch, clear_cooldown=False):
        """Change a provider's policy; ``clear_cooldown`` lifts a server-requested pause."""
        self._row(provider)
        updates = value.model_dump(exclude_unset=True, exclude={"expected_version"})
        if any(value is None for value in updates.values()):
            raise DomainError(422, "provider_policy", "Provider policy values cannot be null.")
        with self.db.transaction() as connection:
            row = connection.execute("SELECT * FROM providers WHERE id=?", (provider,)).fetchone()
            check_version(row, value.expected_version)
            policy = ProviderPolicy.model_validate({**json.loads(row["policy"]), **updates})
            runtime = json.loads(row["runtime"])
            if updates.get("enabled"):
                runtime.pop("access_stop", None)
            if clear_cooldown:
                if (
                    provider in ("arbeitsagentur", "eleman", "kariyer")
                    and epoch(runtime.get("cooldown_until")) > time.time()
                ):
                    raise ProviderDeferred(provider, "provider_cooldown", runtime["cooldown_until"])
                runtime.pop("cooldown_until", None)
                runtime["throttle_count"] = 0
            connection.execute(
                "UPDATE providers SET policy=?,runtime=?,version=version+1,updated_at=? WHERE id=?",
                (encode(policy.model_dump()), encode(runtime), now(), provider),
            )
        return self.get(provider)


class ProviderBudget:
    """Per-instance request hook, also usable by the manual URL importer.

    `request(send, method, url, **kwargs)` wraps requests/curl compatible senders.
    HTTPX streaming callers can use `before`/`after` around each attempt instead.
    Tiny pacing waits belong to the dedicated collection loop. Long windows
    raise ProviderDeferred and are persisted on the task rather than sleeping.
    """

    def __init__(
        self,
        store,
        provider,
        *,
        active=None,
        authorize=None,
        validate_url=None,
        resolve_host=None,
        max_wait=5,
    ):
        if provider == "career_ops":
            require_owner("search the career-ops Map")
            if active is None or authorize is None:
                missing("Provider")
        else:
            store._row(provider)
        self.store, self.provider = store, provider
        self.active = active
        self.authorize = authorize
        self.validate_url = validate_url
        # resolve_host(host, port) returns checked addresses; sessions connect only to those.
        self.resolve_host = resolve_host
        self.max_wait = max_wait
        # The providers that the current request counts for, this one last: it names a refusal.
        self.charged = (provider,)
        self.requests = 0
        self.responses = []
        self.last_response_url = None
        self.blocked = None

    def require_active(self):
        """Stop on a workspace hold or cancellation without reserving another request."""
        self.store.require_open()
        self._check_active()

    def _check_active(self):
        if self.active is not None and not self.active():
            self.blocked = DomainError(409, "task_cancelled", "Collection was cancelled.")
            raise self.blocked

    def require_open(self):
        """Keep the original refusal for the worker even if a scraper catches it."""
        require_known_address(self.provider)
        try:
            self.store.require_open()
        except DomainError as refusal:
            self.blocked = refusal
            raise

    def stop_access(self, reason):
        """Stop all searches of this site, including after a restart."""
        with withdrawal(self.store.db), self.store.db.transaction() as connection:
            row = connection.execute(
                "UPDATE providers SET policy=json_set(policy,'$.enabled',json('false')),"
                "runtime=json_set(runtime,'$.access_stop',?),version=version+1,updated_at=? "
                "WHERE id=? RETURNING version",
                (reason, now(), self.provider),
            ).fetchone()
            events.record(
                connection,
                "provider_updated",
                ("provider", self.provider),
                {"fields": ["enabled"], "version": row["version"]},
            )
        raise access_error(reason)

    def before(self, method, url, *, body=None):
        """Check the destination and reserve one request after any short interval wait."""
        self.require_open()
        self._check_active()
        if self.provider == "career_ops" and (method != "POST" or url != MAP_URL):
            raise DomainError(409, "map_destination", "Use the career-ops Map search.")
        refuse_blocked_site(url)
        target_provider = provider_for_url(url)
        if target_provider not in ("manual", self.provider):
            # The rest of the address is text of a stranger.
            host = (urlsplit(url).hostname or "")[:100]
            raise DomainError(
                422,
                "provider_redirect",
                f"This address leads to another site: {host}. Open the ad there and use its address.",
                {
                    "provider": self.provider,
                    "destination_provider": target_provider,
                    "destination_host": host,
                },
            )
        if self.blocked is not None:
            raise self.blocked
        # A company board can be on the company's own domain, where chai also reads pages by
        # their address: both keep the same pause and the same limits of the site.
        own_domain = (
            self.provider
            in (
                "avature",
                "dvinci",
                "phenom",
                "radancy",
                "suxess",
                "typo3",
                "recruitee",
                "successfactors",
            )
            and target_provider == "manual"
        )
        self.charged = ("manual", self.provider) if own_domain else (self.provider,)
        started = time.monotonic()
        wait = 0
        while True:
            if wait:
                self.require_active()
            moment = time.time()
            wait_until, reason, waiting = moment, "provider_interval", self.provider
            charges = []
            with self.store.db.transaction() as connection:
                if self.authorize is not None and self.provider != "career_ops":
                    self.authorize(connection, method, url, body=body)
                for provider in self.charged:
                    row = connection.execute(
                        "SELECT * FROM providers WHERE id=?", (provider,)
                    ).fetchone()
                    policy, runtime = json.loads(row["policy"]), json.loads(row["runtime"])
                    if stopped := runtime.get("access_stop"):
                        # Leaving this task queued would hold the other sites in its search.
                        raise access_error(stopped)
                    if not policy["enabled"]:
                        self.blocked = ProviderDeferred(provider, "provider_paused")
                        raise self.blocked
                    if (until := daily_limit_until(provider, runtime)) > moment:
                        self.blocked = ProviderDeferred(provider, "daily_limit", iso(until))
                        raise self.blocked
                    charges.append((provider, policy, runtime))
                    for key, why in (
                        ("next_allowed_at", "provider_interval"),
                        ("cooldown_until", "provider_cooldown"),
                    ):
                        target = epoch(runtime.get(key))
                        if target > wait_until:
                            wait_until, reason, waiting = target, why, provider
                if self.requests >= REQUEST_BATCH_SIZE:
                    self.blocked = ProviderDeferred(self.provider, "collection_batch")
                    raise self.blocked
                if wait_until <= moment:
                    for provider, policy, runtime in charges:
                        events = [at for at in runtime.get("events", []) if at > moment - 86400]
                        runtime.update(
                            {
                                "events": [*events, moment],
                                "total_requests": runtime.get("total_requests", 0) + 1,
                                "last_request_at": iso(moment),
                                "next_allowed_at": iso(moment + policy["min_interval_seconds"]),
                            }
                        )
                        connection.execute(
                            "UPDATE providers SET runtime=?,updated_at=? WHERE id=?",
                            (encode(runtime), now(), provider),
                        )
                    if self.provider == "career_ops":
                        # Commit the search checkpoint and the charge together, never on a wait.
                        self.authorize(connection, method, url, body=body)
                    self.requests += 1
                    return
            wait = wait_until - moment
            if reason != "provider_interval" or wait + time.monotonic() - started > self.max_wait:
                self.blocked = ProviderDeferred(waiting, reason, iso(wait_until))
                raise self.blocked
            until = time.monotonic() + wait
            while time.monotonic() < until:
                time.sleep(min(0.1, max(0, until - time.monotonic())))
                self._check_active()
                if self.store.db.closed:
                    self.store.require_open()  # chai has stopped: this read raises
            self.require_open()

    def check_connection(self, error, *, temporary_dns=False):
        """Keep a local outage out of the source's retry count, even if a scraper catches it."""
        if self.active is not None and (temporary_dns or no_route(error)):
            self.blocked = ProviderDeferred(self.provider, "network_unavailable")
            raise self.blocked from error

    def after(self, status, headers=None, error=None):
        moment = time.time()
        headers = {key.lower(): value for key, value in (headers or {}).items()}
        with self.store.db.transaction() as connection:
            for provider in self.charged:
                self._record(connection, provider, moment, status, headers, error)
        self.responses.append({"status": status, "retry_after": headers.get("retry-after")})

    def _record(self, connection, provider, moment, status, headers, error):
        """Store the answer of a request in the runtime of one provider it counts for."""
        row = connection.execute("SELECT runtime FROM providers WHERE id=?", (provider,)).fetchone()
        runtime = json.loads(row["runtime"])
        runtime["last_status"] = status
        runtime["last_error"] = (
            str(error)[:300] if error else (f"HTTP {status}" if status and status >= 400 else None)
        )
        target = retry_after(headers.get("retry-after"), moment)
        if status == 429:
            count = runtime.get("throttle_count", 0) + 1
            runtime["throttle_count"] = count
            target = (
                target if target is not None else moment + min(3600, 60 * 2 ** min(count - 1, 6))
            )
            if provider == "career_ops":
                target = max(target, (moment // 86400 + 1) * 86400)
        elif status and (200 <= status < 300 or status == 304):
            runtime["throttle_count"] = 0
        if target is not None and (status == 429 or status == 503):
            target = max(target, epoch(runtime.get("cooldown_until")))
            runtime["cooldown_until"] = iso(target)
            self.blocked = ProviderDeferred(provider, "provider_cooldown", iso(target))
        connection.execute(
            "UPDATE providers SET runtime=?,updated_at=? WHERE id=?",
            (encode(runtime), now(), provider),
        )

    def request(self, send, method, url, **kwargs):
        """Validate, charge and pin each hop of a requests or curl transfer."""
        if self.authorize is not None:
            # Managed adapters only use the pinned HTTPX GET path.
            raise DomainError(
                409, "managed_destination", "Read the reviewed source in its own way."
            )
        kwargs["allow_redirects"] = False
        owner = getattr(send, "__self__", None)
        is_curl = any(cls.__module__.startswith("curl_cffi") for cls in type(owner).__mro__)
        current = feed_url(url)
        plain_read = method.upper() == "GET" and all(
            kwargs.get(key) is None for key in ("data", "json", "files", "content", "multipart")
        )
        deadline = time.monotonic() + TRANSFER_SECONDS
        for _ in range(6):
            self.require_open()
            remaining(deadline)
            if self.validate_url:
                self.validate_url(current)
            self.before(method, current)
            content = bytearray()
            overflow = False

            def receive(chunk):
                """Stop curl when the task is cancelled or the response exceeds its limit."""
                nonlocal overflow
                if self.active is not None and not self.active():
                    return 0xFFFFFFFF  # CURL_WRITEFUNC_ERROR; stop this transfer.
                if len(content) + len(chunk) > 8 * 1024 * 1024:  # noqa: B023 - used in this pass
                    overflow = True
                    return 0xFFFFFFFF
                content.extend(chunk)  # noqa: B023 - used in this pass
                return len(chunk)

            # curl's content callback bounds the transfer without an unbounded
            # background stream queue. requests uses a synchronous bounded read.
            kwargs["content_callback" if is_curl else "stream"] = receive if is_curl else True
            try:
                if self.resolve_host and owner is not None:
                    pin_session(
                        owner, current, self.resolve_host, is_curl=is_curl, deadline=deadline
                    )
                kwargs["timeout"] = remaining(deadline, kwargs.get("timeout"))
                response = send(method, current, **kwargs)
            except Exception as error:
                self.check_connection(error)
                failed = getattr(error, "response", None)
                self.after(
                    getattr(failed, "status_code", None),
                    getattr(failed, "headers", None),
                    error=type(error).__name__,
                )
                self._check_active()
                if overflow:
                    raise DomainError(
                        422,
                        "source_too_large",
                        "This page is larger than chai’s limit of 8 MB.",
                    ) from error
                raise
            self.after(response.status_code, response.headers)
            if self.blocked:
                response.close()
                raise self.blocked
            if response.status_code in (301, 302, 303, 307, 308) and response.headers.get(
                "location"
            ):
                response.close()
                target = feed_url(urljoin(current, response.headers["location"]))
                move = (
                    plain_read
                    and urlsplit(target).scheme == "https"
                    and urlsplit(current).hostname != urlsplit(target).hostname
                    and self.provider != "manual"
                    and provider_for_url(current) == self.provider == provider_for_url(target)
                )
                check_redirect(current, target, allow_move=move)
                current = target
                kwargs.pop("params", None)
                if response.status_code == 303 or (
                    response.status_code in (301, 302) and method.upper() == "POST"
                ):
                    method = "GET"
                    kwargs.pop("json", None)
                    kwargs.pop("data", None)
                continue
            if is_curl:
                response.content = bytes(content)
            else:
                try:
                    # urllib3 bounds a single decoder, but not every intermediate decoding.
                    if "," in response.headers.get("content-encoding", ""):
                        raise DomainError(
                            422, "source_encoding", "Chai cannot read this page's compression."
                        )
                    for chunk in response.iter_content(chunk_size=65536):
                        self._check_active()
                        if len(content) + len(chunk) > 8 * 1024 * 1024:
                            raise DomainError(
                                422,
                                "source_too_large",
                                "This page is larger than chai’s limit of 8 MB.",
                            )
                        content.extend(chunk)
                    response._content = bytes(content)
                    response._content_consumed = True
                finally:
                    response.close()
            return response
        raise DomainError(
            422,
            "source_redirect",
            "This address leads through too many pages. Copy the final address from your browser.",
        )

    def diagnostics(self):
        blocked = self.blocked
        return {
            "provider": self.provider,
            "state": "deferred" if blocked else "ok",
            "message": blocked.message if blocked else None,
            "requests": self.requests,
            "responses": self.responses,
            "next_run_at": getattr(blocked, "next_run_at", None),
        }
