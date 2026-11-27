"""轻量联网检索（无需 API Key）。

检索顺序：DeepSeek Search 主引擎 → Bing 中国（``cn.bing.com``）→ 百度 →
DuckDuckGo HTML → Sogou → 360 搜索 → 头条搜索 → Yahoo → Brave HTML。
取前 3 条标题/URL/摘要，再抓第 1 条正文前 3000 字，返回带查询时间与来源 URL
的资料块。

安全边界：
* 只允许 http/https；
* 拒绝 localhost、回环、RFC1918 私网、链路本地、``*.local`` 等地址；
* 主机名先做 DNS 解析，所有解析结果都必须是公网地址；
* 重定向逐跳重新校验，避免 302 跳进内网。

预算：整次检索最多 12 秒，单引擎最多 3 秒，单页最多读 1MB。
"""
from __future__ import annotations

import asyncio
import inspect
import ipaddress
import json
import logging
import os
import re
import socket
import time
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, quote, quote_plus, unquote, urljoin, urlparse

import httpx

logger = logging.getLogger(__name__)

MAX_BYTES = 1024 * 1024
BODY_CHARS = 3000
DEFAULT_BUDGET = 12.0
MAX_REDIRECTS = 3
ENGINE_TIMEOUT = 3.0

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
WEB_WORDS = (
    "最新", "最近", "今天", "现在", "实时", "新闻", "价格", "多少钱",
    "汇率", "股价", "发布", "版本", "更新", "查一下", "搜一下", "搜索",
    "帮我查", "官网", "什么时候", "排名", "哪家", "上市", "财报", "发布会",
)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

Resolver = Callable[[str], list[str] | Awaitable[list[str]]]


class UnsafeURL(ValueError):
    """URL 指向非公网地址或协议不受支持。"""


def needs_web(text: str) -> bool:
    """文本含 URL，或命中时效词时需要联网。"""
    raw = text or ""
    if URL_RE.search(raw):
        return True
    return any(word in raw for word in WEB_WORDS)


def _engine_specs() -> tuple[tuple[str, str, Callable[[str], list[dict]]], ...]:
    """按回落顺序返回 ``(引擎名, URL 模板, parser)``；每个引擎可单独覆盖。"""
    defaults = (
        ("bing", "CCP_WEB_BING_URL", "https://cn.bing.com/search?q={q}", parse_bing),
        ("baidu", "CCP_WEB_BAIDU_URL", "https://www.baidu.com/s?wd={q}", parse_baidu),
        ("ddg", "CCP_WEB_DDG_URL", "https://html.duckduckgo.com/html/?q={q}", parse_ddg),
        # Sogou 桌面页会跳验证码；移动结果页同样无需 JS/Key，且稳定返回。
        ("sogou", "CCP_WEB_SOGOU_URL", "https://m.sogou.com/web/searchList.jsp?keyword={q}", parse_sogou),
        ("so360", "CCP_WEB_360_URL", "https://www.so.com/s?q={q}", parse_so360),
        ("toutiao", "CCP_WEB_TOUTIAO_URL", "https://so.toutiao.com/search/?keyword={q}&format=json", parse_toutiao),
        ("yahoo", "CCP_WEB_YAHOO_URL", "https://search.yahoo.com/search?p={q}", parse_yahoo),
        ("brave", "CCP_WEB_BRAVE_URL", "https://search.brave.com/search?q={q}", parse_brave),
    )
    return tuple(
        (name, os.environ.get(env_key) or template, parser)
        for name, env_key, template, parser in defaults
    )


def _query_of(text: str) -> str:
    query = re.sub(r"\s+", " ", str(text or "")).strip()
    # 年份和句首时间词会带偏引擎，检索时去掉；展示仍保留原查询
    query = re.sub(r"\b20\d{2}\b", " ", query)
    query = re.sub(r"^(今天|现在|最近|最新|实时|请问|帮我查|查一下|搜一下)\s*", "", query)
    query = re.sub(r"\s+", " ", query).strip()
    return (query or str(text or "").strip())[:200]


