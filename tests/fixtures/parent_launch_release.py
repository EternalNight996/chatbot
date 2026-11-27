"""测试用：模拟控制面进程拉起执行器后立即退出（不清理子进程）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from ccp.config import Settings  # noqa: E402
from ccp.services import releases  # noqa: E402


def main() -> int:
    run_dir = Path(sys.argv[1])
    repo = Path(sys.argv[2])
    script = Path(sys.argv[3])
    tag = sys.argv[4]
    result_path = run_dir / "parent-result.json"
    os.environ["CCP_TEST_RUN_DIR"] = str(run_dir)
    settings = Settings.load(
        data_dir=run_dir / "data",
        db_path=run_dir / "data" / "parent.db",
        mock=False,
        port=18797,
        ops_run_dir=run_dir,
        release_app_dir=repo,
        release_script=script,
        release_spawn_mode="cmd-start",
        release_lock_timeout=8,
        mcp_allowed_hosts=["127.0.0.1"],
    )
    result = releases.start_release(settings, tag=tag, dry_run=True)
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    sys.stdout.flush()
    # 模拟 8788 被强杀：不 join、不 atexit 清理，直接退出父进程。
    os._exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
