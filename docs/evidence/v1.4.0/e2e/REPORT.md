# v1.4.0 多 QQ 客户端 · 真实 UI E2E 与文案落地报告

- 执行人：阿构（客户端与发版）
- 时间：2026-11-23 14:50–15:00（Asia/Shanghai）
- 范围：只动 `D:\Chatbot\staging`；未提交 commit；未重启 8787/8788；未接真 QQ；未发任何群消息；未重打 ccp.exe / setup.exe。
- 结论：**四步 E2E 全部跑通并留下截图 + 请求/响应证据**；发现 1 个 UI 缺陷（已修）和 3 个需要后端/产品定夺的契约问题（含 `/api/event` 不存在、官方多 AppID 仅 UI 限制、空 `CCP_ONEBOT_URL` 时个人 QQ 无法发送）。

## 1. 环境

| 项 | 值 |
|---|---|
| sidecar | `D:\Chatbot\staging\desktop\dist\ccp\ccp.exe`（14:37:58 版） |
| sidecar SHA256 | `3FE411E7862390E05920E2677E9721D725F14DE2DB812E686F1F68CA2090BC50` |
| 端口 | 8791（**不是** 8787/8788；生产 8787 全程 PID 38252 未动） |
| 变量 | `CCP_DATA_DIR=<临时目录>`、`CCP_MOCK=1`、`CCP_PROVIDER=external`、`CCP_ONEBOT_URL=` |
| 假驱动 | `http://127.0.0.1:3010`（uin 2147314156）、`http://127.0.0.1:3011`（uin 3147314157），只记请求体 |
| 浏览器 | MengBot 内置浏览器 |
| 证据目录 | `D:\Chatbot\staging\docs\evidence\v1.4.0\e2e\` |

> 两点执行说明：
> 1. `desktop\build\ccp\ccp.exe` 没有同级 `_internal`，单跑会缺 DLL；实际运行用同一构建产物的 `desktop\dist\ccp\ccp.exe`（字节数/时间一致，均 11,180,872 字节 / 14:37:58）。
> 2. `CCP_MOCK=1` 会 seed 3 个演示 bot，且 `bots.mode` 默认写成 `official`，会让“官方只允许一个”在全新库直接误判。E2E 前用 `DELETE /api/bots/{id}` 清掉这 3 行演示数据（见缺陷 D3）。

## 2. 四步 E2E（run1：14:37 包内 web，未改文案）

| # | 步骤 | 结果 | 证据 |
|---|---|---|---|
| 1 | 新建个人 QQ（E2E个人A / 2147314156 / `http://127.0.0.1:3010`） | **通过**：POST `/api/bots` 200，bot_36338712f45a；矩阵出现；绑定页 协议 `SnowLuma · OneBot v11`、端点 `http://127.0.0.1:3010`、QQ 号 `2147314156` | `02-modal-personal-filled.png`、`03-personal-A-bindings.png`、`04-matrix-A.png` |
| 1b | 新建第二个个人 QQ（E2E个人B / 3147314157 / 3011） | **通过**：POST 200，bot_fe1c88be371c，矩阵 2 个个人 QQ | `08-matrix-3bots.png` |
| 2 | 同 self_id（2147314156）再建一次（换 3011 端点） | **后端通过 / UI 失败**：POST 409 `{"detail":{"code":"qq_already_bound","bot_id":"bot_36338712f45a","bot_name":"E2E个人A"}}`；UI toast 显示 `创建失败：[object Object]` | `05-duplicate-qq-409-object-object.png` |
| 3 | 新建官方 QQ（E2E官方A / AppID 102934857） | **通过**：POST 200，bot_6c47fe66f2ec；PUT `/api/official/config` 200；绑定页 协议 `QQ 官方机器人 API v2`、AppID `102934857` | `06-modal-official-filled.png`、`07-official-A-bindings.png` |
| 4 | 再开弹层选官方（AppID 209384756） | **通过**：UI 立即提示 `当前只支持一个官方 AppID，请先删除现有官方机器人`，未发任何请求 | `09-second-official-rejected.png` |

### run2：端点分流（同一 exe，`CCP_ONEBOT_URL=http://127.0.0.1:3010`）

