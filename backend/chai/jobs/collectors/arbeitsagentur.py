"""One newest-first page of public Arbeitsagentur ads, with resumable details."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ...common import now, posting_complete
from ...errors import DomainError
from ..discovery.network import fetch_bytes
from ..fetching import structured_posting

ROOT = "https://www.arbeitsagentur.de/jobsuche/"
AD = re.compile(r"(?:https://www\.arbeitsagentur\.de)?/jobsuche/jobdetail/([\w-]{1,150})", re.ASCII)


def _in_range(metadata, cutoff):
    """Compare exact moments only when the ad gave a time zone. Keep undated ads."""
    if moment := metadata.get("published_at"):
        return datetime.fromisoformat(moment) >= cutoff
    day = metadata.get("date_posted")
    return not day or day >= cutoff.date().isoformat()


def collect(config, source, budget, limit):
    """Keep only reference numbers in the checkpoint, never follow a supplied address."""
    state = source.get("checkpoint", {})
    save = source.get("on_checkpoint")
    if "pending_details" not in state:
        params = {"suchbereich": "jobs", "was": config.query, "sort": "veroeffdatum"}
        if place := config.location.strip():
            params.update(wo=place, umkreis=config.radius_km)
        listing = fetch_bytes(ROOT + "suche?" + urlencode(params), budget=budget)
        page = BeautifulSoup(listing, "html.parser")
        refs = list(
            dict.fromkeys(
                match[1] for link in page.select("a[href]") if (match := AD.fullmatch(link["href"]))
            )
        )
        if not refs and not page.find("jb-job-liste"):
            raise DomainError(
                422,
                "provider_response",
                "Chai could not read the list from Arbeitsagentur. Check the search on the site.",
            )
        state.update(
            pending_details=refs[: min(limit, 25)],
            listed=len(refs),
            unavailable_descriptions=0,
            complete=not refs,
        )
        if save:
            save(state)
    items = []
    pending = state["pending_details"]
    started = datetime.now(UTC)
    cutoff = started - timedelta(hours=config.hours_old)
    recent = (started - timedelta(days=1)).isoformat()
    while pending:
        ref = pending[0]
        key = "arbeitsagentur:" + ref
        url = ROOT + "jobdetail/" + ref
        if not recent < source.get("detail_checked", {}).get(key, "") <= now():
            try:
                item = structured_posting(fetch_bytes(url, budget=budget), employer_link=True)
                if not item:
                    raise DomainError(
                        422,
                        "provider_response",
                        "Chai could not read this ad on Arbeitsagentur and stopped.",
                    )
            except DomainError as error:
                if (error.details or {}).get("http_status") not in (404, 410):
                    raise
                item = {}
            if not item or not posting_complete(item["posting"], item["metadata"], {}):
                state["unavailable_descriptions"] += 1
            elif _in_range(item["metadata"], cutoff):
                item.update(source_key=key, url=item.get("url") or url)
                item["metadata"].update(source="arbeitsagentur", external_id=ref)
                source.setdefault("detail_checks", {})[key] = now()
                if store := source.get("on_item"):
                    store(item)
                else:
                    items.append(item)
        pending.pop(0)
        state["complete"] = not pending
        if save:
            save(state)
    source["listed"] = state["listed"]
    if state["unavailable_descriptions"]:
        source["skipped_ads"] = state["unavailable_descriptions"]
    return items
