"""Plan readings use only subscription status and the program's control channel."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

import pytest

from answers import agreed
from chai.assistant import plan
from chai.jobs.judging import settings
from doubles import Clock

URL = "/api/v1/ai/plan"
MATCHING = "/api/v1/matching"
ACCOUNT = "reader@example.org"
CLOCK = Clock()
# Codex tells its account and its limits in a start each.
STARTS = {"claude": ["login", "plan"], "codex": ["login", "server", "server"]}
HOUR = CLOCK.stamp(3600)

PROGRAM = """
import json, os, sys, time
from pathlib import Path

here = Path(sys.argv[0])
args = sys.argv[1:]
assert "CHAI_TOKEN" not in os.environ and "OPENAI_API_KEY" not in os.environ
with here.with_suffix(".calls").open("a") as calls:
    calls.write(("login" if "status" in args else "server" if "app-server" in args else "plan") + "\\n")
if "status" in args:
    if here.name == "claude":
        assert os.environ["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
        print(json.dumps({"authMethod":"claude.ai", "email":"reader@example.org"}))
    else:
        print("Logged in using ChatGPT", file=sys.stderr)
    sys.exit()

response = json.loads(here.with_suffix(".json").read_text())
first = json.loads(input())
if here.name == "claude":
    assert Path.cwd().name == "plan" and not list(Path.cwd().iterdir())
    if "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" in os.environ:
        response = {"rate_limits_available":True, "rate_limits":None}
    else:
        for flag in ("TELEMETRY", "ERROR_REPORTING", "AUTOUPDATER", "FEEDBACK_COMMAND"):
            assert os.environ["DISABLE_" + flag] == "1"
    assert "--safe-mode" in args and "--restricted" in args and "-p" in args
    assert args[args.index("--input-format")+1] == args[args.index("--output-format")+1] == "stream-json"
    assert first["type"] == "control_request"
    assert first["request"] == {"subtype":"get_usage", "skip_behaviors":True}
    result = {"request_id":first["request_id"], "subtype":"success", "response":response}
    if response == "old":
        result.update(subtype="error", error="Unknown request: get_usage")
    event = {"type":"control_response","response":result}
else:
    assert args[0] == "app-server" and args[args.index("--disable")+1] == "plugins"
    assert 'cli_auth_credentials_store="keyring"' in args
    assert first["method"] == "initialize"
    print(json.dumps({"id":first["id"], "result":{}}), flush=True)
    assert json.loads(input())["method"] == "initialized"
    request = json.loads(input())
    if request["method"] == "account/read":
        account = {"type":"chatgpt", "email":"reader@example.org", "planType":"plus"}
        print(json.dumps({"id":request["id"], "result":{"account":account}}), flush=True)
        sys.exit()
    assert request["method"] == "account/rateLimits/read"
    assert Path.cwd().name == "plan" and not list(Path.cwd().iterdir())
    event = {"id":request["id"], "result":response}
    if response == "old":
        event = {"id":request["id"], "error":{"code":-32601, "message":"Method not found"}}
    if response == "variant":
        event = {"id":request["id"], "error":{"code":-32600,
                 "message":"Invalid request: unknown variant `account/rateLimits/read`"}}
if response == "giant":
    print("x" * 80000, flush=True)
if response == "invalid":
    print("{", flush=True)
    time.sleep(60)
if response == "crash":
    sys.exit(7)
if response == "silent":
    time.sleep(60)
if isinstance(response, dict) and response.get("noise"):
    print("Starting up", flush=True)
print('{"type":"notice"}', flush=True)
print(json.dumps(event), flush=True)
assert sys.stdin.read() == ""
if isinstance(response, dict) and response.get("exit"):
    sys.exit(1)
"""


@pytest.fixture
def local(tmp_path, monkeypatch):
    """Put stand-ins first and keep all configuration in this test's folder."""
    monkeypatch.setenv("CHAI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "store"))
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    monkeypatch.setenv("CHAI_TOKEN", "synthetic")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(plan, "now", CLOCK.stamp)
    for name in ("claude", "codex"):
        cli = tmp_path / name
        cli.write_text(f"#!{sys.executable}\n{PROGRAM}")
        cli.chmod(0o700)

    def serve(name, answer):
        """Set the program's answer and return the file that counts starts."""
        (tmp_path / f"{name}.json").write_text(json.dumps(answer))
        return tmp_path / f"{name}.calls"

    return serve


def allow(client, name, account=ACCOUNT):
    """Grant permission for one account through the owner operation."""
    version = client.get(MATCHING).json()["version"]
    response = client.patch(
        MATCHING,
        json={
            "allowed": True,
            "enabled": True,
            "provider": name,
            "account": account,
            "daily_limit": 5,
            "expected_version": version,
            "agreed": agreed(client, provider=name),
        },
    )
    assert response.status_code == 200, response.text


def read(client, program="claude"):
    """Read the owner's plan as the dashboard would."""
    response = client.get(URL, params={"program": program})
    assert response.status_code == 200, response.text
    return response.json()


def claude(**limits):
    """Include values which the server must discard."""
    return {
        "rate_limits_available": True,
        "rate_limits": limits,
        "session": {"total_cost_usd": 999},
    }


def codex(minutes, used=52, **extra):
    """A single Codex window can have any duration and a Unix reset time."""
    window = {"windowDurationMins": minutes, "usedPercent": used, "resetsAt": int(CLOCK()) + 3600}
    return {
        "rateLimits": {
            "primary": window | extra,
            "secondary": None,
            "credits": {"balance": "private"},
        }
    }


@pytest.mark.parametrize(
    ("name", "answer", "expected"),
    [
        (
            "claude",
            claude(
                five_hour={"utilization": 0.5, "resets_at": HOUR},
                seven_day={"utilization": 100, "resets_at": HOUR},
                other="private",
            ),
            [(300, 0.5), (10080, 100)],
        ),
        (
            "claude",
            claude(five_hour=None, seven_day={"utilization": 0, "resets_at": HOUR}),
            [(10080, 0)],
        ),
        ("codex", codex(43200), [(43200, 52)]),
        ("codex", codex(10080), [(10080, 52)]),
        ("claude", claude(five_hour={"utilization": 101, "resets_at": HOUR}), [(300, 100)]),
        ("codex", codex(300, 112), [(300, 100)]),
        ("codex", codex(300) | {"noise": True}, [(300, 52)]),
        ("codex", codex(300) | {"exit": True}, [(300, 52)]),
    ],
)
def test_only_account_windows_are_kept(client, app, local, name, answer, expected):
    """Keep durations and percentages as reported and drop all other data."""
    calls = local(name, answer)
    allow(client, name)
    result = read(client, name)
    assert result["state"] == "known"
    assert datetime.fromisoformat(result["read_at"]) == CLOCK.moment
    assert [(w["minutes"], w["used_percent"]) for w in result["windows"]] == expected
    assert all(
        datetime.fromisoformat(w["resets_at"]) == datetime.fromisoformat(HOUR)
        for w in result["windows"]
    )
    saved = str(app.state.workspace.get_settings("ai_plan"))
    assert not any(word in saved for word in (ACCOUNT, "private", "credits", "cost", "session"))
    assert calls.read_text().splitlines() == STARTS[name]


@pytest.mark.parametrize(
    ("name", "answer"),
    [
        ("claude", claude(future={"utilization": 1})),
        ("claude", claude(seven_day={"utilization": "42", "resets_at": HOUR})),
        ("claude", claude(five_hour={"utilization": True, "resets_at": HOUR})),
        ("claude", claude(five_hour={"utilization": 10, "resets_at": "no date"})),
        ("claude", {"rate_limits_available": False, "rate_limits": None}),
        ("codex", codex(0)),
        ("codex", codex(50000)),
        ("codex", codex(True)),
        ("codex", codex(300, -1)),
        ("codex", codex(300, resetsAt=1)),
        ("codex", codex(300, resetsAt=int(CLOCK()) + 86400)),
        ("codex", codex(300, resetsAt="tomorrow")),
        ("codex", {"rateLimits": []}),
        ("claude", "giant"),
        ("codex", "invalid"),
        ("claude", "crash"),
        ("codex", "silent"),
        ("codex", "old"),
        ("codex", "variant"),
        ("claude", "old"),
    ],
)
def test_a_failed_read_also_counts(client, local, monkeypatch, name, answer):
    """No answer, an old program and invalid data never start a second request."""
    if answer in ("silent", "invalid"):
        monkeypatch.setattr(plan, "TIMEOUT", 1)
    calls = local(name, answer)
    allow(client, name)
    for _ in range(2):
        result = read(client, name)
        assert result["state"] == ("update_required" if answer in ("old", "variant") else "unknown")
        assert result["windows"] == []
    assert calls.read_text().splitlines() == STARTS[name]


def test_permission_is_required_and_follows_the_account(client, local):
    """A choice alone grants nothing. A different login never sees get_usage."""
    calls = local("claude", claude(five_hour={"utilization": 34, "resets_at": HOUR}))
    assert client.patch("/api/v1/preparation", json={"harness": "claude"}).is_success
    assert read(client)["state"] == "unknown" and not calls.exists()
    allow(client, "claude", "other@example.org")
    assert read(client)["state"] == "unknown"
    assert calls.read_text().splitlines() == ["login"]


def test_two_askers_share_one_reading_until_fifteen_minutes_pass(client, local, monkeypatch):
    """The last answer survives repeated calls, but never changes accounts."""
    clock = Clock()
    monkeypatch.setattr(plan, "now", clock.stamp)
    calls = local("codex", codex(300))
    allow(client, "codex")
    start = Barrier(2)

    def ask(_):
        """Enter both requests at once."""
        start.wait(timeout=5)
        return read(client, "codex")

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(ask, range(2))
    assert first == second and first["state"] == "known"
    clock.advance(899)
    assert read(client, "codex") == first
    assert calls.read_text().splitlines() == STARTS["codex"]
    clock.advance(1)
    local("codex", codex(300, 88))
    assert read(client, "codex")["windows"][0]["used_percent"] == 88
    allow(client, "codex", "other@example.org")
    assert read(client, "codex")["windows"] == []
    assert calls.read_text().splitlines() == STARTS["codex"] * 2


def test_a_waiting_job_shares_the_owners_reading_without_disclosing_it(client, local, token, app):
    """No job, no reading. The runner receives only the ordinary sign-in challenge."""
    calls = local("codex", codex(300))
    allow(client, "codex")
    client.put(
        "/api/v1/preferences/looking_for",
        json={"expected_version": 0, "items": [{"text": "Nights"}]},
    )
    headers = token(scope="matching")["headers"]
    assert client.get(URL, params={"program": "codex"}, headers=headers).status_code == 403
    assert (
        client.post(MATCHING + "/next", headers=headers, json={}).json()["wait"]
        == "nothing_waiting"
    )
    assert not calls.exists()
    app.state.workspace.ingest_job({"title": "Bakery", "posting": "Nights"})
    result = client.post(MATCHING + "/next", headers=headers, json={}).json()
    assert result["wait"] == "check_cli" and "windows" not in result
    assert calls.read_text().splitlines() == STARTS["codex"]
    assert read(client, "codex")["state"] == "known"
    assert calls.read_text().splitlines() == STARTS["codex"]


def test_a_failed_refresh_keeps_the_last_reset_private(client, app, local, monkeypatch):
    """An old answer stays dated and cannot pass for a fresh reading."""
    clock = Clock()
    monkeypatch.setattr(plan, "now", clock.stamp)
    local("codex", codex(300, 90))
    allow(client, "codex")
    first = read(client, "codex")
    assert first["state"] == "known"
    clock.advance(900)
    local("codex", "crash")
    failed = read(client, "codex")
    assert failed["state"] == "unknown" and not failed["windows"]
    assert read(client, "codex") == failed
    saved = app.state.workspace.get_settings("ai_plan")["data"]["codex"]
    assert saved["last"] == first


def test_withdrawing_permission_during_login_stops_the_request(client, app, local, monkeypatch):
    """Allow a concurrent edit while the program runs. It wins before any control request."""
    calls = local("claude", claude(five_hour={"utilization": 34, "resets_at": HOUR}))
    allow(client, "claude")
    probe = plan.detection.probe

    def withdraw(*args, **kwargs):
        """End the grant while the sign-in check is in flight."""
        login = probe(*args, **kwargs)
        app.state.workspace.set_settings("matching", {"allowed": {}})
        return login

    monkeypatch.setattr(plan.detection, "probe", withdraw)
    assert read(client)["state"] == "unknown"
    assert calls.read_text().splitlines() == ["login"]


def test_each_program_has_its_own_cooldown(client, local):
    """Changing programs does not spend the other one's reading."""
    first = local("claude", claude(five_hour={"utilization": 78, "resets_at": HOUR}))
    allow(client, "claude")
    assert read(client)["state"] == "known"
    answer = codex(240)
    answer["rateLimits"]["secondary"] = codex(10080, 14)["rateLimits"]["primary"]
    second = local("codex", answer)
    allow(client, "codex")
    result = read(client, "codex")
    assert [w["minutes"] for w in result["windows"]] == [240, 10080]
    allow(client, "claude")
    assert read(client)["windows"][0]["used_percent"] == 78
    assert first.read_text().splitlines() == STARTS["claude"]
    assert second.read_text().splitlines() == STARTS["codex"]


def test_unstarted_window_has_no_reset(client, local):
    """Claude can report an unused window before its clock starts."""
    local("claude", claude(five_hour={"utilization": 0, "resets_at": None}))
    allow(client, "claude")
    assert read(client)["windows"] == [{"minutes": 300, "used_percent": 0, "resets_at": None}]


@pytest.mark.parametrize(
    "bad",
    [
        {"utilization": 101, "resets_at": CLOCK.stamp(-1)},
        {"utilization": None, "resets_at": HOUR},
        {"utilization": 1, "resets_at": CLOCK.stamp(90000)},
        {"utilization": 1, "resets_at": "bad date"},
    ],
)
def test_bad_short_window_leaves_the_week(client, local, bad):
    """A bad reset or percentage has no bearing on the other window."""
    local("claude", claude(five_hour=bad, seven_day={"utilization": 62, "resets_at": HOUR}))
    allow(client, "claude")
    assert [w["minutes"] for w in read(client)["windows"]] == [10080]


def test_model_limit_is_not_the_account_limit(client, local):
    """A model-specific bucket cannot stand in for the whole plan."""
    answer = codex(300)
    answer["rateLimits"]["limitId"] = "other-model"
    local("codex", answer)
    allow(client, "codex")
    assert read(client, "codex")["state"] == "unknown"


def test_expired_codex_window_does_not_hide_the_other(client, local):
    """Codex may put the expired window first."""
    answer = codex(10080, resetsAt=int(CLOCK()))
    answer["rateLimits"]["secondary"] = codex(300, 22)["rateLimits"]["primary"]
    local("codex", answer)
    allow(client, "codex")
    assert [w["minutes"] for w in read(client, "codex")["windows"]] == [300]


def test_reading_budget_leaves_room_to_stop():
    """Both the account check and the control exchange share this budget."""
    assert plan.TIMEOUT <= 10


def test_a_reset_can_pass_while_the_answer_is_cached(client, local, monkeypatch):
    """An old percentage disappears at reset, without spending a new reading."""
    clock = Clock()
    monkeypatch.setattr(plan, "now", clock.stamp)
    calls = local("codex", codex(300, resetsAt=int(clock()) + 15))
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    clock.advance(15)
    assert read(client, "codex")["state"] == "unknown"
    assert calls.read_text().splitlines() == STARTS["codex"]


@pytest.mark.parametrize("minutes", [10080, 40320, 43200, 44640])
def test_last_reading_follows_duration_and_grant(client, app, local, monkeypatch, minutes):
    """A long primary window survives a failed refresh, but not another grant."""
    clock = Clock()
    monkeypatch.setattr(plan, "now", clock.stamp)
    monkeypatch.setattr(settings, "now", clock.stamp)
    answer = codex(minutes, 88)
    answer["rateLimits"].update(limitId="codex", secondary=codex(1440, 31)["rateLimits"]["primary"])
    local("codex", answer)
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    clock.advance(901)
    local("codex", "crash")
    assert read(client, "codex")["state"] == "unknown"
    ws = app.state.workspace
    with ws.db.transaction() as conn:
        last = settings.last_plan(ws, conn, "codex")
        assert last.short.read_at == clock.moment - timedelta(seconds=901)
        assert last.short.used_percent == 31 and last.long.used_percent == 88
    allow(client, "codex", "other@example.org")
    with ws.db.transaction() as conn:
        assert settings.last_plan(ws, conn, "codex") is None


def test_fullest_short_window_wins(client, app, local, monkeypatch):
    """Two short limits leave the long window unknown."""
    monkeypatch.setattr(settings, "now", CLOCK.stamp)
    answer = codex(300, 85)
    answer["rateLimits"]["secondary"] = codex(1440, 30)["rateLimits"]["primary"]
    local("codex", answer)
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    ws = app.state.workspace
    with ws.db.transaction() as conn:
        last = settings.last_plan(ws, conn, "codex")
    assert last.short.minutes == 300 and last.long is None


@pytest.fixture
def clock(monkeypatch):
    """Keep the plan reader and judging on the same clock."""
    timer = Clock()
    monkeypatch.setattr(plan, "now", timer.stamp)
    monkeypatch.setattr(settings, "now", timer.stamp)
    return timer


def last(app, program="codex"):
    """Read the cached limits as the queue sees them."""
    ws = app.state.workspace
    with ws.db.transaction() as conn:
        return settings.last_plan(ws, conn, program)


def test_clock_rollback_allows_a_new_attempt(client, app, local, clock):
    """A later timestamp cannot keep a stale reading in use or delay its replacement."""
    calls = local("codex", codex(300, 75))
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    clock.advance(-7200)
    local("codex", "crash")
    assert read(client, "codex")["state"] == "unknown"
    assert calls.read_text().splitlines() == STARTS["codex"] * 2
    clock.advance(7200)
    assert last(app) is None


def test_future_reading_is_unknown(client, local, clock):
    """Even within a valid attempt's cooldown, reject a future reading."""
    local("codex", codex(300))
    allow(client, "codex")
    saved = settings.Plan.model_validate(read(client, "codex"))
    clock.advance(-60)
    assert saved.current(clock.moment).state == "unknown"


@pytest.mark.parametrize(
    "short",
    [
        None,
        {"utilization": None, "resets_at": HOUR},
        {"utilization": 90, "resets_at": CLOCK.stamp(60)},
    ],
)
def test_week_alone_differs_from_an_unknown_short_limit(client, app, local, clock, short):
    """The week must not replace a short window whose value is unknown."""
    local("claude", claude(five_hour=short, seven_day={"utilization": 48, "resets_at": HOUR}))
    allow(client, "claude")
    assert read(client)["state"] == "known"
    clock.advance(61)
    reading = last(app, "claude")
    assert reading.short is None and reading.long.used_percent == 48
    assert reading.has_short == (short is not None)


def test_no_reset_ends_after_one_window(client, app, local, clock):
    """Missing reset times do not make a reading last forever."""
    local("codex", codex(5, 65, resetsAt=None))
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    clock.advance(300)
    assert read(client, "codex")["state"] == "unknown"
    assert last(app).short is None


@pytest.mark.parametrize(
    ("minutes", "kind"), [(1512, "short"), (9576, "long"), (10584, "long"), (45360, "long")]
)
def test_duration_tolerance(client, app, local, clock, minutes, kind):
    """Programs can round the duration of a day, week or month."""
    local("codex", codex(minutes))
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    reading = last(app)
    assert reading and getattr(reading, kind).minutes == minutes


def test_login_mismatch_forgets_the_last_reading(client, app, local, clock):
    """An account change during refresh is not an ordinary failure."""
    calls = local("codex", codex(300, 92))
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    cli = calls.with_suffix("")
    cli.write_text(cli.read_text().replace(ACCOUNT, "other@example.org"))
    clock.advance(901)
    assert read(client, "codex")["state"] == "unknown"
    assert last(app) is None
    assert "last" not in app.state.workspace.get_settings("ai_plan")["data"]["codex"]


def test_runner_can_notice_the_account_change_first(client, app, local, token):
    """The runner's sign-in check can fail while the last reading is still fresh."""
    local("codex", codex(300))
    allow(client, "codex")
    assert read(client, "codex")["state"] == "known"
    ws = app.state.workspace
    grant = ws.get_settings("matching")["data"]["allowed"]
    result = client.post(
        MATCHING + "/report",
        headers=token(scope="matching")["headers"],
        json={"harness": "codex", "permission": grant["id"], "state": "account_changed"},
    )
    assert result.is_success
    assert "last" not in ws.get_settings("ai_plan")["data"]["codex"]


def test_unreadable_codex_duration_does_not_prove_a_week_only_plan(client, app, local, clock):
    """The runner cannot guess the missing duration from the order of the windows."""
    answer = codex(10080)
    answer["rateLimits"]["secondary"] = {"windowDurationMins": None, "usedPercent": 25}
    local("codex", answer)
    allow(client, "codex")
    result = read(client, "codex")
    assert set(result) == {"state", "read_at", "windows"}
    assert [w["minutes"] for w in result["windows"]] == [10080]
    reading = last(app)
    assert reading.has_short and reading.short is None
    assert reading.has_long and reading.long.used_percent == 52


def test_a_full_limit_outlives_answers_that_leave_out_its_value(client, app, local, clock):
    """It keeps the time of its own reading, until it starts again or can be read again."""

    def ask(short):
        """Read the plan a quarter of an hour later, with the week at 48 percent."""
        clock.advance(901)
        local("claude", claude(five_hour=short, seven_day={"utilization": 48, "resets_at": week}))
        shown = read(client)
        assert [w["minutes"] for w in shown["windows"]] == ([300] if short != broken else []) + [
            10080
        ]
        return last(app, "claude")

    week, broken = clock.stamp(6 * 86400), {"utilization": None, "resets_at": HOUR}
    allow(client, "claude")
    full = {"utilization": 95, "resets_at": clock.stamp(4 * 3600)}
    first = ask(full)
    for _ in range(2):
        reading = ask(broken)
        assert (reading.short, reading.long.used_percent) == (first.short, 48)
        assert reading.long.read_at == clock.moment
    clock.advance(901)
    local("claude", "crash")
    assert read(client)["state"] == "unknown"
    assert last(app, "claude").short == first.short
    assert ask(full | {"utilization": 20}).short.used_percent == 20
    assert ask(broken).short.used_percent == 20
    clock.advance(4 * 3600)
    reading = last(app, "claude")
    assert reading.has_short and reading.short is None


def test_a_yearly_window_is_neither_short_nor_long(client, app, local, clock):
    """A valid length above a month says nothing about the other two limits."""
    answer = codex(10080)
    answer["rateLimits"]["secondary"] = codex(525600, 99)["rateLimits"]["primary"]
    local("codex", answer)
    allow(client, "codex")
    assert [w["minutes"] for w in read(client, "codex")["windows"]] == [10080]
    reading = last(app)
    assert reading.long.used_percent == 52 and not reading.has_short


def test_only_the_same_account_keeps_its_reading_after_off_and_on(client, app, local, clock):
    """Turning the checks off and on is no way round a limit."""
    local("claude", claude(five_hour={"utilization": 95, "resets_at": HOUR}))
    allow(client, "claude")
    read(client)
    version = client.get(MATCHING).json()["version"]
    client.patch(MATCHING, json={"enabled": False, "expected_version": version}).raise_for_status()
    allow(client, "claude")
    assert last(app, "claude").short.used_percent == 95
    assert read(client)["windows"][0]["used_percent"] == 95
    allow(client, "claude", "other@example.org")
    assert last(app, "claude") is None
