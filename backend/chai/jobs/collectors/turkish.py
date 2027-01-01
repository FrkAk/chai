"""Shared public HTML and robots checks for Turkish job portals."""

import json
import re
import time

from ...common import encode
from ...errors import DomainError
from ..discovery.network import PublicResponse, fetch_public_get
from ..discovery.resolution import _CareersPage
from ..discovery.robots import MAX_ROBOTS_BYTES, parse_robots
from .policy import PROVIDERS

MAX_PAGE = 2 * 1024 * 1024


def _broken(site):
    """Never treat a partial response as an empty list."""
    return DomainError(
        422, "provider_response", f"Chai could not read the full page on {site} and stopped."
    )


def _get(url, budget, maximum, site):
    """Refuse redirects and stop all searches when the site refuses access."""
    reply = fetch_public_get(url, budget=budget, maximum=maximum)
    if 300 <= reply.status < 400 or reply.status in (401, 403, 407, 451):
        budget.stop_access(f"{site} did not return the public page. Chai stopped.")
    page = _CareersPage()
    page.feed(reply.content.decode(errors="replace"))
    if page.access_check or page.login_title:
        budget.stop_access(f"{site} asked for a sign-in or a robot check. Chai stopped.")
    return reply


def _rules(root, budget, site):
    """Keep the last readable robots.txt privately at the gate for one day."""
    db = budget.store.db
    cached = db.one(
        "SELECT json_extract(runtime,'$.robots') AS rules FROM providers WHERE id=?",
        (budget.provider,),
    )["rules"]
    if cached:
        stamp, text = json.loads(cached)
        if stamp <= time.time() < stamp + 86400:
            return parse_robots(PublicResponse(200, "text/plain", text.encode()))
    reply = _get(root + "/robots.txt", budget, MAX_ROBOTS_BYTES, site)
    rules = parse_robots(reply)
    if rules is None:
        raise DomainError(422, "robots_unavailable", f"{site} did not provide its robots.txt.")
    with db.transaction() as conn:
        conn.execute(
            "UPDATE providers SET runtime=json_set(runtime,'$.robots',?) WHERE id=?",
            (encode([time.time(), reply.content.decode()]), budget.provider),
        )
    return rules


def read_public_page(url, root, budget, maximum=MAX_PAGE, *, search=False):
    """Check the exact path, including query parameters, before opening it."""
    site = PROVIDERS[budget.provider][0]
    if not url.startswith(root + "/"):
        raise _broken(site)
    path = url.removeprefix(root)
    if not _rules(root, budget, site).allows(path):
        message = f"{site} does not allow programs to read this page."
        if search:
            budget.stop_access(message)
        raise DomainError(422, "robots_denied", message)
    reply = _get(url, budget, min(maximum, MAX_PAGE), site)
    if reply.status in (404, 410):
        raise DomainError(
            422,
            "source_http",
            f"{site} could not find this page.",
            {"http_status": reply.status},
        )
    if reply.status != 200:
        raise _broken(site)
    try:
        body = reply.content.decode()
    except UnicodeDecodeError:
        raise _broken(site) from None
    if not re.search(r"</body>\s*</html>\s*$", body[-160:], re.IGNORECASE):
        raise _broken(site)
    return body
