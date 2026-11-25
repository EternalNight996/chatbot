# v1.4.0 最终 QA 复核报告

**结论：测试可交付。**
app 全量 **226 passed / 1 xfailed / 0 failed**（EXIT 0），staging 全量（排除并发 v1.5.0 文件）**254 passed / 0 failed / 0 xfail**（EXIT 0），指定三套 **23 passed**、新增 9 条 **9 passed**，全部有退出码和绝对路径证据。迁移副本 **PASS**：两班时间与 persona 哈希均正确，原 `data/ccp.db` 哈希/修改时间未变。

**但本报告不等于安装包或 UI 放行**：安装包/UI E2E 由阿构另出证据，QA 尚未验包；真实 QQ/群、8787/8788 服务级验收、线上库实际迁移均未执行。

- 复核时间：2026-11-23 16:05–16:13（Asia/Shanghai）
- app HEAD：`ca01d3f9bcb5b8f115976696b87f56d4cdf3b488`
- staging HEAD：`bb269baef390a04bb6d364490dbc7c497e940bef`（工作树有阿拓同期未提交改动）
- Python 3.13.14 / pytest 9.2.0
- 本轮未提交 commit；未改 `src/`、`data/`、`ccp.env`；未重启 8787；未发群、未接真 QQ。

## 1. 测试结果与证据

| # | 范围 | 命令要点 | 结果 | 退出码 | 证据（绝对路径） |
|---|---|---|---|---|---|
| 1 | app 全量 | `pytest -p qa_pytest_wintmp -p no:cacheprovider -q` | **226 passed, 1 xfailed**（47.34s） | 0 | `D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-app-pytest-final.txt` |
| 2 | staging 全量（排除 v1.5.0 文件） | `pytest -p no:cacheprovider -q --ignore=tests/test_channel_accept.py` | **254 passed**（102.36s） | 0 | `D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-staging-pytest-final.txt` |
| 3 | 指定三套 | `pytest tests/test_multibot.py tests/test_onebot.py tests/test_console_api.py` | **23 passed**（46.58s） | 0 | `D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-staging-three-final.txt` |
| 4 | pytest-new 9 条 | `pytest-new.txt` 中的 9 个 nodeid | **9 passed**（12.05s） | 0 | `D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-staging-nine-final.txt` |
| 5 | 四项契约焦点 | 6 个用例，见第 4 节 | **6 passed**（13.09s） | 0 | `D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-v140-contract-coverage-final.txt` |
| 6 | 迁移副本 | 见第 3 节 | **PASS**，二次 migrate 幂等 | 0 | `D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-v140-migration-final.txt` |

### 精确命令

app：

```powershell
cd D:\Chatbot\app
$env:TMP='D:\Chatbot\app\.qa-tmp-final'; $env:TEMP=$env:TMP
$env:PYTHONPATH='D:\Chatbot\app\scripts'
.venv\Scripts\python.exe -m pytest -p qa_pytest_wintmp -p no:cacheprovider -q
# 226 passed, 1 xfailed in 47.34s；EXIT=0
```

staging：

```powershell
cd D:\Chatbot\staging
$env:TMP='D:\Chatbot\staging\tmp\qa-final'; $env:TEMP=$env:TMP
.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q --ignore=tests/test_channel_accept.py
# 254 passed in 102.36s；EXIT=0
```

三套与 9 条：

```powershell
.venv\Scripts\python.exe -m pytest tests/test_multibot.py tests/test_onebot.py tests/test_console_api.py -p no:cacheprovider -q
# 23 passed in 46.58s；EXIT=0

.venv\Scripts\python.exe -m pytest `
  tests/test_multibot.py::test_empty_global_onebot_url_uses_per_bot_endpoints `
  tests/test_multibot.py::test_shift_uses_per_bot_endpoint_without_global_url `
  tests/test_onebot.py::test_event_alias_uses_same_handler_and_token `
  tests/test_onebot.py::test_global_url_still_falls_back_when_bot_has_no_endpoint `
  tests/test_console_api.py `
  tests/test_core.py::test_mock_seed_creates_no_official_bots `
  tests/test_shift_roles.py::test_personas_table_shift_columns_match_two_shift_table `
  tests/test_shift_roles.py::test_v140_migration_preserves_manual_persona_from_old_shift `
  tests/test_shift_roles.py::test_migration_is_idempotent_and_keeps_manual_persona `
  -p no:cacheprovider -q
# 9 passed in 12.05s；EXIT=0
```

