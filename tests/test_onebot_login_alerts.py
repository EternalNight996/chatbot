"""未绑定 / 解绑的 OneBot 账号不应产生登录态告警（不启动无限循环）。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from ccp.api.app import (
    _observe_onebot_login,
    _onebot_bound,
    _onebot_self_id,
    _onebot_sync_target,
)
from ccp.services.notifier import Notifier

BASE_URL = "http://127.0.0.1:3010"


class FakeDB:
    def __init__(self, rows=None) -> None:
        self.rows = rows or []

    async def query(self, sql, params=()):
        return self.rows


def rules() -> dict:
    return {
        "suppress_seconds": 600,
        "alerts_file": "logs/test-alerts.jsonl",
        "desktop": {"enabled": False},
        "qq": {"enabled": False, "uin": "", "severities": ["P0"]},
        "events": {"login_invalid": {"severity": "P0", "title": "QQ 登录态失效"}},
        "thresholds": {"login_failures_before_alert": 3},
    }


def make_ctx(tmp_path: Path, *, rows=None):
    notifier = Notifier(
        data_dir=tmp_path,
        rules=rules(),
        desktop_sender=lambda title, body: None,
    )
    ctx = SimpleNamespace(
        db=FakeDB(rows),
        settings=SimpleNamespace(onebot_url=BASE_URL),
        notifier=notifier,
    )
    return ctx, notifier


def records(tmp_path: Path) -> list[dict]:
    path = tmp_path / "logs" / "test-alerts.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


async def test_unbound_failures_produce_no_alerts(tmp_path):
    """首次使用 / 从未绑定：同步失败 10 次也不能有任何告警记录。"""
    ctx, notifier = make_ctx(tmp_path)

    for _ in range(10):
        await _observe_onebot_login(ctx, False, False)

    assert records(tmp_path) == []
    assert notifier._login_failures == 0


async def test_bound_failures_alert_then_success_recovers(tmp_path):
    ctx, _ = make_ctx(tmp_path)

    for _ in range(3):
        await _observe_onebot_login(ctx, False, True)

    rows = records(tmp_path)
    assert len(rows) == 1
    assert rows[0]["kind"] == "alert"
    assert rows[0]["event"] == "login_invalid"
    assert rows[0]["severity"] == "P0"
    assert rows[0]["detail"]["base_url"] == BASE_URL

    await _observe_onebot_login(ctx, True, True)
    assert [r["kind"] for r in records(tmp_path)] == ["alert", "recovered"]


async def test_unbind_after_alert_recovers_once_and_stays_quiet(tmp_path):
    ctx, notifier = make_ctx(tmp_path)

    for _ in range(3):
        await _observe_onebot_login(ctx, False, True)
    assert len(records(tmp_path)) == 1

    # 解绑后（bound=False）只补一条 recovered，之后不再新增告警。
    await _observe_onebot_login(ctx, False, False)
    await _observe_onebot_login(ctx, False, False)
    for _ in range(5):
        await _observe_onebot_login(ctx, False, False)

    rows = records(tmp_path)
    assert [r["kind"] for r in rows] == ["alert", "recovered"]
    assert rows[-1]["message"] == "QQ 未绑定，忽略登录态告警"
    assert notifier._login_failures == 0


def test_onebot_self_id_parsing():
    assert _onebot_self_id({"config": json.dumps({"self_id": "2147314156"})}) == "2147314156"
    assert _onebot_self_id({"config": {"self_id": 2147314156}}) == "2147314156"
    assert _onebot_self_id({"config": json.dumps({"self_id": ""})}) == ""
    assert _onebot_self_id({"config": "{not json"}) == ""
    assert _onebot_self_id({"config": None}) == ""
    assert _onebot_self_id({"config": json.dumps([])}) == ""
    assert _onebot_self_id(None) == ""


async def test_onebot_bound_uses_persisted_self_id(tmp_path):
    bound_ctx, _ = make_ctx(
        tmp_path, rows=[{"id": "bot_1", "config": json.dumps({"self_id": "2147314156"})}]
    )
    assert await _onebot_bound(bound_ctx) is True

    unbound_ctx, _ = make_ctx(
        tmp_path, rows=[{"id": "bot_1", "config": json.dumps({"self_id": ""})}]
    )
    assert await _onebot_bound(unbound_ctx) is False

    empty_ctx, _ = make_ctx(tmp_path)
    assert await _onebot_bound(empty_ctx) is False

def test_sync_target_prefers_bot_endpoint(tmp_path):
    """部署后的实例用 bot.config.onebot_url（如 3201），不能拿全局 3010 误报掉线。"""
    ctx, _ = make_ctx(tmp_path)
    bot = {"config": json.dumps({
        "self_id": "3239269617",
        "onebot_url": "http://127.0.0.1:3201",
        "onebot_token": "bot-token",
    })}
    assert _onebot_sync_target(ctx, bot) == ("http://127.0.0.1:3201", "bot-token")
    assert _onebot_sync_target(ctx, {"config": {}}) == (BASE_URL, "")
