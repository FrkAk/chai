"""One local suggestion to follow the company behind a recent Map ad."""

from urllib.parse import urlsplit

from pydantic import Field

from ...access import GENERATION, check_owner
from ...actors import require_owner
from ...common import encode, now, posting_complete_sql
from ...errors import DomainError, conflict
from ...models import Identifier
from ...store import events
from ...store.idempotency import fingerprint, replay
from ...store.operations import SET_SETTING, withdrawal
from .. import groups, places
from ..collectors import softgarden
from . import managed, selection
from .directory import destination_board, site_terms
from .models import Filters, Input, SiteTerms, SourceCreate, SourceTest
from .resolution import detect_source, unclear_page
from .runs import BEFORE_START

READERS = ("greenhouse", "lever", "ashby", "softgarden", "workable", "recruitee")


class CompanyQuery(Input):
    job_id: Identifier | None = None


class CompanyChoice(Input):
    job_id: Identifier
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    follow: bool


class CompanyOffer(Input):
    job_id: Identifier
    digest: str
    company: str
    title: str
    url: str
    area: str
    terms: SiteTerms | None


def _destination(kind, board):
    """Keep path case except where the directory or a hostname folds it."""
    if kind in ("greenhouse", "recruitee"):
        board = board.lower()
    if kind == "softgarden":
        board = board.removesuffix(".career.softgarden.de")
    return kind, board


def _board(row):
    """Rebuild only a known reader's board, never following an ad or its redirects."""
    from ..fetching import map_target

    parts = row["identity"].split(":")
    if len(parts) != 3 or parts[0] not in READERS:
        return None
    kind, board, number = parts
    card = {"url": row["url"], "source": {"ats": kind, "board": board, "posting_id": number}}
    if not map_target(card):
        return None
    site = urlsplit(row["url"]).netloc
    if kind == "softgarden":
        path = softgarden.listing_path(row["url"])
    else:
        path = "/" if kind == "recruitee" else "/" + board
    url = f"https://{site}{path}"
    try:
        resolved = detect_source(url)
    except DomainError:
        return None
    config = resolved["config"]
    if resolved["kind"] != kind or config["board"] != board:
        return None
    return card, url, _destination(kind, destination_board(kind, board, config.get("region")))


def _area(scope):
    """The manual source must keep the owner's places, or ask in the place picker."""
    if scope.circles:
        names = [
            f"{c.km} km of {places.place(c.id, distinguish=False)['name']}" for c in scope.circles
        ]
        return "within " + " or ".join(names), Filters(circles=scope.circles)
    if all(scope.places.values()):
        cities = [city for group in scope.places.values() for city in group]
        return "near " + " or ".join(cities), Filters(locations=cities)
    return "", None


