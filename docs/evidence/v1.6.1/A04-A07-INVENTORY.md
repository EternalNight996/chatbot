# A-04 ~ A-07 现状盘点（v1.6.0 代码，只盘点不改功能）

日期：2026-11-27
代码基线：`D:\Chatbot\worktrees\port-v160-ui`，`release/v1.6.0` = `ca6585b`（本次在 `fix/remove-terminal` 分支盘点，后端未改）
生产：`D:\Chatbot\app` 未动，8787 未重启。

## 总表

| ID | 判定 | 一句话 | 缺口粗估 |
|---|---|---|---|
| A-04 memory-eternal 0.55.5 独立部署 | **半** | 只有健康代理能读到上游 db；8540/独立库/备份监控都没有 | 2–3 人天 |
| A-05 记忆隔离 | **半** | 代理层有 knowledge 共享 / daily 按 host 过滤；没有 memory_entries 表与隔离测试 | 2–3 人天 |
| A-06 记忆界面嵌入 | **无** | 没有 /admin/memory-ui、没有 SSO/短期 token、没有查看/删除/打标审计 | 3–4 人天 |
| A-07 核心记忆推荐 | **半** | 推荐服务与文案配置在；core 写入/加权、按授权群限制、UI 都没有 | 2 人天 |

---

## A-04 memory-eternal 0.55.5

**判定：半。**

已有什么：
- `GET /api/memory-eternal/health` 代理上游 `/health`，返回 `version/db/cards/pending`，因此“健康检查读到实际 db 路径”这一项 **有**：`src/ccp/api/routes.py:2914-2947`（`db` 透传在 2937-2941）。
- 上游地址可配：`CCP_MEMORY_ETERNAL_URL`，默认 `http://127.0.0.1:8792/memory-eternal/api`：`src/ccp/api/routes.py:2906-2911`。

缺什么：
- 独立端口 **8540 没有**：`src/ccp/config.py` 没有 `memory_eternal_*` 字段；全仓 `8540` 只出现在文档，没有监听（`Get-NetTCPConnection -LocalPort 8540` 空）。
- 独立库 **`memory_eternal_0555.db` 没有**：全仓无该文件；配置默认仍是 8792，库名只出现在设计文档。
- **备份监控没有**：`src/ccp` 下搜 `memory.*backup|backup.*memory` 无结果。
- 0.55.5 实际部署没有：当前无 8540 监听、无 0.55.5 进程；文档 `docs/design/v1.6.0/MEMORY-055-DIFF.md` 只做了探针，未落部署。

缺口：0.55.5 本地 tag 部署 + 8540/独立库配置 + 备份监控 + 联调测试，约 **2–3 人天**。

证据路径：
- `src/ccp/api/routes.py:2906-2947`
- `src/ccp/config.py`（无 memory_eternal 字段）
- `docs/design/v1.6.0/MEMORY-055-DIFF.md`（0.55.5 探针与库名建议）

---

## A-05 记忆隔离

**判定：半。**

已有什么：
- 代理层已实现“knowledge 跨 host 可见、daily 只认本 host”的过滤：`src/ccp/api/routes.py:3028-3040`。
- host 列表接口：`GET /api/memory/hosts`，`src/ccp/api/routes.py:2949-2967`。
- 有 `memories` 表（`bot_id/scope_type/scope_key/kind/key`），但不是 `memory_entries`：`schema/schema.sql:216-230`。

缺什么：
- **`memory_entries` 表不存在**：全 schema 搜 `memory_entries` 0 命中；现有的是 `memories`、`person_facts`、`group_facts`（`schema/memory_v11.sql`）。
- **host_id/bot_id/scope/type 四字段不齐**：`memories` 只有 `bot_id/scope_type/scope_key`，没有 `host_id`、没有 `type`。
- **host 语义不对**：`GET /api/memory/hosts` 把 `host_id` 写成 `chatbot:<bot id>`（`routes.py:2954-2962`），即把 bot 当宿主；`docs/design/v1.6.0/UI-GAP.md:412` 明确要求 host_id = 部署实例 ID（生产 8787 与 staging 8788 必须不同）。
- **隔离测试没有**：`tests/test_r1_c3_ui.py` 只测 hosts 列表与上游 503 降级（36-67 行），没有“daily 互不可见 / knowledge 互可见”的数据级用例。
- `tests/test_memory_rules.py` 的 classify 只是 oracle，文件头 4-10 行明确“不是生产实现”。

