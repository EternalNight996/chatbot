# v1.4.0 收尾：重打包 + 真实 UI E2E 报告

- 执行人：阿构（客户端与发版）
- 时间：2026-11-23 16:06–16:13（Asia/Shanghai）
- 范围：只动 `D:\Chatbot\staging`；未 commit/push；未连真 QQ；未发群；官方 token 只打本地假服务；生产 8787、`D:\Chatbot\app`、`D:\Chatbot\data` 未动。
- 结论：**sidecar 与 NSIS 安装包已在当前源码上重建；真实 UI 八步 E2E 全部通过**——两个不同 AppID 的官方 bot 并存、同 AppID 409、个人 QQ 重复 409、A/B 端点与 token 分流、端口显示 8791、`/api/event` 双路径 401/200 都有截图与请求响应证据。仅有 3 个非阻塞偏差见第 6 节。

## 1. 构建产物

| 产物 | 路径 | 大小 | 时间 | SHA256 |
|---|---|---|---|---|
| sidecar | `D:\Chatbot\staging\desktop\dist\ccp\ccp.exe` | 11,193,641 B | 2026-11-23 16:06:16 | `71A46CD9D92D3FCC34DED752553014EA8A65B5F60078DD550364692638C76D05` |
| 内嵌 web | `...\dist\ccp\_internal\ccp\web\index.html` | 229,860 B | 16:06:16 | `89BAC25928263068AD5B7C0B64FB1D477B10F12D2B2ACBCAAB73CA52E142366C` |
| Tauri 资源副本 | `D:\Chatbot\staging\desktop\src-tauri\resources\ccp\_internal\ccp\web\index.html` | 229,860 B | 16:06:16 | `89BAC2…142366C`（同上） |
| NSIS（构建输出） | `D:\Chatbot\staging\desktop\src-tauri\target\release\bundle\nsis\Chatbot_1.4.0_x64-setup.exe` | 23,671,039 B | 16:07:41 | `FD7813E5C819D8707697D7893A4E290C3741C12FF8CCB69DFC06534014046D28` |
| NSIS（交付副本） | `D:\Chatbot\staging\desktop\bundle\nsis\Chatbot_1.4.0_x64-setup.exe` | 23,671,039 B | 16:07:41 | 同上 |

构建命令（日志：`docs\evidence\v1.4.0\final-e2e\pyinstaller.log`、`tauri-build.log`）：

```
cd D:\Chatbot\staging
.\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --distpath desktop\dist --workpath desktop\build desktop\ccp.spec
robocopy desktop\dist\ccp desktop\src-tauri\resources\ccp /MIR
cd desktop
.\node_modules\.bin\tauri.cmd build --bundles nsis
```

内嵌验证：E2E 用的就是这个 16:06 的 `dist\ccp\ccp.exe`，页面已出现新文案「每个 AppID 一条独立连接…可添加多个官方机器人」「AppSecret 已保存」「webhook 统一指向 /api/event」，说明 exe 内嵌 web 即 `89BAC…`；`resources` 副本与 dist 内嵌文件哈希一致，安装包在 16:07:41 打包（晚于 16:06:16 的资源同步）。

## 2. 环境

| 项 | 值 |
|---|---|
| 控制面 | `127.0.0.1:8791`，PID 44744，数据目录 `D:\Chatbot\staging\tmp\final-e2e\data` |
| 环境变量 | `CCP_MOCK=1`、`CCP_PROVIDER=external`、`CCP_ONEBOT_URL=`（空）、`CCP_ONEBOT_TOKEN=e2e-token-140`、`CCP_OFFICIAL_TOKEN_URL=http://127.0.0.1:3012/app/getAppAccessToken`、`CCP_OFFICIAL_API_BASE=http://127.0.0.1:3012` |
| 假 OneBot | 3010（uin 20001）、3011（uin 20002），记录 Authorization 与请求体 |
| 假官方 token | 3012，返回 `{"code":10004,"message":"app not found"}`（无 access_token） |
| 浏览器 | MengBot 内置浏览器 |
| 初始状态 | 全新数据目录；seed 的 3 个 mock 演示 bot 启动后删除，矩阵从 0 开始 |

## 3. 真实 UI 步骤

