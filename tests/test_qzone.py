"""QQ 空间授权的纯函数测试；不启动浏览器、不联网。"""
from __future__ import annotations

import os

import pytest

from ccp.services.qzone import (
    QzoneError,
    _clean_text,
    _dpapi,
    _normalize_uin,
    _parse_jsonp,
    g_tk,
    parse_moments_payload,
)


def test_uin_and_g_tk():
    assert _normalize_uin("o123456") == "123456"
    assert _normalize_uin("123456") == "123456"
    assert g_tk("abc") == 193485963


def test_jsonp_and_moments_parser():
    data = _parse_jsonp(
        '_preloadCallback({"code":0,"msglist":['
        '{"tid":1,"created_time":1700000000,"content":"<b>hello</b> [em]e1[/em]","secret":0},'
        '{"tid":2,"created_time":1700000001,"content":"second","secret":1,"pic":"x"}'
        "]});"
    )
    rows = parse_moments_payload(data, 20)
    assert len(rows) == 2
    assert rows[0]["text"] == "hello"
    assert rows[1]["secret"] == 1
    assert rows[1]["has_image"] is True


def test_jsonp_rejects_garbage():
    with pytest.raises(QzoneError):
        _parse_jsonp("not-jsonp")


def test_clean_text_strips_markup():
    assert _clean_text("<p>hi</p> [em]e1[/em]&nbsp;there") == "hi there"


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows-only")
def test_dpapi_roundtrip():
    raw = b"qzone-cookie-test"
    enc = _dpapi(raw, protect=True)
    assert enc != raw
    assert _dpapi(enc, protect=False) == raw
