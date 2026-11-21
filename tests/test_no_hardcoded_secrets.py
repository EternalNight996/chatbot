"""仓库级硬编码口令守卫。

只检查 git 跟踪的文本文件，避免把构建产物、虚拟环境或本地草稿误判为源码。
断言失败时只报告文件与行号，不输出命中的内容，防止测试日志再次泄露口令。
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# CCP_GATEWAY_ADMIN_PASSWORD 后面紧跟一个字符串字面量，例如：
#   .env("CCP_GATEWAY_ADMIN_PASSWORD", "***")
#   os.environ["CCP_GATEWAY_ADMIN_PASSWORD"] = "***"
#   {"CCP_GATEWAY_ADMIN_PASSWORD": "***"}
_ENV_LITERAL_RE = re.compile(
    r"CCP_GATEWAY_ADMIN_PASSWORD\s*[\"']\s*(?:,|:|=|\+)\s*[\"']"
)

# 旧口令使用的前缀。运行期拼接，避免测试文件自身命中扫描。
_LEGACY_PREFIX_RE = re.compile(re.escape("Dsh" + "Bot-"))

# git ls-files 本身不会列出 .git；这里仍显式排除，防止误用工作区遍历时漏掉。
_SKIPPED_PARTS = {".git", ".venv"}


def _tracked_text_files():
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    for raw in result.stdout.split(b"\x00"):
        if not raw:
            continue
        relative = raw.decode("utf-8", errors="surrogateescape")
        if _SKIPPED_PARTS.intersection(Path(relative).parts):
            continue
        path = REPO_ROOT / relative
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in data:
            continue
        yield relative, data.decode("utf-8", errors="replace")


def _matches(pattern, files):
    hits = []
    for relative, text in files:
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            hits.append(f"{relative}:{line}")
    return hits


def test_desktop_sources_do_not_embed_gateway_password():
    files = [
        (relative, text)
        for relative, text in _tracked_text_files()
        if Path(relative).parts and Path(relative).parts[0].lower() == "desktop"
    ]
    hits = _matches(_ENV_LITERAL_RE, files)
    assert not hits, (
        "desktop 源码中仍有硬编码的网关管理口令字面量（仅列位置）："
        + ", ".join(hits)
    )


def test_no_legacy_prefixed_credential_in_tracked_files():
    hits = _matches(_LEGACY_PREFIX_RE, _tracked_text_files())
    assert not hits, (
        "受版本控制的文件里仍有旧口令前缀（仅列位置）：" + ", ".join(hits)
    )
