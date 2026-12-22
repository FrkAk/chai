"""The demo's sources and the checks they ran."""

import json

from ..actors import OWNER, acting_as
from ..common import encode, new_id
from ..jobs.discovery.models import RSSConfig, SourceCreate
from . import marker
from .marker import ago


def add_sources(app):
    """Add searches, a company board and a feed; their ids by key."""
    db, discovery = app.state.workspace.db, app.state.discovery

    # Searches and company boards use the same settings as the dashboard.
    sources = {}
    with marker.moment(db, days=65), acting_as(OWNER):
        for key, value in (
            (
                "search",
                SourceCreate(
                    name="Backend roles, Amsterdam",
                    kind="sites",
                    config={
                        "query": "backend engineer python",
                        "location": "Amsterdam",
                        "country": "netherlands",
                        "providers": ["linkedin", "indeed"],
                        "results_wanted": 30,
                        "hours_old": 72,
                    },
                    filters={"exclude_titles": ["intern", "working student"]},
                    enabled=True,
                    schedule={
                        "kind": "daily",
                        "times": ["07:00"],
                        "timezone": "Europe/Berlin",
                    },
                ),
            ),
            (
                "europe",
                SourceCreate(
                    name="Data and backend roles, Europe",
                    kind="sites",
                    config={
                        "query": "data platform engineer python",
                        "location": "Europe",
                        "providers": ["linkedin"],
                        "results_wanted": 40,
                        "hours_old": 72,
                    },
                    filters={"exclude_titles": ["intern", "working student"]},
                    enabled=True,
                    schedule={
                        "kind": "daily",
                        "times": ["07:30"],
                        "timezone": "Europe/Berlin",
                    },
                ),
            ),
            (
                "voltline",
                SourceCreate(
                    name="Voltline Grid Analytics careers",
                    kind="greenhouse",
                    url="https://careers.voltline.example.org/jobs",
                    config={"board": "voltline"},
                    enabled=True,
                ),
            ),
        ):
            sources[key] = discovery.create_source(value)["id"]
        for key, query, location in (
            ("munich", "Forward deployed", "Munich"),
            ("berlin", "Integrations", "Berlin"),
            ("lisbon", "Backend", "Lisbon"),
            ("data", "Data engineering", "Munich"),
            ("platform", "Platform", "Berlin"),
            ("solutions", "Solutions", "Amsterdam"),
            ("support", "Customer support", "Munich"),
            ("operations", "Operations", "Lisbon"),
        ):
            sources[key] = discovery.create_source(
                SourceCreate(
                    name=f"{query}, {location}",
                    kind="sites",
                    config={"query": query, "location": location, "providers": ["linkedin"]},
                    enabled=True,
                )
            )["id"]
    # A feed's address is resolved when it is saved; stored directly, without the network.
    feed = "https://example.org/jobs/remote-python.rss"
    with marker.moment(db, days=40), db.transaction() as conn:
        sources["feed"] = new_id()
        saved = ago()
        conn.execute(
            "INSERT INTO sources(id,name,kind,config,enabled,schedule,last_scheduled_at,"
            "created_at,updated_at) VALUES(?,?,?,?,1,?,?,?,?)",
            (
                sources["feed"],
                "Remote Python jobs feed",
                "rss",
                encode(
                    {
                        **RSSConfig(url=feed, max_results=50).model_dump(),
                        "url": feed,
                        "filters": {
                            "titles": ["python", "backend", "platform"],
                            "locations": [],
                            "exclude_titles": [],
                        },
                    }
                ),
                encode({"kind": "interval", "minutes": 720}),
                saved,
                saved,
                saved,
            ),
        )
    return sources


def seed_history(records):
    """Record recent checks for the scheduled searches, feed and board."""
    with records.workspace.db.transaction() as conn:
        # It replaces the first checks the new sources queued when they were added.
        conn.execute("DELETE FROM tasks WHERE kind='collect'")
        conn.execute("DELETE FROM collection_runs")
        for source, name, received, created, hours in (
            ("search", "Backend roles, Amsterdam", 24, 3, 28),
            ("search", "Backend roles, Amsterdam", 27, 5, 4),
            ("europe", "Data and backend roles, Europe", 38, 9, 3),
            ("voltline", "Voltline Grid Analytics careers", 9, 1, 3),
            ("feed", "Remote Python jobs feed", 18, 6, 2),
            ("munich", "Forward deployed, Munich", 2, 0, 5),
            ("berlin", "Integrations, Berlin", 1, 0, 5),
            ("lisbon", "Backend, Lisbon", 1, 0, 6),
        ):
            run_id, started = new_id(), ago(hours=hours)
            finished = ago(hours=hours, seconds=-40)
            conn.execute(
                "INSERT INTO collection_runs(id,source_id,source_name,source_version,"
                "source_snapshot,created_at) VALUES(?,?,?,1,'{}',?)",
                (run_id, records.sources[source], name, started),
            )
            conn.execute(
                "INSERT INTO tasks(id,kind,source_id,run_id,state,payload,result,attempts,"
                "next_run_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,1,?,?,?)",
                (
                    new_id(),
                    "collect",
                    records.sources[source],
                    run_id,
                    "succeeded",
                    json.dumps(
                        {"provider": source if source in ("voltline", "feed") else "linkedin"}
                    ),
                    json.dumps(
                        {
                            "received": received,
                            "created": created,
                            "existing": received - created,
                            "started_at": started,
                            "processing_seconds": 31.5,
                            "http_requests": 4,
                        }
                    ),
                    started,
                    started,
                    finished,
                ),
            )
            conn.execute(
                "UPDATE sources SET last_run_at=?,last_scheduled_at=? WHERE id=?",
                (finished, started, records.sources[source]),
            )
