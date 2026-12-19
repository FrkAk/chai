"""The job site's own fields and the places named in its address."""

from .facts import resolve_salaries, unique
from .location import field_facts
from .provider import provider_facts

# The job check bounds long ads.
POSTING_CHARS = 100_000


def extract(location, metadata, metadata_origin="caller"):
    """Read fields supplied by the site and the places named in the ad’s address."""
    found = (
        list(provider_facts(metadata))
        if metadata_origin == "provider" and isinstance(metadata, dict)
        else []
    )
    resolve_salaries(found)
    found.extend(field_facts(location or ""))
    for item in found:
        if item["fact"] == "work_mode" and item["value"] == "remote":
            found.append({**item, "fact": "remote_countries", "value": "unknown"})
            break
    return unique(found)
