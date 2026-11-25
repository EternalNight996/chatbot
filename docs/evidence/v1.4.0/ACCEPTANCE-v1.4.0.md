# v1.4.0「多 QQ 新建机器人」验收结论

- 复核人：阿策（chatbot 开发小组主管 / PM）
- 时间：2026-11-23 16:30（Asia/Shanghai）
- 范围：只复核 `D:\Chatbot\staging`；生产 `D:\Chatbot\app`、8787、`D:\Chatbot\data` 未动
- 结论：**功能验收通过，可交 CEO 验收；生产发版未放行。**

## 1. 结论

| 验收项 | 结论 | 关键证据 |
|---|---|---|
| 个人 QQ 多开（A/B） | **通过**：20001→3010、20002→3011，两个 bot 并存 | `final-e2e\03-personal-A-bindings.png`、`04-matrix-2-personal.png` |
| 同 self_id 重复创建 | **通过**：409 `qq_already_bound`，UI 提示带已绑定 bot 名 | `final-e2e\05-duplicate-qq-409.png`、`net-evidence.json` |
| 官方 QQ 多 AppID | **通过（控制面/UI）**：10000001、10000002 两条独立记录、两个独立 adapter，均 `configured:true` | `final-e2e\08-official-B-bindings.png`、`09-matrix-4-bots.png`、`GET /api/official/status` |
| 同 AppID 重复创建 | **通过**：409 `app_id_already_bound` | `final-e2e\10-duplicate-appid-409.png` |
| 每 bot 独立端点/令牌 | **通过**：A 只到 3010（Bearer tok-3010），B 只到 3011（Bearer tok-3011），互不串台 | `final-e2e\driver-3010.jsonl`、`driver-3011.jsonl` |
| `/api/event` webhook | **通过**：无 token 401，带 token 200；与 `/api/onebot/event` 同 handler | `net-evidence.json`；现场 `POST /api/event` 401 |
| 端口显示 | **通过**：顶栏/总览/绑定页/设置均显示 8791 | `final-e2e\11-settings-about-8791.png` |
| 真实 QQ 连通/发群 | **未验证**：本轮只打本地假 OneBot/假官方 token，未接真 QQ、未发群 | `sidecar-8791.log` 外联命中 0；`official-token-3012.jsonl` |

## 2. 构建产物（本轮交付）

| 产物 | 大小 | 时间 | SHA256 |
|---|---:|---|---|
| sidecar `desktop\dist\ccp\ccp.exe` | 11,193,641 B | 16:06:16 | `71A46CD9D92D3FCC34DED752553014EA8A65B5F60078DD550364692638C76D05` |
| 内嵌 web `...\_internal\ccp\web\index.html` | 229,860 B | 16:06:16 | `89BAC25928263068AD5B7C0B64FB1D477B10F12D2B2ACBCAAB73CA52E142366C` |
| NSIS `desktop\bundle\nsis\Chatbot_1.4.0_x64-setup.exe` | 23,671,039 B | 16:07:41 | `FD7813E5C819D8707697D7893A4E290C3741C12FF8CCB69DFC06534014046D28` |

- 资源链一致：`desktop\src-tauri\resources\ccp\ccp.exe` 与 dist exe 同哈希；资源内 web 与源 bundle 同为 `89BAC…`；安装包 VersionInfo 为 1.4.0。
- **旧包不要用**：`C:\Users\Administrator\Downloads\Chatbot-1.4.0-setup.exe` 是 14:39 的旧包（23,638,891 B，SHA `1FC4D3…5BFC`），早于后端/UI 收尾，不能用于本轮验收。
- 安装包未签名，且未在本机静默安装验证（避免覆盖生产已装客户端）；已用资源哈希 + VersionInfo + 打包时间链证明内嵌关系。

## 3. 测试

| 树 | 结果 | 说明 | 证据 |
|---|---|---|---|
| staging | **254 passed, 0 failed, 0 xfail** | 阿策 16:18 独立复跑 67.35s；QA 16:09 复跑 102.36s | `final\qa-staging-pytest-final.txt` |
| app | **226 passed, 1 xfailed, 0 failed，exit 0** | xfail 是 app 冻结树未同步 `roles_v140.sql` 的既有守卫，非本轮失败 | `final\qa-app-pytest-final.txt` |
| 三套 | **23 passed** | `test_multibot` + `test_onebot` + `test_console_api` | `final\qa-staging-three-final.txt` |
| 迁移副本 | **PASS，二次 migrate 幂等** | 两班 12:00/00:00；persona 736 字、SHA16 `e22fbfc3f63653cd` 未变 | `final\qa-v140-migration-final.txt` |

- v1.5.0 并发文件 `tests\test_channel_accept.py`（未跟踪，16:10 仍在改）已排除；其 AC-19 硬比对正在写入的生产库，AC-06 依赖 8790，不属于 v1.4.0 范围。排除记录：`final\qa-v150-exclusion-final.txt`。
- 新数据目录启动 E2E 时，人设页已显示「小梦 12:00–24:00」，证明 sidecar 内已带 `roles_v140.sql` 并在启动时迁移；**staging 原 `data\ccp.db` 尚未实际迁移**，部署时会由启动迁移执行。

