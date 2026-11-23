# v1.5.0 渠道 P0 后端证据（阿拓）

> 分支：`feat/v150-channel-p0`（基线 `bb269ba`，未 push、未合并 main）
> 提交：`af93bb1`（代码与证据；本 README 的后续修正见 `git log`）
> 范围：staging only；生产 `D:\Chatbot\app`、8787/8788、`D:\Chatbot\data\ccp.db` 未改动。

## 结论

- **AC-01 / AC-02 / AC-03 / AC-04 / AC-06：PASS**（阿验 `scripts/channel_accept.py` 黑盒跑在隔离 `127.0.0.1:18790` + `data/channel-int.db`）。
- **S11（429 退避）：PASS**（单独以 `CCP_FAKE_429_TIMES=2` 起 18791，`attempts=3`、`publish=1`）。
- 后端自检 **45/45 PASS**（迁移、28 工具 schema、scope、待批、审批 token hash、假发布回读、幂等、429、验证码、审计链）。
- 全量 smoke 当前 **9/14 PASS**：S09/S12/S13 是验收 harness 自身代码问题；S14 是页面脚本/`AC-15/review.json` 问题；S11 需按 429 环境单独起服务。后端语义均已单独复现通过，见下文。
- 全量 pytest（隔离 18790 + `data/channel-int.db`）：**259 passed / 14 skipped / 1 failed**；唯一失败为 **AC-19** 生产 `ccp.db` 逻辑 SHA 相对基线漂移。AC-06 在同一套 pytest 用例下随隔离服务重跑 **4/4 passed**。AC-19 不是本分支改动，但按门禁规则仍记 FAIL，需阿策/阿验处理。

## 代码与命令

| 项 | 值 |
|---|---|
| 新包 | `src/ccp/channel/`（`migrate.py`、`store.py`、`tokens.py`、`service.py`、`mcp_server.py`、`audit.py`、`adapters/fake.py`） |
| 迁移 | `python -m ccp.channel.migrate --db D:\Chatbot\staging\data\channel.db`（连跑两次幂等） |
| 启动 | `python -m ccp.channel.mcp_server --port 8790 --db data\channel.db --env config\channel.env` |
| 回滚 | `python -m ccp.channel.migrate --db data\channel.db --rollback-to 0 --yes`；代码用 `git revert <sha>` |
| 审计 | `python -m ccp.channel.audit --verify --db data\channel.db` → `OK n entries` / `FAIL at id=<id>` |
| token | 只在 `config/channel.env`（gitignored）；日志只出现前缀 4 位 + hash |

## 工具契约

`src/ccp/channel/service.py` 的 `ToolCatalog` 直接加载
`docs/design/v1.5.0-channel/mcp-tools-v1.5.0.json` 并原样返回 `tools/list`。
AC-02 已验证 28 个工具的名称、`inputSchema.required`、`properties`、`annotations`、`risk` 与 JSON 一致。

## 证据目录

| 目录 | 内容 |
|---|---|
| `backend/harness/` | 阿验 harness 的 AC-01/02/03/04/06 运行证据（5/5 PASS） |
| `backend/harness-s11/` | S11 429 单独运行证据（PASS） |
| `backend/unit/` | 后端自检 45/45（stdout + summary.json + exit_code） |
| `backend/quota/` | 配额为 0 时任务停 `queued/wait_reason=quota`、适配器 0 调用 |
| `backend/artifacts/` | 任务详情 artifacts 的 sha256 与下载内容逐项一致 |
| `backend/pytest/` | 全量 pytest 输出与退出码 |
| `backend/harness-s14/`、`harness-s14b/` | S14 页面检查失败证据（前端/验收脚本） |

## Smoke 14/14 逐条状态与责任

| ID | 状态 | 说明 |
|---|---|---|
| S01–S08, S10 | PASS | 迁移、工具清单、采集、写拒绝、待批、token、批准执行、回读、幂等 |
| S09 | FAIL | harness `s09()` 用 `task_row()` 的原始 DB 行取 `artifacts`，原始行没有该键；后端 `dispatch.get_task`/`GET /api/channel/tasks/{id}` 返回 2 个 artifact，sha256 均与下载内容一致（见 `backend/artifacts/`） |
| S11 | BLOCKED（环境） | 需要 8790 以 `CCP_FAKE_429_TIMES=2` 启动；单独跑 18791 已 PASS |
| S12 | BLOCKED | harness `seed_quota()` 对 `sqlite3` 默认 tuple 行执行 `dict(r)`，`ValueError`；后端配额行为已单独验证 PASS（`backend/quota/`） |
| S13 | BLOCKED | harness `s13()` 用 `run(cmd, max(ctx.timeout, 60))` 调只接受关键字的 `run()`，`TypeError`；`ccp.channel.audit --verify` 已单独验证 OK/FAIL |
| S14 | FAIL | `s14()` 只在 `dispatch.html` 里查 12 组字段，字段实际在 `dispatch.js`；且缺 `docs/evidence/v1.5.0/AC-15/review.json`（浏览器 console error/交互复核）。后端已补 `/./dispatch.js` 与 `/dispatch.js` 路由，均 200 |

> 上述 harness 行号：`scripts/channel_accept.py` s09 约 1303、seed_quota 约 1402、s13 约 1456、s14 约 1491/1505。该文件属阿验，本分支未修改。

## P0 只读 API 的口径

`GET /api/channel/tasks` 与 `/{id}` 在本机无 token 时返回 `read_only=true` 的只读快照，供
`#/dispatch` 页面直接打开；带 token 时校验读 scope（`dispatch:read` 或 `channel:read`）。
MCP `/mcp/` 仍然**强制** Bearer：无 token 一律 401，写工具 scope 不足一律 `-32003`。
写操作没有 REST 入口，P0 只读。

## 未验证 / 阻塞

- **AC-19**：基线 `D:\Chatbot\data\ccp.db` SHA256 `763bf82b97d60e49…`；当前逻辑备份 SHA256 在 15:59 为 `2dbdc0f29dfc45c6…`、16:03 为 `1dd7c7abebf08794…`，两次不同；文件大小 `823296` 与 mtime `2026-11-23 14:37:01` 未变。本分支没有写生产库；疑似 8787 运行期写入/WAL 导致逻辑内容持续变化，需按 AC-19 规则确认并重定基线或停写后复测。
- **S09/S12/S13/S14**：需要阿验收 harness / 阿构页面配合，后端侧证据已给出。
- **真实平台**：P0 仅假适配器；抖音/小红书/微信官方 API、RPA device-agent 未实现（按 P0 非目标）。

## 回滚与影响面

- 只新增 `src/ccp/channel/**` 与证据目录；未改 `src/ccp/api/*`、`src/ccp/web/*`、`services/commands.py`、`tests/test_multibot.py`、`tests/test_shift_roles.py`。
- 删除/回滚：`git revert <sha>`；`channel.db` 用 `--rollback-to 0 --yes` 只删 8 张渠道表，`ccp.db` 不受影响。
- 8790 独立进程，停掉不影响 8787/8788；未接真账号，未产生平台副作用。
