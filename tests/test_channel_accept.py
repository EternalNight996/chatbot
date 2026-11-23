"""v1.5.0 渠道 P0 验收的 pytest 包装（阿验 / QA）。

只调用 `scripts/channel_accept.py` 的同一套实现，不重复写断言。
- AC-01 用 tmp DB，避免污染共享 channel.db。
- AC-02/03/04/06 需要 8790 与 token；未起时 skip，不伪造 pass。
- AC-19 直跑生产只读比对；不一致即 fail（这是质量闸门，不吞）。
- smoke 14 条默认 skip，设 `CCP_CHANNEL_SMOKE=1` 才跑（会写 staging channel.db）。
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("channel_accept", ROOT / "scripts" / "channel_accept.py")
assert _spec and _spec.loader
channel_accept = importlib.util.module_from_spec(_spec)
sys.modules["channel_accept"] = channel_accept
_spec.loader.exec_module(channel_accept)

BASE = os.environ.get("CCP_CHANNEL_BASE", "http://127.0.0.1:8790")
SHARED_DB = Path(os.environ.get("CCP_CHANNEL_DB", ROOT / "data" / "channel.db"))
TOKEN_ENV = Path(os.environ.get("CCP_CHANNEL_TOKEN_ENV", ROOT / "config" / "channel.env"))
EVIDENCE = ROOT / ".pytest_channel_evidence"


def make_ctx(tmp_path: Path, db: Path) -> channel_accept.Context:
    return channel_accept.Context(
        base=BASE,
        db=db,
        ccp_db=Path(r"D:\Chatbot\data\ccp.db"),
        token_env=TOKEN_ENV,
        evidence=tmp_path / "evidence",
        timeout=30.0,
        python=channel_accept.python_exe(),
        account=os.environ.get("CCP_CHANNEL_TEST_ACCOUNT", "acct_dy_001"),
        tokens=channel_accept.load_tokens(TOKEN_ENV),
        s11_base=os.environ.get("CCP_SMOKE_429_BASE"),
    )


def run_item(ctx: channel_accept.Context, item: str, fn) -> channel_accept.Result:
    result = channel_accept.execute(ctx, item, fn)
    return result


def _require_service() -> None:
    h = channel_accept.health(channel_accept.Context(
        base=BASE, db=SHARED_DB, ccp_db=Path(r"D:\Chatbot\data\ccp.db"),
        token_env=TOKEN_ENV, evidence=EVIDENCE, timeout=5.0,
        python=channel_accept.python_exe(), account="acct_dy_001",
        tokens=channel_accept.load_tokens(TOKEN_ENV),
    ))
    if not h.get("ok"):
        pytest.skip(f"8790 未就绪（{BASE} /healthz: {h.get('error') or h.get('status')}）；AC 记未执行")


# ---------------------------------------------------------------------------
# P0 AC：一条一个
# ---------------------------------------------------------------------------


def test_ac01_migration_idempotent(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, tmp_path / "channel.db")
    result = run_item(ctx, "AC-01", channel_accept.ac01)
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac02_tools_list(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-02", channel_accept.ac02)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac03_readonly_token_cannot_write(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-03", channel_accept.ac03)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac04_no_approval_no_execution(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-04", channel_accept.ac04)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac06_idempotency(tmp_path: Path) -> None:
    _require_service()
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-06", channel_accept.ac06)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


def test_ac19_production_zero_change(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, SHARED_DB)
    result = run_item(ctx, "AC-19", channel_accept.ac19)
    assert result.status != "BLOCKED", f"{result.summary}\n证据: {result.run_dir}"
    # AC-19 是硬闸门：FAIL 必须让 pytest 红，不能 skip/xfail。
    assert result.status == "PASS", f"{result.summary}\n证据: {result.run_dir}"


# ---------------------------------------------------------------------------
# 渠道 smoke 14 条（opt-in）
# ---------------------------------------------------------------------------

_smoke_cache: dict[str, channel_accept.Result] = {}


@pytest.fixture(scope="module")
def smoke_results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, channel_accept.Result]:
    if os.environ.get("CCP_CHANNEL_SMOKE") != "1":
        pytest.skip("smoke 需 8790 + 写入 staging channel.db；设 CCP_CHANNEL_SMOKE=1 后运行")
    if not channel_accept.health(channel_accept.Context(
        base=BASE, db=SHARED_DB, ccp_db=Path(r"D:\Chatbot\data\ccp.db"),
        token_env=TOKEN_ENV, evidence=EVIDENCE, timeout=5.0,
        python=channel_accept.python_exe(), account="acct_dy_001",
        tokens=channel_accept.load_tokens(TOKEN_ENV),
    )).get("ok"):
        pytest.skip("8790 未就绪；smoke 记未执行")
    ctx = make_ctx(tmp_path_factory.mktemp("smoke"), SHARED_DB)
    results, _root, _code = channel_accept.run_smoke(ctx, list(channel_accept.SMOKE_IDS), write=False)
    return {r.item: r for r in results}


def _assert_smoke(results: dict[str, channel_accept.Result], sid: str) -> None:
    result = results.get(sid)
    assert result is not None, f"{sid} 未返回结果"
    if result.status == "BLOCKED":
        pytest.skip(f"{sid} 未执行：{result.summary}")
    assert result.status == "PASS", f"{sid} {result.summary}"


def test_smoke_s01_migration(smoke_results) -> None:
    _assert_smoke(smoke_results, "S01")


def test_smoke_s02_tools(smoke_results) -> None:
    _assert_smoke(smoke_results, "S02")


def test_smoke_s03_collector_read(smoke_results) -> None:
    _assert_smoke(smoke_results, "S03")


def test_smoke_s04_collector_write_denied(smoke_results) -> None:
    _assert_smoke(smoke_results, "S04")


def test_smoke_s05_waiting_approval(smoke_results) -> None:
    _assert_smoke(smoke_results, "S05")


def test_smoke_s06_approval_token(smoke_results) -> None:
    _assert_smoke(smoke_results, "S06")


def test_smoke_s07_approved_execute(smoke_results) -> None:
    _assert_smoke(smoke_results, "S07")


def test_smoke_s08_readback(smoke_results) -> None:
    _assert_smoke(smoke_results, "S08")


def test_smoke_s09_artifact_sha(smoke_results) -> None:
    _assert_smoke(smoke_results, "S09")


def test_smoke_s10_idempotency(smoke_results) -> None:
    _assert_smoke(smoke_results, "S10")


def test_smoke_s11_retry_429(smoke_results) -> None:
    _assert_smoke(smoke_results, "S11")


def test_smoke_s12_quota(smoke_results) -> None:
    _assert_smoke(smoke_results, "S12")


def test_smoke_s13_audit_chain(smoke_results) -> None:
    _assert_smoke(smoke_results, "S13")


def test_smoke_s14_dispatch_page(smoke_results) -> None:
    _assert_smoke(smoke_results, "S14")