def _stamp(now: float | None) -> str:
    moment = datetime.fromtimestamp(now if now is not None else time.time()).astimezone()
    return moment.isoformat(timespec="seconds")


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.strip().strip("[]"))
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def _literal_host(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _check_host(host: str) -> None:
    name = (host or "").strip().strip("[]").lower().rstrip(".")
    if not name:
        raise UnsafeURL("empty_host")
    if name in {"localhost", "localhost.localdomain"} or name.endswith(".localhost"):
        raise UnsafeURL("localhost")
    if name.endswith(".local") or name.endswith(".internal"):
        raise UnsafeURL("local_domain")
    if _literal_host(name) and not _is_public_ip(name):
        raise UnsafeURL("non_public_ip:%s" % name)


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    out: list[str] = []
    for info in infos:
        addr = info[4][0]
        if addr not in out:
            out.append(addr)
    return out


async def _resolve(host: str, resolver: Resolver | None) -> list[str]:
    if _literal_host(host):
        return [host]
    fn = resolver or _default_resolver
    value = fn(host)
    if inspect.isawaitable(value):
        value = await value  # type: ignore[assignment]
    return [str(v) for v in (value or [])]


async def validate_url(url: str, *, resolver: Resolver | None = None) -> str:
    """校验协议、主机名与 DNS 结果；不合法时抛 :class:`UnsafeURL`。"""
    parsed = urlparse(url or "")
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeURL("scheme:%s" % (parsed.scheme or "none"))
    host = parsed.hostname
    if not host:
        raise UnsafeURL("empty_host")
    if parsed.username or parsed.password:
        raise UnsafeURL("credentials_in_url")
    if parsed.port is not None and not (0 < parsed.port < 65536):
        raise UnsafeURL("bad_port")
    _check_host(host)
    addresses = await _resolve(host, resolver)
    if not addresses:
        raise UnsafeURL("dns_empty:%s" % host)
    for address in addresses:
        if not _is_public_ip(address):
            raise UnsafeURL("dns_non_public:%s=%s" % (host, address))
    return url


async def _fetch_bytes(
    client: httpx.AsyncClient,
    url: str,
    *,
    resolver: Resolver | None,
    deadline: float,
    max_bytes: int = MAX_BYTES,
) -> tuple[bytes, str]:
    """带逐跳校验与大小上限的 GET。"""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        await validate_url(current, resolver=resolver)
        remaining = deadline - time.monotonic()
        if remaining <= 0.2:
            raise TimeoutError("research_budget_exhausted")
        async with client.stream("GET", current, timeout=remaining, follow_redirects=False) as resp:
            if resp.status_code in {301, 302, 303, 307, 308}:
                location = resp.headers.get("location")
                if not location:
                    raise httpx.HTTPError("redirect_without_location")
                current = urljoin(current, location)
                continue
            if resp.status_code >= 400:
                raise httpx.HTTPStatusError(
                    "http_%d" % resp.status_code, request=resp.request, response=resp
                )
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                room = max_bytes - len(buf)
                if room <= 0:
                    break
                buf.extend(chunk[:room])
                if len(buf) >= max_bytes:
                    break
            return bytes(buf), str(resp.url)
    raise UnsafeURL("too_many_redirects")


class _BingParser(HTMLParser):
    """只取 ``li.b_algo`` 里的标题、链接与摘要。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict] = []
        self._cur: dict | None = None
        self._li_depth = 0
        self._in_title = False
        self._in_snippet = False

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        data = dict(attrs)
        classes = data.get("class") or ""
        if tag == "li":
            if "b_algo" in classes and self._cur is None:
                self._cur = {"title": "", "url": "", "snippet": ""}
                self._li_depth = 1
                return
            if self._cur is not None:
                self._li_depth += 1
            return
        if self._cur is None:
            return
        if tag == "h2":
            self._in_title = True
        elif tag == "a" and self._in_title and not self._cur["url"]:
            href = str(data.get("href") or "")
            if href.startswith(("http://", "https://")):
                self._cur["url"] = href
        elif tag == "p" and not self._cur["snippet"]:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if self._cur is None:
            return
        if tag == "h2":
            self._in_title = False
        elif tag == "p":
            self._in_snippet = False
        elif tag == "li":
            self._li_depth -= 1
            if self._li_depth <= 0:
                self._finish()

    def handle_data(self, data: str) -> None:
        if self._cur is None:
            return
        if self._in_title:
            self._cur["title"] += data
        elif self._in_snippet:
            self._cur["snippet"] += data

    def _finish(self) -> None:
        cur, self._cur = self._cur, None
        self._li_depth = 0
        self._in_title = False
        self._in_snippet = False
        if not cur:
            return
        cur["title"] = _clean(cur["title"])
        cur["snippet"] = _clean(cur["snippet"])
        if cur["url"] and cur["title"]:
            self.items.append(cur)


class _DDGParser(HTMLParser):
    """DuckDuckGo html 版结果页。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict] = []
        self._cur: dict | None = None
        self._in_title = False
        self._in_snippet = False

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        data = dict(attrs)
        classes = data.get("class") or ""
        if tag == "a" and "result__a" in classes:
            self._finish()
            self._cur = {
                "title": "",
                "url": _clean_ddg_url(str(data.get("href") or "")),
                "snippet": "",
            }
            self._in_title = True
            return
        if self._cur is not None and "result__snippet" in classes:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"a", "div"} and self._in_snippet:
            self._in_snippet = False
        if tag == "a" and self._in_title:
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._cur is None:
            return
        if self._in_title:
            self._cur["title"] += data
        elif self._in_snippet:
            self._cur["snippet"] += data

    def _finish(self) -> None:
        cur, self._cur = self._cur, None
        self._in_title = False
        self._in_snippet = False
        if not cur:
            return
        cur["title"] = _clean(cur["title"])
        cur["snippet"] = _clean(cur["snippet"])
        if cur["url"] and cur["title"]:
            self.items.append(cur)

    def close(self) -> None:
        super().close()
        self._finish()


