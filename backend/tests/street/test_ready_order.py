from chai.demo import seed_demo
from chai.web.app import create_app


def demo(tmp_path):
    app = create_app(tmp_path / "demo.sqlite", start_worker=False, demo=True)
    seed_demo(app)
    return app.state.workspace


def sending_order(item):
    """The next deadline, then the priority, then the oldest."""
    return (
        item["deadline"] is None,
        item["deadline"] or "",
        item["priority"] or 6,
        item["created_at"],
    )


def test_what_is_ready_goes_in_one_order_wherever_it_is_listed(tmp_path):
    workspace = demo(tmp_path)
    for sort in ("needs", "deadline"):
        items = workspace.list_applications(sort=sort, limit=50)["items"]
        ready = [item for item in items if item["ready"]]
        assert ready == sorted(ready, key=sending_order)


def test_a_day_to_keep_comes_before_everything_else(tmp_path):
    items = demo(tmp_path).list_applications(sort="needs", limit=50)["items"]
    days = [
        item["answer_by"] if item["stage"] == "offer" else (item["next_interview"] or {}).get("day")
        for item in items
        if item["stage"] != "closed"
    ]
    kept = [day for day in days if day]
    assert kept
    assert days[: len(kept)] == sorted(kept)
