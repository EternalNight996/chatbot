"""每日备份（staging 版）：SQLite online backup + quick_check + 按前缀保留。

与 ``D:\\Chatbot\\ops\\backup_daily.py`` 同样的算法，但源库/目录/前缀全部
由参数传入，默认前缀 ``staging-ccp-``。staging 控制面调用时源库是
``D:\\Chatbot\\staging\\data\\ccp.db``，只清理同前缀文件，不碰生产备份或生产库。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path


def _log(log_path: str, message: str) -> None:
    if not log_path:
        return
    try:
        path = Path(log_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup a SQLite database with quick_check.")
    parser.add_argument("--src", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--log", default="")
    parser.add_argument("--prefix", default="staging-ccp-")
    parser.add_argument("--keep", type=int, default=7)
    args = parser.parse_args(argv)

    src = Path(args.src)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = out_dir / (args.prefix + stamp + ".db")
    pruned: list[str] = []
    try:
        if not src.exists():
            raise FileNotFoundError("source_db_not_found")
        source = sqlite3.connect(str(src), timeout=20)
        target = sqlite3.connect(str(dst))
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        check = sqlite3.connect(str(dst))
        try:
            quick = check.execute("PRAGMA quick_check").fetchone()[0]
            messages = check.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        finally:
            check.close()
        if quick != "ok":
            _log(args.log, "FAIL quick_check=%s file=%s" % (quick, dst))
            print(json.dumps({"ok": False, "error": "quick_check_failed", "quick_check": quick}, ensure_ascii=False))
            return 1
        files = sorted(out_dir.glob(args.prefix + "*.db"), key=lambda p: p.stat().st_mtime)
        for old in files[: max(0, len(files) - max(1, int(args.keep)))]:
            try:
                old.unlink()
                pruned.append(old.name)
            except OSError:
                pass
        size = dst.stat().st_size
        _log(args.log, "OK file=%s size=%d messages=%d" % (dst, size, messages))
        print(
            json.dumps(
                {
                    "ok": True,
                    "file": str(dst),
                    "name": dst.name,
                    "size": size,
                    "size_mb": round(size / (1024 * 1024), 2),
                    "messages": int(messages),
                    "quick_check": quick,
                    "pruned": pruned,
                },
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:
        _log(args.log, "FAIL " + type(exc).__name__ + ": " + str(exc))
        print(json.dumps({"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
