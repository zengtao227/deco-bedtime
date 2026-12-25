"""设备定时断网：时间表计算、临时调整，以及把结果交给 Deco 执行。

网页只写“想要的状态”，拉黑和解除只由定时线程（调用 tick）执行。
"""

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import date as Date
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from deco_bedtime.i18n import translate
from deco_bedtime.storage import (
    add_managed_device,
    delete_removed_device,
    get_managed_devices,
    get_setting,
    set_setting,
    update_managed_device,
)

logger = logging.getLogger("deco_bedtime")

EXTEND_SECONDS = 1800.0
# 和其他管理程序抢 Deco 会话时会偶尔失败，按 7 秒重试算，约一分钟还不行才提醒。
ALERT_AFTER_FAILURES = 8
_MAC_PATTERN = re.compile(r"([0-9A-F]{2}-){5}[0-9A-F]{2}")
_TIME_PATTERN = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

# 只是网页上的预填值；enabled=False，家长保存并打开之前不会断网。
DEFAULT_SCHEDULE: dict = {
    "enabled": False,
    "days": [
        {"on": True, "stop": "23:30" if day in (4, 5) else "23:00", "resume": "07:00"}
        for day in range(7)
    ],
}

DEFAULT_HOLIDAY: dict = {"stop": "23:30", "resume": "06:00", "periods": []}


def validate_schedule(schedule: dict) -> None:
    if len(schedule["days"]) != 7:
        raise ValueError("时间表必须有 7 天")
    for day in schedule["days"]:
        _validate_times(day)


def _validate_times(times: dict) -> None:
    for key in ("stop", "resume"):
        if not _TIME_PATTERN.fullmatch(times[key]):
            raise ValueError("时间格式不对，应为 23:00 这样")
    if times["stop"] == times["resume"]:
        raise ValueError("停用时间和恢复时间不能相同")


def _validate_period(period: dict) -> None:
    try:
        first, last = (Date.fromisoformat(period[key]) for key in ("first", "last"))
    except ValueError:
        raise ValueError("请填好假期的第一天和最后一天") from None
    if first > last:
        raise ValueError("假期最后一天不能早于第一天")
    if len(period["name"]) > 20:
        raise ValueError("假期名称最多 20 个字")


def _windows(schedule: dict, now: float, zone: ZoneInfo) -> list[tuple[float, float]]:
    """now 前后各一周内的停用时段。恢复时间不晚于停用时间，就算到第二天。"""
    if not schedule["enabled"]:
        return []
    today = datetime.fromtimestamp(now, zone).date()
    windows: list[tuple[float, float]] = []
    for offset in range(-2, 9):
        date = today + timedelta(days=offset)
        times = _holiday_times(schedule.get("holiday"), date)
        if times is None:
            times = schedule["days"][date.weekday()]
            if not times["on"]:
                continue
        end_date = _end_date(times, date)
        windows.append((_timestamp(date, times["stop"], zone), _timestamp(end_date, times["resume"], zone)))
    return windows


def _end_date(times: dict, date: Date) -> Date:
    return date if times["resume"] > times["stop"] else date + timedelta(days=1)


def _holiday_times(holiday: dict | None, date: Date) -> dict | None:
    """看恢复的那天早上是否还在放假：假期最后一晚次日要上学，按平时的时间。"""
    if holiday is None:
        return None
    morning = _end_date(holiday, date).isoformat()
    on_holiday = any(p["first"] <= morning <= p["last"] for p in holiday["periods"])
    return holiday if on_holiday else None


def _timestamp(date: Date, clock: str, zone: ZoneInfo) -> float:
    return datetime.fromisoformat(f"{date.isoformat()}T{clock}").replace(
        tzinfo=zone
    ).timestamp()


def is_scheduled(schedule: dict, now: float, zone: ZoneInfo) -> bool:
    return any(start <= now < end for start, end in _windows(schedule, now, zone))


def next_change(schedule: dict, now: float, zone: ZoneInfo) -> float | None:
    """时间表下一次在“停用”和“可用”之间切换的时刻。"""
    current = is_scheduled(schedule, now, zone)
    boundaries = sorted({edge for window in _windows(schedule, now, zone) for edge in window})
    for edge in boundaries:
        if edge > now and is_scheduled(schedule, edge, zone) != current:
            return edge
    return None


