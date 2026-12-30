---
name: chatbot-channel-onboarding
description: 给 chatbot（ccp 总控台）新增或改造 IM 渠道时的唯一流程：先判四态（真适配器 / 半适配器 / 复用现有通道 / 明确不做），再按 10 步接线（capability→适配器→注册表→凭证→API→渠道页 UI→测试→文档→证据），并跑 scripts/channel_wiring_check.py 自检。覆盖个人 QQ（OneBot）、个人微信、企业微信、微信公众号、Telegram、Discord、飞书。
whenToUse: 用户说「接入/新增/改造一个渠道」「下次做个人微信/企业微信/Telegram」「渠道页/渠道卡片/凭证表单/测试连接」「QQ 接入流程」，或要把某个平台的接入方式复用到另一个平台时。
metadata:
  owner: 梦神
  project: chatbot
  verified_against: v1.8.x（HEAD 含 src/ccp/channels + desktop/ui/app/index.html CH_* 渠道页）
---

# 渠道接入（chatbot / ccp）

一句话：**渠道 = 一个 `ChannelAdapter` + 5 处注册表登记 + 1 张卡片 1 张表单 + 12 条单测 + 1 份接入文档。**
照单做完就是「可复用」；少做任何一步，症状都会在 UI 上以「卡片点不开 / 填了没生效 / 测试连接永远失败」的形式回来。

先跑体检，再动手：

```powershell
.\.venv\Scripts\python.exe scripts\channel_wiring_check.py --all          # 全景：哪个平台还缺哪块
.\.venv\Scripts\python.exe scripts\channel_wiring_check.py -p telegram    # 单个平台逐项
```

`telegram` 全绿（10 PASS / 0 FAIL）就是「标准答案」的基线；`qq_onebot`、`qq_official`、`wechat_personal` 当前的 FAIL 就是下次要补的活（它们走 legacy 路径，不在 `channels/` 注册表里）。
每个平台固定 14 项检查：C1–C13 + C7b。

---

## 0. 先决策：这个平台按哪一态落地（不要跳）

| 态 | 判据 | 代码形态 | 例子 |
|---|---|---|---|
| **真适配器** | 有官方 API 或稳定的本机协议端，能真实收发 | `ChannelAdapter` 子类，`capability.live=True`，`status=ready` | telegram / discord / feishu / wecom / wechat_mp |
| **半适配器** | 有 API 但要企业资质/经营能力审核，本机拿不到 | `HalfAdapter` 子类，`live=False` + 回放夹具，`status=requires_approval` | douyin / kuaishou / xiaohongshu |
| **复用现有通道** | 已有独立代码路径在跑，不进 `channels/` 注册表 | UI 卡片专属 `mode`，只做状态展示 + 跳转/专属面板 | **个人 QQ**（`mode:'qq'`，legacy `adapters/onebot.py`）；**个人微信**（`mode:'wechat'`，`integrations/wechatauto_bridge` + `/api/wechat/*`，P0 只读） |
| **明确不做** | 无官方 API、且违反平台规则 | capability `status=not_supported, live=False`，UI `mode:'unsupported'`，只弹说明 | channels 矩阵里的 `wechat_personal` 条目（历史口径，见下方口径冲突） |

> **口径冲突（已知，别再重新发明）**：`channels/capabilities.py` 仍把 `wechat_personal` 标成 `not_supported`「明确不做」，
> 但产品侧已经用 `mode:'wechat'` + 本地协议桥（只读）接了一个「微信个人号」卡片。
> 动这块之前先确认是走 `channels/` 统一骨架，还是继续走 `mode:'wechat'` 的专属面板——两套不要同时改。
> 另：协议桥 P0 **只能读不能发**（`POST /send` → 501 `read_only`），卡片文案里的「UIA 发送」目前还没有实现，别当成已有能力。

写进 capability 的 `live` 只有一种含义：**代码能发真实请求**；不代表本机已配凭证、更不代表联调过。`notes` 必须写清资质与未验证点——这条被反复纠正过，别再写「已接入」这种夸大。

