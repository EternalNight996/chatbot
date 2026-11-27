"""v1.4.0 多机器人 / 多 AppID 后端契约。

全部使用本机假网关与 monkeypatch，不连接真实 QQ：

- 两个随机端口的假 OneBot HTTP 服务，验证不同 bot 的 send_group_msg 分流；
- 官方通道把 OfficialAdapter.start 替换为 no-op，只验证实例路由 / 生命周期；
- 覆盖重复 self_id、重复 app_id、official status items、删除/改配置停旧连接。
"""
from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from ccp.adapters.official import OfficialAdapter
from ccp.api.app import create_app
from ccp.config import Settings
from ccp.services.shift_roles import ShiftManager


class _OneBotHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - stdlib handler name
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw or b"{}")
        except (json.JSONDecodeError, TypeError):
            payload = {}
        requests = getattr(self.server, "requests", None)
        if requests is None:
            requests = []
            self.server.requests = requests
        requests.append(
            {
                "path": self.path,
                "payload": payload,
                "authorization": self.headers.get("authorization") or "",
            }
        )
        body = json.dumps(
            {"status": "ok", "retcode": 0, "data": {"message_id": len(requests)}}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:  # keep pytest output clean
        return


@contextlib.contextmanager
def fake_onebot():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OneBotHandler)
    server.requests = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def base_url(server: ThreadingHTTPServer) -> str:
    host, port = server.server_address[0], server.server_address[1]
    return f"http://{host}:{port}"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    async def _noop_start(self) -> None:
        self._connected = False

    async def _noop_stop(self) -> None:
        self._connected = False

    monkeypatch.setattr(OfficialAdapter, "start", _noop_start)
    monkeypatch.setattr(OfficialAdapter, "stop", _noop_stop)
    with fake_onebot() as gateway_a, fake_onebot() as gateway_b:
        settings = Settings.load(
            data_dir=tmp_path,
            db_path=tmp_path / "multibot.db",
            mock=False,
            onebot_url=base_url(gateway_a),
            onebot_token="global-token",
            mcp_allowed_hosts=["testserver"],
        )
        app = create_app(settings)
        with TestClient(app) as client:
            yield client, app, gateway_a, gateway_b


