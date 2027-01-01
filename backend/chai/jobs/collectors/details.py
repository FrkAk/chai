"""Resume a public search one ad at a time."""

from datetime import datetime, timedelta

from ...common import now, posting_complete
from ...errors import DomainError
from .policy import ProviderDeferred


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
    scheduled = source.get("scheduled", False)
    opened = source.get("opened", {})
    checked = source.get("detail_checked", {})
    started = datetime.fromisoformat(now())
    recent = (started - timedelta(days=1)).isoformat(timespec="microseconds")
    if "pending_details" not in state:
        refs = listing()
        pending = refs[:limit]
        if scheduled:
            unread, known = [], []
            listed = set()
            for entry in refs[:2000]:
                key = provider + ":" + resolve(entry)[0]
                listed.add(key)
                group = known if key in source["known"] else unread
                group.append((max(opened.get(key, ""), checked.get(key, "")), entry))
            for key in opened.keys() - listed:
                if key.startswith(provider + ":"):
                    del opened[key]
            # Stable order for ties. Never tried first, then failed pages, then saved ads.
            unread.sort(key=lambda pair: pair[0])
            known.sort(key=lambda pair: pair[0])
            pending = [entry for _, entry in unread + known[: max(0, limit - len(unread))]]
        state.update(
            pending_details=pending,
            listed=len(refs),
            unavailable_descriptions=0,
            complete=not refs,
        )
        if save:
            save(state)
    items = []
    pending = state["pending_details"]
    cutoff = started - timedelta(hours=config.hours_old)
    for _ in range(min(limit, len(pending))):
        ref, url = resolve(pending[0])
        key = provider + ":" + ref
        last = max(opened.get(key, ""), checked.get(key, ""))
        if not recent < last <= now():
            try:
                item = read(url)
            except ProviderDeferred as error:
                if not scheduled:
                    raise
                # Save earlier misses without counting the deferred request as a visit.
                source["collection_error"] = error
                break
            except DomainError as error:
                if (error.details or {}).get("http_status") in (404, 410):
                    item = {}
                elif scheduled and error.code in (
                    "provider_response",
                    "source_http",
                    "source_encoding",
                    "source_too_large",
                    "source_unavailable",
                ):
                    # Let the task save this turn before it reports the failure.
                    opened[key] = recent
                    source["collection_error"] = error
                    break
                else:
                    raise
            complete = item and posting_complete(item["posting"], item["metadata"], {})
            if scheduled:
                # Like a failed board page, an unreadable ad is due on the next visit.
                opened[key] = now() if complete else recent
            if not complete:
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
    if scheduled and state["listed"] > 2000:
        source["candidate_capped"] = True
    if state["unavailable_descriptions"]:
        source["skipped_ads"] = state["unavailable_descriptions"]
    return items