### 环境说明

- app 首跑时 `D:\Chatbot\app\.qa-tmp-final` 尚不存在，pytest 回退到被完整性标签锁住的 `app\pytest-of-Administrator`，出现大批 setup errors；预建**空** `.qa-tmp-final` 后按同一命令重跑，得到 **226 passed / 1 xfailed / EXIT 0**。这是环境准备问题，不是代码失败；最终证据只保留成功运行。
- app 的 1 条 xfailed 是既有的 `test_personas_table_shift_columns_match_two_shift_table`（app 侧 schema 尚未同步 `roles_v140.sql`，personas 表班次列仍是四班旧值）；不是本轮新增失败。
- staging 的 `test_shift_roles.py` **无 xfail**；同一守卫在 staging 已转为 PASS。检查证据：`D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-xfail-check-final.txt`（staging 0 次，app 2 次均为该 xfail 标记）。

## 2. v1.5.0 并发文件排除

`tests/test_channel_accept.py` 是 **v1.5.0 QA 并发新增、未跟踪**文件（当前 7391 bytes，mtime 2026-11-23 16:10:21），**不属于 v1.4.0 范围**，本轮未修改、未删除。

既有字面全量证据（含该文件，15:58 生成）：

- 路径：`D:\Chatbot\staging\docs\evidence\v1.4.0\rework\pytest-full-literal.txt`
- 结果：`2 failed, 258 passed, 14 skipped`（107.89s），EXIT 1
- 失败项：`test_ac06_idempotency`（15:58 字面运行时 8790 未启动 → BLOCKED）、`test_ac19_production_zero_change`（硬比对生产库 `D:\Chatbot\data\ccp.db` 的 SHA 不一致）

排除理由：

1. AC-19 会直接读取并硬比对生产库 SHA；本轮按边界不碰生产库、不执行。
2. AC-06 依赖 8790；15:58 字面证据生成时 8790 未启动，结果为 BLOCKED。当前 8790 已在监听（16:13，PID 37968），但该文件仍属 v1.5.0 并发范围，本轮不纳入 v1.4.0。
3. 该文件当前仍在被 v1.5.0 开发改动（16:10 还在变），不能作为 v1.4.0 判据。

`pytest tests/test_channel_accept.py --collect-only -q` 收集 **20 tests**；274（字面全量总数）− 20 = **254**，与排除后 254 passed 完全对齐。证据：`D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-v150-channel-collect-final.txt`；排除记录：`D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-v150-exclusion-final.txt`。

## 3. 数据迁移副本

**只对副本迁移，原库未动。**

- 原库：`D:\Chatbot\staging\data\ccp.db`
- 源哈希（前/后）：`6804067B3E15D93DAF0C076C9E5551A33711301D6CA4C79FAE5C609DF93383B4` / 同值
- 源 mtime（前/后）：`2026-11-23 15:28:17` / 同值；`SOURCE_UNCHANGED=True`
- 说明：原 `ccp.db` 主文件未变；`data` 目录当前另有 SQLite 伴生文件 `ccp.db-wal`（0 B）与 `ccp.db-shm`（32 KB），未写入库内容。
- 副本：`D:\Chatbot\staging\tmp\qa-migrate\ccp-copy.db`
- 迁移：`Database(copy, schema).migrate()`，schema 版本 2；再跑一次仍幂等

副本迁移后：

