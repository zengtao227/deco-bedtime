import json
from datetime import datetime
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from deco_bedtime import router as router_module
from deco_bedtime.access import ALERT_AFTER_FAILURES, AccessControl
from deco_bedtime.access import is_scheduled as is_scheduled_in
from deco_bedtime.access import next_change as next_change_in
from deco_bedtime.config import load_config
from deco_bedtime.main import Worker
from deco_bedtime.storage import init_db
from deco_bedtime.web import create_app

ZONE = ZoneInfo("Europe/Berlin")
ANNA, BEN, SERVER = "02-00-00-00-00-01", "02-00-00-00-00-02", "02-00-00-00-00-99"
ONLINE = [
    {"mac": ANNA, "name": "tablet-1"},
    {"mac": BEN, "name": "tablet-2"},
    {"mac": SERVER, "name": "server"},
]


def is_scheduled(plan, now):
    return is_scheduled_in(plan, now, ZONE)


def next_change(plan, now):
    return next_change_in(plan, now, ZONE)


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=ZONE).timestamp()


def schedule(**changes):
    """周日到周四 23:00，周五周六 23:30，早上 07:00 恢复。"""
    days = [
        {"on": True, "stop": "23:30" if d in (4, 5) else "23:00", "resume": "07:00"}
        for d in range(7)
    ]
    for day, value in changes.items():
        days[int(day[1:])].update(value)
    return {"enabled": True, "days": days}


# 2026-12-24 是周四，25 周五，26 周六，27 周日
@pytest.mark.parametrize(
    "when,blocked",
    [
        ("2026-12-24T22:59", False),
        ("2026-12-24T23:00", True),
        ("2026-12-25T06:59", True),
        ("2026-12-25T07:00", False),
        ("2026-12-25T23:15", False),
        ("2026-12-25T23:30", True),
        ("2026-12-27T23:00", True),
    ],
)
def test_weekday_weekend_and_midnight(when, blocked):
    assert is_scheduled(schedule(), at(when)) is blocked


def test_stop_after_midnight_belongs_to_that_calendar_day():
    only_saturday = schedule(**{f"d{d}": {"on": d == 5} for d in range(7)})
    only_saturday["days"][5]["stop"] = "00:30"
    assert not is_scheduled(only_saturday, at("2026-12-26T00:29"))
    assert is_scheduled(only_saturday, at("2026-12-26T00:30"))
    assert not is_scheduled(only_saturday, at("2026-12-26T07:00"))


def test_disabled_schedule_or_day_never_blocks():
    plan = schedule(d3={"on": False})
    assert not is_scheduled(plan, at("2026-12-24T23:30"))
    plan["enabled"] = False
    assert not is_scheduled(plan, at("2026-12-25T23:45"))
    assert next_change(plan, at("2026-12-25T23:45")) is None


def test_clock_change_nights_follow_wall_clock():
    # 2027-03-28 春季拨快，2026-10-25 秋季拨慢
    assert is_scheduled(schedule(), at("2027-03-28T06:59"))
    assert not is_scheduled(schedule(), at("2027-03-28T07:00"))
    assert is_scheduled(schedule(), at("2026-10-25T06:59"))
    assert not is_scheduled(schedule(), at("2026-10-25T07:00"))


@pytest.fixture
def setup(tmp_path):
    db_path = str(tmp_path / "t.sqlite3")
    init_db(db_path)
    clock = {"now": at("2026-12-24T22:00")}
    router, alert = MagicMock(), MagicMock()
    control = AccessControl(
        db_path, router, alert, ZONE, frozenset({SERVER}), lambda: clock["now"]
    )
    control.add(ANNA, "Anna")
    return control, clock, router, alert


def run_at(setup, when):
    control, clock, router, _ = setup
    clock["now"] = at(when)
    router.reset_mock()
    control.tick()
    return [call.args[2] for call in router.call_args_list]


def test_default_is_off_and_never_touches_router(setup):
    assert run_at(setup, "2026-12-24T23:59") == []


def test_schedule_sends_one_command_per_change(setup):
    setup[0].save(ANNA, "Anna", schedule())
    assert run_at(setup, "2026-12-24T22:59") == []
    assert run_at(setup, "2026-12-24T23:00") == [True]
    assert run_at(setup, "2026-12-24T23:01") == []
    assert run_at(setup, "2026-12-25T07:00") == [False]


