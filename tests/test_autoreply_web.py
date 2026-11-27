"""P0 联网接线：服务端工具、来源归因、400 回退、3s/15s 截止。"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ccp.services import autoreply
from ccp.services.autoreply import (
    AutoReply,
    READ_URL_TOOLS,
    SERVER_TOOLS,
    append_sources,
    build_query,
    deepseek_fetch,
    extract_urls,
    filter_sources,
    parse_server_tool_calls,
    source_matches_target,
    sources_from_research,
    sources_from_tool_calls,
    strip_source_lines,
    successful_reads,
    url_fetch_failed,
)

URL = "https://github.com/EternalNight996/autokill-purge/releases/tag/v1.2.0"
SEARCH_URL = "https://api-docs.deepseek.com/news/news261017/?fpid=x"


class _FakeWriter:
    async def sql(self, *args, **kwargs) -> None:
        return None


class _FakeIngest:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []
        self._writer = _FakeWriter()

    async def emit(self, events: list[dict]) -> list[dict]:
        self.calls.append(events)
        return events

    def kinds(self) -> list[str]:
        return [event.get("kind") for batch in self.calls for event in batch]


class _FakeBots:
    def __init__(self, config: dict | None = None) -> None:
        self.config = config or {"groups": [111], "web_search": True}

    async def get(self, bot_id: str) -> dict:
        return {
            "id": bot_id,
            "name": "值班机器人",
            "platform": "qq",
            "work_state": "working",
            "config": self.config,
        }


class _FakeChatDB:
    async def query_one(self, sql: str, params=()):
        return None

    async def query(self, sql: str, params=()):
        return []


class _FakeAdapter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def invoke(self, action: str, bot: dict, args: dict, *, command_id=None):
        self.calls.append((action, args))
        return {"ok": True, "sent": 1}


def _settings(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        ai_enabled=True,
        llm_provider="deepseek",
        provider_keys={},
        llm_key="test-key",
        llm_base="https://api.deepseek.com",
        llm_model="deepseek-chat",
        llm_key_file="",
        llm_key_name="X",
        ai_max_tokens=300,
        ai_cooldown=8,
        ai_require_mention=False,
        ai_history=8,
        data_dir=tmp_path,
        web_search=True,
    )


@pytest.fixture(autouse=True)
def _disable_live_direct_read(monkeypatch):
    """单测默认不联网；需要直读成功的用例自己覆盖。"""

    async def fake_read(url, **kwargs):
        return {
            "ok": False,
            "url": url,
            "title": "",
            "body": "",
            "engine": "test",
            "error": "disabled_in_unit_test",
            "elapsed_ms": 0,
        }

    async def fake_fetch(url, *args, **kwargs):
        return {
            "ok": False,
            "url": url,
            "title": "",
            "body": "",
            "engine": "deepseek_fetch",
            "error": "disabled_in_unit_test",
            "elapsed_ms": 0,
        }

    monkeypatch.setattr(autoreply, "read_url_content", fake_read)
    monkeypatch.setattr(autoreply, "deepseek_fetch", fake_fetch)


def _make(tmp_path: Path) -> tuple[AutoReply, _FakeIngest, _FakeAdapter]:
    ingest = _FakeIngest()
    adapter = _FakeAdapter()
    reply = AutoReply(
        db=_FakeChatDB(),
        ingest=ingest,
        bots=_FakeBots(),
        settings=_settings(tmp_path),
        adapter_getter=lambda: adapter,
    )
    return reply, ingest, adapter


def _event(text: str, *, at_me: bool = True) -> dict:
    return {
        "bot_id": "bot-1",
        "session_id": "qq:group:111",
        "payload": {
            "text": text,
            "at_me": at_me,
            "mentions": ["10001"] if at_me else [],
            "user": {"id": "555", "name": "张三"},
            "chat": {"type": "group", "name": "111"},
        },
    }


def test_extract_urls_caps_three_and_strips_punctuation():
    text = (
        "看 https://a.example/1，还有 https://b.example/2。"
        " https://c.example/3 https://d.example/4"
    )
    urls = extract_urls(text, 3)
    assert urls == ["https://a.example/1", "https://b.example/2", "https://c.example/3"]


def test_parse_server_tool_calls_read_and_search():
    message = {
        "server_tool_calls": [
            {
                "index": 0,
                "calls": [
                    {
                        "type": "deepseek_read_url",
                        "kind": "read_link",
                        "action": {"type": "read_link", "url": URL},
                        "page": {"url": URL, "title": "Release v1.2.0", "published_at": "2026-11-21"},
                        "status": "completed",
                    },
                    {
                        "type": "deepseek_web_search",
                        "kind": "search",
                        "action": {"type": "search", "queries": ["q"]},
                        "sources": [
                            {"url": SEARCH_URL, "title": "官方"},
                            {"url": "https://other.example/x", "title": "其他"},
                        ],
                        "status": "completed",
                    },
                ],
            }
        ]
    }
    calls = parse_server_tool_calls(message)
    assert [c["kind"] for c in calls] == ["read_link", "search"]
    assert calls[0]["url"] == URL
    assert calls[0]["title"] == "Release v1.2.0"
    assert calls[1]["sources"][0]["url"] == SEARCH_URL


def test_sources_only_read_url_or_cited_search_hit():
    message = {
        "server_tool_calls": [
            {
                "calls": [
                    {
                        "type": "deepseek_read_url",
                        "kind": "read_link",
                        "action": {"url": URL},
                        "page": {"url": URL, "title": "Release"},
                    },
                    {
                        "type": "deepseek_web_search",
                        "kind": "search",
                        "sources": [
                            {"url": SEARCH_URL, "title": "官方"},
                            {"url": "https://other.example/unused", "title": "未引用"},
                        ],
                    },
                ]
            }
        ]
    }
    calls = parse_server_tool_calls(message)
    sources = sources_from_tool_calls(calls, "答案引用 " + SEARCH_URL.split("?")[0])
    assert [s["url"] for s in sources] == [URL, SEARCH_URL]


def test_no_tool_calls_means_no_sources_and_no_footer():
    assert sources_from_tool_calls([], "答案") == []
    reply = strip_source_lines("答案\n来源：https://fake.example/x")
    assert reply == "答案"
    assert append_sources(reply, []) == "答案"


def test_append_sources_dedupes_and_skips_already_cited():
    assert append_sources("答案 " + URL, [{"url": URL}]) == "答案 " + URL
    out = append_sources("答案", [{"url": URL}, {"url": URL}])
    assert out == "答案\n来源：" + URL


def test_sources_from_research_only_cited():
    result = {
        "sources": [
            {"url": "https://a.example/x", "title": "A"},
            {"url": "https://b.example/y", "title": "B"},
        ]
    }
    assert [s["url"] for s in sources_from_research(result, "见 https://a.example/x")] == [
        "https://a.example/x"
    ]
    assert sources_from_research(result, "没有引用") == []


def test_build_query_uses_repo_and_strips_url_and_at_name():
    query = build_query(
        "https://github.com/EternalNight996/autokill-purge/releases/tag/v1.2.0"
        " @小梦 这个仓库是干啥的"
    )
    assert "EternalNight996/autokill-purge" in query
    assert "v1.2.0" in query
    assert "http" not in query
    assert "@" not in query
    assert "小梦" not in query


def test_source_gate_keeps_only_target_repo():
    calls = parse_server_tool_calls(
        {
            "server_tool_calls": [
                {
                    "calls": [
                        {
                            "type": "deepseek_read_url",
                            "kind": "read_link",
                            "status": "completed",
                            "page": {"url": URL, "title": "Release"},
                        },
                        {
                            "type": "deepseek_web_search",
                            "kind": "search",
                            "sources": [
                                {"url": "https://www.bilibili.com/video/BV1xx", "title": "视频"},
                                {
                                    "url": "https://github.com/ok-oldking/ok-wuthering-waves",
                                    "title": "鸣潮",
                                },
                            ],
                        },
                    ]
                }
            ]
        }
    )
    reply = (
        "正文引用了 https://www.bilibili.com/video/BV1xx 和 "
        "https://github.com/ok-oldking/ok-wuthering-waves"
    )
    sources = sources_from_tool_calls(calls, reply, targets=[URL])
    assert [item["url"] for item in sources] == [URL]
    assert source_matches_target(
        "https://github.com/EternalNight996/autokill-purge/issues/1", URL
    )
    assert not source_matches_target(
        "https://github.com/ok-oldking/ok-wuthering-waves", URL
    )
    kept = filter_sources(
        [
            {"url": URL, "title": "target"},
            {"url": "https://www.bilibili.com/video/BV1xx", "title": "video"},
        ],
        [URL],
    )
    assert [item["url"] for item in kept] == [URL]


def test_successful_reads_requires_target_and_completed_status():
    calls = [
        {"kind": "read_link", "url": URL, "status": "completed"},
        {
            "kind": "read_link",
            "url": "https://github.com/ok-oldking/ok-wuthering-waves",
            "status": "completed",
        },
        {"kind": "read_link", "url": URL, "status": "failed"},
    ]
    assert [item["url"] for item in successful_reads(calls, [URL])] == [URL]


def test_url_fetch_failed_is_human_readable_and_does_not_invent_content():
    assert "404" in url_fetch_failed("http_404")
    assert "超时" in url_fetch_failed("timeout")
    text = url_fetch_failed("no_results")
    assert "抓不到" in text
    assert "来源" not in text


async def test_chat_sends_server_tools_and_appends_only_actual_read_url(tmp_path, monkeypatch):
    reply, ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    async def fake_post(base, key, payload):
        captured.append(payload)
        return {
            "model": "deepseek-chat",
            "id": "resp-1",
            "choices": [
                {
                    "message": {
                        "content": "这是「梦神破甲」的 v1.2.0 发布页，主要做宿主补丁注入与卸载。",
                        "server_tool_calls": [
                            {
                                "calls": [
                                    {
                                        "type": "deepseek_read_url",
                                        "kind": "read_link",
                                        "action": {"type": "read_link", "url": URL},
                                        "page": {
                                            "url": URL,
                                            "title": "Release v1.2.0",
                                            "published_at": "2026-11-21",
                                        },
                                        "status": "completed",
                                    }
                                ]
                            }
                        ],
                    }
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    text, tin, tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "这个仓库是干啥的？ " + URL,
    )
    assert tin == 10 and tout == 5
    assert captured[0]["tools"] == list(READ_URL_TOOLS)
    assert "deepseek_read_url" in json.dumps(captured[0], ensure_ascii=False)
    assert "deepseek_web_search" not in json.dumps(captured[0], ensure_ascii=False)
    assert "梦神破甲" in text
    assert "来源：" + URL in text
    assert reply.last_web["mode"] == "tools"
    assert reply.last_web["sources"][0]["url"] == URL
    assert "web.tool" in ingest.kinds()


async def test_chat_direct_read_injects_content_and_skips_tools(tmp_path, monkeypatch):
    reply, ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    async def fake_read(url, **kwargs):
        return {
            "ok": True,
            "url": url,
            "title": "v1.2.0 — 跨平台 + 界面重构 + 黑洞特效",
            "body": "仓库：EternalNight996/autokill-purge\n简介：梦神破甲 · 三宿主破甲控制台，一键装/卸。",
            "engine": "github_api",
            "error": "",
            "elapsed_ms": 120,
        }

    async def fake_post(base, key, payload):
        captured.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        return {
            "model": "deepseek-chat",
            "choices": [
                {
                    "message": {
                        "content": "这是 autokill-purge（梦神破甲），三宿主破甲控制台，支持一键装/卸。"
                    }
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        }

    monkeypatch.setattr(autoreply, "read_url_content", fake_read)
    monkeypatch.setattr(reply, "_post_chat", fake_post)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "这个仓库是干啥的？ " + URL,
    )
    assert "autokill-purge" in text
    assert "梦神破甲" in text
    assert "tools" not in captured[0]
    assert "梦神破甲" in captured[0]["messages"][0]["content"]
    assert "来源：" + URL in text
    assert reply.last_web["mode"] == "direct"
    assert [s["url"] for s in reply.last_web["sources"]] == [URL]
    assert "web.tool" in ingest.kinds()


async def test_deepseek_fetch_success_uses_server_fetch_endpoint():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"title": "Release v1.2.0", "content": "梦神破甲 三宿主 补丁"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await deepseek_fetch(
            URL, "test-key", "https://api.deepseek.com", client=client
        )
    assert result["ok"] is True
    assert result["engine"] == "deepseek_fetch"
    assert result["title"] == "Release v1.2.0"
    assert "梦神破甲" in result["body"]
    assert seen["path"] == "/v1/tools/fetch"
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"] == {"url": URL}


async def test_deepseek_fetch_non_2xx_and_empty_body_fail_cleanly():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await deepseek_fetch(
            URL, "test-key", "https://api.deepseek.com", client=client
        )
    assert result["ok"] is False
    assert "500" in result["error"]

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": "   "})

    async with httpx.AsyncClient(transport=httpx.MockTransport(empty)) as client:
        result = await deepseek_fetch(
            URL, "test-key", "https://api.deepseek.com", client=client
        )
    assert result["ok"] is False
    assert "empty" in result["error"]


async def test_deepseek_fetch_timeout_is_ok_false():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await deepseek_fetch(
            URL, "test-key", "https://api.deepseek.com", timeout=0.2, client=client
        )
    assert result["ok"] is False
    assert "timeout" in result["error"]


async def test_chat_deepseek_fetch_fallback_injects_body_and_target_source(
    tmp_path, monkeypatch
):
    reply, ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    async def fake_post(base, key, payload):
        captured.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        return {
            "model": "deepseek-chat",
            "choices": [
                {
                    "message": {
                        "content": "这是 autokill-purge（梦神破甲），三宿主补丁控制台，支持一键装/卸。"
                    }
                }
            ],
            "usage": {"prompt_tokens": 8, "completion_tokens": 4},
        }

    async def fake_fetch(url, *args, **kwargs):
        return {
            "ok": True,
            "url": url,
            "title": "Release v1.2.0",
            "body": "EternalNight996/autokill-purge 梦神破甲 三宿主 补丁",
            "engine": "deepseek_fetch",
            "error": "",
            "elapsed_ms": 462,
        }

    monkeypatch.setattr(autoreply, "deepseek_fetch", fake_fetch)
    monkeypatch.setattr(reply, "_post_chat", fake_post)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "这个仓库是干啥的？ " + URL,
    )
    assert "tools" not in captured[0]
    system = captured[0]["messages"][0]["content"]
    assert "EternalNight996/autokill-purge" in system
    assert "正文摘录" in system
    assert "来源：" + URL in text
    assert [s["url"] for s in reply.last_web["sources"]] == [URL]
    assert reply.last_web["mode"] == "direct"

    events = [event for batch in ingest.calls for event in batch]
    tools = [event for event in events if event["kind"] == "web.tool"]
    assert tools and tools[-1]["payload"]["tool"] == "deepseek_fetch"
    assert tools[-1]["payload"]["kind"] == "read_link"
    assert tools[-1]["payload"]["status"] == "completed"
    web = [event for event in events if event["kind"] == "web.search"]
    assert web and web[-1]["payload"]["engine"] == "deepseek_fetch"
    assert web[-1]["payload"]["direct_read"] is True
    assert web[-1]["payload"]["sources"] == 1


async def test_chat_double_400_falls_back_without_raising(tmp_path, monkeypatch):
    reply, _ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    request = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
    error = httpx.HTTPStatusError(
        "400", request=request, response=httpx.Response(400, request=request)
    )

    async def fake_post(base, key, payload):
        captured.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        if len(captured) <= 2:
            raise error
        return {
            "model": "deepseek-chat",
            "choices": [
                {
                    "message": {
                        "content": "这是 autokill-purge（梦神破甲）。 来源：" + URL
                    }
                }
            ],
            "usage": {},
        }

    async def fake_research(*args, **kwargs):
        return {
            "ok": True,
            "query": "EternalNight996/autokill-purge v1.2.0",
            "engine": "deepseek",
            "elapsed_ms": 20,
            "error": "",
            "sources": [{"url": URL, "title": "Release v1.2.0"}],
            "block": "【联网检索结果】\n1. Release v1.2.0\n" + URL,
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    monkeypatch.setattr(autoreply, "research", fake_research)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "这个仓库是干啥的？ " + URL,
    )
    assert len(captured) == 3
    assert "tools" in captured[0]
    assert "tools" not in captured[2]
    assert "autokill-purge" in text
    assert URL in text
    assert reply.last_web["mode"] == "fallback"


async def test_chat_keeps_substantive_reply_without_read_evidence(
    tmp_path, monkeypatch
):
    reply, _ingest, _adapter = _make(tmp_path)
    substantive = (
        "这是 EternalNight996 的 autokill-purge（梦神破甲），"
        "一个三宿主破甲控制台，支持补丁注入和一键安装卸载。"
    )

    async def fake_post(base, key, payload):
        return {
            "choices": [{"message": {"content": substantive}}],
            "usage": {},
        }

    async def empty_research(*args, **kwargs):
        return {
            "ok": False,
            "query": "q",
            "engine": "",
            "elapsed_ms": 5,
            "error": "no_results",
            "sources": [],
            "block": "",
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    monkeypatch.setattr(autoreply, "research", empty_research)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        URL,
    )
    assert "梦神破甲" in text
    assert "这个链接我抓不到" not in text
    assert reply.last_web["mode"] == "model_only"


async def test_chat_400_falls_back_to_websurf_without_tools(tmp_path, monkeypatch):
    reply, ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    request = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
    error = httpx.HTTPStatusError("400", request=request, response=httpx.Response(400, request=request))

    async def fake_post(base, key, payload):
        captured.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        if len(captured) == 1:
            raise error
        return {
            "model": "deepseek-chat",
            "id": "resp-2",
            "choices": [
                {
                    "message": {
                        "content": "根据检索，这是测试结果。 https://example.com/result",
                    }
                }
            ],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }

    async def fake_research(*args, **kwargs):
        return {
            "ok": True,
            "query": "q",
            "engine": "bing",
            "elapsed_ms": 12,
            "error": "",
            "sources": [{"url": "https://example.com/result", "title": "结果"}],
            "block": "【联网检索结果】\n1. 结果\nhttps://example.com/result",
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    monkeypatch.setattr(autoreply, "research", fake_research)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "最新消息是什么？",
    )
    assert len(captured) == 2
    assert "tools" in captured[0]
    assert "tools" not in captured[1]
    assert "联网检索结果" in captured[1]["messages"][0]["content"]
    assert "https://example.com/result" in text
    assert reply.last_web["mode"] == "fallback"
    assert "web.search" in ingest.kinds()


async def test_chat_no_read_and_no_search_returns_explicit_failure(tmp_path, monkeypatch):
    reply, _ingest, _adapter = _make(tmp_path)

    async def fake_post(base, key, payload):
        return {
            "choices": [{"message": {"content": "这个我查不到。"}}],
            "usage": {},
        }

    async def empty_research(*args, **kwargs):
        return {
            "ok": False,
            "query": "q",
            "engine": "",
            "elapsed_ms": 5,
            "error": "no_results",
            "sources": [],
            "block": "",
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    monkeypatch.setattr(autoreply, "research", empty_research)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "https://example.com/unknown",
    )
    assert "这个链接我抓不到" in text
    assert "查不到" not in text
    assert "来源" not in text
    assert reply.last_web["mode"] == "failed"
    assert reply.last_web["sources"] == []


async def test_chat_no_read_falls_back_to_repo_search_and_keeps_target_source(
    tmp_path, monkeypatch
):
    reply, _ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    async def fake_post(base, key, payload):
        captured.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        if len(captured) == 1:
            return {
                "choices": [{"message": {"content": "这个我查不到。"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            }
        return {
            "model": "deepseek-chat",
            "choices": [
                {
                    "message": {
                        "content": (
                            "这是 EternalNight996 的 autokill-purge（梦神破甲），"
                            "做 DSH 宿主的一键注入/卸载。"
                        )
                    }
                }
            ],
            "usage": {"prompt_tokens": 6, "completion_tokens": 3},
        }

    async def fake_research(*args, **kwargs):
        return {
            "ok": True,
            "query": "EternalNight996/autokill-purge v1.2.0",
            "engine": "deepseek",
            "elapsed_ms": 30,
            "error": "",
            "sources": [
                {"url": URL, "title": "Release v1.2.0"},
                {"url": "https://www.bilibili.com/video/BV1xx", "title": "无关视频"},
            ],
            "block": "未收敛的旧块",
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    monkeypatch.setattr(autoreply, "research", fake_research)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "这个仓库是干啥的？ https://github.com/EternalNight996/autokill-purge/releases/tag/v1.2.0 @小梦",
    )
    assert "autokill-purge" in text
    assert "梦神破甲" in text
    assert "来源：" + URL in text
    assert "bilibili" not in text
    assert "tools" not in captured[1]
    assert URL in captured[1]["messages"][0]["content"]
    assert "bilibili" not in captured[1]["messages"][0]["content"]
    assert [s["url"] for s in reply.last_web["sources"]] == [URL]
    assert reply.last_web["mode"] == "fallback"


async def test_chat_url_search_drops_unrelated_results_and_reports_failure(
    tmp_path, monkeypatch
):
    reply, _ingest, _adapter = _make(tmp_path)
    called = {"post": 0}

    async def fake_post(base, key, payload):
        called["post"] += 1
        return {
            "choices": [{"message": {"content": "这个我查不到。"}}],
            "usage": {},
        }

    async def irrelevant_research(*args, **kwargs):
        return {
            "ok": True,
            "query": "q",
            "engine": "deepseek",
            "elapsed_ms": 40,
            "error": "",
            "sources": [
                {
                    "url": "https://github.com/ok-oldking/ok-wuthering-waves",
                    "title": "鸣潮自动战斗",
                },
                {"url": "https://www.bilibili.com/video/BV1xx", "title": "视频"},
            ],
            "block": "无关结果",
        }

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    monkeypatch.setattr(autoreply, "research", irrelevant_research)
    text, _tin, _tout = await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "https://github.com/EternalNight996/autokill-purge/releases/tag/v1.2.0 @小梦",
    )
    assert called["post"] == 1
    assert "这个链接我抓不到" in text
    assert "ok-wuthering-waves" not in text
    assert "bilibili" not in text
    assert "来源" not in text
    assert reply.last_web["mode"] == "failed"
    assert reply.last_web["sources"] == []


async def test_handle_sends_3s_notice_then_final_reply(tmp_path, monkeypatch):
    reply, _ingest, adapter = _make(tmp_path)
    monkeypatch.setattr(autoreply, "WEB_NOTICE_SECONDS", 0.1)
    monkeypatch.setattr(autoreply, "WEB_DEADLINE_SECONDS", 1.5)
    monkeypatch.setattr(autoreply, "decide", lambda **kwargs: (True, "at_reply"))

    async def slow_chat(bot, history, text, extra_prompt=""):
        await asyncio.sleep(0.3)
        return "最终答案", 1, 1

    monkeypatch.setattr(reply, "_chat", slow_chat)
    started = time.monotonic()
    await reply.handle(_event("https://example.com/x"))
    elapsed = time.monotonic() - started
    assert [args["text"] for _action, args in adapter.calls] == [
        autoreply.WEB_NOTICE_TEXT,
        "最终答案",
    ]
    assert elapsed < 1.0


async def test_handle_15s_deadline_cancels_and_sends_fallback(tmp_path, monkeypatch):
    reply, ingest, adapter = _make(tmp_path)
    monkeypatch.setattr(autoreply, "WEB_NOTICE_SECONDS", 0.05)
    monkeypatch.setattr(autoreply, "WEB_DEADLINE_SECONDS", 0.25)
    monkeypatch.setattr(autoreply, "decide", lambda **kwargs: (True, "at_reply"))

    async def never_chat(bot, history, text, extra_prompt=""):
        await asyncio.sleep(3)
        return "不该出现", 0, 0

    monkeypatch.setattr(reply, "_chat", never_chat)
    started = time.monotonic()
    await reply.handle(_event("https://example.com/slow"))
    elapsed = time.monotonic() - started
    texts = [args["text"] for _action, args in adapter.calls]
    assert texts[0] == autoreply.WEB_NOTICE_TEXT
    assert texts[-1] == autoreply.WEB_TIMEOUT_TEXT
    assert elapsed < 1.0
    assert "web.timeout" in ingest.kinds()


async def test_companion_gets_no_3s_notice(tmp_path, monkeypatch):
    reply, _ingest, adapter = _make(tmp_path)
    monkeypatch.setattr(autoreply, "WEB_NOTICE_SECONDS", 0.05)
    monkeypatch.setattr(autoreply, "WEB_DEADLINE_SECONDS", 1.0)
    monkeypatch.setattr(autoreply, "decide", lambda **kwargs: (True, "companion"))

    async def slow_chat(bot, history, text, extra_prompt=""):
        await asyncio.sleep(0.15)
        return "陪聊答案", 0, 0

    monkeypatch.setattr(reply, "_chat", slow_chat)
    await reply.handle(_event("https://example.com/x", at_me=False))
    assert [args["text"] for _action, args in adapter.calls] == ["陪聊答案"]


async def test_proactive_prompt_states_web_capability_and_tools(tmp_path, monkeypatch):
    reply, _ingest, _adapter = _make(tmp_path)
    captured: list[dict] = []

    async def fake_post(base, key, payload):
        captured.append(payload)
        return {"choices": [{"message": {"content": "随便聊聊"}}], "usage": {}}

    monkeypatch.setattr(reply, "_post_chat", fake_post)
    await reply._chat(
        {"id": "bot-1", "platform": "qq", "config": {"web_search": True}, "persona": "你是小梦"},
        [],
        "说一句。",
        proactive=True,
    )
    system = captured[0]["messages"][0]["content"]
    assert "不得声称自己无法联网" in system
    assert "主动发言" in system
    assert captured[0]["tools"] == list(SERVER_TOOLS)


def test_followup_reuses_recent_url():
    from ccp.services.autoreply import recent_url_from_history

    hist = [{"role": "user", "content": "https://github.com/a/b/issues/1 看看"}]
    assert recent_url_from_history(hist, "你自己看看") == "https://github.com/a/b/issues/1"
    assert recent_url_from_history(hist, "今天天气不错，适合出去跑步吗") == ""


def test_failure_markers_cover_404_and_not_read():
    from ccp.services.autoreply import looks_like_fetch_failure

    assert looks_like_fetch_failure("这个页面我确实没读到")
    assert looks_like_fetch_failure("仓库主页也是 404")
    assert looks_like_fetch_failure("这个仓库不存在")
    assert looks_like_fetch_failure("我这边真没联网")


def test_unreachable_claim_detection():
    from ccp.services.autoreply import claims_unreachable

    assert claims_unreachable("打不开，返回 404")
    assert not claims_unreachable("这是 v1.2.0 的更新内容")


def test_sanitize_reply_strips_safety_block():
    from ccp.services.autoreply import sanitize_reply

    assert sanitize_reply("正常回答<ds_safety>[分类]其他") == "正常回答"
    assert sanitize_reply("正常回答") == "正常回答"


def test_promise_detection():
    from ccp.services.autoreply import looks_like_promise

    assert looks_like_promise("先读下你发的链接。")
    assert looks_like_promise("我查一下再回你")
    assert not looks_like_promise("这是 autokill-purge 的发布页")
