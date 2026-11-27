from __future__ import annotations

import httpx
import pytest

from ccp.channels.douyin import DouyinAdapter
from ccp.channels.kuaishou import KuaishouAdapter
from ccp.channels.xiaohongshu import XiaohongshuAdapter
from support import load_fixture

CASES = [
    pytest.param("douyin", DouyinAdapter, "im_message", "comment", id="douyin"),
    pytest.param("kuaishou", KuaishouAdapter, "message", "comment", id="kuaishou"),
    pytest.param("xiaohongshu", XiaohongshuAdapter, "dm", "note_comment", id="xiaohongshu"),
]


def blocked_client():
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - 不应被调用
        calls.append(request)
        raise AssertionError("half adapter must not hit network")

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


def make(cls, **config):
    client, calls = blocked_client()
    adapter = cls({"access_token": "placeholder-half-token", **config}, client=client)
    return adapter, calls


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_capability_requires_approval_and_not_live(platform, cls, first, second):
    adapter, _ = make(cls)
    cap = adapter.capability
    assert cap.platform == platform
    assert cap.requires_approval is True
    assert cap.live is False
    assert cap.status == "requires_approval"
    assert cap.notes


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_fixture_replay_parses_message(platform, cls, first, second):
    adapter, calls = make(cls)
    try:
        messages = await adapter.on_message(load_fixture(platform, first))
    finally:
        await adapter.stop()
    assert len(messages) == 1
    message = messages[0]
    assert message.platform == platform
    assert message.text
    assert message.session_id.startswith(f"{platform}:")
    assert calls == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_fixture_replay_parses_comment(platform, cls, first, second):
    adapter, _ = make(cls)
    try:
        messages = await adapter.on_message(load_fixture(platform, second))
    finally:
        await adapter.stop()
    assert len(messages) == 1
    assert messages[0].chat_type == "group"


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_fixture_replay_is_idempotent(platform, cls, first, second):
    adapter, _ = make(cls)
    fixture = load_fixture(platform, first)
    try:
        first_pass = await adapter.on_message(fixture)
        second_pass = await adapter.on_message(fixture)
    finally:
        await adapter.stop()
    assert len(first_pass) == 1 and second_pass == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_empty_content_is_skipped(platform, cls, first, second):
    adapter, _ = make(cls)
    fixture = load_fixture(platform, first)
    data = fixture.get("data") if isinstance(fixture.get("data"), dict) else fixture
    data = dict(data)
    data["content"] = "   "
    if isinstance(fixture.get("data"), dict):
        fixture["data"] = data
    else:
        fixture = {**fixture, **data}
    try:
        messages = await adapter.on_message(fixture)
    finally:
        await adapter.stop()
    assert messages == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_unknown_event_is_ignored(platform, cls, first, second):
    adapter, _ = make(cls)
    try:
        messages = await adapter.on_message({"event": "like_notify", "data": {"msg_id": "x", "content": "hi"}})
    finally:
        await adapter.stop()
    assert messages == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_send_text_blocked_without_network(platform, cls, first, second):
    adapter, calls = make(cls)
    try:
        result = await adapter.send_text(f"{platform}:user:u1", "hello")
    finally:
        await adapter.stop()
    expected = "not_supported" if platform == "xiaohongshu" else "requires_approval"
    assert result.ok is False and result.error_code == expected
    assert calls == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_send_image_blocked_without_network(platform, cls, first, second):
    adapter, calls = make(cls)
    try:
        result = await adapter.send_image(f"{platform}:user:u1", "base64:aGVsbG8=")
    finally:
        await adapter.stop()
    expected = "not_supported" if platform == "xiaohongshu" else "requires_approval"
    assert result.ok is False and result.error_code == expected
    assert calls == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_build_request_is_not_executed(platform, cls, first, second):
    adapter, calls = make(cls)
    try:
        request = adapter.build_request("send_text", {"to_user": "u1", "content": "hi"})
    finally:
        await adapter.stop()
    assert request["executed"] is False
    assert request["live"] is False
    assert "Bearer placeholder-half-token" in request["headers"]["authorization"]
    assert calls == []


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_health_reports_requires_approval(platform, cls, first, second):
    adapter, _ = make(cls)
    try:
        health = await adapter.health()
    finally:
        await adapter.stop()
    assert health["ok"] is False
    assert health["error_code"] == "requires_approval"
    assert health["detail"]["live"] is False


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_malformed_payload_is_ignored(platform, cls, first, second):
    adapter, _ = make(cls)
    try:
        assert await adapter.on_message(["not", "a", "dict"]) == []  # type: ignore[arg-type]
        assert await adapter.on_message({"data": None}) == []
    finally:
        await adapter.stop()


@pytest.mark.parametrize(("platform", "cls", "first", "second"), CASES)
async def test_approved_but_not_live_still_blocked(platform, cls, first, second):
    adapter, calls = make(cls, approved=True, live=False)
    try:
        result = await adapter.send_text(f"{platform}:user:u1", "hello")
    finally:
        await adapter.stop()
    expected = "not_supported" if platform == "xiaohongshu" else "requires_approval"
    assert result.error_code == expected
    assert calls == []