def test_extend_before_and_after_cutoff(setup):
    control = setup[0]
    control.save(ANNA, "Anna", schedule())
    control.extend(control.device(ANNA))
    assert run_at(setup, "2026-12-24T23:29") == []
    assert run_at(setup, "2026-12-24T23:30") == [True]
    control.extend(control.device(ANNA))
    assert run_at(setup, "2026-12-24T23:31") == [False]
    assert run_at(setup, "2026-12-25T00:00") == [True]


def test_block_now_and_allow_now_hand_back_to_schedule(setup):
    control = setup[0]
    control.save(ANNA, "Anna", schedule())
    control.block_now(control.device(ANNA))
    assert run_at(setup, "2026-12-24T22:01") == [True]
    assert run_at(setup, "2026-12-24T23:01") == []
    control.allow_now(control.device(ANNA))
    assert run_at(setup, "2026-12-24T23:02") == [False]
    assert run_at(setup, "2026-12-25T06:59") == []
    assert run_at(setup, "2026-12-25T23:30") == [True]


def test_block_now_without_schedule_lasts_until_allowed(setup):
    control = setup[0]
    control.block_now(control.device(ANNA))
    assert run_at(setup, "2026-12-24T22:01") == [True]
    assert run_at(setup, "2026-12-30T12:00") == []
    control.allow_now(control.device(ANNA))
    assert run_at(setup, "2026-12-30T12:01") == [False]


def test_failure_retries_and_alerts_once(setup):
    control, _, router, alert = setup
    control.block_now(control.device(ANNA))
    router.side_effect = RuntimeError("secret-token")
    for _ in range(10):
        control.tick()
    assert router.call_count == 10
    assert alert.call_count == 1
    assert "secret-token" not in alert.call_args.args[0]
    assert control.device(ANNA)["status"]["failed"]
    router.side_effect = None
    control.tick()
    assert control.device(ANNA)["status"]["blocked"] and not control.device(ANNA)["status"]["pending"]


@pytest.mark.parametrize(
    "start,want,writes", [(False, True, 1), (True, False, 1), (True, True, 0)]
)
def test_router_write_touches_only_this_mac_and_is_confirmed(start, want, writes):
    listed = {"on": start}
    sent = []

    def reply(path, body):
        data = json.loads(body)
        if data["operation"] == "list":
            return {"client_list": [{"mac": ANNA}] if listed["on"] else {}}
        sent.append(data)
        listed["on"] = data["operation"] == "block"

    with patch.object(router_module, "TPLinkDecoClient") as client:
        client.return_value.request.side_effect = reply
        router_module.DecoRouter("h", "u", "p").set_blocked(ANNA, "pad", want)
        client.return_value.logout.assert_called_once()
    assert len(sent) == writes
    for item in sent:
        entries = item["params"]["client_list"]
        assert len(entries) == 1 and ANNA in str(entries)


def test_unconfirmed_write_raises():
    with patch.object(router_module, "TPLinkDecoClient") as client:
        client.return_value.request.return_value = {"client_list": {}}
        with pytest.raises(RuntimeError):
            router_module.DecoRouter("h", "u", "p").set_blocked(ANNA, "pad", True)


def test_online_devices_skips_offline_and_decodes_names():
    items = [
        {"mac": ANNA.replace("-", ":").lower(), "name": "5bmz5p2/", "online": True},
        {"mac": BEN, "name": "eA==", "online": False},
    ]
    with patch.object(router_module, "TPLinkDecoClient") as client:
        client.return_value.request.return_value = {"client_list": items}
        assert router_module.DecoRouter("h", "u", "p").online_devices() == [
            {"mac": ANNA, "name": "平板"}
        ]


@pytest.fixture
def web(setup):
    app = create_app(setup[0], lambda: ONLINE, "right-password")
    return app.test_client(), setup[0]


def login(client):
    assert client.post("/login", data={"password": "right-password"}).status_code == 303
    with client.session_transaction() as saved:
        return saved["csrf"]


def test_everything_needs_login(web):
    client, control = web
    assert "家长密码" in client.get("/").text
    assert client.get("/status").status_code == 403
    assert client.post(f"/device/{ANNA}/action", data={"action": "block"}).status_code == 403
    assert client.post(f"/device/{ANNA}/save", data={}).status_code == 403
    assert not control.device(ANNA)["status"]["wanted"]