开工前先回答三问，答案写进 `docs/` 那份接入文档的开头：
1. 收消息走什么？（长轮询 / webhook 回调 / WS 网关 / 本机协议端推送）
2. 凭证从哪抄？（谁给的、几位、能不能只读探活）
3. 怎么证明通了？（哪条命令、哪些断言、失败长什么样）

---

## 1. 现在的两张皮（先认清，别改错目录）

| | `src/ccp/channels/`（新，IM 渠道） | `src/ccp/channel/`（旧，任务调度台） |
|---|---|---|
| 干什么 | Telegram/Discord/飞书/企微/公众号 收发消息 | 抖音/快手发布任务、审批、MCP 工具、`channel.db` |
| 入口 | `GET/PUT /api/channels/*`，渠道页 | `POST /channel/*`，8788 `/channel/dispatch` |
| 加平台改哪 | `channels/` + `api/channel_routes.py` + 渠道页 | 别碰，除非确定是「发布调度」需求 |

个人 QQ 更特殊：它**不在** `channels/` 注册表里，走 `src/ccp/adapters/onebot.py` + `POST /api/onebot/event` + `bots.transport='onebot'`。`channel_wiring_check.py` 对 `qq_onebot` 报的 FAIL 就是在说这件事——想让个人 QQ 也吃统一的「保存即热加载 / 测试连接」体验，才需要把它迁进 `channels/`。

---

## 2. 十步接入单（每步都有验证动作）

> 顺序不要换：capability 先定口径，UI 最后接。跳过 3/4 步 = 白写适配器。

| # | 动作 | 文件 | 验证 |
|---|---|---|---|
| 1 | 定四态 + 写 capability 条目（label/live/status/notes） | `src/ccp/channels/capabilities.py` `CAPABILITIES` | `channel_wiring_check -p <p>` C1 PASS |
| 2 | 写适配器：六件事 `start/stop/send_text/send_image/on_message/health` | `src/ccp/channels/<p>.py`（骨架见 `templates/adapter_official.py` / `adapter_bridge.py`） | `python -c "from ccp.channels.<p> import *"` 可导入 |
| 3 | 注册表 5 处登记 | `src/ccp/channels/registry.py`：`PLATFORM_ADAPTERS`、`SECRET_FIELDS`、`REQUIRED_CREDENTIALS`、`DEFAULT_NAMES`、必要时 `PUBLIC_FIELDS` | C3/C5/C6/C7 PASS |
| 4 | 解除 `_require_supported()` 的硬拦截 | `registry.py` 里 `wechat_personal→not_supported` / `qq_onebot|qq_official|mock→not_implemented` | C2 PASS |
| 5 | 加 API：配置/状态/测试已通用，只需补**入站回调** | `src/ccp/api/channel_routes.py`（webhook 型）；长轮询型不需要 | C8 PASS / SKIP |
| 6 | 写单测 ≥12 条（验签失败、幂等、429、5xx、重连、空内容、健康检查不含 token） | `tests/channels/test_<p>.py` | `pytest tests/channels -q` |
| 7 | 渠道页卡片 + 表单 + 回调地址 | **`src/ccp/web/index.html`**（真源）：`CH_CARDS` / `CH_FIELDS` / `CH_HOOKS` | C9/C10 PASS；页面点得开 |
| 8 | 错误码 → 中文文案映射（凭证错/网络不通/待审核/不支持分开写） | 同上 `chErrorOf()` | 故意填错 token，看文案是否说人话 |
| 9 | 接入文档（照 `docs/09-QQ接入.md` 结构） | `docs/` 新建 `<平台>接入.md` | C13 PASS |
| 10 | 验收证据留档 | `docs/evidence/<version>/channels/` 放 curl 输出/pytest 输出/mock 回放 | 引用路径写进 PR/交付说明 |

> **UI 只有一个真源：`src/ccp/web/index.html`**（服务端 `web_dir` 默认就是它，`/` 每请求读这份文件）。
> `desktop/ui/app/`、`desktop/ui/static/`、`desktop/src-tauri/resources/ccp/**/web/` 全是历史快照或打包残留，**改了不生效**。
> 改完 UI 要重新打包 sidecar/安装包（`desktop/scripts/build-sidecar.ps1` → `build.ps1`），不是拷文件。