缺口：补 `memory_entries` 表与四字段迁移、host_id 改部署实例、隔离数据测试，约 **2–3 人天**。

证据路径：
- `schema/schema.sql:216-230`
- `schema/memory_v11.sql`（无 memory_entries）
- `src/ccp/api/routes.py:2949-2967,3028-3040`
- `tests/test_r1_c3_ui.py:36-67`
- `docs/design/v1.6.0/UI-GAP.md:412`

---

## A-06 记忆界面嵌入

**判定：无。**

已有什么：
- 有一个通用“记忆库”页面（persona_memory 体系）：`src/ccp/web/index.html:3011`（`memoryHTML`）、`2719`（全局记忆页）、`2454`（导航）。
- 删除事实接口：`DELETE /api/memory/facts/{fact_id}`，`src/ccp/api/routes.py:2889-2901`。

缺什么：
- **`/admin/memory-ui` 不存在**；也没有 `/memory-eternal` 页面路由：`src/ccp/api/app.py` 只有 `/`、`/pop`、`/host`、`/v160-admin`，没有记忆嵌入页。
- **SSO + 短期 token 没有**：`src/ccp` 搜 `sso|short.?token|memory.?token` 0 命中。
- **查看/删除/打标审计没有**：查看与打标无审计；删除只写 `deleted_facts` 表（`src/ccp/services/persona_memory.py:1170-1195`），不写 `audit_log`。
- `v160-admin` 页面没有记忆分区（`src/ccp/web/v160-admin.html` 搜 `memory` 无业务块）。

缺口：嵌入页 + SSO/短期 token + 查看/删除/打标审计 + 权限，约 **3–4 人天**。

证据路径：
- `src/ccp/api/app.py`（无 memory 页面路由）
- `src/ccp/web/index.html:3011`
- `src/ccp/services/persona_memory.py:1170-1195`
- `tests/test_r1_c3_ui.py`（只覆盖降级）

---

## A-07 核心记忆推荐

**判定：半。**

已有什么：
- 推荐服务完整：开关、每 N 条、同会话同产品 ≤1、同群每日上限、仅 knowledge、群内不带 URL、文案带作者：`src/ccp/services/recommend.py:19-30,126-190`。
- 文案可配置：`src/ccp/resources/recommend.json`，改配置不改代码（`recommend.py:40-50`）。
- 发送审计：`recommend.py:192-210` 写 `audit_log`。
- 单测覆盖：`tests/test_recommend.py` 7 条（10 条知识恰好 2 次、闲聊 0 次、every_n、群日上限、suppress、禁用文案、真实配置）。

缺什么 / 半在哪：
- **core 打标写入没有**：只有读过滤 `core` 参数（`src/ccp/api/routes.py:2976,3005`），没有 `set_core` 写接口/按钮；`tests/test_memory_rules.py` 只是规则 oracle（文件头 4-10 行）。
- **检索加权没有**：没有 core×1.5+2 之类的加权实现。
- **推荐开关不生效**：`config_layers.py:99` 明确写 `recommend_enabled 仅存，A-07 前不生效`；`v160-admin` 虽然有开关（`v160-admin.js:248`），后端服务不读它。
- **仅授权群限制没有**：调用点没有传 `group_enabled`，也没有查授权群：`src/ccp/services/autoreply.py:1471-1482`；`recommend.py` 的 `group_enabled` 默认 True。
- **UI 没有**：生产 `index.html` 没有 core/推荐卡片；R1 UI 契约测试整体 skip（`tests/test_r1_ui_contract.py:12-14`）。

缺口：core 写入 + 加权（约 1 人天）、授权群 gating（0.5 人天）、UI 接通（0.5 人天），合计约 **2 人天**。

证据路径：
- `src/ccp/services/recommend.py:19-30,126-210`
- `src/ccp/config_layers.py:99`
- `src/ccp/services/autoreply.py:1471-1482`
- `src/ccp/api/routes.py:2976,3005`
- `tests/test_recommend.py`
- `tests/test_r1_ui_contract.py:12-14`
