#!/usr/bin/env python
"""把 FINAL_PERSONAS 一次性同步到已有 DB 的 personas 表。

`schema/roles_v112.sql` 为保护人工修改，遇到相同班次不会覆盖 persona；
已有库升级到本次人设修复时，需要显式跑一次本脚本。只更新四个固定角色。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from ccp.services.personas_v112 import FINAL_PERSONAS  # noqa: E402

ROLES = ("xiaozao", "xiaolv", "xiaomeng", "xiaofen")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--db",
        default=str(ROOT / "data" / "ccp.db"),
        help="目标 ccp.db（默认 staging/data/ccp.db）",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    con = sqlite3.connect(args.db)
    try:
        now = int(time.time() * 1000)
        for role in ROLES:
            row = con.execute(
                "SELECT persona FROM personas WHERE role_id = ?", [role]
            ).fetchone()
            current = str((row or [""])[0] or "")
            wanted = FINAL_PERSONAS[role]
            changed = current != wanted
            print(f"{role} changed={'true' if changed else 'false'} len={len(wanted)}")
            if changed and not args.dry_run:
                con.execute(
                    "UPDATE personas SET persona = ?, updated_at = ? WHERE role_id = ?",
                    [wanted, now, role],
                )
        if not args.dry_run:
            con.commit()
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
