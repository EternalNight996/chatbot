# 渠道页 UI：可复制片段与固定约束

真源：**`src/ccp/web/index.html`**（单文件内联 HTML+CSS+JS，约 7300 行）。
`desktop/ui/**`、`desktop/src-tauri/resources/ccp/**/web/**` 是快照/打包残留，改了不生效。
样式全在文件头 `<style>`（约 9-1190 行），唯一外部脚本是 `/static/live.js`，渠道页不依赖它。

## 1. 页面结构（无 id，全靠 class）

```
.page.ch-page
├── pageHead(...)                    页头 + 刷新按钮
├── .ch-summary                      四桶计数：.ch-sum.ok / 空 / .warn / .bad
└── .ch-layout
    ├── .ch-col > .ch-grid           卡片网格：article.ch-card.is-connected|is-idle|is-pending|is-unsupported
    │                                每张：.ch-top(.plat-ico.<brand> + .ch-name>b+small) .ch-desc .ch-meta .ch-foot
    └── section.card.ch-panel        右侧常驻面板（不是弹窗）：.ch-panel-head + .ch-panel-body
```

选中平台来自 URL：`#/channels?p=telegram`（`channelsHTML()` 读 `state.route.q.get('p')`）。
卡片点击 = `data-act="ch-select" data-v="<platform>"`；弹窗只用于「首次接入 / 创建 / 说明」。

## 2. 三张表决定一切

### CH_CARDS（卡片）

```js
{ key: 'telegram', label: 'Telegram', brand: 'telegram', mode: 'live',
  sub: 'Bot API · 长轮询 / Webhook',
  desc: '找 @BotFather 发 /newbot 拿 Bot Token；群聊要关 Privacy Mode 或给机器人管理员。' }
```

`mode` 枚举与行为：

| mode | 状态判定 | 卡片 foot | 点开 |
|---|---|---|---|
| `live` | `chItem().configured` → 已接 / 未接 | 接入 · 编辑配置 · 测试连接 | `channel-create` 弹窗 / 右侧通用表单 |
| `approval` | 固定「待审核」 | 查看审核要求 | `channel-info`（只说明，**不建 bot**） |
| `unsupported` | 固定「不支持」 | 为什么不做 | `channel-info`（只说明，**不建 bot**） |
| `qq` | `chQQBot('onebot')` 是否存在 | 去机器人矩阵新建 | `qq-create` 弹窗 |
| `qq-official` | `chQQBot('official')` 是否存在 | 去机器人矩阵新建 | `openNewBot('official')`（扫码） |
| `wechat` | `state.channels.wechatBridge.data.health.ok` → 已接；有 status → 待登录；否则未启动 | 去绑定里登录 / 创建微信机器人 | `wechat-login` 弹窗 |

**当前活跃卡片只有 3 张**（`qq`、`qq_official`、`wechat_personal`，后者 `mode:'wechat'`），其余平台整段 `/* … */` 注释在 `CH_CARDS` 里保留。放回 = 去掉注释 + 移到活跃段，并重新验证该平台（这是 v1.9 的收敛决定，不是遗漏）。

### CH_FIELDS（表单 schema，纯前端硬编码，不来自后端）

```js
telegram: [
  { k: 'bot_token', label: 'Bot Token', req: true, secret: true,
    ph: '123456789:AA...', hint: 'BotFather 发的新 token；保存后只显示后 4 位。' },
  { k: 'webhook_secret', label: 'Webhook Secret', secret: true, ph: '可选；webhook 模式验签用',
    hint: '对应 X-Telegram-Bot-Api-Secret-Token。' },
  { k: 'mode', label: '接收模式', type: 'select',
    options: [['', '保持当前'], ['polling', '长轮询（推荐）'], ['webhook', 'Webhook']], adv: true },
  { k: 'api_base', label: 'API Base', ph: '留空用 https://api.telegram.org', adv: true }
]
```

字段对象全集：`k` `label` `req` `cond` `secret` `type('select'|'number')` `options([[v,label]])` `ph` `hint` `adv`。

- `secret:true` → `type=password` + 眼睛按钮 + 落库加密 + 只回显 `••••last4`
- `adv:true` → 收进「高级字段」折叠区
- **表单不回填任何已存值**（含非密文）；用户不填就不会提交该键

### CH_HOOKS（平台回调地址）

```js
telegram: { path: '/api/channels/telegram/webhook', label: 'Webhook 地址',
            tip: 'Telegram setWebhook 时填这个地址；secret_token 与上面的 Webhook Secret 一致。' }
```

