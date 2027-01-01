"""One newest-first page of public Arbeitsagentur ads, with resumable details."""

import re
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ...errors import DomainError
from ..discovery.network import fetch_bytes
from ..fetching import structured_posting
from .details import collect_details

ROOT = "https://www.arbeitsagentur.de/jobsuche/"
AD = re.compile(r"(?:https://www\.arbeitsagentur\.de)?/jobsuche/jobdetail/([\w-]{1,150})", re.ASCII)


def collect(config, source, budget, limit):
    """Keep only reference numbers in the checkpoint, never follow a supplied address."""

    def listing():
        """Read the references in the order shown."""
        params = {"suchbereich": "jobs", "was": config.query, "sort": "veroeffdatum"}
        if place := config.location.strip():
            params.update(wo=place, umkreis=config.radius_km)
        body = fetch_bytes(ROOT + "suche?" + urlencode(params), budget=budget)
        page = BeautifulSoup(body, "html.parser")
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
        return refs

    def resolve(ref):
        """Build the public address for a reference."""
        return ref, ROOT + "jobdetail/" + ref

    def read(url):
        """Keep a direct employer link when available."""
        item = structured_posting(fetch_bytes(url, budget=budget), employer_link=True)
        if not item:
            raise DomainError(
                422,
                "provider_response",
                "Chai could not read this ad on Arbeitsagentur and stopped.",
            )
        return item

    return collect_details(config, source, "arbeitsagentur", min(limit, 25), listing, resolve, read)
