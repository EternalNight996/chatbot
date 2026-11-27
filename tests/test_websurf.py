"""联网检索：判定、SSRF 防护、解析与注入。"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import httpx
import pytest

from ccp.services import websurf
from ccp.services.websurf import (
    UnsafeURL,
    _decode_html,
    _dedupe,
    _deepseek_search,
    _relevant,
    _source_url,
    build_web_context,
    needs_web,
    parse_baidu,
    parse_bing,
    parse_brave,
    parse_ddg,
    parse_so360,
    parse_sogou,
    parse_toutiao,
    parse_yahoo,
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
    assert needs_web("你能到github搜索一下mengbot?")
    assert needs_web("上github搜索")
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


# ---------------------------------------------------------------- v1.0.7 新增引擎
SO360_HTML = """
<ul class="result">
<li class="res-list"><h3 class="res-title"><a href="https://www.so.com/link?m=a"
 data-mdurl="https://example.com/360a">360 标题 A</a></h3>
<p class="res-desc">360 摘要 A</p></li>
<li class="res-list"><h3 class="res-title"><a href="https://www.so.com/link?m=b">360 标题 B</a></h3>
<p class="res-desc">360 摘要 B</p></li>
<li class="res-list"><h3 class="res-title"><a href="https://www.so.com/link?m=c"
 data-mdurl="https://example.com/360a#frag">360 重复</a></h3>
<p class="res-desc">重复摘要</p></li>
</ul>
"""

SOGOU_HTML = """
<div react_card_root="1"><a class="title__saTitle_1"
 href="./id=x?url=https%3A%2F%2Fexample.com%2Fsogou&amp;title=t">
<h3 class="title__titleContainer_1"><em>搜狗</em> 标题</h3></a>
<div class="card_normal_result__clamp2_1"><div>搜狗摘要</div></div></div>
<div react_card_root="1"><a class="title__saTitle_1"
 href="./id=y?url=https%3A%2F%2Fexample.com%2Fsogou2">