class _TextExtractor(HTMLParser):
    """抓正文：去掉脚本/样式，块级标签补空格。"""

    _SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    _BLOCK = {
        "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
        "section", "article", "header", "footer", "table", "ul", "ol",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._BLOCK:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag in self._BLOCK:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _clean(value: str) -> str:
    text = unescape(value or "")
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_ddg_url(href: str) -> str:
    href = unescape(href or "").strip()
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.path.startswith("/l/") or parsed.netloc.endswith("duckduckgo.com"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            href = target[0]
    return href if href.startswith(("http://", "https://")) else ""


def _decode_html(raw: bytes) -> str:
    """按 BOM/meta 猜编码；中文站常把 GBK 页标成 utf-8，故严格解码失败再回落。"""
    if not raw:
        return ""
    for bom, encoding in (
        (b"\xef\xbb\xbf", "utf-8-sig"),
        (b"\xff\xfe", "utf-16-le"),
        (b"\xfe\xff", "utf-16-be"),
    ):
        if raw.startswith(bom):
            return raw.decode(encoding, "ignore")
    head = raw[:4096].decode("ascii", "ignore").lower()
    match = re.search(r'charset=["\']?([a-z0-9_-]+)', head)
    candidates = [match.group(1)] if match else []
    candidates += ["utf-8", "gb18030"]
    for encoding in candidates:
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "ignore")


def _strip_tags(value: str) -> str:
    return _clean(re.sub(r"<[^>]+>", " ", value or ""))


def _source_url(value: str) -> str:
    """结果 URL 只留 http/https 公网地址，挡掉解析器被投毒到内网的情况。"""
    url = unescape(str(value or "")).strip()
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    try:
        _check_host(parsed.hostname)
    except UnsafeURL:
        return ""
    return url


def _query_url(href: str) -> str:
    """从搜索站跳转链接的 ``url=`` 参数取真实目标。"""
    href = unescape(href or "").strip()
    if not href:
        return ""
    parsed = urlparse(href)
    target = (parse_qs(parsed.query).get("url") or [""])[0]
    return _source_url(target) or _source_url(href)


def _clean_yahoo_url(href: str) -> str:
    href = unescape(href or "").strip()
    if "search.yahoo.com" in href and "/RU=" in href:
        tail = href.split("/RU=", 1)[1]
        tail = re.split(r"/(?:RK|RS)=", tail, maxsplit=1)[0]
        href = unquote(tail)
    return _source_url(href)


def _toutiao_url(href: str) -> str:
    url = _query_url(href)
    if url and (urlparse(url).hostname or "").endswith("zlink.toutiao.com"):
        inner = parse_qs(urlparse(url).query).get("h5_url") or []
        url = _source_url(inner[0]) if inner else url
    return url


def parse_bing(html_text: str) -> list[dict]:
    parser = _BingParser()
    parser.feed(html_text)
    parser.close()
    return _dedupe(parser.items)


def parse_baidu(html_text: str) -> list[dict]:
    """百度自然结果：``result c-container`` 块里的 ``mu`` 是真实 URL。"""
    items: list[dict] = []
    for block in str(html_text or "").split('class="result c-container')[1:]:
        match = re.search(r'\bmu="(https?://[^"]+)"', block)
        title_match = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
        if not match or not title_match:
            continue
        title = _clean(re.sub(r"<[^>]+>", " ", title_match.group(1)))
        if not title:
            continue
        text = html_to_text(block)
        snippet = text.replace(title, "", 1).strip()[:300]
        items.append({"title": title, "url": match.group(1), "snippet": snippet})
        if len(items) >= 3:
            break
    return _dedupe(items)


def parse_ddg(html_text: str) -> list[dict]:
    parser = _DDGParser()
    parser.feed(html_text)
    parser.close()
    return _dedupe(parser.items)


def parse_sogou(html_text: str) -> list[dict]:
    """Sogou 移动结果页：标题 ``h3`` + 跳转链接里的 ``url=`` 是真实目标。"""
    items: list[dict] = []
    for block in str(html_text or "").split('react_card_root="1"')[1:]:
        title_match = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
        if not title_match:
            continue
        title = _strip_tags(title_match.group(1))
        if not title:
            continue
        url = ""
        for anchor in re.finditer(r'<a[^>]+href="([^"]+)"', block):
            url = _query_url(anchor.group(1))
            if url:
                break
        if not url:
            continue
        snippet_match = re.search(
            r'<div[^>]*class="[^"]*card_normal_result__clamp2[^"]*"[^>]*>(.*?)</div>',
            block,
            re.S,
        )
        if not snippet_match:
            snippet_match = re.search(
                r'<div[^>]*class="[^"]*text__saText[^"]*"[^>]*>(.*?)</div>', block, re.S
            )
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": _strip_tags(snippet_match.group(1))[:300] if snippet_match else "",
            }
        )
    return _dedupe(items)