第 7 步的真实插入点（真源行号，均为 2026-12 现状，改前用 `grep -n` 复核）：

| 位置 | 行 | 干什么 |
|---|---|---|
| `.plat-ico.<brand>` / `.plat-badge.<brand>` CSS | 884-905 | 品牌色，复制一行改 brand |
| `BRAND_SVG` / `BRAND_ALIAS` / `AVATAR_BG` | 1358-1369 / 1542 | 图标与中文名映射，复制改 key |
| `PLATFORMS`（新建机器人栅格） | 1344-1357 | 复制一条改 key/label |
| `CH_CARDS` | 5513-5527 | 卡片定义，`mode` ∈ `live\|approval\|unsupported\|qq\|qq-official\|wechat` |
| `CH_FIELDS[<key>]` | 5528-5564 | 表单 schema：`{ k, label, req?, cond?, secret?, type?, options?, ph?, hint?, adv? }` |
| `CH_HOOKS[<key>]` | 5565-5570 | 回调地址块，webhook 型才要 |
| `chStateOf()` | 5581-5595 | 四态判定；状态源不是 `configured` 时必须新写分支（微信卡走 `wechatBridge.health.ok`） |
| `chCardHTML()` | 5609-5643 | 卡片 meta/foot 专属分支 |
| `chErrorOf()` | 5718-5774 | 错误码→中文，测试按钮的语义映射在这 |
| `chPanelHTML()` | 5896-5961 | 右侧面板；不写分支就自动走「通用表单 + 保存/测试」 |
| `channel-open` 分流 | 6054-6062 | 点卡片后开哪个弹窗（qq-create / official / channel-create / wechat-login / channel-info） |

保存走 `PUT /api/channels/<key>/config`，测试走 `POST /api/channels/<key>/test`，渲染/状态机 `chCardHTML/chFormHTML/chTestBoxHTML/chErrorOf` 全部现成，**不要重写**。

---

## 3. 硬规则（都是踩过坑写下的，别重新发明）

1. **字段白名单**：适配器 `config.get(x)` 读的每个键，必须出现在 `PUBLIC_FIELDS` 或 `SECRET_FIELDS[平台]`，否则 `configure()` 静默丢弃，UI 填了等于没填。`channel_wiring_check` C7/C7b 专治这个。
2. **凭证只走 `bots.config.credentials`**（Fernet，前缀 `enc:v1:`，key 来自 `CCP_CREDENTIAL_KEY` 或 `data_dir/credential.key`）；任何响应只给 `configured + last4`，`_sanitize_detail` 会拦 token/secret/webhook_url。
3. **适配器不写库**：入站一律 `emit()` → `ChannelRegistry` → `Ingest`。写库的旧适配器只有 onebot/official 两个，别照抄它们的 `_resolve_bot`。
4. **不新增 schema**：渠道配置全部落在 `bots.config` JSON 里，删 bot 行即清除配置。要加表先停下来问。
5. **半适配器默认不发真实请求**：`live=False` 时 `send_*` 返回 `requires_approval`；必须 `live=True` **且** `approved=True` 才走 `_deliver`。
6. **UI 四态不许塌成两态**：`已接 / 未接 / 待审核 / 不支持`，卡片颜色、文案、按钮都不同；「待审核」「不支持」只弹说明，**不建 bot**。
7. **保存后必须热加载 + 刷新矩阵**：`chLoad(true)` + `liveRefresh({heavy:true})`，否则新 bot 不进机器人矩阵（v1.7.1 的回归）。
8. **一账号一机器人**：同 transport/同账号/同班次再建 → `409 account_shift_conflict`；不要为了「多开」放行。
9. **名字持久化**：重装/重启后 bot 名被平台 username 覆盖，是 `_install` 时没传 `bot_id` 导致的（v1.7.6）——注册表安装路径必须带 `bot_id`。
10. **别信文档里的接口**：`docs/09-QQ接入.md` 写的 `GET /api/onebot/health` 现在返回 404；`verify_qq.py` 实际 13 条断言不是 11 条。以代码和实跑为准。

---

## 4. 三条验收命令（每轮都要跑）

