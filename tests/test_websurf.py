"""联网检索：判定、SSRF 防护、解析与注入。"""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from ccp.services.websurf import (
    UnsafeURL,
    _deepseek_search,
    _relevant,
    build_web_context,
    needs_web,
    parse_baidu,
    parse_bing,
    parse_ddg,
    research,
    validate_url,
)

BING_HTML = """
<html><body><ol>
<li class="b_algo"><h2><a href="https://example.com/a">Example A</a></h2>
<p>这是 A 的摘要。</p></li>
<li class="b_algo"><h2><a href="https://example.com/b">Example B</a></h2>
<p>这是 B 的摘要。</p></li>
</ol></body></html>
"""

DDG_HTML = """
<html><body>
<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fddg">DDG Title</a>
<a class="result__snippet">DDG 摘要</a>
</body></html>
"""


def run(coro):
    return asyncio.run(coro)


def public_resolver(host):
    return ["93.184.216.34"]


def test_needs_web_detects_time_sensitive_and_urls():
    assert needs_web("现在最新的版本是多少")
    assert needs_web("帮我看下 https://example.com")
    assert not needs_web("这个函数怎么写")
    assert not needs_web("你好")


def test_validate_url_blocks_local_and_private():
    with pytest.raises(UnsafeURL):
        run(validate_url("http://127.0.0.1/"))
    with pytest.raises(UnsafeURL):
        run(validate_url("http://10.0.0.8/x"))
    with pytest.raises(UnsafeURL):
        run(validate_url("file:///etc/passwd"))
    with pytest.raises(UnsafeURL):
        run(validate_url("https://user:pass@example.com/"))


def test_validate_url_checks_dns_result():
    with pytest.raises(UnsafeURL):
        run(validate_url("https://example.com/", resolver=lambda host: ["10.0.0.8"]))
    assert run(validate_url("https://example.com/", resolver=public_resolver)) == "https://example.com/"


def test_parse_bing_and_ddg():
    bing = parse_bing(BING_HTML)
    assert bing[0]["title"] == "Example A"
    assert bing[0]["url"] == "https://example.com/a"
    assert "摘要" in bing[0]["snippet"]
    ddg = parse_ddg(DDG_HTML)
    assert ddg[0]["title"] == "DDG Title"
    assert ddg[0]["url"] == "https://example.com/ddg"


def test_build_web_context_requires_sources_and_no_fabrication():
    ok = build_web_context(
        {"ok": True, "fetched_at": "2026-11-22T18:00:00+08:00", "block": "【联网检索结果】\n1. A\nhttps://example.com"}
    )
    assert "引用来源" in ok
    assert "禁止编造" in ok
    fail = build_web_context({"ok": False, "error": "timeout"})
    assert "本次联网失败" in fail
    assert "不要编造" in fail


def test_research_parses_bing_and_fetches_body():
    def handler(request: httpx.Request) -> httpx.Response:
        target = str(request.url)
        if "bing.com/search" in target:
            return httpx.Response(200, text=BING_HTML, headers={"content-type": "text/html"})
        if target.startswith("https://example.com/a"):
            return httpx.Response(
                200,
                text="<html><body><script>x</script><p>正文第一段。</p><p>正文第二段。</p></body></html>",
                headers={"content-type": "text/html"},
            )
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    try:
        result = run(research("Example 版本", client=client, resolver=public_resolver, budget_seconds=3.0))
    finally:
        run(client.aclose())
    assert result["ok"] is True
    assert result["engine"] == "bing"
    assert result["sources"][0]["url"] == "https://example.com/a"
    assert "正文第一段" in result["body"]
    assert "https://example.com/a" in result["block"]


def test_research_rejects_redirect_to_private():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    try:
        result = run(research("最新版本", client=client, resolver=public_resolver, budget_seconds=3.0))
    finally:
        run(client.aclose())
    assert result["ok"] is False
    assert result["sources"] == []
    assert "UnsafeURL" in (result["error"] or "") or "unsafe" in (result["error"] or "").lower()


def test_relevance_filter_drops_holiday_noise():
    assert _relevant({"title": "2026年_百度百科", "snippet": "2026 年节假日"}, "2026 大模型 API 价格") is False
    assert _relevant({"title": "DeepSeek 发布 V4", "snippet": "最新模型"}, "DeepSeek 最新模型") is True
    assert _relevant({"title": "GitHub Trending", "snippet": "today"}, "GitHub trending today") is True


BAIDU_HTML = """
<div class="result c-container xpath-log new-pmd" mu="https://example.com/baidu">
<h3 class="cosc-title">百度标题</h3><div>百度摘要内容</div></div>
"""


def test_parse_baidu_uses_mu_url():
    items = parse_baidu(BAIDU_HTML)
    assert items[0]["title"] == "百度标题"
    assert items[0]["url"] == "https://example.com/baidu"


def test_deepseek_search_parses_and_ranks():
    payload = {
        "results": [
            {"title": "低分", "url": "https://example.com/low", "summary": "低", "content": "低正文", "rerank_score": 0.8},
            {"title": "高分", "url": "https://example.com/high", "summary": "高", "content": "高正文", "rerank_score": 2.7},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/v1/tools/search" in str(request.url)
        return httpx.Response(200, json=payload)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    try:
        items = run(_deepseek_search(client, "测试", api_key="k", api_base="https://api.deepseek.com",
                                    deadline=time.monotonic() + 5))
    finally:
        run(client.aclose())
    assert items[0]["title"] == "高分"
    assert items[0]["url"] == "https://example.com/high"


def test_research_prefers_deepseek():
    payload = {
        "results": [
            {"title": "DeepSeek 官方", "url": "https://api-docs.deepseek.com/x",
             "summary": "摘要", "content": "官方正文", "rerank_score": 2.5},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if "/v1/tools/search" in str(request.url):
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    try:
        result = run(research("最新", client=client, api_key="k", api_base="https://api.deepseek.com",
                              resolver=public_resolver, budget_seconds=3.0))
    finally:
        run(client.aclose())
    assert result["ok"] is True
    assert result["engine"] == "deepseek"
    assert result["sources"][0]["url"] == "https://api-docs.deepseek.com/x"
    assert "官方正文" in result["body"]