def test_wrong_password_is_throttled(web):
    client, _ = web
    assert client.post("/login", data={"password": "密码"}).status_code == 401
    assert client.post("/login", data={"password": "right-password"}).status_code == 429


def test_action_needs_csrf_token(web):
    client, control = web
    token = login(client)
    assert client.post(f"/device/{ANNA}/action", data={"action": "block"}).status_code == 403
    assert client.post(f"/device/{ANNA}/action", data={"action": "block", "csrf": token}).status_code == 303
    assert control.device(ANNA)["status"]["wanted"]


def test_password_change_invalidates_old_login(web):
    client, control = web
    login(client)
    cookie = client.get_cookie("session")
    app = create_app(control, lambda: ONLINE, "new-password")
    other = app.test_client()
    other.set_cookie("session", cookie.value)
    assert "家长密码" in other.get("/").text


def test_schedule_form_saves_and_rejects_bad_time(web):
    client, control = web
    form = {"csrf": login(client), "enabled": "on", "name": "Anna"}
    for day in range(7):
        form |= {f"on{day}": "on", f"stop{day}": "22:30", f"resume{day}": "07:00"}
    assert client.post(f"/device/{ANNA}/save", data=form).status_code == 303
    assert control.device(ANNA)["schedule"]["enabled"] and control.device(ANNA)["schedule"]["days"][0]["stop"] == "22:30"
    bad = client.post(f"/device/{ANNA}/save", data=form | {"stop3": "25:00"})
    assert bad.status_code == 400 and "没有保存" in bad.text
    assert control.device(ANNA)["schedule"]["days"][3]["stop"] == "22:30"


def test_devices_are_independent(setup):
    control, _, router, _ = setup
    control.add(BEN, "Ben 的手机")
    control.save(ANNA, "Anna", schedule())
    control.block_now(control.device(BEN))
    control.tick()
    router.assert_called_once_with(BEN, "Ben 的手机", True)
    router.side_effect = lambda mac, name, blocked: 1 / 0 if mac == ANNA else None
    control.block_now(control.device(ANNA))
    control.allow_now(control.device(BEN))
    control.tick()
    assert control.device(ANNA)["status"]["failed"]
    assert not control.device(BEN)["status"]["blocked"]


def test_protected_and_malformed_devices_cannot_be_added(setup):
    control = setup[0]
    assert [item["mac"] for item in control.candidates(ONLINE)] == [BEN]
    for mac in (SERVER, "FF-FF", "", "x' OR 1"):
        with pytest.raises(ValueError):
            control.add(mac, "x")


def test_removed_device_is_unblocked_before_it_is_forgotten(setup):
    control, _, router, _ = setup
    control.block_now(control.device(ANNA))
    control.tick()
    router.side_effect = RuntimeError()
    control.remove(ANNA)
    control.tick()
    assert control.device(ANNA) is None
    router.reset_mock(side_effect=True)
    control.tick()
    router.assert_called_once_with(ANNA, "Anna", False)
    router.reset_mock()
    control.tick()
    router.assert_not_called()


def test_add_and_remove_pages(web):
    client, control = web
    assert client.get("/add").status_code == 303
    token = login(client)
    page = client.get("/add").text
    assert BEN in page and SERVER not in page
    reply = client.post("/add", data={"csrf": token, "mac": BEN, "name": "<b>Ben"})
    assert reply.status_code == 303
    assert "&lt;b&gt;Ben" in client.get("/").text
    assert client.post("/add", data={"csrf": token, "mac": SERVER, "name": "x"}).status_code == 400
    assert client.post(f"/device/{BEN}/remove", data={}).status_code == 403
    client.post(f"/device/{BEN}/remove", data={"csrf": token})
    assert control.device(BEN) is None
    assert client.get(f"/device/{BEN}").status_code == 404


def test_devices_are_grouped_by_person_and_choice_is_remembered(web):
    client, control = web
    token = login(client)
    client.post("/add", data={"csrf": token, "mac": BEN, "name": "Ben pad", "person": "Ben"})
    control.save(ANNA, "Anna pad", schedule(), "Anna")
    first = client.get("/?who=Ben").text
    assert "Ben pad" in first and "Anna pad" not in first
    assert "Ben pad" in client.get("/").text
    assert "Anna pad" in client.get("/?who=Anna").text
    assert client.get("/?who=nobody").status_code == 200