def parse_so360(html_text: str) -> list[dict]:
    """360 搜索结果：``li.res-list`` 块，优先取 ``data-mdurl`` 的真实地址。"""
    items: list[dict] = []
    for block in str(html_text or "").split('<li class="res-list"')[1:]:
        title_match = re.search(
            r'<h3[^>]*class="[^"]*res-title[^"]*"[^>]*>(.*?)</h3>', block, re.S
        )
        if not title_match:
            continue
        title = _strip_tags(title_match.group(1))
        if not title:
            continue
        direct = re.search(r'data-mdurl="(https?://[^"]+)"', title_match.group(1))
        if not direct:
            direct = re.search(r'data-mdurl="(https?://[^"]+)"', block)
        if direct:
            url = _source_url(direct.group(1))
        else:
            anchor = re.search(r'<a[^>]+href="([^"]+)"', title_match.group(1))
            url = _source_url(anchor.group(1)) if anchor else ""
        if not url:
            continue
        snippet_match = re.search(r'<p class="res-desc">(.*?)</p>', block, re.S)
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": _strip_tags(snippet_match.group(1))[:300] if snippet_match else "",
            }
        )
    return _dedupe(items)


def parse_toutiao(html_text: str) -> list[dict]:
    """头条搜索 JSON（``dom`` 字段）或 HTML；标题在 ``cr-params`` 里。"""
    text = str(html_text or "")
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("dom"), str):
        text = payload["dom"]
    items: list[dict] = []
    for block in text.split('<div class="result-content"')[1:]:
        params: dict = {}
        params_match = re.search(r'cr-params="([^"]+)"', block, re.S)
        if params_match:
            try:
                loaded = json.loads(unescape(params_match.group(1)))
                if isinstance(loaded, dict):
                    params = loaded
            except (TypeError, ValueError):
                params = {}
        title = _strip_tags(str(params.get("title") or ""))
        gid = str(params.get("gid") or "")
        url = _source_url(str(params.get("url") or ""))
        if not title:
            title_match = re.search(
                r'<div[^>]*class="[^"]*l-card-title[^"]*"[^>]*>(.*?)</div>', block, re.S
            )
            title = _strip_tags(title_match.group(1)) if title_match else ""
        if not url:
            anchor = re.search(r'<a[^>]+href="([^"]*/search/jump\?[^"]+)"', block)
            if anchor:
                url = _toutiao_url(anchor.group(1))
        if not url and gid.isdigit():
            url = "https://toutiao.com/group/%s/" % gid
        if not title or not url:
            continue
        snippet_match = re.search(
            r'<div[^>]*class="[^"]*(?:abstract|summary)[^"]*"[^>]*>(.*?)</div>', block, re.S
        )
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": _strip_tags(snippet_match.group(1))[:300] if snippet_match else "",
            }
        )
    return _dedupe(items)


def parse_yahoo(html_text: str) -> list[dict]:
    """Yahoo 结果：``h3.title > a``；真实地址在 ``/RU=<encoded>`` 段。"""
    items: list[dict] = []
    text = str(html_text or "")
    for block in re.split(r'<div class="(?:dd )?algo', text)[1:]:
        title_match = re.search(
            r'<h3[^>]*class="[^"]*title[^"]*"[^>]*>(.*?)</h3>', block, re.S
        )
        if not title_match:
            continue
        anchor = re.search(r'<a[^>]+href="([^"]+)"', title_match.group(1))
        url = _clean_yahoo_url(anchor.group(1)) if anchor else ""
        title = _strip_tags(title_match.group(1))
        if not title or not url:
            continue
        snippet_match = re.search(
            r'<div[^>]*class="[^"]*compText[^"]*"[^>]*>(.*?)</div>', block, re.S
        )
        if not snippet_match:
            snippet_match = re.search(r'<p[^>]*class="[^"]*lh-16[^"]*"[^>]*>(.*?)</p>', block, re.S)
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": _strip_tags(snippet_match.group(1))[:300] if snippet_match else "",
            }
        )
    return _dedupe(items)


def parse_brave(html_text: str) -> list[dict]:
    """Brave HTML 结果：``data-type="web"`` 卡片，标题/摘要各一个 class。"""
    items: list[dict] = []
    text = str(html_text or "")
    for block in re.split(r'<div[^>]+data-type="web"', text)[1:]:
        anchor = re.search(r'<a[^>]+href="([^"]+)"', block)
        url = _source_url(anchor.group(1)) if anchor else ""
        title_match = re.search(
            r'<div[^>]*class="[^"]*(?:snippet-title|snippet__title|title)[^"]*"[^>]*>(.*?)</div>',
            block,
            re.S,
        )
        title = _strip_tags(title_match.group(1)) if title_match else ""
        if not title:
            title = _strip_tags(block[:300])
        if not title or not url:
            continue
        snippet_match = re.search(
            r'<div[^>]*class="[^"]*snippet-description[^"]*"[^>]*>(.*?)</div>', block, re.S
        )
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": _strip_tags(snippet_match.group(1))[:300] if snippet_match else "",
            }
        )
    return _dedupe(items)