`CCP_ONEBOT_URL` 为空时 `ctx.onebot=None`，`POST /api/chat/send` 直接 400 `onebot_not_configured`，3010/3011 一个请求都收不到（见缺陷 D6）。设一个全局 adapter 后再发，按 bot 自己的 `config.onebot_url` 分流：

| bot | 调用 | 3010 收到 | 3011 收到 |
|---|---|---|---|
| A（3010） | `POST /api/chat/send` | `/send_private_msg` `{"user_id":10001,"message":[{"type":"text","data":{"text":"E2E-route-A"}}]}` → message_id 5 | — |
| B（3011） | `POST /api/chat/send` | — | `/send_private_msg` `{"user_id":10002,...E2E-route-B}` → message_id 1 |

3010 另外收到全局 adapter 的 `get_login_info` / `get_group_list` / `set_qq_profile`；3011 只有 B 的发送。原始 JSONL：`driver-3010.jsonl`、`driver-3011.jsonl`。

## 3. 文案与 bundle（B）

只改两个文件，未改后端、未重打包：

- `D:\Chatbot\staging\docs\design\v1.4.0-ui\live\overrides.js`
  - 个人 QQ 区：`多开个人 QQ：每个 QQ 需独立驱动端口（如 3000/3010）；webhook 统一指向 /api/event（当前构建实际为 /api/onebot/event）；同一 QQ 号只能绑定一个 bot。`
  - 官方区：`每个 AppID 一条独立连接。当前版本仍只维护一个官方连接，多 AppID 待后端契约接入；已有官方机器人时需先删除旧记录。`
- `D:\Chatbot\staging\docs\design\v1.4.0-ui\live\boot.js`
  - 新增 `apiErrText()`：结构化 `detail` 取 `code` + `bot_name`，不再 `[object Object]`（缺陷 D1 修复）。

构建与校验：

```
cd D:\Chatbot\staging\docs\design\v1.4.0-ui\live
node build.mjs
# built D:\Chatbot\staging\src\ccp\web\index.html 214668 chars (228326 bytes, 14:57:30)
grep -n "api/event|每个 AppID 一条独立连接|apiErrText" D:\Chatbot\staging\src\ccp\web\index.html
# 1625 / 1631 / 2101 / 2119 命中
```

同一个 14:37 `ccp.exe` 加 `CCP_WEB_DIR=D:\Chatbot\staging\src\ccp\web` 起 8791，**重跑四步全部通过**（run3）：

| # | 结果 | 证据 |
|---|---|---|
| 1 | POST 200 bot_25ee6cb3abf3；绑定页协议/端点/QQ 号正确 | `11-personal-modal-newcopy.png`、`12-personal-A-bindings.png`、`13-matrix-1bot.png` |
| 2 | POST 409；toast `创建失败：qq_already_bound（已绑定：验证个人A）` | `14-duplicate-qq-409-code.png` |
| 3 | POST 200 bot_498384e16de5 + PUT 200；AppID 显示 102934857 | `15-official-modal-newcopy.png`、`16-official-A-bindings.png` |
| 4 | 客户端拦截，toast `当前只支持一个官方 AppID，请先删除现有官方机器人` | `18-second-official-rejected.png` |

请求/响应明细：`net-evidence.json`；访问日志：`sidecar-run1.log`、`sidecar-run2-routing.log`、`sidecar-run3-copyfix.log`。

## 4. 发现的缺陷