<h3 class="title__titleContainer_1">搜狗第二条</h3></a>
<div class="card_normal_result__clamp2_1"><div>第二条摘要</div></div></div>
"""

TOUTIAO_HTML = {
    "dom": (
        '<div class="result-content" cr-params="{&quot;gid&quot;:&quot;123&quot;,'
        '&quot;title&quot;:&quot;头条标题&quot;,&quot;url&quot;:null}"></div>'
        '<div class="result-content" cr-params="{&quot;gid&quot;:&quot;456&quot;,'
        '&quot;title&quot;:&quot;头条第二条&quot;,&quot;url&quot;:&quot;https://example.com/t2&quot;}">'
        "</div>"
        '<div class="result-content" cr-params="{&quot;gid&quot;:&quot;789&quot;,'
        '&quot;title&quot;:&quot;头条第三条&quot;,&quot;url&quot;:null}">'
        '<a href="/search/jump?url=https%3A%2F%2Fexample.com%2Ft3">x</a></div>'
    )
}

YAHOO_HTML = """
<div class="dd algo algo-sr"><div class="compTitle"><h3 class="title">
<a href="https://r.search.yahoo.com/_ylt=x/RU=https%3a%2f%2fexample.com%2fyahoo/RK=2/RS=abc">
Yahoo 标题</a></h3></div>
<div class="compText aAbs"><p class="lh-16">Yahoo 摘要</p></div></div>
"""

BRAVE_HTML = """
<div class="snippet" data-type="web" data-testid="result">
<a href="https://example.com/brave"><div class="snippet-title">Brave 标题</div></a>
<div class="snippet-description">Brave 摘要</div></div>
"""


def test_parse_so360_uses_mdurl_and_dedupes():
    items = parse_so360(SO360_HTML)
    assert len(items) == 2
    assert items[0]["title"] == "360 标题 A"
    assert items[0]["url"] == "https://example.com/360a"
    assert "360 摘要 A" in items[0]["snippet"]
    assert items[1]["url"] == "https://www.so.com/link?m=b"


def test_parse_sogou_unwraps_url_param():
    items = parse_sogou(SOGOU_HTML)
    assert items[0]["title"] == "搜狗 标题"
    assert items[0]["url"] == "https://example.com/sogou"
    assert "搜狗摘要" in items[0]["snippet"]
    assert items[1]["url"] == "https://example.com/sogou2"


def test_parse_toutiao_json_dom_and_group_fallback():
    items = parse_toutiao(json.dumps(TOUTIAO_HTML, ensure_ascii=False))
    assert items[0]["title"] == "头条标题"
    assert items[0]["url"] == "https://toutiao.com/group/123/"
    assert items[1]["url"] == "https://example.com/t2"
    assert items[2]["url"] == "https://example.com/t3"


def test_parse_yahoo_unwraps_ru_redirect():
    items = parse_yahoo(YAHOO_HTML)
    assert items[0]["title"] == "Yahoo 标题"
    assert items[0]["url"] == "https://example.com/yahoo"
    assert "Yahoo 摘要" in items[0]["snippet"]


def test_parse_brave_html():
    items = parse_brave(BRAVE_HTML)
    assert items[0]["title"] == "Brave 标题"
    assert items[0]["url"] == "https://example.com/brave"
    assert "Brave 摘要" in items[0]["snippet"]


def test_new_parsers_tolerate_garbage():
    for parser in (parse_sogou, parse_so360, parse_toutiao, parse_yahoo, parse_brave):
        assert parser("<html><body>no results here</body></html>") == []
        assert parser("") == []


def test_decode_html_falls_back_to_gbk():
    raw = '<meta charset="utf-8"><p>搜狗搜索</p>'.encode("gb18030")
    assert "搜狗搜索" in _decode_html(raw)


def test_source_url_rejects_private_and_credentials():
    assert _source_url("http://127.0.0.1/x") == ""
    assert _source_url("http://10.0.0.8/x") == ""
    assert _source_url("https://user:pass@example.com/x") == ""
    assert _source_url("https://example.com/x") == "https://example.com/x"


def test_dedupe_ignores_fragment_and_trailing_slash():
    items = [
        {"url": "https://example.com/a#x"},
        {"url": "https://example.com/a#y"},
        {"url": "https://example.com/a/"},
        {"url": "https://example.com/b"},
    ]
    assert [i["url"] for i in _dedupe(items)] == ["https://example.com/a#x", "https://example.com/b"]


def test_search_falls_back_in_configured_order(monkeypatch):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/sogou":
            return httpx.Response(200, text=SOGOU_HTML)
        if request.url.path == "/result":
            return httpx.Response(200, text="<html><body><p>正文</p></body></html>")
        return httpx.Response(200, text="<html><body></body></html>")

    specs = (
        ("bing", "https://mock.test/bing?q={q}", parse_bing),
        ("baidu", "https://mock.test/baidu?q={q}", parse_baidu),
        ("sogou", "https://mock.test/sogou?q={q}", parse_sogou),
    )
    monkeypatch.setattr(websurf, "_engine_specs", lambda: specs)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    try:
        result = run(research("搜狗", client=client, resolver=public_resolver, budget_seconds=5.0))
    finally:
        run(client.aclose())
    assert result["engine"] == "sogou"
    assert calls[:3] == ["/bing", "/baidu", "/sogou"]


def test_parser_failure_does_not_stop_fallback(monkeypatch, caplog):
    def broken(_html: str) -> list[dict]:
        raise ValueError("boom")

    specs = (
        ("broken", "https://mock.test/broken?q={q}", broken),
        ("sogou", "https://mock.test/sogou?q={q}", parse_sogou),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sogou":
            return httpx.Response(200, text=SOGOU_HTML)
        if request.url.path == "/result":
            return httpx.Response(200, text="<html><body><p>正文</p></body></html>")
        return httpx.Response(200, text="<html></html>")

    monkeypatch.setattr(websurf, "_engine_specs", lambda: specs)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    try:
        with caplog.at_level(logging.WARNING):
            result = run(research("搜狗", client=client, resolver=public_resolver, budget_seconds=5.0))
    finally:
        run(client.aclose())
    assert result["engine"] == "sogou"
    assert "web parser broken failed: ValueError" in caplog.text


def test_engine_timeout_caps_and_falls_back(monkeypatch, caplog):
    # 0.6s 仍高于 _fetch_bytes 的 0.2s 预算底线，可真正触发 wait_for 取消。
    monkeypatch.setattr(websurf, "ENGINE_TIMEOUT", 0.6)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/slow":
            await asyncio.sleep(1.2)
            return httpx.Response(200, text=SOGOU_HTML)
        if request.url.path == "/result":
            return httpx.Response(200, text="<html><body><p>正文</p></body></html>")
        return httpx.Response(200, text=SOGOU_HTML)

    specs = (
        ("slow", "https://mock.test/slow?q={q}", parse_sogou),
        ("sogou", "https://mock.test/fast?q={q}", parse_sogou),
    )
    monkeypatch.setattr(websurf, "_engine_specs", lambda: specs)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    started = time.monotonic()
    try:
        with caplog.at_level(logging.DEBUG):
            result = run(research("搜狗", client=client, resolver=public_resolver, budget_seconds=4.0))
    finally:
        run(client.aclose())
    assert result["engine"] == "sogou"
    assert "web engine slow timed out" in caplog.text
    assert time.monotonic() - started < 1.2