_STOP_TOKENS = {
    "今天", "现在", "最近", "最新", "实时", "新闻", "什么", "怎么", "如何",
    "多少", "请问", "帮我", "查一下", "搜一下", "一下", "这个", "那个",
    "2024", "2025", "2026", "2027", "2028",
}


def _query_tokens(query: str) -> list[str]:
    """提取查询里的实词：英文词 + 中文 2~4 字片段；滤掉时间/疑问词。"""
    raw = str(query or "")
    tokens: list[str] = []
    for word in re.findall(r"[A-Za-z][A-Za-z0-9.+_-]{1,}", raw):
        if word.lower() not in _STOP_TOKENS:
            tokens.append(word)
    for seg in re.findall(r"[\u4e00-\u9fff]+", raw):
        if len(seg) < 2:
            continue
        for i in range(len(seg) - 1):
            piece = seg[i : i + 2]
            if piece not in _STOP_TOKENS:
                tokens.append(piece)
    seen: set[str] = set()
    out: list[str] = []
    for token in tokens:
        key = token.lower()
        if key not in seen:
            seen.add(key)
            out.append(token)
    return out


def _relevant(item: dict, query: str) -> bool:
    tokens = _query_tokens(query)
    if not tokens:
        return True
    hay = (str(item.get("title") or "") + " " + str(item.get("snippet") or "")).lower()
    return any(token.lower() in hay for token in tokens)


