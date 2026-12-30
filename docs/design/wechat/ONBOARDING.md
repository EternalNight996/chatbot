# 个人微信接入（legacy 专属通道）

> 按 `chatbot-channel-onboarding` 技能：个人微信**不迁入** `src/ccp/channels/` 注册表，
> 继续走 `mode:'wechat'` + `/api/wechat/*` + `integrations/wechatauto_bridge` 的 legacy 路径。

## 0. 三问

### 收消息走什么？

```text
本机微信数据库只读
wechatauto Bridge 轮询 /sessions /messages
Chatbot /api/wechat/sessions /api/wechat/messages
```

当前没有 webhook、没有云端推送、没有协议端主动回调。

### 凭证从哪抄？

```text
协议：wechatauto 1.3.0.3
微信：4.2.0.53
凭证：Bridge 本地 token（默认 local-only）
地址：127.0.0.1:19501 / 19511 / ...
```

不接公众号 AppID、不接企业微信 Secret、不接 iPad 协议。

### 怎么证明通了？

```powershell
# 1. Bridge 健康
Invoke-RestMethod http://127.0.0.1:19501/health -Headers @{ 'X-Bridge-Token'='local-only' }

# 2. 会话/消息
Invoke-RestMethod http://127.0.0.1:19501/sessions -Headers @{ 'X-Bridge-Token'='local-only' }
Invoke-RestMethod 'http://127.0.0.1:19501/messages?chat=filehelper&limit=5' -Headers @{ 'X-Bridge-Token'='local-only' }

# 3. 控制面代理
Invoke-RestMethod http://127.0.0.1:18787/api/wechat/instances
Invoke-RestMethod http://127.0.0.1:18787/api/wechat/protocols
```

失败长什么样：

```text
数据库无可用密钥: contact\contact.db
→ 微信未登录 / 当前构建密钥提取失败
```

## 1. 四态判定

| 态 | 本项目选择 |
|---|---|
| 真适配器 | 否；不是官方 API |
| 半适配器 | 否；没有企业资质审核 |
| 复用现有通道 | **是**：`mode:'wechat'`，legacy |
| 明确不做 | `channels/capabilities.py` 里历史口径仍是 not_supported |

口径冲突处理：

```text
本轮不迁 channels/
不修改 capabilities.py 的历史 not_supported
不把 wechat_personal 塞进 PLATFORM_ADAPTERS
```

因此 `channel_wiring_check -p wechat_personal` 的 C2/C3 FAIL 是**预期**，不是漏做；
C1/C9 PASS，C10/C12 SKIP，C13 由本文件补齐。

## 2. 十步单（legacy 版）

| # | 动作 | 本项目 |
|---|---|---|
| 1 | 定四态 | 复用现有通道 |
| 2 | 适配器 | `src/ccp/adapters/wechat.py` 薄客户端；桥在 `integrations/wechatauto_bridge` |
| 3 | 注册表 | 不登记 `channels/registry.py`（legacy 明确例外） |
| 4 | 解除拦截 | 不改 `_require_supported`；只走 `/api/wechat/*` |
| 5 | API | `/api/wechat/bridge/*`、`/api/wechat/instances`、`/api/wechat/sessions`、`/api/wechat/messages` |
| 6 | 单测 | 桥/实例测试放 `tests/wechat/`（P0 只读） |
| 7 | UI | `CH_CARDS` 的 `wechat_personal`，`mode:'wechat'`；创建在渠道页，登录/启停在绑定页 |
| 8 | 错误文案 | 登录失败/密钥失败/协议未启动分开写 |
| 9 | 文档 | 本文件 + `PLAN.md` + `COMPARISON.md` |
| 10 | 证据 | `docs/evidence/<version>/wechat/` 放 health/sessions 输出 |

## 3. UI 真源

只改：

```text
src/ccp/web/index.html
```

不要改：

```text
desktop/ui/app/index.html
desktop/ui/static/index.html
desktop/src-tauri/resources/ccp/**/web/index.html
```

改完重新打包 sidecar/安装包，不是拷文件。

## 4. P0 边界

```text
只读：/health /account /sessions /messages
发送：POST /send → 501 read_only
自动回复：未启用
朋友圈：未接入
```

P0 验收只看：

1. Bridge 健康（微信已登录）。
2. 会话列表非空。
3. 最近消息可读。
4. 控制面 API 能代理。
5. 不产生任何发送。

## 4.1 创建与部署顺序（对齐个人 QQ）

```text
渠道接入：只选协议 + 创建机器人记录（deploy_pending）
绑定页：检测微信运行时 → 复制协议实例 + 分配端口 → 启动协议 → 登录微信
```

接口：

```text
GET  /api/wechat/runtime
POST /api/bots/{id}/wechat/deploy
POST /api/wechat/instances/{id}/start
POST /api/wechat/instances/{id}/stop
```

## 5. 多实例

```text
wechat-a → 19501
wechat-b → 19511
wechat-c → 19521
```

实例目录：

```text
%LOCALAPPDATA%\com.eternal.chatbot\control-plane\wechat-instances\<id>\server.py
```

共享 venv，不重复复制依赖。每个实例独立：

```text
WECHAT_BRIDGE_PORT
WECHAT_ACCOUNT
WECHAT_HWND
```

一账号一机器人；不允许同账号重复建 bot。

## 6. 验证命令

```powershell
.\.venv\Scripts\python.exe scripts\channel_wiring_check.py -p wechat_personal
.\.venv\Scripts\python.exe -m pytest tests\channels -q
```

预期：

```text
C2/C3 FAIL：legacy 路径不登记 channels/，已知且接受
C13 PASS：本文件存在
```