| role_id | 班次 | 标签 | persona 字符 | persona SHA256 前 16 |
|---|---|---|---|---|
| `xiaomeng` | 12:00–24:00 | 日班 | 736 | `e22fbfc3f63653cd` |
| `xiaofen` | 00:00–12:00 | 夜班 | 736 | `e22fbfc3f63653cd` |

副本 `PERSONAS_TOTAL=6`（仍保留 xiaozao/xiaolv 历史行）、`MESSAGES_TOTAL=230`。

**原件当前仍是四班旧值**（未迁移）：

- `xiaomeng 18:00–24:00 晚班`
- `xiaofen 00:00–06:00 夜班`

因此副本验证的是“迁移脚本可正确升级”，**不等于线上 `data/ccp.db` 已升级**；实际部署时仍需对目标库执行同一迁移。完整记录：`D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-v140-migration-final.txt`。

## 4. 四项返工覆盖核查

6 条焦点用例全部 PASS（证据：`D:\Chatbot\staging\docs\evidence\v1.4.0\final\qa-v140-contract-coverage-final.txt`）：

| 要求 | 测试 | 实际验证方式 | 结论 |
|---|---|---|---|
| `/api/event` 别名 | `test_onebot.py::test_event_alias_uses_same_handler_and_token` | 真实 FastAPI TestClient；两路径无 token 均 401，带同一 token 均 200 且返回同一事件结果；源码中两路径共用同一 handler | 真实验证 |
| 空 `CCP_ONEBOT_URL` 双端点 | `test_multibot.py::test_empty_global_onebot_url_uses_per_bot_endpoints`、`test_shift_uses_per_bot_endpoint_without_global_url` | 本机启动两个随机端口 OneBot HTTP 服务；`/api/chat/send`、`/api/commands`、手动切班均按 bot.config 端点发送，校验各自 token/文本不串台 | 真实验证（假网关，真 HTTP/真路由） |
| 两个不同 AppID 官方并存 | `test_create_personal_and_official_bots`、`test_official_status_items_and_config_contract` | 真实 `/api/bots`、`/api/official/status`、SQLite 与 registry；两条官方记录各自独立 adapter、独立 app_id，cross-assign 409 | 控制面真实验证；**官方通道 start/stop 被 no-op，未验真实 QQ 连通性** |
| 重复 self_id / app_id 409 | `test_duplicate_self_id_returns_409`、`test_duplicate_app_id_returns_409` | 真实 `POST /api/bots` 触发 SQLite 唯一约束，断言 409 与 `qq_already_bound` / `app_id_already_bound` | 真实验证 |

未使用“只 mock 返回值再断言 mock”的写法：请求、DB、registry、状态接口均为真实调用；仅官方适配器的外部连接 `start/stop` 被替换为 no-op，以避免测试期间接真 QQ，这一点在上表已标明。

## 5. 未验证项

- **安装包**：未构建/未安装/未验签，由阿构另出证据；QA 尚未验包。
- **UI E2E**：未跑 1440×900 / 1280×720 路由与截图验收，由阿构另出证据；QA 未验 UI。
- **服务级**：未重启 8787，未对 8788 staging 做在线验收；仅 pytest + 临时 DB。
- **真实 QQ/群**：未接真 QQ、未向任何真实群发消息。
- **线上迁移**：只迁移副本；原 `data/ccp.db` 仍是四班旧值，实际迁移未执行。
- **官方通道连通性**：测试只覆盖控制面并存/路由，未验证真实官方 WebSocket 连接。
- 字面全量证据是 15:58 的历史快照；`test_channel_accept.py` 在 16:10 仍被并发修改，不能代表当前 v1.5.0 状态。

## 6. 结论口径

**测试可交付**：v1.4.0 两班倒相关的 21 条旧断言已全部转绿，指定回归、9 条新增、四项返工契约和迁移副本均有独立证据。

**不宣称 v1.4.0 发版放行**：安装包与 UI E2E 尚未由 QA 验证，线上库迁移尚未执行，真实 QQ/群与服务级验收未做；这些需阿构/阿策在后续闸门补齐。
