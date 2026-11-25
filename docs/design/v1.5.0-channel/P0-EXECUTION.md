# v1.5.0 P0 执行契约（2026-11-23 15:45）

> 目的：CEO 已验收设计，P0 进入实施。本文件只解决“谁写哪些文件、按什么接口对接、什么时候算过”，不改 PRD 范围。生产 `D:\Chatbot\app` 与 8787 冻结；所有代码只落 `D:\Chatbot\staging`。

## 0. P0 目标（一句话）

在不接真账号、不发真内容、不花钱的前提下，用**假适配器**把“建任务 → 待批 → 批准 → 执行 → 回读 → 产物 → 审计”跑通；`tools/list` 与 28 工具 schema 一致；`#/dispatch` 能读任务卡且未确认 hash 时批准按钮禁用。

## 1. 检查点（硬日期，不因多 QQ 顺延）

| 时间 | 必须绿 | 判定命令 | 证据 |
|---|---|---|---|
| 11/25 18:00 | AC-01 / AC-02 / AC-06 | `python scripts/channel_accept.py --ac 01,02,06` | `docs/evidence/v1.5.0/AC-01|02|06/` |
| 11/28 18:00 | 渠道 smoke 14/14 + AC-19 | `python scripts/channel_accept.py --smoke`；`python scripts/channel_accept.py --ac 19` | `docs/evidence/v1.5.0/SMOKE/`、`AC-19/` |
| 12/05 02:00–04:00 | v1.5.0 发版候选 | 五项闸门（PRD §13.1） | `docs/evidence/v1.5.0/` |

**红线**：P0 不得顺延到 12/01 之后；多 QQ 优先，但 P0 每天至少推进 4 小时（阿拓）。

## 2. 范围与非范围

| 做（P0） | 不做（P0） |
|---|---|
| `channel.db` 8 表迁移 + 幂等 | 改 `ccp.db` / `commands` / `bots` 表 |
| `ccp-channel-mcp` 8790 骨架，28 工具注册 | 接真实抖音/小红书/微信 API |
| 三把 token：collector / publisher / approver | OAuth、平台资质、真实账号 |
| 假适配器：publish / 429 / captcha / 配额 | RPA 设备、device-agent |
| 任务状态机 6 态 + 幂等 + 审计链 | 批量窗口授权、定时发布 |
| `#/dispatch` 任务卡骨架（12 组字段） | 完整 v1.4 导航整合、移动端适配 |
| AC harness：AC-01/02/03/04/06/19 | 其余 14 条 AC（P0 后段/ P1） |

## 3. 文件所有权（避免互相覆盖）

| 人 | 只写这些路径 | 不写 |
|---|---|---|
| 阿拓 | `src/ccp/channel/*.py`（除 `web/`）；`scripts/channel_mcp.py`；`config/channel.env`（本机，不入库） | `src/ccp/web/`、`src/ccp/api/`、`scripts/channel_accept.py`、`tests/` |
| 阿构 | `src/ccp/channel/web/dispatch.html` / `dispatch.js` / `dispatch.css` | 其他 `src/ccp/channel/*.py`、`src/ccp/api/` |
| 阿验 | `scripts/channel_accept.py`、`tests/test_channel_accept.py`、`docs/evidence/v1.5.0/` | `src/ccp/channel/`、`src/ccp/web/` |
| 阿策 | `docs/design/v1.5.0-channel/`、`docs/evidence/v1.5.0/README.md`、本文件 | 所有代码 |

**冲突规则**：
- 阿拓需要在 8790 挂 `/dispatch` 静态目录，只在 `mcp_server.py` 里加一行 mount；不修改阿构的 HTML/JS。
- 阿构不直接改 `app.py`；P0 页面由 8790 提供，主控制台 8788 的整合放 P1。
- 阿验测试需要后端 fixture 时，先按本文件契约写，再找阿拓对名字；不直接改后端代码。

## 4. 接口契约（P0 最小集）

### 4.1 迁移

```powershell
python -m ccp.channel.migrate --db D:\Chatbot\staging\data\channel.db
```

- 8 表：`channel_accounts` / `channel_tasks` / `channel_task_steps` / `channel_approvals` / `channel_artifacts` / `channel_audit` / `channel_rate_buckets` / `channel_devices`；字段以 PRD §6.2 为准。
- `schema_meta` 写 `channel_schema_version=1`；连跑两次不报错、不丢数据。
- 迁移前备份到 `data/backups/channel-<ts>.db`；`--rollback-to 0 --yes` 只删这 8 表。
- 不执行 `ccp.db` 的 `migrate()`。

