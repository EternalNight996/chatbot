# 返工史 → 硬规则（这些是「一遍遍重新教」的原件）

每一条都对应一次真实返工；下次动手前扫一眼，比事后改三遍便宜。

## v1.7.1 · 渠道页/机器人矩阵

| 症状 | 根因 | 现在的规则 |
|---|---|---|
| 渠道里配好了，机器人矩阵看不到新 bot | 保存后只 `chLoad(true)`，没刷新矩阵 | 保存成功必须 `chLoad(true)` + `liveRefresh({heavy:true})` |
| 「恢复接待」按钮点了没用 | bot 实际 `paused`，UI 没回写本地对象 | 切换成功后先写本地状态再 refresh |
| 平台名一律显示「QQ」 | `live.js` 平台字段硬编码 | 会话/机器人显示名取 `bot.platform` 的中文映射表 |
| 品牌图标是通用白色 glyph | 用 `icon()` 而不是 `brandSVG()` | 平台图标一律 `brandSVG(brand)` + `.plat-ico.<brand>` |

## v1.7.4 · QQ 官方扫码

- 链路：`POST /api/official/onboard` → `create_bind_task` → `/api/qr.png` 出图 → 轮询 `poll_bind_result` → AES-256-GCM 解 `bot_encrypt_secret` → `finish` 建 bot。
- 规则：扫码是「人肉一步」，不要假装全自动；二维码 PNG 必须可预览（当时交付 953 B 有效 PNG 作为证据）。

## v1.7.6 · 绑定页极简

- 页面只保留「已绑定 / 平台 / 连接状态 / 解绑」，去掉网关、模型路由、白名单、预览大表单。
- **名字持久化坑**：`official_registry._install` 早期传 `bot_id=None`，重启后 `_sync_bot` 把本地名称覆盖成平台 username。规则：注册表安装路径必须带 `bot_id`。

## v1.7.8 · 个人 QQ 归属 + 一号一机器人

- 个人 QQ 只由主控 8787 托管；18787 只保留飞书 + QQ 官方（避免两个面抢同一个协议端）。
- `find_account_shift_conflict` 恢复：同 transport/同账号/同班次再建 → `409 account_shift_conflict`；删掉了「同账号多 bot 按群路由」的临时逻辑。
- 规则：多开需求用「一号一机器人 + 班次」解决，不要用共享连接。

## v1.7.12 / v1.7.14 · 渠道接入并入机器人矩阵

- 左侧导航去掉独立「渠道接入」项，改为机器人矩阵右上角按钮 + 抽屉；后来又回到 `#/channels` 页面（当前形态）。
- 「新建接入 / 打开完整渠道配置」按钮被删；统一从渠道页卡片进入。
- 11 个平台全部显示、品牌图标齐全；点卡片按 `mode` 分流：可接入 → 动态表单（`CH_FIELDS`）；待审核/不支持 → 只弹说明**且不建 bot**；QQ 个人号 → 新建个人 QQ；QQ 官方 → 扫码。
- 规则：四态不许塌成两态；「待审核/不支持」永远是只读路径。

## v1.7.19 / v1.9 · 端口与 UI 真源

- 3010 是 SnowCat 内嵌 OneBot 的固定端口（桌面版由 Rust 直接注入 `CCP_ONEBOT_URL=http://127.0.0.1:3010`、`CCP_ONEBOT_TOKEN=chatbot-local`）。
- **UI 真源只有 `src/ccp/web/index.html`**。`desktop/ui/app`、`desktop/ui/static`、`desktop/src-tauri/resources/ccp/**/web` 都是快照/残留；改了不生效，且会让包内页面落后。
- v1.9 把渠道页收敛成 3 张卡（QQ 个人号 / QQ 官方号 / 微信个人号），其余平台整段注释保留待验证。

## 反复出现的四类错误（预判你自己）

1. **只在 UI 加字段，后端白名单没加** → `configure()` 静默丢弃。`channel_wiring_check` C7 就是这条。
2. **只在注册表加适配器，没建回调路由** → 平台回调 404，只在真实联调时炸。C8 就是这条。
3. **把「代码能发」当成「已接入」** → capability `live` 只表示能发真实请求；`notes` 必须写资质与未验证点，不许写「已接入」。
4. **文档写了不存在的接口**（`/api/onebot/health`）→ 交付前用 `curl` 实跑一遍文档里的每个端点，跑不通就改文档。

## 「别做」清单

- 不给 `channels/` 的适配器加写库逻辑（入站只 `emit()`）。
- 不为渠道配置新增表/schema；配置全在 `bots.config`。
- 不把 OneBot 的传统 `invoke` 动作（`bot.enable`、`persona.update`、群公告、资料修改）塞进 `ChannelAdapter`——那是控制面命令，不属于消息语义。
- 不在公开群里默认开防撤回；不把协议端端口暴露公网；不用主号。
