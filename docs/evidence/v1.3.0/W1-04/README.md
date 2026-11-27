# W1-04 · P0 ⑤ 执行器脱离控制面（8788 演练证据）

| 项 | 内容 |
|---|---|
| 日期 | 2026-11-23（中国时间 UTC+8） |
| 分支 | `fix/v130-w1-migration-executor` |
| 代码 | `D:\Chatbot\staging\src\ccp\services\releases.py`、`src\ccp\config.py` |
| 演练实例 | staging 8788（`run\w1-04\data\ccp.db`），不是生产 8787 |
| 结论 | **通过**：8788 在第 10 秒被 `taskkill /F /T` 杀掉后，执行器继续写状态并跑完 90 秒；重启 8788 读到同一 `release_id`/`pid`；运行中第二次发版返回 409；生产 8787 未动 |

## 1. 根因与修法

**根因**：`start_release` 用普通 `Popen` 直接挂 `release.ps1`，执行器是 8788 的子进程；`_LAUNCHED` 只在内存；`release-status.json` 由执行器写，控制面重启后没有可信的 pid/owner。生产 `stop-all.ps1` 用 `taskkill /F /T`，会把执行器一起杀。

**修法**（`src/ccp/services/releases.py`）：

| 位置 | 改动 |
|---|---|
| `:26` | `LAUNCH_FILE = "release-launch.json"`，持久化 `id/pid/mode/state/tag/log/console_log` |
| `:200` `read_launch` | 控制面重启后从磁盘读回执行器记录 |
| `:226` `_wait_for_lock` | 从 `release.lock` 回读执行器真实 `$PID`/`id`（只接受本次拉起后的锁） |
| `:237` `_spawn_executor` | Windows 默认 `cmd.exe /c start "" /b powershell ...`：cmd 立即退出，执行器挂到已死的 cmd 下，**不在 8788 的进程树里**；`taskkill /F /T` 杀 8788 不会带走它。测试/非 Windows 退回 `DETACHED_PROCESS｜CREATE_NEW_PROCESS_GROUP｜CREATE_BREAKAWAY_FROM_JOB` |
| `:317` `release_active` | 先看 launch pid 存活；pid 未回读时 2 分钟防重；再看 status/lock 兜底 |
| `:383` `_effective_status` | 以 `launch.id` 为准；旧任务覆盖 status 时不让它劫持当前视图 |
| `:428` `start_release` | 进程内 `_START_LOCK` + 落 launch 记录 + 启动 + 回读 lock pid；已有执行器直接 `ReleaseBusy` |
| `:518` `status_raw` | 返回合并后的当前执行器状态（含 pid） |

配置（`src/ccp/config.py:90-91,172-173`）：`release_spawn_mode`（默认 `cmd-start`）、`release_lock_timeout`（默认 6 秒），可用 `CCP_RELEASE_SPAWN_MODE` / `CCP_RELEASE_LOCK_TIMEOUT` 覆盖。

演练脚本：`D:\Chatbot\staging\scripts\w1_04_drill.ps1`（编排）、`D:\Chatbot\staging\scripts\release_drill_90s.ps1`（90 秒假执行器，写同一 `release.lock`/`release-status.json` 契约）。

> 说明：本机 `Invoke-CimMethod Win32_Process Create` 返回 **拒绝访问**（当前用户无 WMI 建进程权限），因此没有用 WMI；`cmd /c start` 的 reparent 方案经 `taskkill /F /T` 实测存活，满足“脱离控制面进程树”。

## 2. 8788 演练时间线（run2，精确 10 秒）

| 时间 | 事件 | 证据 |
|---|---|---|
| 04:30:32 | 8788 通过 API 拉起执行器 `20261123-043032`，pid 40080 | `release-start-response.json`（`elapsed_ms=553`） |
| 04:30:32 | 执行器写 `release.lock` / `release-status.json` | `release-status.json`、`release-20261123-043032.log` |
| 04:30:41 | `taskkill /F /T /PID 4124` 杀 8788；executor 不在进程树内 | `taskkill-tree.txt`、`process-tree-before-kill.json` |
| 04:30:41+ | 8788 已退出；执行器仍存活 | `kill-result.json`：`ccp_alive_after_taskkill=false`、`executor_alive_after_taskkill=true` |
| 04:30:42/47/52 | 执行器继续写 heartbeat（elapsed=10/15/20） | `release-20261123-043032.log` |
| 04:30:55 | 重启 8788（pid 8328） | `process-tree-after-restart.json` |
| 04:30:55 | 读到同一 `status.id=launch.id=20261123-043032`、`pid=40080`、`active=true` | `release-snapshot-after-restart.json` |
| 04:31:02 | 状态推进到 `smoke` | `release-status-after-restart.json`、截图 02 |
| 04:32:03 | 执行器跑完 90 秒，`done`；`active=false` | `release-status-done.json`、截图 03 |