### 4.2 MCP 8790

| 项 | 值 |
|---|---|
| 监听 | `127.0.0.1:8790` |
| 端点 | `POST/GET /mcp/`（结尾斜杠） |
| 健康 | `GET /healthz`；`channel.health` |
| 页面 | `GET /dispatch` → `src/ccp/channel/web/dispatch.html` |
| 任务 API | `GET /api/channel/tasks`、`GET /api/channel/tasks/{id}`（P0 只读） |
| 鉴权 | `Authorization: Bearer <token>`；三把 token 从环境变量读，日志只打 token 前缀 4 位 + hash |
| 工具数 | 28：20 渠道 + 8 dispatch；名称/必填/annotations 与 `mcp-tools-v1.5.0.json` 逐项一致 |
| 未实现工具 | 返回 `-32023 not_implemented`（P0 允许），但 `tools/list` 必须全量注册 |

**Token 环境变量（本机 `config/channel.env`，gitignored）**：

```text
CCP_CHANNEL_COLLECTOR_TOKEN=<test-only>
CCP_CHANNEL_PUBLISHER_TOKEN=<test-only>
CCP_CHANNEL_APPROVER_TOKEN=<test-only>
CCP_CHANNEL_DB=D:\Chatbot\staging\data\channel.db
```

> 测试 token 只用于本机 P0，不是平台密钥；不得写进文档、日志、截图。

### 4.3 假适配器契约

`src/ccp/channel/adapters/fake.py`：

| 能力 | 行为 |
|---|---|
| `publish(image)` | 返回 `work_id=fake_work_<n>`、`share_url=https://example.invalid/fake/<n>`；写入 fake 作品表，供 `readback` 读回 |
| `429` | 由 `CCP_FAKE_429_TIMES=2` 控制，前 N 次抛 `rate_limited` |
| `captcha` | 由 `CCP_FAKE_CAPTCHA=1` 控制，抛 `manual_captcha` |
| `/_calls` | `GET http://127.0.0.1:8790/_fake/calls` 返回调用计数与最近参数（脱敏） |
| 配额 | 由 DB `channel_rate_buckets` 控制，测试可预置 |

### 4.4 任务状态机（P0 实现子集）

- `queued → waiting_approval`：high 风险且无 token。
- `waiting_approval → queued`：`dispatch.approve` 成功，token 绑定 `content_sha256 + args_hash + account_id`。
- `queued → running → succeeded`：假适配器发布 + 回读。
- `running → failed`：不可重试错误；`429` 按 2s/4s 退避，最多 2 次。
- `succeeded → rolled_back`：P0 只做接口占位，AC-14 不在本轮。
- 非法转移 → `invalid_transition`，不写 DB。

### 4.5 `#/dispatch` 页面（P0 骨架）

| 要求 | 判定 |
|---|---|
| 路由 | `http://127.0.0.1:8790/dispatch`（P0）；页面内 hash `#/dispatch` |
| 数据 | `GET /api/channel/tasks?limit=20`；无数据时显示空态 |
| 任务卡 12 组字段 | 身份 / 目标 / 内容 / 状态 / 执行 / 审批 / 产物 / 证据 / 配额 / 错误 / 时间 / 关联 |
| 审批按钮 | 未填 `content_sha256` 前 6 位时 `disabled`；填错也不启用 |
| 无权限/离线 | 显示只读层；写按钮禁用 |
| 控制台 | 无 JS error；1280×720 无横向溢出 |
| 不碰 | 不改 `index.html` / `app.js`；P1 再整合 |

## 5. 渠道 smoke 14/14（P0 的“全链路”定义）

| # | 检查 | 通过标准 |
|---|---|---|
| S1 | 迁移幂等 | 跑两次，8 表，版本 1，行数不变 |
| S2 | tools/list | 28 个名字，required/annotations 与 JSON 一致 |
| S3 | collector 读 | `douyin.search_works` 返回 fake 1 条 |
| S4 | collector 写拒绝 | `douyin.publish` → `-32003`，0 任务 |
| S5 | publisher 建待批 | 无 token 建发布 → `waiting_approval`，0 适配器调用 |
| S6 | 审批 token | `dispatch.approve` 返回一次性 token，DB 只存 hash |
| S7 | 批准执行 | 带 token 执行 → `succeeded`，1 次发布 |
| S8 | 回读 | `work_id` 非空，`share_url` 可被 `get_work` 读到 |
| S9 | 产物 | artifact `sha256` 与内容一致 |
| S10 | 幂等 | 同 key 两次 → 同 task，1 行，1 次调用 |
| S11 | 429 退避 | 前 2 次 429 → 第 3 次成功，attempts=3，不重发 |
| S12 | 配额 | 第 4 条同日发布 → `queued`，`wait_reason=quota`，0 调用 |
| S13 | 审计 | `--verify` OK；篡改 1 行 → FAIL |
| S14 | 页面 | 12 组字段；hash 未确认时批准 disabled；无 console error |

