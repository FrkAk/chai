"""Run saved searches on job sites within the request limits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..._vendor.sites.model import Country, DescriptionFormat, JobType, ScraperInput, Site
from ...errors import DomainError
from ..posting import circle_match, count_places, matches_filters
from ..search_places import linkedin_location
from .policy import PROVIDERS

# Keep the original defaults for saved searches that omit the list.
SEARCH_PROVIDERS = ("linkedin", "indeed", "glassdoor")


class SitesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=1, max_length=300)
    location: str = Field(default="", max_length=300)
    country: str = Field(
        default="",
        max_length=100,
        description="The portal market, such as switzerland, uk or usa. Indeed and Glassdoor need it. For LinkedIn, chai adds it to town names.",
    )
    providers: list[
        Literal["linkedin", "indeed", "glassdoor", "arbeitsagentur", "eleman", "kariyer"]
    ] = Field(default_factory=lambda: list(SEARCH_PROVIDERS), min_length=1, max_length=6)
    radius_km: int = Field(
        default=25,
        ge=0,
        le=200,
        description="Arbeitsagentur radius around the place in kilometers.",
    )
    results_wanted: int = Field(
        default=20,
        ge=1,
        le=50,
        description="Results per check on LinkedIn and Glassdoor. Indeed keeps one page (up to 100).",
    )
    hours_old: int = Field(default=72, ge=1, le=24 * 365)
    is_remote: bool = Field(
        default=False,
        description="Remote only where supported. LinkedIn returns all work places.",
    )
    job_type: (
        Literal[
            "fulltime",
            "parttime",
            "contract",
            "temporary",
            "internship",
            "perdiem",
            "other",
            "volunteer",
        ]
        | None
    ) = None

    @field_validator("query")
    @classmethod
    def clean_query(cls, value):
        if not value.strip():
            raise ValueError("Enter one explicit search query.")
        return value.strip()

    @field_validator("country")
    @classmethod
    def valid_country(cls, value):
        return Country(value).value if value.strip() else ""

    @model_validator(mode="after")
    def country_for_national_sites(self):
        turkish = [PROVIDERS[name][0] for name in ("eleman", "kariyer") if name in self.providers]
        if turkish and (
            self.country != Country.TURKEY.value
            or self.location.strip().lower() in ("", "türkiye", "turkey")
        ):
            raise ValueError(f"Choose Türkiye and enter a city for {' and '.join(turkish)}.")
        national = [name for name in ("indeed", "glassdoor") if name in self.providers]
        if national and not self.country:
            raise ValueError(
                f"Choose a country for {' and '.join(item.title() for item in national)} (for example, switzerland, uk or usa), or search only LinkedIn."
            )
        return self

    @field_validator("providers")
    @classmethod
    def unique_providers(cls, value):
        return list(dict.fromkeys(value))


def request_estimate(config, preview=False):
    cfg = SitesConfig.model_validate(config)
    count = min(cfg.results_wanted, 3) if preview else cfg.results_wanted
    providers = []
    for provider in cfg.providers:
        if provider == "arbeitsagentur":
            minimum, maximum = 1, 1 + min(count, 25)
        elif provider in ("eleman", "kariyer"):
            minimum, maximum = 1, 2 + min(count, 30)
        elif provider == "linkedin":
            minimum, maximum = 1, (count + 9) // 10 + count
        elif provider == "glassdoor":
            minimum, maximum = 1, 2 + (count + 24) // 25
        else:
            minimum = maximum = 1
        providers.append({"id": provider, "min": minimum, "max": maximum})
    return {
        "total": sum(value["max"] for value in providers),
        "providers": providers,
        "note": "Estimate excludes redirects and transport errors; shared request spacing and server cooldowns apply.",
    }


def _scraper(provider, budget, html_text):
    """Convert new details before the provider saves them alongside cached plain text."""
    # Loading only the configured provider avoids dataframe and unrelated portal code.
    if provider == "linkedin":
        from ..._vendor.sites.linkedin import LinkedIn

        class LinkedInText(LinkedIn):
            def _fetch_details(self, job_id):
                """Undo LinkedIn's indentation of inline tags before reading the blocks."""
                detail = super()._fetch_details(job_id)
                if detail and detail.get("description"):
                    detail["description"] = html_text(" ".join(detail["description"].splitlines()))
                return detail

        return LinkedInText(transport=budget)
    if provider == "indeed":
        from ..._vendor.sites.indeed import Indeed
        from ..._vendor.sites.indeed.constant import full_time_is_permanent_in, job_type_codes

        class IndeedPage(Indeed):
            """The request estimate covers one page, even if it has a next cursor."""

            def _process_job(self, raw):
                """Keep only the hours the listing's own codes state."""
                job = super()._process_job(raw)
                job.description = html_text(job.description or "")
                if self.scraper_input.country_indeed == full_time_is_permanent_in and not any(
                    item.get("key") in job_type_codes[JobType.FULL_TIME]
                    for item in raw["attributes"]
                ):
                    job.job_type = [
                        kind for kind in job.job_type or [] if kind != JobType.FULL_TIME
                    ]
                return job

            def save_jobs(self, jobs, **values):
                """End pagination after the first response, including on resume."""
                values.update(complete=True, cursor=None)
                super().save_jobs(jobs, **values)

        return IndeedPage(transport=budget)

    from ..._vendor.sites.glassdoor import Glassdoor

    class GlassdoorText(Glassdoor):
        def _fetch_details(self, job_ids):
            """Read the HTML of each returned detail in the batch."""
            details = super()._fetch_details(job_ids)
            for detail in details.values():
                if detail.get("description"):
                    detail["description"] = html_text(detail["description"])
            return details

    return GlassdoorText(transport=budget)