```powershell
.\.venv\Scripts\python.exe scripts\channel_wiring_check.py --all      # 接线体检，FAIL 归零再交付
.\.venv\Scripts\python.exe -m pytest tests\channels -q                # 渠道专项（基线 155 passed / 67s）
.\.venv\Scripts\python.exe -m pytest -q -x                            # 全量，至少确认没把别人测试跑挂
```

个人 QQ 额外的端到端冒烟（不起真号，用假网关）：

```powershell
# 窗口1 假 OneBot 网关
.\.venv\Scripts\python.exe scripts\fake_onebot.py serve --port 3000 --token demo-token --ccp http://127.0.0.1:8787/api/onebot/event --ccp-token demo-token --self-id 10001
# 窗口2 总控台（token 必须一致）
$env:CCP_ONEBOT_URL="http://127.0.0.1:3000"; $env:CCP_ONEBOT_TOKEN="demo-token"; .\.venv\Scripts\python.exe -m ccp
# 窗口3 13 项断言
.\.venv\Scripts\python.exe scripts\verify_qq.py
```

真实联调换号只改三处：`CCP_ONEBOT_URL` 指向 NapCat（默认 `http://127.0.0.1:3000`）、token 换成 NapCat 里配的、`self_id` 换成真实号。

---

## 5. 复用对照（下次做微信/企微/Telegram 时按这张表挑要改的层）

| 层 | 个人 QQ（OneBot，legacy 路径） | 个人微信 | 企业微信 | Telegram |
|---|---|---|---|---|
| 收 | 协议端 HTTP POST 到 `/api/onebot/event` | 本机桥 `integrations/wechatauto_bridge`（只读：`/messages`）+ 窗口截图 | 应用回调 `msg_signature + AES`；群机器人只能出 | `getUpdates` 长轮询 / webhook secret |
| 发 | `send_group_msg` / `send_private_msg`（无重试，失败喂告警） | **P0 未实现**（`POST /send` → 501），只读 | 应用消息 API / 群机器人 webhook | `sendMessage` / `sendPhoto` |
| 登录态 | 协议端（NapCat/Lagrange）+ 扫码，5 条链路并存 | 桌面客户端登录态（`/api/wechat/client/start`） | 无（CorpID+Secret） | 无（Bot Token） |
| 凭证 | `bots.config.onebot_url/token`（**明文**，注意） | 桥 token（`X-Bridge-Token`，只监听 127.0.0.1:19501） | `corp_id/agent_id/secret`、`webhook_url` | `bot_token`、`webhook_secret` |
| 落点 | `channels/` 没有它，走 legacy | `mode:'wechat'` 专属面板 + `/api/wechat/*`；要不要迁进 `channels/` 先定口径 | `channels/wecom.py`（`wecom` + `wecom_bot` 共用一个类） | `channels/telegram.py`（已有，可当模板） |
| 复用度 | 协议层不可复用，UI/测试/验收可 | 桥可复用，UI 换 `mode` 即可 | 复用 `HalfAdapter` 之外的全部 | 直接照 `telegram.py` 换协议 |

---

## 6. 深入材料（需要细节时再读，不要一次全读）

- `references/architecture.md` — 数据流、两次注册表、事件/消息落库、防撤回、失败兜底
- `references/ui-wiring.md` — 渠道页全部可复用片段（卡片/表单/回调/测试状态机/错误码文案表）
- `references/platform-matrix.md` — 13 平台逐行差异 + 每平台「凭证从哪抄」
- `references/pitfalls.md` — v1.7.1→v1.7.19 的渠道返工史，一条一条对应到硬规则
- `references/verification.md` — 断言清单、假网关能力边界、证据留档格式
- `templates/adapter_official.py` — 官方 API 型骨架（HTTP + 轮询/webhook 双模 + 去重 + 限速）
- `templates/adapter_bridge.py` — 协议端型骨架（外部守护进程推送 + 登录态 + 二维码）
- `templates/test_channel.py` — 12 条单测骨架（打本机 mock server，不出网）
- `templates/ui_snippets.js` — CH_CARDS / CH_FIELDS / CH_HOOKS 复制片段
- `templates/docs_onboarding.md` — 接入文档骨架