def _dedupe(items: list[dict]) -> list[dict]:
    """按 URL 去重（忽略 ``#fragment`` 与末尾斜杠），最多保留 3 条。"""
    seen: set[str] = set()
    out: list[dict] = []
    for item in items:
        url = str(item.get("url") or "")
        if not url:
            continue
        key = url.split("#", 1)[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= 3:
            break
    return out


def html_to_text(html_text: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:  # pragma: no cover - 畸形 HTML 尽力而为
        logger.debug("html text parse failed", exc_info=True)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def _render_block(
    *,
    query: str,
    fetched_at: str,
    sources: list[dict],
    body: str,
    body_url: str,
    engine: str,
) -> str:
    lines = ["【联网检索结果】", "查询时间：%s" % fetched_at, "查询词：%s" % query, "来源："]
    for index, item in enumerate(sources[:3], 1):
        lines.append("%d. %s" % (index, item.get("title") or item.get("url")))
        lines.append("   %s" % item.get("url"))
        snippet = str(item.get("snippet") or "")
        if snippet:
            lines.append("   %s" % snippet[:300])
    if body:
        lines += [
            "",
            "正文摘录（%s，前 %d 字）：" % (body_url, BODY_CHARS),
            body[:BODY_CHARS],
        ]
    lines.append("")
    lines.append("检索引擎：%s" % engine)
    return "\n".join(lines)


def build_web_context(result: dict) -> str:
    """把检索结果转成注入 system 的约束文本。"""
    if result.get("ok"):
        block = str(result.get("block") or "")
        return (
            "\n\n以下是刚刚联网检索到的资料（查询时间 %s）。回答要求："
            "优先依据资料；必须引用来源 URL；资料里没有或本次查不到就直说查不到，"
            "禁止编造实时信息。\n%s" % (result.get("fetched_at") or "", block)
        )
    reason = str(result.get("error") or "unknown")
    return (
        "\n\n本次联网失败（%s），没有拿到可核实的实时资料。"
        "如果用户问的是最新/实时信息，必须明确说本次查不到，"
        "不要编造具体数字、版本、新闻或发布时间。" % reason
    )


async def _deepseek_search(
    client: httpx.AsyncClient,
    query: str,
    *,
    api_key: str,
    api_base: str,
    deadline: float,
) -> list[dict]:
    """DeepSeek 自研搜索：结构化结果，带摘要/正文/权威性/排序分。"""
    if not api_key:
        return []
    root = (api_base or "https://api.deepseek.com").rstrip("/")
    url = root + "/tools/search" if root.endswith("/v1") else root + "/v1/tools/search"
    remaining = deadline - time.monotonic()
    if remaining <= 0.2:
        raise TimeoutError("research_budget_exhausted")
    resp = await client.post(
        url,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        json={"query": query[:128], "count": 5, "need_content": True, "ori_question": query[:128]},
        timeout=remaining,
    )
    if resp.status_code >= 400:
        raise httpx.HTTPStatusError("deepseek_search_%d" % resp.status_code, request=resp.request, response=resp)
    data = resp.json()
    items: list[dict] = []
    for item in data.get("results") or []:
        if not isinstance(item, dict) or not item.get("url") or not item.get("title"):
            continue
        items.append(
            {
                "title": str(item.get("title") or ""),
                "url": str(item.get("url") or ""),
                "snippet": str(item.get("summary") or item.get("snippet") or "")[:600],
                "content": str(item.get("content") or ""),
                "date": item.get("date"),
                "authority": item.get("authority"),
                "score": item.get("rerank_score"),
            }
        )
    items.sort(key=lambda x: float(x.get("score") or 0), reverse=True)
    strong = [x for x in items if float(x.get("score") or 0) >= 1.2]
    return (strong or items)[:3]


def _engine_timeout() -> float:
    raw = os.environ.get("CCP_WEB_ENGINE_TIMEOUT")
    if raw:
        try:
            return max(0.5, float(raw))
        except ValueError:
            pass
    return ENGINE_TIMEOUT


async def _search(
    client: httpx.AsyncClient,
    query: str,
    *,
    resolver: Resolver | None,
    deadline: float,
) -> tuple[list[dict], str, str]:
    errors: list[str] = []
    encoded = quote_plus(query)
    for engine, template, parser in _engine_specs():
        remaining = deadline - time.monotonic()
        if remaining <= 0.25:
            errors.append("%s:budget" % engine)
            break
        url = template.replace("{q}", encoded)
        engine_deadline = min(deadline, time.monotonic() + _engine_timeout())
        try:
            raw, _final = await asyncio.wait_for(
                _fetch_bytes(client, url, resolver=resolver, deadline=engine_deadline),
                timeout=max(0.25, engine_deadline - time.monotonic()),
            )
        except (asyncio.TimeoutError, TimeoutError):
            logger.debug("web engine %s timed out after %.1fs", engine, _engine_timeout())
            errors.append("%s:timeout" % engine)
            continue
        except Exception as exc:  # noqa: BLE001 - 单个引擎失败走回落
            logger.debug("web engine %s failed: %s", engine, type(exc).__name__)
            errors.append("%s:%s" % (engine, type(exc).__name__))
            continue
        try:
            parsed = parser(_decode_html(raw))
        except Exception as exc:  # noqa: BLE001 - 解析失败只记错误，不中断回落
            logger.warning("web parser %s failed: %s", engine, type(exc).__name__)
            errors.append("%s:parse:%s" % (engine, type(exc).__name__))
            continue
        try:
            items = [item for item in parsed if _relevant(item, query)]
        except Exception as exc:  # noqa: BLE001 - 坏结果条目不能拖垮整条链
            logger.warning("web filter %s failed: %s", engine, type(exc).__name__)
            errors.append("%s:filter:%s" % (engine, type(exc).__name__))
            continue
        if items:
            return _dedupe(items), engine, ""
        errors.append("%s:empty" % engine)
    return [], "", ";".join(errors)


async def _research(
    client: httpx.AsyncClient,
    query: str,
    *,
    fetched_at: str,
    resolver: Resolver | None,
    deadline: float,
    api_key: str = "",
    api_base: str = "",
) -> dict[str, Any]:
    sources: list[dict] = []
    engine = ""
    error = ""
    if api_key:
        try:
            sources = await _deepseek_search(
                client, query, api_key=api_key, api_base=api_base, deadline=deadline
            )
            if sources:
                engine = "deepseek"
        except Exception as exc:  # noqa: BLE001 - DeepSeek 失败回落网页引擎
            error = "deepseek:%s" % type(exc).__name__
    if not sources:
        sources, engine, web_error = await _search(
            client, query, resolver=resolver, deadline=deadline
        )
        error = ";".join(x for x in (error, web_error) if x)
    if not sources:
        return {
            "ok": False,
            "query": query,
            "sources": [],
            "engine": engine,
            "fetched_at": fetched_at,
            "error": error or "no_results",
            "body": "",
            "block": "",
        }
    body = ""
    body_url = str(sources[0].get("url") or "")
    body_error = ""
    if sources[0].get("content"):
        body = str(sources[0]["content"])[:BODY_CHARS]
    else:
        try:
            raw, body_url = await _fetch_bytes(
                client, body_url, resolver=resolver, deadline=deadline
            )
            body = html_to_text(raw.decode("utf-8", "ignore"))[:BODY_CHARS]
        except Exception as exc:  # noqa: BLE001 - 正文失败仍保留搜索结果
            body_error = type(exc).__name__
            logger.debug("web body fetch failed: %s", body_error, exc_info=True)
    block = _render_block(
        query=query,
        fetched_at=fetched_at,
        sources=sources,
        body=body,
        body_url=body_url,
        engine=engine,
    )
    return {
        "ok": True,
        "query": query,
        "sources": sources,
        "engine": engine,
        "fetched_at": fetched_at,
        "error": body_error,
        "body": body,
        "block": block,
    }


async def research(
    text: str,
    *,
    client: httpx.AsyncClient | None = None,
    resolver: Resolver | None = None,
    now: float | None = None,
    budget_seconds: float = DEFAULT_BUDGET,
    api_key: str = "",
    api_base: str = "",
) -> dict[str, Any]:
    """检索并返回 ``{ok, query, sources, block, fetched_at, elapsed_ms, error}``。

    任何网络/解析错误都收敛为 ``ok=False``，不向调用方抛异常（取消除外）。
    """
    query = _query_of(text)
    fetched_at = _stamp(now)
    started = time.monotonic()
    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        )
    budget = max(0.1, float(budget_seconds))
    try:
        result = await asyncio.wait_for(
            _research(
                client,
                query,
                fetched_at=fetched_at,
                resolver=resolver,
                deadline=started + budget,
                api_key=api_key,
                api_base=api_base,
            ),
            timeout=budget,
        )
    except asyncio.TimeoutError:
        result = {
            "ok": False,
            "query": query,
            "sources": [],
            "engine": "",
            "fetched_at": fetched_at,
            "error": "timeout",
            "body": "",
            "block": "",
        }
    except Exception as exc:  # noqa: BLE001 - 检索失败不能拖垮回复
        logger.warning("web research failed: %s", type(exc).__name__)
        result = {
            "ok": False,
            "query": query,
            "sources": [],
            "engine": "",
            "fetched_at": fetched_at,
            "error": type(exc).__name__,
            "body": "",
            "block": "",
        }
    finally:
        if own_client:
            await client.aclose()
    result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    return result


def _github_target_parts(url: str) -> tuple[str, str, str] | None:
    """``github.com/<owner>/<repo>[/releases/tag/<tag>]`` → 三段；非仓库页返回空。"""
    parsed = urlparse(str(url or ""))
    if (parsed.hostname or "").lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if owner.lower() in {
        "features", "topics", "trending", "search", "settings", "marketplace",
        "sponsors", "orgs", "collections", "events", "about", "pricing",
    }:
        return None
    tag = ""
    if len(parts) >= 4 and parts[2] == "releases" and parts[3] == "tag" and len(parts) >= 5:
        tag = parts[4]
    return (owner, repo, tag) if owner and repo else None


async def _github_read(
    client: httpx.AsyncClient, url: str, deadline: float
) -> dict[str, Any] | None:
    """GitHub API 直读仓库/Release；不依赖网页 HTML 渲染。"""
    target = _github_target_parts(url)
    if target is None:
        return None
    owner, repo, tag = target

    async def get(path: str) -> dict:
        remaining = deadline - time.monotonic()
        if remaining <= 0.2:
            raise TimeoutError("read_budget_exhausted")
        resp = await client.get(
            "https://api.github.com" + path,
            headers={
                "User-Agent": _UA,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=max(0.5, remaining),
        )
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError(
                "github_api_%d" % resp.status_code, request=resp.request, response=resp
            )
        data = resp.json()
        return data if isinstance(data, dict) else {}

    repo_data = await get(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}")
    full_name = str(repo_data.get("full_name") or f"{owner}/{repo}")
    description = str(repo_data.get("description") or "")
    title = full_name + ((" · " + description) if description else "")
    lines = [f"仓库：{full_name}"]
    if description:
        lines.append("简介：" + description)
    if repo_data.get("homepage"):
        lines.append("主页：" + str(repo_data["homepage"]))
    topics = repo_data.get("topics") or []
    if topics:
        lines.append("标签：" + "、".join(str(item) for item in topics[:10]))
    if tag:
        release = await get(
            f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/releases/tags/{quote(tag, safe='')}"
        )
        release_name = str(release.get("name") or tag)
        title = release_name + " · " + full_name
        lines.extend(
            [
                "版本：" + tag,
                "发布标题：" + release_name,
                "发布时间：" + str(release.get("published_at") or ""),
                "发布正文：",
                str(release.get("body") or ""),
            ]
        )
    return {
        "ok": True,
        "url": url,
        "title": title,
        "body": "\n".join(lines)[:BODY_CHARS],
        "engine": "github_api",
        "error": "",
        "elapsed_ms": 0,
    }


def _validate_url_shape(url: str) -> str:
    """只校验 URL 形状与主机字面量，不做 DNS 解析。

    DeepSeek Fetch 由服务端取页，必须绕开本机 hosts/SSRF；但 localhost、
    回环、私网字面量和非 http(s) 仍在这里拒绝。
    """
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeURL("scheme:%s" % (parsed.scheme or "none"))
    host = parsed.hostname
    if not host:
        raise UnsafeURL("empty_host")
    if parsed.username or parsed.password:
        raise UnsafeURL("credentials_in_url")
    if parsed.port is not None and not (0 < parsed.port < 65536):
        raise UnsafeURL("bad_port")
    _check_host(host)
    return url


def _deepseek_fetch_endpoint(api_base: str) -> str:
    root = str(api_base or "https://api.deepseek.com").strip().rstrip("/")
    if not root:
        root = "https://api.deepseek.com"
    if root.endswith("/v1"):
        return root + "/tools/fetch"
    return root + "/v1/tools/fetch"


async def deepseek_fetch(
    url: str,
    api_key: str,
    api_base: str,
    timeout: float = 5.0,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """用 DeepSeek 服务端 Fetch API 取页，绕开本机 hosts/DNS/SSRF。

    成功返回 ``{ok, url, title, body, engine:"deepseek_fetch", elapsed_ms}``；
    非 2xx、空正文、超时都收敛为 ``ok=False``，不向调用方抛异常。
    """
    started = time.monotonic()

    def failed(error: str) -> dict[str, Any]:
        return {
            "ok": False,
            "url": url,
            "title": "",
            "body": "",
            "engine": "deepseek_fetch",
            "error": error,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }

    try:
        _validate_url_shape(url)
    except Exception as exc:  # noqa: BLE001 - 形状不合法直接拒绝
        return failed("unsafe_url:%s" % type(exc).__name__)
    key = str(api_key or "").strip()
    if not key:
        return failed("missing_api_key")
    endpoint = _deepseek_fetch_endpoint(api_base)
    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=max(0.5, float(timeout)), trust_env=False)
    try:
        response = await client.post(
            endpoint,
            headers={
                "authorization": "Bearer " + key,
                "content-type": "application/json",
            },
            json={"url": url},
            timeout=max(0.5, float(timeout)),
        )
        if response.status_code >= 400:
            return failed("deepseek_fetch_%d" % response.status_code)
        try:
            data = response.json()
        except ValueError:
            return failed("deepseek_fetch_invalid_json")
        content = str((data or {}).get("content") or "").strip()
        if not content:
            return failed("deepseek_fetch_empty_content")
        return {
            "ok": True,
            "url": url,
            "title": str((data or {}).get("title") or ""),
            "body": content,
            "engine": "deepseek_fetch",
            "error": "",
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    except httpx.TimeoutException:
        return failed("deepseek_fetch_timeout")
    except Exception as exc:  # noqa: BLE001 - 网络/解析失败都降级
        return failed("deepseek_fetch_%s" % type(exc).__name__)
    finally:
        if own_client:
            await client.aclose()


async def read_url_content(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    resolver: Resolver | None = None,
    budget_seconds: float = 8.0,
) -> dict[str, Any]:
    """直接读一个 URL：GitHub 走 API，其余走受控 HTML 抓取。

    与 ``research`` 不同，这里只读用户明确给出的 URL，不做搜索。GitHub API
    失败时再尝试一次 HTML；两者都失败则返回 ``ok=False`` 和可读的 ``error``。
    ``CCP_WEB_INSECURE_TLS=1`` 仅用于本机自签/抓包环境，生产默认关闭。
    """
    started = time.monotonic()
    deadline = started + max(0.5, float(budget_seconds))
    insecure = os.environ.get("CCP_WEB_INSECURE_TLS", "").strip().lower() in {
        "1", "true", "yes", "on"
    }
    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=max(1.0, float(budget_seconds)),
            follow_redirects=False,
            trust_env=False,
            verify=not insecure,
            headers={
                "User-Agent": _UA,
                "Accept": "application/vnd.github+json, text/html;q=0.9",
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
    api_error = ""
    try:
        try:
            github = await _github_read(client, url, deadline)
        except Exception as exc:  # noqa: BLE001 - API 失败再试 HTML
            github = None
            api_error = "github:%s" % type(exc).__name__
        if github is not None:
            github["elapsed_ms"] = int((time.monotonic() - started) * 1000)
            return github
        await validate_url(url, resolver=resolver)
        raw, final = await _fetch_bytes(
            client, url, resolver=resolver, deadline=deadline
        )
        html = _decode_html(raw)
        body = html_to_text(html).strip()
        match = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        title = _clean(_strip_tags(match.group(1))) if match else str(final)
        if not body:
            return {
                "ok": False,
                "url": url,
                "title": title,
                "body": "",
                "engine": "http_html",
                "error": "empty_body",
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }
        return {
            "ok": True,
            "url": url,
            "title": title or url,
            "body": body[:BODY_CHARS],
            "engine": "http_html",
            "error": "",
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    except Exception as exc:  # noqa: BLE001 - 直读失败收敛为 ok=False
        return {
            "ok": False,
            "url": url,
            "title": "",
            "body": "",
            "engine": "github_api" if _github_target_parts(url) else "http_html",
            "error": ";".join(
                part for part in (api_error, type(exc).__name__) if part
            ) or "read_failed",
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    finally:
        if own_client:
            await client.aclose()