## 4. 官方多 AppID 技术结论

**真实现，不是前端假装。** `src\ccp\adapters\official_registry.py` 为每个 official bot 建独立 `OfficialAdapter`（独立 app_id/secret/token/WS/httpx 客户端），commands 按 bot 分发；`PUT /api/official/config` 带 `bot_id`，多官方时不带 `bot_id` 返回 400 `bot_id_required`；重复 app_id 返回 409。UI 已删除“只支持一个官方”拦截，允许不同 AppID 并存。

**未验证**：真实 AppID/Secret 的 `bots.qq.com` token、官方 WS `op10→op2→op0` 握手、真实群/私聊发送。E2E 的官方 token 只打本地 3012，返回 10004（app not found），`connected:false` 符合预期。

## 5. 发版闸门（未过）

| 闸门 | 状态 | 说明 |
|---|---|---|
| pytest 全绿 | **通过（带 1 条既有 xfail）** | staging 254 passed；app 226 passed + 1 xfailed，exit 0 |
| 隔离 smoke 14/14 | **未过：12/14** | `docs\evidence\v1.4.0\final\lead-smoke-14.txt` |
| 阿验报告 | **通过** | `QA-REPORT-v1.4.0-final.md` |
| CEO 终验 | **未完成** | 等 CEO |

smoke 两个失败：

- **S04 版本元数据不一致**：运行版本 1.4.0，`pyproject.toml` 仍是 1.2.3，smoke 的 identity 检查失败。改 `pyproject.toml` 为 1.4.0 后重跑即可（不影响已打 sidecar/安装包，安装包 VersionInfo 已是 1.4.0）。
- **S10 是测试脚本解码问题**：seed 自检 `checks_passed=12 checks_failed=0`，bots=2、duty=1、dup=0；失败原因是 smoke 读取 seed 的 GBK 中文输出触发 `UnicodeEncodeError`，不是产品数据失败。修 smoke 的编码读取或设 UTF-8 后重跑。

## 6. 发版前必修 / 已知问题

| # | 级别 | 问题 | 证据 | 建议 owner |
|---|---|---|---|---|
| 1 | **发版阻断** | 构建身份是 `prod-stable-v1.1.4-14-g302ed35-dirty`，分支 `feat/v150-channel-p0`；v1.4.0 改动未 commit，且混入 v1.5.0 P0 提交，无法从 commit 复现 | `/api/ops/summary`；`09-matrix-4-bots.png` 显示 `1.4.0 302ed35-dirty` | 阿构/阿策 |
| 2 | **发版前必修（P1）** | `onebot_token` 明文回传：`GET /api/fleet/bots` 和创建响应 config 均含 tok 值 | 现场 `/api/fleet/bots`；`net-evidence.json` | 阿拓 |
| 3 | AC 未完全达标（P2） | 绑定页协议显示 `SnowLuma · OneBot v11`，缺 `2.4.2`；external provider 下 `/api/driver/status` 400，`driver.version` 为空 | `03-personal-A-bindings.png`；`live.js` | 阿构/阿拓 |
| 4 | P2 | `mask_app_id` 只留前 5 位，10000001/10000002 均显示 `10000***`，两条官方无法靠掩码区分 | `/api/official/status` | 阿拓 |
| 5 | P2 | 绑定页「网关连接」卡仍显示全局 `127.0.0.1:3000 / 未就绪`，与账号绑定的 3010 端点不一致，多开时易误导 | `03-personal-A-bindings.png` | 阿构 |
| 6 | P2 | 安装包未签名、未做本机静默安装验证 | `Get-AuthenticodeSignature` = NotSigned | 阿构 |
| 7 | P3 | 官方 `app_secret`/`onebot_token` 脱敏后编辑语义需确认；当前仅 `app_secret` 有 `has_secret` | `src\ccp\services\bots.py` | 阿拓 |
| 8 | P3 | E2E 删除 seed mock bot 后 5 次 `FOREIGN KEY constraint failed` 日志噪声，不影响功能 | `sidecar-8791.log` | 阿构 |

## 7. 建议下一步

1. **CEO 功能验收**：用 16:07 的新安装包（SHA `FD7813…`），不要用 Downloads 里 14:39 的旧包；验收范围限“新建/重复拦截/多开并存/绑定页展示”。
2. **若要发生产**：先做第 6 节第 1、2 项（干净 v1.4.0 commit/tag + token 脱敏），同步修 `pyproject` 1.4.0 与 smoke S10 编码；再重打 sidecar/安装包，阿验重跑双端全量 + smoke 14/14 + 阿构重跑 E2E，最后 CEO 终验。发版窗口仍按 02:00–04:00。
3. 生产 `D:\Chatbot\app`、8787、`D:\Chatbot\data` 本轮全程未动（8787 PID 38252）。