> S1–S13 由 `scripts/channel_accept.py --smoke` 跑；S14 由阿构截图 + 阿验复核。14/14 才算 P0 可跑。

## 6. AC 归属

| AC | 主责 | 依赖 | 11/25 | 11/28 |
|---|---|---|---|---|
| AC-01 | 阿拓 | 迁移脚本 | ✅ | — |
| AC-02 | 阿拓/阿验 | tools/list | ✅ | — |
| AC-03 | 阿拓/阿验 | token scope | — | ✅ |
| AC-04 | 阿拓/阿验 | 待批任务 | — | ✅ |
| AC-06 | 阿拓/阿验 | 幂等键 | ✅ | — |
| AC-19 | 阿验 | 基线文件 | — | ✅ |
| AC-15（部分） | 阿构 | 页面骨架 | — | ✅（S14） |
| 其余 14 条 | 阿验 | P0 后段 | — | 不承诺 |

## 7. 人力分配（11/24–11/28，实际工时）

| 人 | 多 QQ 收尾 | P0 渠道 | 说明 |
|---|---:|---:|---|
| 阿拓 | 50% | 50% | 12/01 前上限；每天先保多 QQ 阻断，再做 P0 后端 |
| 阿构 | 20% | 80% | v1.4 只做收尾；P0 页面优先 |
| 阿验 | 40% | 60% | 先跑多 QQ 回归，再跑渠道 AC |
| 阿绘 | 0 | 20% | 只评审任务卡 12 组字段，不排新稿 |
| 阿策 | 10% | 90% | 协调、验收、证据、对 CEO 汇报 |

**11/24 起每日 18:00 一页**：完成 / 未完成 / 阻塞 / 证据路径 / 次日人力。阿策汇总，不另开会议。

## 8. 合并顺序

1. **文档/基线**（阿策）：PRD、P0 执行契约、AC-19 基线。无代码行为。
2. **迁移 + store**（阿拓）：只新增 `src/ccp/channel/`，不改现有模块。
3. **MCP 8790 + 假适配器**（阿拓）：独立进程，不改 8787/8788。
4. **页面**（阿构）：只新增 `src/ccp/channel/web/`，由 8790 mount。
5. **AC harness**（阿验）：只新增 `scripts/channel_accept.py` + `tests/test_channel_accept.py`。
6. **P0 评审**（阿策）：跑 14/14 + AC-19，出证据，报小梦。

**禁止**：在 P0 分支改 `src/ccp/api/routes.py`、`src/ccp/api/app.py`、`src/ccp/services/commands.py`、`src/ccp/web/index.html`、`src/ccp/web/app.js`、`tests/test_multibot.py`、`tests/test_shift_roles.py`。

## 9. 风险与升级

| 风险 | 信号 | 处理 |
|---|---|---|
| 阿拓被多 QQ 拉满 | 11/25 AC-01/02/06 未绿 | 阿策砍 P0 非核心（页面/工具桩），保迁移+幂等；报小梦 |
| 8790 与现有端口冲突 | 启动 bind 失败 | 只用 8790；8791 留 RPA；8792 已占用不用 |
| 前后端契约漂移 | tools/list 与 JSON 不一致 | 以 `mcp-tools-v1.5.0.json` 为唯一事实源；阿验逐项 diff |
| 测试污染生产 | `ccp.db` 变小或 schema 变 | 迁移只认 `data/channel.db`；AC-19 每次比对（size 只判不缩小，mtime 仅记录） |
| 假证据 | 证据目录只有结论无命令 | 证据必须含命令、stdout、退出码、时间；没有就写“未执行” |

## 10. 证据规则

- 目录：`docs/evidence/v1.5.0/AC-NN/`；每次运行一个子目录 `run-YYYYMMDD-HHMMSS/`。
- 必含：`command.txt`、`stdout.txt`、`exit_code.txt`；页面加 `*.png`；JSON 接口加 `*.json`。
- 失败也要留证据；修好后从 AC-01 重跑，不覆盖失败记录。
- 没有运行的项，在 `docs/evidence/v1.5.0/STATUS.md` 写“未执行”，不许写“通过”。
