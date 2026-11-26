"""班次 v2 验收脚本：在隔离临时库上跑 AC-S1~S5 冲突矩阵。

用法（在 worktree 根目录）：
  python scripts/shift_v2_accept.py

不会连接真实 QQ、不会碰 8787 / staging 库。
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from ccp.adapters.official import OfficialAdapter  # noqa: E402
from ccp.api.app import create_app  # noqa: E402
from ccp.config import Settings  # noqa: E402
from ccp.services.qq_accounts import QqAccounts  # noqa: E402


def _payload(name: str, account: str, shift_id: str, start: str = "", end: str = "") -> dict:
    return {
        "platform": "qq",
        "name": name,
        "transport": "onebot",
        "mode": "dream",
        "config": {
            "self_id": account,
            "uin": account,
            "driver_auto": False,
            "groups": [111],
        },
        "shift_id": shift_id,
        "shift_start": start,
        "shift_end": end,
        "shift_label": "自定义" if shift_id == "custom" else "",
    }


def main() -> int:
    base = ROOT / ".tmp-shift-accept"
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)

    async def noop(self, *args, **kwargs):
        return None

    OfficialAdapter.start = noop  # type: ignore[method-assign]
    OfficialAdapter.stop = noop  # type: ignore[method-assign]
    QqAccounts.inject = noop  # type: ignore[method-assign]

    settings = Settings.load(
        data_dir=base,
        db_path=base / "accept.db",
        mock=False,
        onebot_url="",
        provider="external",
        mcp_allowed_hosts=["testserver"],
    )
    app = create_app(settings)
    failures: list[str] = []
    with TestClient(app) as client:
        day = client.post("/api/bots", json=_payload("小梦", "10001", "day"))
        night = client.post("/api/bots", json=_payload("小粉", "10001", "night"))
        print("AC-S1 day=%s night=%s" % (day.status_code, night.status_code))
        if day.status_code != 201 or night.status_code != 201:
            failures.append("AC-S1")
            print("  body:", day.text[:300], night.text[:300])
        bots = client.get("/api/fleet/bots").json()["items"]
        same = [bot for bot in bots if bot["config"].get("self_id") == "10001"]
        print(
            "  same_account=%d shifts=%s"
            % (len(same), sorted(bot["shift_id"] for bot in same))
        )

        dup = client.post("/api/bots", json=_payload("小梦重复", "10001", "day"))
        print("AC-S2 duplicate=%s body=%s" % (dup.status_code, json.dumps(dup.json(), ensure_ascii=False)))
        if dup.status_code != 409 or dup.json().get("code") != "account_shift_conflict":
            failures.append("AC-S2")

        other = client.post("/api/bots", json=_payload("账号B", "10002", "day"))
        print("AC-S3 other_account_same_shift=%s" % other.status_code)
        if other.status_code != 201:
            failures.append("AC-S3")
            print("  body:", other.text[:300])

        overlap = client.post(
            "/api/bots",
            json=_payload("午间重叠", "10001", "custom", "13:00", "15:00"),
        )
        print(
            "AC-S4 overlap=%s body=%s"
            % (overlap.status_code, json.dumps(overlap.json(), ensure_ascii=False))
        )
        if overlap.status_code != 409 or overlap.json().get("code") != "shift_overlap":
            failures.append("AC-S4")

        coverage = client.get("/api/shifts/coverage", params={"account": "10001"})
        print(
            "AC-S5 coverage=%s body=%s"
            % (coverage.status_code, json.dumps(coverage.json(), ensure_ascii=False))
        )
        if coverage.status_code != 200:
            failures.append("coverage")
        data = coverage.json()
        if data.get("coverage") != [[0, 1440]] or data.get("gaps") or data.get("overlaps"):
            failures.append("coverage-shape")

    print("RESULT:", "PASS" if not failures else "FAIL " + ",".join(failures))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