页面自动拼 `location.origin + path` 并提供复制；提示固定带一句「控制面默认只监听 127.0.0.1，公网回调要反代/隧道」。

## 3. 渲染与状态机函数（复用，不要重写）

| 函数 | 作用 |
|---|---|
| `chCard(key)` / `chItem(key)` / `chCap(key)` | 查卡片定义 / `/api/channels` 单条 / capability |
| `chStateOf(card)` | 四态：`{key: connected\|idle\|pending\|unsupported, label, tone, cls}` |
| `chSummaryHTML()` | 顶部四桶计数 |
| `chCardHTML(card)` | 卡片；专属 meta/foot 需要自己加分支 |
| `chFieldHTML/chFormHTML` | schema 驱动的表单渲染（含 adv 折叠） |
| `chWebhookHTML` / `chTestBoxHTML` / `chDetailText` | 回调块 / 测试结果框 / 技术详情文本 |
| `chErrorOf(platform, r)` | **错误码 → 中文文案**，返回 `{state,title,message,code,latency,detail}` |
| `chLoad(force)` / `chSelect` / `chRunTest` / `chCollect` / `chSave` | 读配置 / 选中 / 测试 / 收集输入 / 保存 |
| `chPanelHTML(card)` | 右侧面板；不写专属分支就自动走「通用表单 + 保存 / 测试」 |

保存成功后的固定动作：`state.channels.forms[key]={}; showToast('已保存，适配器已热加载'); chLoad(true); liveRefresh({heavy:true, toast:false});`
少 `liveRefresh` = 新 bot 不进机器人矩阵（v1.7.1 回归）。

## 4. 测试连接状态机

`state.channels.test.state` ∈ `running | success | credential | platform | network | config | approval | unsupported`

- `running`：脉冲圆点 `.ch-run` +「正在测试连接…向 X 发一次只读探活请求，不会发消息。」
- 终态：`.ch-testbox.<state>` + 标题 + 文案 + `<details>技术详情</details>`（`error_code` / `latency_ms` / `detail` JSON）
- 只渲染当前选中平台的结果（`t.platform !== card.key` 直接空串）
- 控制面层异常单独映射：有 `e.body.error_code` → 走 `chErrorOf`；只有 `e.status` → `config` + `http_<status>`；什么都没有 → `network` + `request_failed`

### 错误码 → 文案（新增平台时按这张表补分支）

| error_code | state | 要点 |
|---|---|---|
| `unauthorized` / `<p>_auth_error` / `credential_decrypt_failed` | credential | 凭证错；解密失败要求重存 |
| `not_configured` / `credential_missing` / `channel_not_configured` | config | 补必填，列出 `detail.missing` |
| `bot_platform_mismatch` / `channel_bot_not_found` | config | bot 记录不匹配/已删，刷新重试 |
| `network_error` | network | DNS/TLS/出口 |
| `timeout` | network | 超时，可调 `timeout` |
| `requires_approval` | approval | 待平台审核，`live=false` |
| `not_supported` / `unsupported_platform` / `not_implemented` | unsupported | 没官方接口或没实现 |
| `http_error` / `not_found` | platform | 4xx / 路径不存在 → 查权限与 API Base |
| `rate_limited` | platform | 限流，1 分钟后重试 |
| `upstream_error` | platform | 5xx |
| `health_failed` | platform | 探活失败无细码 |
| 其它 | platform | 默认桶「平台没有接受这次探活请求」 |

## 5. 新增平台最小 diff（真源）

必须改：`CH_CARDS`（卡片）→ `CH_FIELDS[<key>]`（表单）→ 需要回调时 `CH_HOOKS[<key>]` → `chErrorOf` 补平台专属错误码（可选）→ `channel-open` 分流（专属弹窗时才要）。
纯复制即可：`.plat-ico/.plat-badge` 品牌色、`BRAND_SVG`、`BRAND_ALIAS`、`AVATAR_BG`、`PLATFORMS`、`live.js:134` 的中文标签表。
必须新写：`chStateOf` 分支（状态源不是 `configured` 时）、`chCardHTML` 专属 meta、`chPanelHTML` 专属面板、专属动作（`ch-*`）与专属模态。

## 6. 别踩的两个坑

1. **改错文件**：改了 `desktop/ui/app/index.html` 页面纹丝不动——它是历史快照。C11 检查项专治。
2. **文案超前**：卡片 `desc` 承诺的能力必须等于代码能力（例：微信卡写「UIA 发送」但桥 P0 `POST /send` 返回 501）。写 desc 前先确认适配器真的能发。
