"""Resume a public search one ad at a time."""

from datetime import UTC, datetime, timedelta

from ...common import now, posting_complete
from ...errors import DomainError


def _in_range(metadata, cutoff):
    """Compare exact moments only when the ad gave a time zone. Keep undated ads."""
    if moment := metadata.get("published_at"):
        return datetime.fromisoformat(moment) >= cutoff
    day = metadata.get("date_posted")
    return not day or day >= cutoff.date().isoformat()


def collect_details(config, source, provider, limit, listing, resolve, read):
    """Keep only site references in the checkpoint and resolve them before each visit."""
    state = source.get("checkpoint", {})
    save = source.get("on_checkpoint")
    if "pending_details" not in state:
        refs = listing()
        state.update(
            pending_details=refs[:limit],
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
        ref, url = resolve(pending[0])
        key = provider + ":" + ref
        if not recent < source.get("detail_checked", {}).get(key, "") <= now():
            try:
                item = read(url)
            except DomainError as error:
                if (error.details or {}).get("http_status") not in (404, 410):
                    raise
                item = {}
            if not item or not posting_complete(item["posting"], item["metadata"], {}):
                state["unavailable_descriptions"] += 1
            elif _in_range(item["metadata"], cutoff):
                item.update(source_key=key, url=item.get("url") or url)
                item["metadata"].update(source=provider, external_id=ref)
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