def _suggest(service, conn, job_id):
    """Find a listed, complete Map observation whose board is still unclaimed."""
    watch = managed.bindings(conn, "career-ops").get("career-ops")
    if not watch or not watch["enabled"] or service.providers.hold(connection=conn):
        return None
    paused = "SELECT 1 FROM settings WHERE key='collection' AND data->>'enabled'=0"
    if conn.execute(BEFORE_START).fetchone() or conn.execute(paused).fetchone():
        return None
    try:
        managed.authorized_source(service, conn, watch["id"])
    except DomainError:
        return None
    rows = conn.execute(
        "SELECT j.id AS job_id,j.title,j.company,j.version,p.identity,p.url "
        "FROM postings p JOIN jobs j ON j.id=p.job_id LEFT JOIN job_verdicts v ON v.job_id=j.id "
        "WHERE p.source_id=? AND p.unlisted_at IS NULL AND p.payload->>'map_board'=j.content_version "
        "AND (? IS NULL OR j.id=?) AND (j.triage='shortlisted' OR "
        f"(j.triage='new' AND v.verdict='fits' AND NOT {groups.outdated_sql(conn)})) "
        f"AND {groups.AD_DAY_SQL} >= date(?, '-{groups.MAX_AD_AGE_DAYS} days') "
        f"AND {posting_complete_sql()} ORDER BY j.triage DESC,j.created_at DESC,j.id,p.id",
        (watch["id"], job_id, job_id, now()),
    )
    taken = None
    for row in rows:
        result = _board(row)
        if not result or not row["company"].strip():
            continue
        card, url, identity = result
        if taken is None:
            directory, _ = service._directory
            taken = {_destination(*item.identity) for item in directory.items}
            taken.update(_destination(*key) for key in selection.manual_sources(conn, READERS))
            taken.update(_destination(*key) for key in selection.saved_destinations(conn)[1])
        key = "company_offer:" + ":".join(identity)
        if (
            identity in taken
            or conn.execute(
                "SELECT 1 FROM settings WHERE key IN (?,?)", (key, managed._hold_key(identity))
            ).fetchone()
        ):
            continue
        terms = next((t for t in site_terms() if t["site"] == identity[0]), None)
        if terms and terms["status"] == "blocked":
            continue
        scope, version = managed.confirmation(conn)
        area, filters = _area(scope)
        generation = conn.execute(f"SELECT {GENERATION}").fetchone()[0]
        digest = fingerprint({**row, "scope": version, "terms": terms, "generation": generation})
        offer = {
            "job_id": row["job_id"],
            "company": row["company"][:200],
            "title": row["title"],
            "url": url,
            "area": area,
            "terms": terms,
            "digest": digest,
        }
        return offer, key, card, row["identity"], filters
    return None


def read(service, job_id=None):
    """Return only what the owner needs to decide."""
    require_owner("see company suggestions")
    with service.db.connect() as conn:
        conn.execute("BEGIN")
        result = _suggest(service, conn, job_id)
        return result[0] if result else None


def _checked(service, conn, choice, request):
    """Bind the press to the same job, owner, area, terms and destination."""
    if request is not None:
        check_owner(service.workspace, conn, request, "choose a company")
    result = _suggest(service, conn, choice.job_id)
    if not result or result[0]["digest"] != choice.digest:
        conflict()
    return result


def record(service, conn, choice, request):
    """Keep the decision even if the manual source is later deleted."""
    _, key, *_ = _checked(service, conn, choice, request)
    conn.execute(SET_SETTING, (key, encode(fingerprint(choice)), now()))
    events.record(conn, "company_offer_decided", ("job", choice.job_id), {"follow": choice.follow})


def decide(service, choice, request=None):
    """Recheck a fresh listing before creating the usual manual watch."""
    from ..fetching import _matches_card

    require_owner("choose a company")
    retry = "company:" + choice.digest
    with withdrawal(service.db), service.db.transaction() as conn:
        if not choice.follow:
            if not conn.execute(
                "SELECT 1 FROM settings WHERE key GLOB 'company_offer:*' AND data=?",
                (encode(fingerprint(choice)),),
            ).fetchone():
                record(service, conn, choice, request)
            return None
        saved = replay(conn, "sources", retry, fingerprint(choice))
        if not saved:
            offer, _, card, member, filters = _checked(service, conn, choice, request)
    if saved:
        return service._source(saved)
    if not filters:
        conflict()

    def authorize(conn, method, url, *, body=None):
        """Recheck consent inside the gate before charging the listing or robots.txt."""
        _checked(service, conn, choice, request)

    test = SourceTest(name=offer["company"], url=offer["url"], details=False)
    items = service.preview_source(test, member=member, authorize=authorize)
    if len(items) != 1 or not (link := items[0]["url"]):
        raise unclear_page()
    row = items[0]["raw"]
    kind = card["source"]["ats"]
    number = row.get("shortcode" if kind == "workable" else "id")
    links = (row.get(key) for key in ("jobUrl", "hostedUrl", "absolute_url", "url"))
    if number is None or not _matches_card(card, number, link, *links):
        raise unclear_page()
    source = SourceCreate(
        name=test.name, url=test.url, enabled=True, filters=filters, idempotency_key=retry
    )
    return service.create_source(source, choice=choice, request=request)