def create_personal(
    client: TestClient,
    *,
    name: str,
    self_id: str,
    endpoint: str,
    token: str,
) -> dict:
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": name,
            "title": "个人 QQ",
            "transport": "onebot",
            "endpoint": endpoint,
            "mode": "dream",
            "config": {
                "self_id": self_id,
                "uin": self_id,
                "onebot_url": endpoint,
                "onebot_token": token,
                "groups": [111],
                "driver_auto": False,
            },
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_official(
    client: TestClient,
    *,
    name: str,
    app_id: str,
    secret: str,
    sandbox: bool = False,
) -> dict:
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": name,
            "title": "QQ 官方机器人",
            "transport": "official",
            "mode": "official",
            "config": {
                "app_id": app_id,
                "app_secret": secret,
                "sandbox": sandbox,
                "auto": True,
            },
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def wait_command(client: TestClient, command_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    command = client.get(f"/api/commands/{command_id}").json()
    while time.time() < deadline:
        command = client.get(f"/api/commands/{command_id}").json()
        if command["state"] in {"done", "partial", "failed", "skipped"}:
            return command
        time.sleep(0.05)
    return command


def test_create_personal_and_official_bots(env, caplog):
    caplog.set_level(logging.DEBUG)
    client, _app, gateway_a, gateway_b = env
    personal_a = create_personal(
        client, name="个人A", self_id="10001", endpoint=base_url(gateway_a), token="tok-a"
    )
    personal_b = create_personal(
        client, name="个人B", self_id="10002", endpoint=base_url(gateway_b), token="tok-b"
    )
    official_a = create_official(
        client, name="官方A", app_id="app-aaa", secret="secret-aaa", sandbox=True
    )
    official_b = create_official(
        client, name="官方B", app_id="app-bbb", secret="secret-bbb"
    )

    assert personal_a["transport"] == "onebot"
    assert personal_a["adapter"] == "onebot"
    assert personal_b["config"]["self_id"] == "10002"
    assert official_a["transport"] == "official"
    assert official_a["adapter"] == "official"
    # secret 不回显，只标记 has_secret。
    assert "app_secret" not in official_a["config"]
    assert "secret" not in official_a["config"]
    assert official_a["config"]["has_secret"] is True
    assert official_b["config"]["app_id"] == "app-bbb"
    # 密钥不进入日志。
    assert "secret-aaa" not in caplog.text
    assert "secret-bbb" not in caplog.text


def test_duplicate_self_id_returns_409(env):
    client, _app, gateway_a, gateway_b = env
    create_personal(
        client, name="个人A", self_id="10001", endpoint=base_url(gateway_a), token="tok-a"
    )
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "个人A副本",
            "transport": "onebot",
            "endpoint": base_url(gateway_b),
            "mode": "dream",
            "config": {"self_id": "10001", "onebot_url": base_url(gateway_b)},
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "account_shift_conflict"
    assert response.json()["account"] == "10001"
    assert response.json()["shift_id"] == "custom"


def test_duplicate_app_id_returns_409(env):
    client, _app, _gateway_a, _gateway_b = env
    create_official(client, name="官方A", app_id="app-aaa", secret="secret-aaa")
    response = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "官方A副本",
            "transport": "official",
            "mode": "official",
            "config": {"app_id": "app-aaa", "app_secret": "secret-other"},
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "account_shift_conflict"
    assert response.json()["account"] == "app-aaa"
    assert response.json()["shift_id"] == "custom"


def test_per_bot_onebot_endpoint_split(env):
    """A/B 两个 bot 的 send_group_msg 必须打到各自 OneBot 端点。"""
    client, _app, gateway_a, gateway_b = env
    personal_a = create_personal(
        client, name="个人A", self_id="10001", endpoint=base_url(gateway_a), token="tok-a"
    )
    personal_b = create_personal(
        client, name="个人B", self_id="10002", endpoint=base_url(gateway_b), token="tok-b"
    )

    created_a = client.post(
        "/api/commands",
        json={"action": "message.send", "bot_ids": [personal_a["id"]], "args": {"text": "A-only"}},
    )
    assert created_a.status_code == 200, created_a.text
    command_a = wait_command(client, created_a.json()["id"])
    assert command_a["state"] == "done", command_a

    created_b = client.post(
        "/api/commands",
        json={"action": "message.send", "bot_ids": [personal_b["id"]], "args": {"text": "B-only"}},
    )
    assert created_b.status_code == 200, created_b.text
    command_b = wait_command(client, created_b.json()["id"])
    assert command_b["state"] == "done", command_b

    requests_a = gateway_a.requests
    requests_b = gateway_b.requests
    sends_a = [item for item in requests_a if item["path"].endswith("/send_group_msg")]
    sends_b = [item for item in requests_b if item["path"].endswith("/send_group_msg")]
    assert sends_a and sends_b

    # A 的请求不得出现在 B，反之亦然；token 也必须是各自 bot 的。
    assert all(item["payload"]["group_id"] == 111 for item in sends_a + sends_b)
    assert all(item["authorization"] == "Bearer tok-a" for item in sends_a)
    assert all(item["authorization"] == "Bearer tok-b" for item in sends_b)
    assert any("A-only" in json.dumps(item["payload"], ensure_ascii=False) for item in sends_a)
    assert not any("A-only" in json.dumps(item["payload"], ensure_ascii=False) for item in sends_b)
    assert any("B-only" in json.dumps(item["payload"], ensure_ascii=False) for item in sends_b)
    assert not any("B-only" in json.dumps(item["payload"], ensure_ascii=False) for item in sends_a)


def test_empty_global_onebot_url_uses_per_bot_endpoints(tmp_path, monkeypatch):
    """CCP_ONEBOT_URL 为空时，chat/send 仍按每个 bot 的 config 端点发送。"""
    async def _noop_tick(self):
        return {"ok": True, "changed": False, "reason": "test"}

    # 避免定时切班在测试期间额外发消息；本用例只验证发送端点分流。
    monkeypatch.setattr(ShiftManager, "tick", _noop_tick)

    from ccp.services.qq_accounts import QqAccounts

    async def _noop_inject(self, uin: str) -> None:
        return None

    # 不触发本机 QQ/驱动注入；本用例只需要 bot 记录和端点配置。
    monkeypatch.setattr(QqAccounts, "inject", _noop_inject)

    with fake_onebot() as gateway_a, fake_onebot() as gateway_b:
        settings = Settings.load(
            data_dir=tmp_path,
            db_path=tmp_path / "empty-url.db",
            mock=False,
            onebot_url="",
            onebot_token="global-token",
            provider="external",
            mcp_allowed_hosts=["testserver"],
        )
        app = create_app(settings)
        with TestClient(app) as client:
            assert app.state.ctx.onebot is not None
            personal_a = create_personal(
                client,
                name="空URL个人A",
                self_id="20001",
                endpoint=base_url(gateway_a),
                token="tok-empty-a",
            )
            personal_b = create_personal(
                client,
                name="空URL个人B",
                self_id="20002",
                endpoint=base_url(gateway_b),
                token="tok-empty-b",
            )

            sent_a = client.post(
                "/api/chat/send",
                json={
                    "bot_id": personal_a["id"],
                    "session_id": "qq:group:111",
                    "text": "from-A",
                },
            )
            assert sent_a.status_code == 200, sent_a.text
            sent_b = client.post(
                "/api/chat/send",
                json={
                    "bot_id": personal_b["id"],
                    "session_id": "qq:group:111",
                    "text": "from-B",
                },
            )
            assert sent_b.status_code == 200, sent_b.text

            sends_a = [
                item for item in gateway_a.requests if item["path"].endswith("/send_group_msg")
            ]
            sends_b = [
                item for item in gateway_b.requests if item["path"].endswith("/send_group_msg")
            ]
            assert len(sends_a) == 1
            assert len(sends_b) == 1
            assert "from-A" in json.dumps(sends_a[0]["payload"], ensure_ascii=False)
            assert "from-B" not in json.dumps(sends_a[0]["payload"], ensure_ascii=False)
            assert "from-B" in json.dumps(sends_b[0]["payload"], ensure_ascii=False)
            assert "from-A" not in json.dumps(sends_b[0]["payload"], ensure_ascii=False)
            assert sends_a[0]["authorization"] == "Bearer tok-empty-a"
            assert sends_b[0]["authorization"] == "Bearer tok-empty-b"

            # message.send 也必须走 bot 自己的端点，而不是空全局地址。
            command = client.post(
                "/api/commands",
                json={
                    "action": "message.send",
                    "bot_ids": [personal_b["id"]],
                    "args": {"text": "cmd-only-B"},
                },
            )
            assert command.status_code == 200, command.text
            finished = wait_command(client, command.json()["id"])
            assert finished["state"] == "done", finished
            sends_a_after = [
                item for item in gateway_a.requests if item["path"].endswith("/send_group_msg")
            ]
            sends_b_after = [
                item for item in gateway_b.requests if item["path"].endswith("/send_group_msg")
            ]
            assert any("cmd-only-B" in json.dumps(item["payload"], ensure_ascii=False) for item in sends_b_after)
            assert not any("cmd-only-B" in json.dumps(item["payload"], ensure_ascii=False) for item in sends_a_after)


def test_shift_uses_per_bot_endpoint_without_global_url(tmp_path, monkeypatch):
    """手动切班的通知也必须走 bot.config.onebot_url（空全局 URL）。"""
    async def _noop_tick(self):
        return {"ok": True, "changed": False, "reason": "test"}

    monkeypatch.setattr(ShiftManager, "tick", _noop_tick)

    from ccp.services.qq_accounts import QqAccounts

    async def _noop_inject(self, uin: str) -> None:
        return None

    monkeypatch.setattr(QqAccounts, "inject", _noop_inject)

    with fake_onebot() as gateway:
        settings = Settings.load(
            data_dir=tmp_path,
            db_path=tmp_path / "empty-url-shift.db",
            mock=False,
            onebot_url="",
            onebot_token="",
            provider="external",
            mcp_allowed_hosts=["testserver"],
        )
        app = create_app(settings)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            create_personal(
                client,
                name="空URL值班",
                self_id="20003",
                endpoint=base_url(gateway),
                token="tok-shift",
            )
            switched = client.post(
                "/api/roles/switch", json={"role_id": "xiaomeng", "notify": True}
            )
            assert switched.status_code == 200, switched.text
            sends = [
                item for item in gateway.requests if item["path"].endswith("/send_group_msg")
            ]
            assert any(
                "小梦上线" in json.dumps(item["payload"], ensure_ascii=False)
                for item in sends
            )
            assert all(item["authorization"] == "Bearer tok-shift" for item in sends)


def test_official_status_items_and_config_contract(env):
    client, app, _gateway_a, _gateway_b = env
    official_a = create_official(
        client, name="官方A", app_id="app-aaa", secret="secret-aaa", sandbox=True
    )
    official_b = create_official(
        client, name="官方B", app_id="app-bbb", secret="secret-bbb"
    )

    status = client.get("/api/official/status").json()
    assert status["configured"] is True
    assert len(status["items"]) == 2
    by_id = {item["bot_id"]: item for item in status["items"]}
    assert by_id[official_a["id"]]["app_id"] == "app-a***"
    assert by_id[official_b["id"]]["app_id"] == "app-b***"
    assert by_id[official_a["id"]]["name"] == "官方A"
    assert by_id[official_a["id"]]["sandbox"] is True
    assert by_id[official_a["id"]]["connected"] is False
    # 旧字段仍存在。
    assert status["app_id"]
    assert "sandbox" in status and "connected" in status

    # 多个 official bot 时，不带 bot_id 的旧调用必须被拒绝。
    ambiguous = client.put(
        "/api/official/config",
        json={"app_id": "app-aaa", "secret": "secret-new", "sandbox": False},
    )
    assert ambiguous.status_code == 400, ambiguous.text
    assert ambiguous.json()["detail"]["code"] == "bot_id_required"

    # 指定 bot_id 更新，只影响该 bot；secret 不回显。
    updated = client.put(
        "/api/official/config",
        json={
            "bot_id": official_b["id"],
            "app_id": "app-bbb",
            "secret": "secret-bbb-new",
            "sandbox": True,
        },
    )
    assert updated.status_code == 200, updated.text
    payload = updated.json()
    assert payload["bot_id"] == official_b["id"]
    assert payload["status"]["configured"] is True
    assert all("secret" not in item for item in payload["status"]["items"])

    bot_b = client.get(f"/api/fleet/bots/{official_b['id']}").json()
    assert "app_secret" not in bot_b["config"]
    assert bot_b["config"]["has_secret"] is True
    assert bot_b["config"]["sandbox"] is True

    # 把 B 改成 A 的 app_id 必须 409。
    conflict = client.put(
        "/api/official/config",
        json={
            "bot_id": official_b["id"],
            "app_id": "app-aaa",
            "secret": "secret-x",
            "sandbox": False,
        },
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["code"] == "account_shift_conflict"
    assert conflict.json()["account"] == "app-aaa"
    assert conflict.json()["existing_bot"]

    # registry 内每个 bot 一个独立适配器实例，token/secret 各归各。
    registry = app.state.ctx.official
    assert set(registry._adapters) == {official_a["id"], official_b["id"]}
    assert registry._adapters[official_a["id"]].app_id == "app-aaa"
    assert registry._adapters[official_b["id"]].app_id == "app-bbb"
    assert registry._adapters[official_a["id"]] is not registry._adapters[official_b["id"]]


def test_delete_official_bot_stops_adapter(env, monkeypatch):
    client, app, _gateway_a, _gateway_b = env
    official = create_official(
        client, name="待删官方", app_id="app-del", secret="secret-del"
    )
    registry = app.state.ctx.official
    adapter = registry._adapters[official["id"]]
    stopped: list[str] = []

    async def _record_stop() -> None:
        stopped.append("stopped")

    monkeypatch.setattr(adapter, "stop", _record_stop)

    deleted = client.delete(f"/api/bots/{official['id']}")
    assert deleted.status_code == 200, deleted.text
    assert stopped == ["stopped"]
    assert official["id"] not in registry._adapters
    assert all(item["bot_id"] != official["id"] for item in registry.status()["items"])


def test_patch_official_config_stops_old_connection(env, monkeypatch):
    client, app, _gateway_a, _gateway_b = env
    official = create_official(
        client, name="改配官方", app_id="app-edit", secret="secret-old"
    )
    registry = app.state.ctx.official
    old_adapter = registry._adapters[official["id"]]
    stopped: list[str] = []

    async def _record_stop() -> None:
        stopped.append("old-stopped")

    monkeypatch.setattr(old_adapter, "stop", _record_stop)

    patched = client.patch(
        f"/api/bots/{official['id']}",
        json={"config": {"app_id": "app-edit", "app_secret": "secret-new", "sandbox": True}},
    )
    assert patched.status_code == 200, patched.text
    assert stopped == ["old-stopped"]
    new_adapter = registry._adapters[official["id"]]
    assert new_adapter is not old_adapter
    assert new_adapter.app_id == "app-edit"
    assert patched.json()["config"]["sandbox"] is True
    assert "app_secret" not in patched.json()["config"]


def test_official_command_routes_to_bound_adapter(env, monkeypatch):
    """commands 只拿到 registry 一个 official 适配器，但 invoke 必须落到目标 bot。"""
    client, app, _gateway_a, _gateway_b = env
    official_a = create_official(
        client, name="命令官方A", app_id="app-cmd-a", secret="secret-cmd-a"
    )
    official_b = create_official(
        client, name="命令官方B", app_id="app-cmd-b", secret="secret-cmd-b"
    )
    registry = app.state.ctx.official
    assert app.state.ctx.commands._adapters["official"] is registry
    called: list[str] = []

    def _fake_invoke(bot_id: str):
        async def _invoke(action, bot, args, *, command_id=None):
            called.append(bot["id"])
            return {"ok": True, "sent": 0, "chats": [], "receipts": []}

        return _invoke

    monkeypatch.setattr(registry._adapters[official_a["id"]], "invoke", _fake_invoke(official_a["id"]))
    monkeypatch.setattr(registry._adapters[official_b["id"]], "invoke", _fake_invoke(official_b["id"]))

    created = client.post(
        "/api/commands",
        json={"action": "message.send", "bot_ids": [official_b["id"]], "args": {"text": "只给B"}},
    )
    assert created.status_code == 200, created.text
    command = wait_command(client, created.json()["id"])
    assert command["state"] == "done", command
    assert called == [official_b["id"]]
    assert official_a["id"] not in called


def test_official_config_without_bot_id_uses_single_bot(env):
    """旧 UI 流程：先建 official bot（只有 app_id），再 PUT 配置不带 bot_id。"""
    client, app, _gateway_a, _gateway_b = env
    created = client.post(
        "/api/bots",
        json={
            "platform": "qq",
            "name": "旧流程官方",
            "transport": "official",
            "mode": "official",
            "config": {"app_id": "app-legacy"},
        },
    )
    assert created.status_code == 201, created.text
    bot_id = created.json()["id"]

    configured = client.put(
        "/api/official/config",
        json={"app_id": "app-legacy", "secret": "secret-legacy", "sandbox": True},
    )
    assert configured.status_code == 200, configured.text
    payload = configured.json()
    assert payload["bot_id"] == bot_id
    assert payload["configured"] is True
    assert len(payload["items"]) == 1
    assert "secret" not in json.dumps(payload, ensure_ascii=False)
    assert app.state.ctx.official._adapters[bot_id].app_id == "app-legacy"
    assert app.state.ctx.official._adapters[bot_id].sandbox is True


def test_startup_restores_official_connections(tmp_path, monkeypatch):
    """重启后按 DB 里已有的 official bot 重建各自连接。"""
    async def _noop_start(self) -> None:
        self._connected = False

    async def _noop_stop(self) -> None:
        self._connected = False

    monkeypatch.setattr(OfficialAdapter, "start", _noop_start)
    monkeypatch.setattr(OfficialAdapter, "stop", _noop_stop)
    settings = Settings.load(
        data_dir=tmp_path,
        db_path=tmp_path / "restart.db",
        mock=False,
        onebot_url="",
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        created = create_official(
            client, name="重启官方", app_id="app-restart", secret="secret-restart"
        )
        bot_id = created["id"]

    app2 = create_app(settings)
    with TestClient(app2) as client2:
        registry = app2.state.ctx.official
        assert bot_id in registry._adapters
        assert registry._adapters[bot_id].app_id == "app-restart"
        status = client2.get("/api/official/status").json()
        assert status["configured"] is True
        item = next(item for item in status["items"] if item["bot_id"] == bot_id)
        assert item["app_id"] == "app-r***"
        assert item["connected"] is False

