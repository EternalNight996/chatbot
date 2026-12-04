from __future__ import annotations

import json
from pathlib import Path

import pytest

from ccp.services.notifier import Notifier


class Clock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def rules(**overrides) -> dict:
    base = {
        "suppress_seconds": 600,
        "alerts_file": "logs/test-alerts.jsonl",
        "desktop": {"enabled": True},
        "qq": {"enabled": False, "uin": "", "severities": ["P0"]},
        "events": {
            "health_loop_failed": {"severity": "P1", "title": "健康采样循环失败"},
            "watchdog_restart": {"severity": "P0", "title": "驱动重启"},
            "inbound_timeout": {"severity": "P0", "title": "入站超时"},
            "login_invalid": {"severity": "P0", "title": "登录失效"},
            "send_failure_rate": {"severity": "P0", "title": "发送失败率超阈值"},
        },
        "thresholds": {
            "inbound_timeout_seconds": 10,
            "login_failures_before_alert": 3,
            "send_failure_rate": {"window_seconds": 300, "min_samples": 5, "ratio": 0.2},
        },
    }
    base.update(overrides)
    return base


def records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def make(tmp_path, *, clock=None, desktop=None, qq=None, **rule_overrides) -> tuple[Notifier, Path]:
    path = tmp_path / "logs" / "test-alerts.jsonl"
    notifier = Notifier(
        data_dir=tmp_path,
        rules=rules(**rule_overrides),
        desktop_sender=desktop if desktop is not None else (lambda title, body: None),
        qq_sender=qq,
        clock=clock or Clock(),
    )
    return notifier, path


@pytest.fixture(autouse=True)
def clear_alert_env(monkeypatch):
    monkeypatch.delenv("CCP_ALERT_QQ", raising=False)
    monkeypatch.delenv("CCP_ALERT_DESKTOP", raising=False)
    monkeypatch.delenv("CCP_ALERT_QQ_UIN", raising=False)


async def test_alert_writes_jsonl_and_desktop(tmp_path):
    desktop: list[tuple[str, str]] = []
    notifier, path = make(tmp_path, desktop=lambda title, body: desktop.append((title, body)))

    assert await notifier.alert("login_invalid", "登录态失效", detail={"uin": "10001"}, now=1000)

    rows = records(path)
    assert len(rows) == 1
    assert rows[0]["kind"] == "alert"
    assert rows[0]["key"] == "login_invalid"
    assert rows[0]["severity"] == "P0"
    assert rows[0]["detail"] == {"uin": "10001"}
    assert desktop and "P0" in desktop[0][0]


async def test_suppression_window(tmp_path):
    # 没有事件级 repeat_seconds 的事件仍走全局 suppress_seconds=600 窗口。
    notifier, path = make(tmp_path)

    assert await notifier.alert("watchdog_restart", "第一次", now=1000) is True
    assert await notifier.alert("watchdog_restart", "窗口内", now=1100) is False
    assert len(records(path)) == 1

    assert await notifier.alert("watchdog_restart", "窗口外", now=1600) is True
    assert len(records(path)) == 2
    assert records(path)[-1]["message"] == "窗口外"


async def test_login_invalid_repeat_seconds_defaults_to_one_hour(tmp_path):
    # 真实掉线：10 分钟后仍被抑制，满 1 小时才允许再提醒一次。
    notifier, path = make(tmp_path)

    assert await notifier.alert("login_invalid", "第一次", now=1000) is True
    assert await notifier.alert("login_invalid", "10 分钟后", now=1600) is False
    assert len(records(path)) == 1

    assert await notifier.alert("login_invalid", "59 分钟", now=4540) is False
    assert await notifier.alert("login_invalid", "1 小时后", now=4600) is True
    assert [r["message"] for r in records(path)] == ["第一次", "1 小时后"]


async def test_event_repeat_seconds_overrides_suppress(tmp_path):
    notifier, path = make(
        tmp_path,
        events={
            "login_invalid": {
                "severity": "P0",
                "title": "登录失效",
                "repeat_seconds": 120,
            }
        },
    )

    assert await notifier.alert("login_invalid", "第一次", now=1000) is True
    assert await notifier.alert("login_invalid", "窗口内", now=1119) is False
    assert await notifier.alert("login_invalid", "窗口外", now=1120) is True
    assert len(records(path)) == 2


async def test_recovery_is_sent_once(tmp_path):
    desktop: list[tuple[str, str]] = []
    notifier, path = make(tmp_path, desktop=lambda title, body: desktop.append((title, body)))

    await notifier.alert("watchdog_restart", "看门狗重启", now=1000)
    assert await notifier.recover("watchdog_restart", "网关恢复", now=1001) is True
    assert await notifier.recover("watchdog_restart", "重复恢复", now=1002) is False

    kinds = [r["kind"] for r in records(path)]
    assert kinds == ["alert", "recovered"]
    assert records(path)[-1]["message"] == "网关恢复"
    assert len(desktop) == 2