def collect(config, provider, budget, *, html_text, preview=False, source=None):
    """Read portal HTML as posting lines, preserving already archived plain text."""
    cfg = SitesConfig.model_validate(config)
    if provider not in cfg.providers:
        raise DomainError(422, "source_provider", "This provider is not part of the saved search.")
    limit = min(cfg.results_wanted, 3) if preview else cfg.results_wanted
    if provider in ("arbeitsagentur", "eleman", "kariyer"):
        from . import arbeitsagentur, eleman, kariyer

        reader = {"arbeitsagentur": arbeitsagentur, "eleman": eleman, "kariyer": kariyer}[provider]
        items = reader.collect(cfg, source if source is not None else {}, budget, limit)
        return items, budget.diagnostics()
    if provider == "indeed" and not preview:
        from ..._vendor.sites.indeed.constant import jobs_per_page

        limit = jobs_per_page
    source = source or {}
    scraper = _scraper(provider, budget, html_text)
    filters = source.get("config", {}).get("filters") or {}
    if circles := filters.get("circles"):

        def select_details(rows):
            """Choose only after pagination so a checkpoint cannot skip a search result."""
            summaries = [
                {
                    "title": row.title,
                    "company": row.company,
                    "location": row.location.display_location() if row.location else "",
                    "metadata": {"is_remote": None if provider == "linkedin" else row.is_remote},
                }
                for row in rows
            ]
            if preview:
                source.update(
                    on_list=len(rows),
                    read=len(rows),
                    whole_list=False,
                    place_counts=count_places(summaries, filters, source.get("previous_filters")),
                )
            selected = [
                (row, item)
                for row, item in zip(rows, summaries, strict=True)
                if matches_filters(item, filters)
            ]
            selected.sort(key=lambda pair: circle_match(pair[1], circles) == "unclear")
            return [row for row, _ in selected]

        scraper.select_details = select_details
    if provider == "linkedin" and cfg.is_remote:
        scraper.warn("LinkedIn includes jobs on site in searches for work from home.")
    scraper.checkpoint = source.setdefault("checkpoint", {}) if not preview else {}
    scraper.on_checkpoint = source.get("on_checkpoint") if not preview else None
    known_posting = source.get("known_posting")
    saved = scraper.checkpoint.get("jobs", [])
    resumed = {job.get("id") for job in saved if job.get("description")}
    # Only the decision to request details depends on cache age.
    cutoff = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
    scraper.known_postings = {
        key: known_posting(key)
        for key, checked in (source.get("detail_checked") or {}).items()
        if known_posting and checked > cutoff and key in (source.get("known") or {})
    }
    location = (
        linkedin_location(cfg.location, cfg.country) if provider == "linkedin" else cfg.location
    )
    scraper_input = ScraperInput(
        site_name=[Site(provider)],
        search_term=cfg.query,
        location=location or None,
        # Only Indeed and Glassdoor read the country, and they always have one.
        **({"country_indeed": Country(cfg.country)} if cfg.country else {}),
        is_remote=cfg.is_remote and provider != "linkedin",
        job_type=JobType(cfg.job_type) if cfg.job_type else None,
        results_wanted=limit,
        hours_old=cfg.hours_old,
        fetch_description=True,
        description_format=DescriptionFormat.HTML,
    )
    try:
        rows = scraper.scrape(scraper_input)
    finally:
        session = getattr(scraper, "session", None)
        if session is not None:
            session.close()
    items = []
    for row in rows:
        raw = row.model_dump(mode="json")
        key = f"{provider}:{row.id or row.job_url}"
        description = row.description or ""
        complete = (
            any(character.isalnum() for character in description) and len(description) <= 200000
        )
        # LinkedIn supplies only a keyword guess from the title or place.
        remote = None if provider == "linkedin" else row.is_remote
        if cfg.is_remote and remote is False:
            continue
        types = row.job_type
        if cfg.job_type and types and JobType(cfg.job_type) not in types:
            continue
        salary = None
        # LinkedIn labels prose estimates separately. Indeed and Glassdoor's parsed
        # amounts do not distinguish estimates from employer pay.
        if provider == "linkedin":
            if raw["salary_source"] == "direct_data":
                salary = {
                    field: raw[field]
                    for field in ("interval", "min_amount", "max_amount", "currency")
                } | {"source": "direct_data"}
            elif key in scraper.known_postings or (
                row.id in resumed and not scraper.checkpoint.get("detail_attempts", {}).get(row.id)
            ):
                # The description can outlive its cache window in a resumed check.
                cached = source.get("known", {}).get(key, {}).get("salary")
                if isinstance(cached, dict) and cached.get("source") == "direct_data":
                    salary = cached
        if description and row.id not in resumed and key not in scraper.known_postings:
            source.setdefault("detail_checks", {})[key] = datetime.now(UTC).isoformat(
                timespec="microseconds"
            )
        items.append(
            {
                "title": row.title[:400],
                "company": (row.company or "")[:300],
                "location": row.location.display_location() if row.location else "",
                "url": row.job_url,
                "posting": description[:200000],
                "source_key": key,
                "metadata": {
                    "source": provider,
                    "collector": "sites",
                    "collector_version": "1.4.1",
                    "is_remote": remote,
                    "job_type": types[0].value if types else None,
                    "job_types": [value.value for value in types or []],
                    "date_posted": raw.get("date_posted"),
                    "salary": salary,
                    "external_id": row.id,
                    "description_complete": complete,
                    "description_status": "complete"
                    if complete
                    else "truncated"
                    if len(description) > 200000
                    else "pending"
                    if scraper.checkpoint.get("pending_details")
                    else "unavailable",
                },
                "raw": raw,
            }
        )
    if source.get("on_item"):
        source["streamed"] = True
        for item in items:
            source["on_item"](item)
    if scraper.checkpoint.get("complete"):
        scraper.checkpoint["unavailable_descriptions"] = sum(
            not item["metadata"]["description_complete"] for item in items
        )
        scraper.checkpoint.pop("jobs", None)
        scraper.checkpoint.pop("detail_attempts", None)
        if scraper.on_checkpoint:
            scraper.on_checkpoint(scraper.checkpoint)
    diagnostic = budget.diagnostics()
    if scraper.error and budget.blocked is None:
        diagnostic.update(state="error", message=scraper.error[:500])
    if scraper.warnings:
        diagnostic["warnings"] = scraper.warnings
        if not items and diagnostic["state"] == "ok":
            diagnostic.update(state="warning", message="; ".join(scraper.warnings)[:500])
    # A challenge or schema error must not appear as a successful empty search.
    if diagnostic["state"] == "error":
        raise DomainError(
            403 if scraper.error_code == "provider_access" else 502,
            scraper.error_code or "provider_response",
            f"{provider}: {diagnostic['message']}",
            diagnostic,
        )
    return items, diagnostic