def active_override(override: dict | None, now: float) -> dict | None:
    if override is None:
        return None
    if override["until"] is not None and now >= override["until"]:
        return None
    return override


def should_block(
    schedule: dict, override: dict | None, now: float, zone: ZoneInfo
) -> bool:
    active = active_override(override, now)
    if active is not None:
        return active["block"]
    return is_scheduled(schedule, now, zone)


class AccessControl:
    def __init__(
        self,
        db_path: str,
        set_blocked: Callable[[str, str, bool], None],
        alert: Callable[[str], object],
        zone: ZoneInfo,
        protected_macs: frozenset[str] = frozenset(),
        clock: Callable[[], float] = time.time,
        language: str = "en",
    ) -> None:
        self.db_path = db_path
        self.wake = threading.Event()
        self._set_blocked = set_blocked
        self._alert = alert
        self.zone = zone
        self.language = language
        self._protected_macs = protected_macs
        self._clock = clock
        self._failures: dict[str, int] = {}

    def holidays(self) -> dict[str, dict]:
        """每个孩子一套假期时间和多段假期，对他名下所有设备生效。"""
        return json.loads(get_setting(self.db_path, "holidays") or "{}")

    def holiday(self, person: str) -> dict:
        return self.holidays().get(person, DEFAULT_HOLIDAY)

    def _save_holiday(self, person: str, holiday: dict) -> None:
        holidays = self.holidays() | {person: holiday}
        set_setting(self.db_path, "holidays", json.dumps(holidays))
        self.wake.set()

    def save_holiday_times(self, person: str, stop: str, resume: str) -> None:
        times = {"stop": stop, "resume": resume}
        _validate_times(times)
        self._save_holiday(person, self.holiday(person) | times)

    def add_holiday(self, person: str, first: str, last: str, name: str = "") -> None:
        """第一天相同就算修改原来那段。"""
        period = {"first": first, "last": last, "name": name.strip()}
        _validate_period(period)
        self._replace_period(person, first, [period])

    def remove_holiday(self, person: str, first: str) -> None:
        self._replace_period(person, first, [])

    def _replace_period(self, person: str, first: str, new: list[dict]) -> None:
        holiday = self.holiday(person)
        kept = [item for item in holiday["periods"] if item["first"] != first]
        periods = sorted(kept + new, key=lambda item: item["first"])
        self._save_holiday(person, holiday | {"periods": periods})

    def _all_devices(self) -> list[dict]:
        holidays = self.holidays()
        return [
            {
                "mac": row["mac"],
                "name": row["name"],
                "person": row["person"],
                "schedule": json.loads(row["schedule"])
                | {"holiday": holidays.get(row["person"])},
                "override": json.loads(row["override"]) if row["override"] else None,
                "applied": bool(row["applied"]),
                "removed": bool(row["removed"]),
            }
            for row in get_managed_devices(self.db_path)
        ]

    def devices(self) -> list[dict]:
        """网页显示用：每台受管设备加上当前状态。"""
        return [
            device | {"status": self._status(device)}
            for device in self._all_devices()
            if not device["removed"]
        ]

    def device(self, mac: str) -> dict | None:
        return next((item for item in self.devices() if item["mac"] == mac), None)

    def _status(self, device: dict) -> dict:
        now = self._clock()
        schedule = device["schedule"]
        override = active_override(device["override"], now)
        wanted = should_block(schedule, override, now, self.zone)
        pending = wanted != device["applied"]
        return {
            "blocked": device["applied"],
            "wanted": wanted,
            "pending": pending,
            "failed": pending and self._failures.get(device["mac"], 0) > 0,
            "override": override,
            "until": override["until"] if override else next_change(schedule, now, self.zone),
        }

    def candidates(self, online: list[dict]) -> list[dict]:
        """现在连着 Wi-Fi、可以加入的设备。"""
        managed = {device["mac"] for device in self.devices()}
        return [
            item
            for item in online
            if item["mac"] not in managed and item["mac"] not in self._protected_macs
        ]

    def add(self, mac: str, name: str, person: str = "") -> None:
        if not _MAC_PATTERN.fullmatch(mac) or mac in self._protected_macs:
            raise ValueError("这台设备不能添加")
        add_managed_device(
            self.db_path,
            mac,
            _clean_name(name),
            json.dumps(DEFAULT_SCHEDULE),
            _clean_person(person),
        )

    def remove(self, mac: str) -> None:
        """先标记，等定时线程确认已恢复上网再真正删除，免得设备一直断着。"""
        update_managed_device(self.db_path, mac, "removed", 1)
        self.wake.set()

    def save(self, mac: str, name: str, schedule: dict, person: str = "") -> None:
        name = _clean_name(name)
        person = _clean_person(person)
        validate_schedule(schedule)
        update_managed_device(self.db_path, mac, "name", name)
        update_managed_device(self.db_path, mac, "person", person)
        update_managed_device(self.db_path, mac, "schedule", json.dumps(schedule))
        self.wake.set()

    def _save_override(self, mac: str, override: dict | None) -> None:
        value = None if override is None else json.dumps(override)
        update_managed_device(self.db_path, mac, "override", value)
        self.wake.set()

    def block_now(self, device: dict) -> None:
        """断到时间表下一次切换；没有时间表就断到手动恢复。"""
        until = next_change(device["schedule"], self._clock(), self.zone)
        self._save_override(device["mac"], {"block": True, "until": until})

    def allow_now(self, device: dict) -> None:
        """恢复上网；若正在停用时段内，放行到该时段结束。"""
        now = self._clock()
        override = None
        if is_scheduled(device["schedule"], now, self.zone):
            until = next_change(device["schedule"], now, self.zone)
            override = {"block": False, "until": until}
        self._save_override(device["mac"], override)

    def extend(self, device: dict) -> None:
        now = self._clock()
        schedule = device["schedule"]
        override = active_override(device["override"], now)
        if override is not None and override["block"]:
            raise ValueError("现在是手动断网，请先点“立刻恢复”")
        if override is not None:
            base = override["until"]
        elif is_scheduled(schedule, now, self.zone):
            base = now
        else:
            base = next_change(schedule, now, self.zone)
        if base is None:
            raise ValueError("定时没有打开，不需要延长")
        self._save_override(
            device["mac"], {"block": False, "until": base + EXTEND_SECONDS}
        )

    @property
    def worst_failures(self) -> int:
        return max(self._failures.values(), default=0)

    def tick(self) -> None:
        """由定时线程调用。只在状态需要改变时才访问 Deco。

        不每轮重发：家长在 Deco App 里手动解除是紧急出口，不能被程序抢回去。
        失败时不更新已确认状态，下一轮自然重试；一台失败不影响其他设备。
        """
        for device in self._all_devices():
            self._apply(device)

    def _apply(self, device: dict) -> None:
        mac, name = device["mac"], device["name"]
        wanted = not device["removed"] and should_block(
            device["schedule"], device["override"], self._clock(), self.zone
        )
        if wanted != device["applied"] and not self._send(mac, name, wanted):
            return
        self._failures.pop(mac, None)
        if device["removed"]:
            delete_removed_device(self.db_path, mac)

    def _send(self, mac: str, name: str, wanted: bool) -> bool:
        action = "block" if wanted else "unblock"
        try:
            self._set_blocked(mac, name, wanted)
        except Exception as error:
            failures = self._failures.get(mac, 0) + 1
            self._failures[mac] = failures
            # 异常消息可能带有登录令牌，只记类型。
            logger.error(
                "%s %s failed failures=%d exception_type=%s",
                mac,
                action,
                failures,
                type(error).__name__,
            )
            if failures == ALERT_AFTER_FAILURES:
                text = (
                    "[上网时间] {name} 断网连续失败 {failures} 次，程序会继续重试。着急的话请在 Deco App 里手动操作。"
                    if wanted
                    else "[上网时间] {name} 恢复上网连续失败 {failures} 次，程序会继续重试。着急的话请在 Deco App 里手动操作。"
                )
                self._alert(
                    translate(self.language, text, name=name, failures=failures)
                )
            return False
        update_managed_device(self.db_path, mac, "applied", int(wanted))
        logger.info("%s %s done", mac, action)
        return True


def _clean_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 40:
        raise ValueError("名字要 1 到 40 个字")
    return name


def _clean_person(person: str) -> str:
    person = person.strip()
    if len(person) > 20:
        raise ValueError("“属于谁”最多 20 个字")
    return person