async def test_qq_is_off_by_default_and_only_p0_when_enabled(tmp_path, monkeypatch):
    sent: list[str] = []

    async def qq(text: str) -> bool:
        sent.append(text)
        return True

    notifier, _ = make(tmp_path, qq=qq)
    await notifier.alert("login_invalid", "P0 登录失效", now=1000)
    assert sent == []  # 环境变量未开，默认关闭

    monkeypatch.setenv("CCP_ALERT_QQ", "true")
    await notifier.alert("send_failure_rate", "P0 发送失败", now=2000)
    await notifier.alert("health_loop_failed", "P1 健康采样失败", now=3000)

    assert len(sent) == 1
    assert "P0" in sent[0] and "发送失败" in sent[0]


async def test_send_failure_rate_alerts_then_recovers(tmp_path):
    clock = Clock()
    notifier, path = make(tmp_path, clock=clock)

    for ok in (True, True, False, False, False):
        clock.value += 1
        await notifier.record_send(ok)

    rows = records(path)
    assert [r["kind"] for r in rows] == ["alert"]
    assert rows[0]["event"] == "send_failure_rate"
    assert rows[0]["detail"]["failures"] == 3
    assert rows[0]["detail"]["samples"] == 5

    clock.value += 301  # 滑出旧窗口
    for _ in range(5):
        clock.value += 1
        await notifier.record_send(True)

    rows = records(path)
    assert [r["kind"] for r in rows] == ["alert", "recovered"]


async def test_inbound_timeout_alerts_and_recovers(tmp_path):
    notifier, path = make(tmp_path)

    await notifier.observe_inbound(11.2)
    assert records(path)[0]["event"] == "inbound_timeout"
    await notifier.observe_inbound(0.4)

    assert [r["kind"] for r in records(path)] == ["alert", "recovered"]


async def test_login_failures_need_threshold(tmp_path):
    notifier, path = make(tmp_path)

    await notifier.observe_login(False)
    await notifier.observe_login(False)
    assert records(path) == []
    await notifier.observe_login(False)
    assert [r["kind"] for r in records(path)] == ["alert"]

    await notifier.observe_login(True)
    assert [r["kind"] for r in records(path)] == ["alert", "recovered"]


async def test_reset_login_without_active_writes_nothing(tmp_path):
    notifier, path = make(tmp_path)

    await notifier.observe_login(False)
    await notifier.observe_login(False)
    assert await notifier.reset_login("QQ 未绑定，忽略登录态告警") is False
    assert records(path) == []
    assert notifier._login_failures == 0

    # 计数已清零：重新累计到阈值之前不会再告警。
    await notifier.observe_login(False)
    await notifier.observe_login(False)
    assert records(path) == []
    await notifier.observe_login(False)
    assert [r["kind"] for r in records(path)] == ["alert"]


async def test_reset_login_recovers_active_alert_once(tmp_path):
    desktop: list[tuple[str, str]] = []
    notifier, path = make(tmp_path, desktop=lambda title, body: desktop.append((title, body)))

    for _ in range(3):
        await notifier.observe_login(False)
    assert [r["kind"] for r in records(path)] == ["alert"]

    assert await notifier.reset_login("QQ 未绑定，忽略登录态告警") is True
    assert await notifier.reset_login("QQ 未绑定，忽略登录态告警") is False

    rows = records(path)
    assert [r["kind"] for r in rows] == ["alert", "recovered"]
    assert rows[-1]["message"] == "QQ 未绑定，忽略登录态告警"
    assert len(desktop) == 2  # 告警 + 恢复各一次桌面提醒


async def test_desktop_failure_does_not_break_file_write(tmp_path):
    def boom(title: str, body: str) -> None:
        raise RuntimeError("toast_unavailable")

    notifier, path = make(tmp_path, desktop=boom)

    assert await notifier.alert("health_loop_failed", "健康采样失败", now=1000) is True
    assert len(records(path)) == 1


async def test_qq_failure_does_not_break_file_write(tmp_path, monkeypatch):
    async def boom(text: str) -> bool:
        raise RuntimeError("onebot_down")

    monkeypatch.setenv("CCP_ALERT_QQ", "true")
    notifier, path = make(tmp_path, qq=boom)

    assert await notifier.alert("login_invalid", "登录失效", now=1000) is True
    assert len(records(path)) == 1


async def test_watchdog_restart_alerts_and_recovers(tmp_path):
    from types import SimpleNamespace

    from ccp.services.watchdog import GatewayWatchdog

    class Supervisor:
        def __init__(self) -> None:
            self.started = True
            self.ready = False
            self.starts = 0

        async def probe(self) -> bool:
            return self.ready

        async def start(self, wait: bool = False) -> None:
            self.starts += 1

    sup = Supervisor()
    notifier, path = make(tmp_path)
    clock = {"t": 1000.0}
    watchdog = GatewayWatchdog(
        settings=SimpleNamespace(gateway_admin_url=""),
        supervisor=sup,
        notifier=notifier,
        clock=lambda: clock["t"],
    )

    # P0 起连续 3 次探活失败才重启（单次失败不算死），这里把时钟推过启动宽限期。
    for _ in range(3):
        clock["t"] += 30
        await watchdog._tick()
    assert sup.starts == 1
    rows = records(path)
    assert rows[0]["event"] == "watchdog_restart"
    assert rows[0]["severity"] == "P0"

    sup.ready = True
    clock["t"] += 30
    await watchdog._tick()
    assert [r["kind"] for r in records(path)] == ["alert", "recovered"]
