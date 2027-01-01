"""DiscoveryService: the shared provider gate, composed with sources, runs and tasks."""

from __future__ import annotations

from urllib.parse import urlsplit

from ...errors import DomainError
from ..collectors.policy import ProviderBudget, ProviderStore, provider_for_url
from .batches import SourceBatches
from .network import MAX_FEED_BYTES, fetch_bytes, public_addresses, public_url
from .runs import RunOperations
from .sources import SourceOperations
from .tasks import TaskOperations


class DiscoveryService(SourceBatches, SourceOperations, RunOperations, TaskOperations):
    def __init__(self, workspace):
        """Bind discovery to a workspace and start a fresh schedule scan."""
        self.workspace = workspace
        self.db = workspace.db
        self.providers = ProviderStore(self.db)
        self._schedule_scan = None
        self._directory_turn = False

    def http_budget(self, provider_id, active=None, *, authorize=None, max_wait=5):
        """Shared per-request gate for collectors, previews and manual URL import."""
        return ProviderBudget(
            self.providers,
            provider_id,
            active=active,
            authorize=authorize,
            validate_url=public_url,
            resolve_host=public_addresses,
            max_wait=max_wait,
        )

    provider_for_url = staticmethod(provider_for_url)

    def fetch_bytes(
        self,
        url,
        *,
        provider_id="manual",
        maximum=MAX_FEED_BYTES,
        budget=None,
        method="GET",
        body=None,
    ):
        if provider_id == "manual":
            provider_id = provider_for_url(url)
        if provider_id in ("eleman", "kariyer"):
            from ..collectors import eleman, kariyer

            reader = eleman if provider_id == "eleman" else kariyer
            if len(url) > 400 or not reader.AD.fullmatch(url):
                site = "an Eleman.net" if provider_id == "eleman" else "a Kariyer.net"
                raise DomainError(422, "invalid_url", f"Paste the address of {site} ad.")
            return reader.read_page(url, budget or self.http_budget(provider_id), maximum).encode()
        if provider_id == "softgarden":
            from ..collectors.softgarden import job_number, reader

            base = f"https://{urlsplit(url).hostname}"
            if not job_number(base, url):
                raise DomainError(422, "invalid_url", "Paste the address of a Softgarden ad.")
            read = reader(base, {}, budget=budget or self.http_budget(provider_id), maximum=maximum)
            return read(url)
        return fetch_bytes(
            url,
            maximum=maximum,
            budget=budget or self.http_budget(provider_id),
            method=method,
            body=body,
        )
