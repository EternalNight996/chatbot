# v1.5.0 写入 API 启动自检（非 AC）

- 日期：2026-11-23 18:26–18:28（UTC+8）
- 范围：`D:\Chatbot\staging`，`127.0.0.1:8790`，临时 DB `tmp\lead-selftest-final\selftest.db`，fake 适配器
- 结论：6 条写路由（create / approve / execute / cancel / retry / rollback）已落地；本次复跑确认 **execute 只认 `dispatch:write`**（approver 403、publisher 200），最小链路与错误码符合约定。
- **本自检不是 AC 验收**，不写任何 AC PASS，`docs/evidence/v1.5.0/STATUS.md` 未改动。

## 环境与隔离

| 项 | 值 |
|---|---|
| 启动命令 | `.venv\Scripts\python.exe -m ccp.channel.mcp_server --port 8790 --db tmp\lead-selftest-final\selftest.db --env config\channel.env` |
| DB | `D:\Chatbot\staging\tmp\lead-selftest-final\selftest.db`（临时，未入库） |
| token | 从本地 gitignored `config\channel.env` 读取；本次未改该文件，未打印明文 |
| 生产 | 未启动/未访问 8787、8788；未碰 `D:\Chatbot\app` 与生产 `ccp.db` |
| 结束状态 | 8790 已关，端口无监听 |

## 启动健康检查

`GET /healthz` → 200：`db_ok=true`、`tools=28`、三把 token `configured=3`、`version=1.5.0-p0`。原始响应见 `healthz.json`。

## 最小链路（curl，Bearer 从 `-K` 配置文件读取，未进命令行）

| # | 请求 | HTTP | 关键读回 |
|---:|---|---:|---|
| 1 | `POST /api/channel/tasks`（publisher，`Idempotency-Key` 头，body 不带该字段） | 201 | `state=waiting_approval`、`risk=high`、`content_sha256` 64 位；证明头注入生效 |
| 2 | `GET /api/channel/tasks/{id}` | 200 | `state=waiting_approval` |
| 3 | `POST .../{id}/approve`（approver） | 200 | `state=queued`，返回一次性 `approval_token` |
| 4 | `POST .../{id}/execute`（**approver** + token） | **403** | `forbidden`，`hint=required: dispatch:write`（token 未被消耗） |
| 5 | `POST .../{id}/execute`（collector + token） | 403 | `forbidden` |
| 6 | `POST .../{id}/execute`（publisher + 同一 token） | 200 | `state=succeeded`、`work_id=fake_work_2` |
| 7 | `GET /api/channel/tasks/{id}` | 200 | `state=succeeded`（读回一致） |
| 8 | `POST /api/channel/tasks/tsk_doesnotexist/approve` | 404 | `not_found` |

任务号：`tsk_hp6zgofn436c`（主链路）。

## 静态页

| 请求 | HTTP | 读回 |
|---|---:|---|
| `GET /dispatch` | 200 | 含 `id="approverToken" type="password"` |
| `GET /dispatch.js` | 200 | 含 `POST .../approve` 调用与 Bearer 头 |

未做浏览器点击联调（AC-15 下次随验收跑）。

## 审计与密钥落库

`channel_audit` 汇总：`http.write` 6 条（ok 3 / forbidden 2 / not_found 1）、`http.execute` 3 条（forbidden 2 / ok 1）；`task.approve` 1、`task.create` 1、`task.approval_token.used` 1。

- 审批记录 1 条，只存 `token_hash`，`used_at` 非空（已消耗 1 次）。
- DB 原始字节、全部审计 `detail_json`、本次实例日志扫描：publisher / approver / collector / 一次性审批 token 明文均 **0 命中**；`chp_` 前缀 **0 命中**。
- 审计 detail 只含 route/status 与 task_id，不含 body/token。
- 详细结果见 `audit-summary.txt`。

## 静态与回归

| 检查 | 结果 |
|---|---|
| `node --check src\ccp\channel\web\dispatch.js` | 退出码 0 |
| `pytest tests\test_channel_accept.py -q`（8790 已停） | **2 passed, 18 skipped** |
| `git diff --check` | 退出码 0 |

## 已知偏差 / 未验证

1. 重复 execute 已成功任务返回 200 `deduplicated=true`，不是 409；这是 `service._execute_with_token` 既有行为，本轮未改 `service.py`。
2. 未跑 `channel_accept.py` 的任何 AC 项；未接真实平台、未发布、未产生费用。
3. 未做浏览器联调（批准按钮真实点击 → 刷新），AC-15 下次随验收一起跑。
4. `config\channel.env` 三把 token 已配置并经本次 8790 实测；此前“token 为空”的结论已过期，待办文档已同步更正。
