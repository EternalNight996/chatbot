"""审计哈希链校验 CLI。

    python -m ccp.channel.audit --verify --db data/channel.db
    -> OK 123 entries       (exit 0)
    -> FAIL at id=42 (hash) (exit 1)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .migrate import default_db_path, ensure_schema
from .store import ChannelStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ccp.channel.audit")
    parser.add_argument("--verify", action="store_true", help="verify the audit hash chain")
    parser.add_argument("--db", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.verify:
        parser.print_help()
        return 2
    db = Path(args.db) if args.db else default_db_path()
    if not db.exists():
        if args.json:
            print(json.dumps({"ok": False, "error": "db_missing", "db": str(db)}))
        else:
            print(f"FAIL: db not found: {db}")
        return 1
    ensure_schema(db)
    store = ChannelStore(db)
    try:
        result = store.verify_audit()
    finally:
        store.close()
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    elif result.get("ok"):
        print(f"OK {result.get('entries', 0)} entries")
    else:
        print(f"FAIL at id={result.get('id')} ({result.get('reason')})")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