| # | 步骤 | 结果 | 证据 |
|---|---|---|---|
| 1 | 新建个人 QQ：E2E个人A / 20001 / `http://127.0.0.1:3010` / 令牌 `tok-3010` | **通过**：POST `/api/bots` 200（bot_9094f9f40c87）；矩阵出现；绑定页 端点 3010、QQ 20001、控制面 `127.0.0.1:8791`、已绑定；协议显示 `SnowLuma · OneBot v11`（无 2.4.2，见 6.1） | `02-personal-A-form.png`、`03-personal-A-bindings.png` |
| 1b | 新建个人 QQ B：E2E个人B / 20002 / 3011 / `tok-3011` | **通过**：200（bot_76efec82e582），矩阵 2 个个人 QQ | `04-matrix-2-personal.png` |
| 2 | 同 self_id 20001 + 端点 3011 再建 | **通过**：POST 409 `{"detail":{"code":"qq_already_bound","bot_id":"bot_9094f9f40c87","bot_name":"E2E个人A"}}`；UI toast `创建失败：qq_already_bound（已绑定：E2E个人A）`，无 `[object Object]` | `05-duplicate-qq-409.png` |
| 3 | 新建官方 A：AppID 10000001 / 假 Secret | **通过**：POST 200（bot_6e350ea08a15）+ PUT `/api/official/config` 200（带 `bot_id`）；绑定页 协议 `QQ 官方机器人 API v2`、AppID 10000001、AppSecret 已保存、已绑定 | `06-official-A-form.png`、`07-official-A-bindings.png` |
| 4 | 新建官方 B：AppID 10000002 / 假 Secret | **通过**：POST 200（bot_d41ac217beed）+ PUT 200（带 `bot_id`）；PUT 响应 items 两条、都 `configured:true`；矩阵 4 个 bot 全在线 | `08-official-B-bindings.png`、`09-matrix-4-bots.png` |
| 5 | 再用 AppID 10000001 建 | **通过**：POST 409 `{"code":"app_id_already_bound","detail":{...,"bot_name":"E2E官方A"}}`；UI toast `创建失败：AppID 已被 E2E官方A 绑定` | `10-duplicate-appid-409.png` |
| 6 | A/B 各发一条测试消息 | **通过**：见第 4 节；A 只到 3010、B 只到 3011，token 各自正确 | `driver-3010.jsonl`、`driver-3011.jsonl` |
| 7 | 端口显示 | **通过**：顶栏 `127.0.0.1:8791`、总览副标题 8791、绑定页「控制面 127.0.0.1:8791」、设置-关于「控制面：127.0.0.1:8791」 | `01-overview-empty-8791.png`、`03-personal-A-bindings.png`、`11-settings-about-8791.png` |
| 8 | `/api/event` 与 `/api/onebot/event` 鉴权 | **通过**：无 token 均 401 `invalid_onebot_token`；带 `Bearer e2e-token-140` 均 200 `{"ok":true,"ignored":"meta_event"}` | 见 `net-evidence.json` |

`GET /api/official/status` 实测：

```json
{"configured": true, "items": [
  {"bot_id":"bot_6e350ea08a15","name":"E2E官方A","app_id":"10000***","connected":false,"sandbox":false,"configured":true},
  {"bot_id":"bot_d41ac217beed","name":"E2E官方B","app_id":"10000***","connected":false,"sandbox":false,"configured":true}
]}
```

## 4. 端点与 token 分流

| bot | 调用 | 驱动收到 | Authorization |
|---|---|---|---|
| A（3010） | `POST /api/chat/send`，`qq:private:10001` | `3010 /send_private_msg {"user_id":10001,"message":[{"type":"text","data":{"text":"FINAL-E2E-A"}}]}` → message_id 3 | `Bearer tok-3010` |
| B（3011） | `POST /api/chat/send`，`qq:private:10002` | `3011 /send_private_msg {"user_id":10002,..."FINAL-E2E-B"}` → message_id 1 | `Bearer tok-3011` |

3010 另收到 `set_qq_profile` / `get_login_info`（同一 token）；3011 只收到 B 的发送。原始 JSONL：`D:\Chatbot\staging\docs\evidence\v1.4.0\final-e2e\driver-3010.jsonl`、`driver-3011.jsonl`。

## 5. 零外联

- sidecar 日志中 `bots.qq.com` / `api.sgroup.qq.com` 命中 **0**。
- 官方 token 请求全部落到本地 3012，两条：AppID 10000001（16:11:01）、10000002（16:11:33），均返回 `code 10004`；`connected:false` 符合预期。
- 日志：`official-token-3012.jsonl`、`sidecar-8791.log`。

## 6. 偏差与已知问题（不影响本轮验收）

1. **绑定页协议显示 `SnowLuma · OneBot v11`，不是 brief 写的 `SnowLuma 2.4.2 · OneBot v11`**。原因：`CCP_PROVIDER=external` 时 `/api/driver/status` 返回 400（`driver_not_embedded`），`driver.version` 为空。要显示 2.4.2 需 embedded driver 或在后端提供版本字段；本轮未改。
2. **官方 status 掩码两条都是 `10000***`**：`mask_app_id` 只保留前 5 位，10000001/10000002 前 5 位相同，掩码无法区分；`configured` 与 bot 名仍可区分。
3. **`BotOut` 回传了个人 QQ 的 `onebot_token` 明文**（新建响应 config 里可见 `tok-3010`/`tok-3011`）。建议后端把 `onebot_token` 加入脱敏键，前端不需要回显。本轮只记录，不改后端。
4. `connected:false` 是假 token 的预期结果，未验证真实 QQ 官方连接。
5. 安装包**未在本机静默安装验证**（避免覆盖生产已安装客户端）：内嵌证明采用“运行中的 dist exe 已服务新 bundle + 资源目录哈希 + 打包时间”链路；未做安装后文件级抽取（环境无 7z）。
6. E2E 噪声：删掉 seed 的 3 个 mock bot 后，mock tick 有 5 次 `FOREIGN KEY constraint failed`，仅日志噪声。

## 7. 现场与停止

| 进程 | PID | 端口 |
|---|---|---|
| ccp.exe（新构建） | 44744 | 8791 |
| fake OneBot A | 25772 | 3010 |
| fake OneBot B | 28580 | 3011 |
| fake 官方 token | 10220 | 3012 |
| 生产 chatbot-ccp（未动） | 38252 | 8787 |

```
# 停止 E2E（只杀 8791/3010/3011/3012，不碰 8787）
Get-NetTCPConnection -State Listen -LocalPort 8791,3010,3011,3012 | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```

证据目录：`D:\Chatbot\staging\docs\evidence\v1.4.0\final-e2e\`（截图 11 张、`net-evidence.json`、三份请求 JSONL、构建与运行日志）。