**第 10 秒**：执行器 04:30:32 启动，`taskkill-tree.txt` 落盘 04:30:41，即第 9 秒；紧接着 04:30:42 的 heartbeat 证明 kill 后仍在写。

## 3. 不产生第二个执行器

- 运行中第二次 `POST /api/ops/releases`：`HTTP 409`，body `{"detail":"release_in_progress"}`（`second-start-result.json`）。
- 运行中按命令行统计 `release_drill_90s.ps1` 真实执行器：`executor_count=1`（`executor-count.txt`，pid 40080）。
- `release.lock` 只由当前执行器持有；`start_release` 在 `_START_LOCK` 内二次检查 `release_active`。

## 4. 单元测试

`tests/test_releases_api.py` 新增 2 条：

1. `test_executor_detached_and_takeover_after_restart`：真实 `cmd start` 拉起假执行器；断言返回 pid 存活、launch/status 同 id/pid；第二实例 `ReleaseBusy`；清空 `_LAUNCHED` 后新 Settings 仍读到同一 id/pid 且 `active=true`；跑完 `active=false`。
2. `test_child_survives_parent_exit_and_keeps_writing`：父进程调用 `start_release` 后 `os._exit(0)`；子进程仍存活并继续更新 `release-status.json`；新控制面读到同一 id/pid。

全量 pytest：`233 passed in 59.70s`（基线 227 + 迁移 4 + 执行器 2），日志 `docs\evidence\v1.3.0\pytest.txt`。

## 5. 证据清单（绝对路径）

`D:\Chatbot\staging\docs\evidence\v1.3.0\W1-04\`

| 文件 | 内容 |
|---|---|
| `release-start-response.json` | API 202 返回 id/pid/mode/elapsed_ms |
| `release-launch.json` | 持久化执行器记录 |
| `process-tree-before-start.json` / `process-tree-before-kill.json` | 8788 进程树；**不含 executor 40080** |
| `process-tree-after-restart.json` | 重启后的 8788 进程树 |
| `executor-before-kill.json` / `executor-after-kill.json` | 执行器 pid/PPID/命令行，kill 前后同一 pid |
| `taskkill-tree.txt` | `taskkill /F /T` 输出 |
| `kill-result.json` | ccp 死、executor 活、release_id/state |
| `release-status.json` / `release-20261123-043032.log` | 完整状态机与 heartbeat（跨 kill 连续） |
| `release-snapshot-after-restart.json` / `release-status-after-restart.json` | 重启接管同 id/pid |
| `release-status-done.json` / `release-snapshot-done.json` | 最终 done / active=false |
| `second-start-result.json` | 第二次发版 409 `release_in_progress` |
| `executor-count.txt` | 运行中执行器数量=1、kill/restart 时间 |
| `screenshot-02-after-restart-running.png` | 重启后运维页：发版运行中、id 20261123-043032、步骤 smoke |
| `screenshot-03-done.png` | 完成后运维页：完成、id 20261123-043032、done |
| `run1\` | 第一次演练（第 15 秒 kill）的同类证据，保留对照 |

## 6. 生产零改动

`prod-zero-change.json`（2026-11-23 04:32:58 读回）：

- `git -C D:\Chatbot\app status --porcelain` = 空
- `git -C D:\Chatbot\app rev-parse HEAD` = `7880700066257949bc46cb6ac83caf7afde61be3`
- `http://127.0.0.1:8787/api/system/info.version` = `1.2.2`
- 生产 pid `36120` 存活，`started_at=1795378604086`（未重启）
- 8788 在演练结束后已停，`staging_8788_listening=false`

## 7. 回滚方法

代码回滚：`git revert <commit>` 或切回 `prod-stable-v1.2.2`（`7880700`）。运行时不需要迁移；`release-launch.json` 是新增旁路文件，删除即可回到旧行为；`release.lock`/`release-status.json` 路径未变。

**未验证 / 风险**：
- 生产 8787 只在发版窗口演练（本 W1 未碰）。
- `cmd /c start` 依赖 `cmd.exe` 可执行；若被安全软件拦截，会退回 `DETACHED_PROCESS`，此时 `taskkill /T` 仍可能带走执行器，需要再评估计划任务方案。
- WMI 方案在本机被拒绝（Access Denied），未作为默认路径。
