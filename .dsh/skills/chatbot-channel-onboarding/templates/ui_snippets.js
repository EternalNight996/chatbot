/* 渠道页新增一个平台：把下面 4 段粘进 src/ccp/web/index.html 对应位置。
 * 真源是 src/ccp/web/index.html（desktop/** 是快照，改了不生效）。
 * 最后必须重新打包：desktop/scripts/build-sidecar.ps1 → desktop/scripts/build.ps1
 */

/* ── 1. CH_CARDS：卡片定义（约 5513 行，活跃段）───────────────────────────── */
{ key: 'todo_platform', label: '示例平台', brand: 'todo_platform', mode: 'live',
  sub: 'Official API · Webhook',
  desc: '一句话说清「去哪拿凭证、有什么前置条件」。别写代码还没实现的能力。' },

/* mode 语义：
 *   live        → 通用表单 + 保存 + 测试连接（最常见）
 *   approval    → 待审核，只弹说明，不建 bot
 *   unsupported → 不支持，只弹说明，不建 bot
 *   qq / qq-official / wechat → 专属面板，走自己的状态源与动作
 */

/* ── 2. CH_FIELDS：表单 schema（约 5528 行）──────────────────────────────── */
todo_platform: [
  { k: 'bot_token', label: 'Bot Token', req: true, secret: true,
    ph: '从平台后台复制', hint: '保存后只显示后 4 位。' },
  { k: 'webhook_secret', label: 'Webhook Secret', secret: true,
    ph: '可选；webhook 模式验签用', hint: '和平台回调里填的一致。' },
  { k: 'mode', label: '接收模式', type: 'select',
    options: [['', '保持当前'], ['polling', '长轮询（推荐）'], ['webhook', 'Webhook']], adv: true },
  { k: 'api_base', label: 'API Base', ph: '留空用官方域名', adv: true }
],

/* 字段对象：k / label / req / cond / secret / type('select'|'number') /
 * options([[value,label]]) / ph / hint / adv
 * 每一个 k 都必须在后端 registry.PUBLIC_FIELDS 或 SECRET_FIELDS[platform] 里，
 * 否则 configure() 静默丢弃（channel_wiring_check C7 会抓）。
 */

/* ── 3. CH_HOOKS：回调地址块（约 5565 行；只有 webhook/回调型才要）────────── */
todo_platform: { path: '/api/channels/todo_platform/event', label: '回调地址',
  tip: '平台后台 → 事件订阅填这个 URL；先过 URL 校验再开事件。' },

/* ── 4. chErrorOf：错误码 → 中文（约 5718 行）。给新平台补分支 ─────────────── */
} else if (code === 'todo_platform_auth_error') {
  t.state = 'credential'; t.title = '示例平台鉴权失败';
  t.message = 'Bot Token 或 Secret 不对，重新复制一次，注意别带空格。';
} else if (code === 'todo_platform_not_ready') {
  t.state = 'credential'; t.title = '示例平台未就绪';
  t.message = '凭证通了但连接没建立：核对应用是否已启用、机器人是否被移出群。';

/* ── 5. 后端回调路由（src/ccp/api/channel_routes.py，约 129 行起）───────────
@router.post("/todo_platform/event")
async def todo_platform_event(request: Request) -> dict:
    raw = await request.body()
    payload = await _json_body(request, raw=raw)
    try:
        return await _registry(request).handle_inbound(
            "todo_platform", payload, headers=dict(request.headers), raw_body=raw
        )
    except ChannelError as exc:
        return _error_response(exc)
 * 别忘 _STATUS 里补该平台的新错误码 → HTTP 状态。
 */

/* ── 6. 品牌资源（复制改名字即可）──────────────────────────────────────────
 * CSS：.plat-ico.todo_platform{background:...} / .plat-badge.todo_platform{...}
 * 图标：BRAND_SVG.todo_platform = '<svg .../>'
 * 中文名：BRAND_ALIAS['示例平台'] = 'todo_platform'
 * 头像底色：AVATAR_BG.todo_platform = 'var(--brand-xx)'
 * 新建机器人栅格：PLATFORMS 加 { key:'todo_platform', label:'示例平台' }
 * live.js:134 平台中文标签表加一条
 */