| # | 级别 | 问题 | 状态 |
|---|---|---|---|
| D1 | P1 | 409 结构化 detail 被 `new Error(object)` 吞成 `[object Object]`，用户看不到 `qq_already_bound` | **已修**（boot.js `apiErrText`，run3 复验通过） |
| D2 | P1 | `/api/event` 在 14:37 构建里 **404**，真实入站路由只有 `/api/onebot/event`（routes.py:747）。按 brief 文案写了 `/api/event` 并在括号标注当前实际路径；若后端不加别名，用户照 UI 配 webhook 会收不到事件 | 待阿拓定契约（加 `/api/event` 别名，或改回 `/api/onebot/event`） |
| D3 | P1 | 官方唯一性只在客户端判断（`BOTS.filter(mode==='official')`），后端 `POST /api/bots` 不校验 AppID；且 `bots.create` 的 `mode` 默认 `official`，mock seed 的 3 个演示 bot 会让全新库直接命中“只支持一个官方” | 待后端：app_id 唯一约束 + seed/默认 mode 修正 |
| D4 | P2 | 多客户端场景下端口写死：实例跑 8791，页面仍显示“控制面 8787 / 网关 127.0.0.1:3000”（index.html 1127/1269/1438/1521/1526/1527/1536 等） | 待产品确认是否改为读 `system.info` |
| D5 | P2 | 官方 bot 创建后 `adapter` 落库成 `mock`，`bound` 只对 onebot 计算 → 绑定页永远“未绑定”，矩阵“在线 2/2”把未绑定的官方也算在线 | 待后端 |
| D6 | P1 | `CCP_ONEBOT_URL` 为空时 `ctx.onebot=None`，即使每个 bot 都配了 `onebot_url`，`/api/chat/send` 也 400 `onebot_not_configured`，两个假驱动零请求；多开个人 QQ 的“各自端点”只在配置层成立 | 待后端：provider=external 时按 bot 建 adapter |

## 5. 未验证 / 未做

- 官方多 AppID 的真实双连接（等阿拓后端契约，按 brief 第二段再做）。
- 真实 QQ 驱动登录、真实群消息、真 AppID 换到有效 token（`connected:false` 是预期）。
- **需要知会**：创建官方 bot 时 `OfficialAdapter` 会真的去 `https://bots.qq.com/app/getAppAccessToken` 换 token（用的是假 AppID 102934857，返回 `code 10004 / 应用不存在`，未建立任何 QQ 连接、未发消息，14:59:23 日志在 `sidecar-run3-copyfix.log`）。下一轮若要“零外联”，给 sidecar 加 `CCP_OFFICIAL_TOKEN_URL` / `CCP_OFFICIAL_API_BASE` 指向本地假服务。
- E2E 噪声：删掉 seed 的 3 个演示 bot 后，`CCP_MOCK=1` 的 mock tick 仍给这些 bot 造消息，`writer` 持续报 `sqlite3.IntegrityError: FOREIGN KEY constraint failed`（只污染日志，不影响四步结论）。
- 未重打 `ccp.exe` / `setup.exe`；未改安装包资源；包内 `web` 仍是 14:37 版本，正式包要等后端定稿后重打包。
- 现存 `D:\Chatbot\staging\desktop\src-tauri\target\release\bundle\nsis\Chatbot_1.4.0_x64-setup.exe`（14:39:21，非本次构建）内嵌的仍是改前 web，**不能**拿它验收这次文案；需要重打包后在下一段一起验。
- 文案里 `/api/event` 后面加了“（当前构建实际为 /api/onebot/event）”半句，是为避免用户照 UI 配一个 404 地址（D2）；若后端补上 `/api/event` 别名，删掉括号即可。
- `/api/event` 入站全链路（当前 404，见 D2）。

## 6. 现场与复现

当前仍在跑（可复核；不碰生产 8787）：

| 进程 | PID | 端口 | 日志 |
|---|---|---|---|
| ccp.exe（run3，新 bundle） | 41992 | 8791 | `D:\Chatbot\staging\tmp\e2e-8791c\sidecar.out.log` |
| fake_onebot 3010 | 40160 | 3010 | `driver-3010.jsonl` |
| fake_onebot 3011 | 37200 | 3011 | `driver-3011.jsonl` |

```
# 复现
$env:CCP_DATA_DIR='D:\Chatbot\staging\tmp\e2e-8791c\data'
$env:CCP_WEB_DIR='D:\Chatbot\staging\src\ccp\web'
$env:CCP_MOCK='1'; $env:CCP_PROVIDER='external'; $env:CCP_ONEBOT_URL=''
D:\Chatbot\staging\desktop\dist\ccp\ccp.exe --host 127.0.0.1 --port 8791

# 停掉 E2E（只杀 8791 / 3010 / 3011，不碰 8787）
Get-NetTCPConnection -State Listen -LocalPort 8791,3010,3011 | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```
