"""生成 v1.7.0 渠道 capability 矩阵 JSON（13 平台，单一代码口径）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ccp.channels.capabilities import matrix_json  # noqa: E402


def main() -> int:
    target = ROOT / "docs" / "evidence" / "v1.7.0" / "channels" / "capability-matrix.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    data = matrix_json()
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {target} ({data['count']} platforms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