HOLIDAY = {"first": "2027-02-06", "last": "2027-02-21", "stop": "23:30", "resume": "06:00"}


@pytest.mark.parametrize(
    "when,blocked",
    [
        ("2027-02-05T23:15", False),  # 放假前一晚（周五）
        ("2027-02-06T06:00", False),
        ("2027-02-15T23:15", False),  # 假期里的周一
        ("2027-02-15T23:30", True),
        ("2027-02-16T05:45", True),
        ("2027-02-16T06:00", False),
        ("2027-02-21T06:00", False),  # 周六晚原本 06:30 / 07:00 才恢复
        ("2027-02-21T23:00", True),  # 最后一晚回到平时
        ("2027-02-22T06:59", True),
    ],
)
def test_holiday_replaces_weekday_times_until_last_evening(when, blocked):
    assert is_scheduled(schedule() | {"holiday": HOLIDAY}, at(when)) is blocked


def test_holiday_covers_only_that_persons_devices(web):
    client, control = web
    holiday = HOLIDAY | {"first": "2026-12-21", "last": "2026-12-28"}
    token = login(client)
    control.add(BEN, "Ben", "Ben")
    control.save(BEN, "Ben", schedule(), "Ben")
    control.save(ANNA, "Anna", schedule(), "Anna")
    url = "/holiday/Anna"
    assert client.post(url, data=holiday).status_code == 403
    assert client.post(url, data=holiday | {"csrf": token}).status_code == 303
    assert control.device(ANNA)["status"]["until"] == at("2026-12-24T23:30")
    assert control.device(BEN)["status"]["until"] == at("2026-12-24T23:00")
    bad = client.post(url, data=holiday | {"csrf": token, "last": "2026-12-01"})
    assert bad.status_code == 400
    assert control.holidays()["Anna"] == holiday
    assert client.get("/holiday/nobody").status_code == 404
    client.post(url, data={"csrf": token, "action": "clear"})
    assert control.device(ANNA)["status"]["until"] == at("2026-12-24T23:00")


def test_pages_work_under_a_prefix_without_redirects(setup):
    client = create_app(setup[0], lambda: ONLINE, "right-password", "/kids").test_client()
    assert client.get("/kids").status_code == 200
    reply = client.post("/kids/login", data={"password": "right-password"})
    assert reply.headers["Location"] == "/kids/"
    assert f'action="/kids/device/{ANNA}/action"' in client.get("/kids").text
    assert client.get("/").status_code == 404


def test_add_page_explains_when_router_is_unreachable(setup):
    def broken():
        raise RuntimeError("secret-token")

    client = create_app(setup[0], broken, "right-password").test_client()
    login(client)
    text = client.get("/add").text
    assert "没连上 Deco" in text and "secret-token" not in text


def test_worker_survives_errors_and_reports_stale():
    control = MagicMock()
    control.tick.side_effect = RuntimeError
    worker = Worker(control)
    worker.last_check -= 400
    worker.run_once()
    assert not worker.healthy
    control.tick.side_effect = None
    worker.run_once()
    assert worker.healthy


def test_config_requires_password_and_normalizes(monkeypatch):
    monkeypatch.setenv("DECO_HOST", "https://router")
    monkeypatch.setenv("DECO_PASSWORD", "x")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        load_config()
    monkeypatch.setenv("ADMIN_PASSWORD", "123")
    with pytest.raises(RuntimeError):
        load_config()
    monkeypatch.setenv("ADMIN_PASSWORD", "123456")
    monkeypatch.setenv("URL_PREFIX", "kids/")
    monkeypatch.setenv("PROTECTED_MACS", "02:00:00:00:00:aa, ")
    config = load_config()
    assert config.url_prefix == "/kids"
    assert config.protected_macs == {"02-00-00-00-00-AA"}


def test_retry_is_quick_at_first_then_slow():
    control = MagicMock(worst_failures=0)
    worker = Worker(control)
    assert worker.wait_seconds == 30
    control.worst_failures = 1
    assert worker.wait_seconds < 30
    control.worst_failures = ALERT_AFTER_FAILURES
    assert worker.wait_seconds > 30
