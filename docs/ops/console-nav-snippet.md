# 控制台「调度台」导航片段（P0.5 协作边界）

- 目的：把 `/channel/dispatch` 入口落位到阿构的 rc.2 生产 UI 基线；机制层（app.py 挂载、channel 资源/API、channel.db）由阿拓负责。
- 当前 staging 的 `src/ccp/web/index.html` 已被阿构替换为 4,757 行基线，并在 L2555 有等价入口；**本文件是复用片段与落位说明，阿拓不再编辑 index.html**。
- 若当前文件已存在 `href="/channel/dispatch"`，不要重复插入。

## 1. 当前生产基线（4,492 行页）的落位

文件：`src/ccp/web/index.html`，函数 `railHTML()`，位置在「指挥」组主 nav 项之后、`</div>` 之前。

```diff
       nav1.map(function (n) { return navItem({ label: n.label, icon: n.icon, href: href(n.raw), raw: n.raw }, active(n.id), n.count, n.hot); }).join('') +
+      '<a class="nav-item" href="/channel/dispatch" aria-label="调度台" title="调度台">' + icon('sliders') + '<span class="nav-label">调度台</span></a>' +
       '</div>' +
```

要点：

- 必须用绝对 `href="/channel/dispatch"`；不要用 `href()` 或 `data-act="nav"`，否则会被 SPA 路由当成 `#/channel/dispatch`，不会请求主控制面。
- 图标 `sliders` 在 4,492 基线可用；若某分支没有该图标，用现有 `grid` 或 `layers`。
- 宽屏显示「调度台」文字；≤1366px 沿用现有折叠图标栏，靠 `aria-label`/`title` 标识，点击仍是整页跳转。

## 2. 旧 2,468 行页的落位（历史分支参考）

若某分支还是旧 rail（`nav1.slice(0, 8)`），用这一行：

```diff
       nav1.slice(0, 8).map(function (n) { return navItem({ label: n.label, icon: n.icon, href: href(n.raw), raw: n.raw }, active(n.id), n.count, n.hot); }).join('') +
+      navItem({ label: '调度台', icon: 'layers', href: '/channel/dispatch', raw: '/channel/dispatch' }, false, null, false) +
       '</div>' +
```

## 3. 版本号改动位置

把可见的 `v1.4.0 UI` / `v1.4.0` 改成 `v1.5.0`；不要改 localStorage/sessionStorage 的 `chatbot.v14` 键。

| 位置 | 改法 |
|---|---|
| `<title>` 行 | `<title>Chatbot 指挥台 · v1.5.0 UI</title>` |
| 页头品牌文案 | `Chatbot 指挥台 · v1.5.0 UI` |
| 左栏底部 `rail-ver` | `<span class="rail-ver">v1.5.0</span>` |
| 设置「关于」卡 | `Chatbot 指挥台 · UI v1.5.0` |
| 运行时 `document.title` | `document.title = 'Chatbot 指挥台 · v1.5.0 UI'` |

当前 4,757 行基线的锚点：L8 `<title>`、L11 页头、L2563 `rail-ver`、L2984 关于卡、L4732 `document.title`；行号会随阿构后续改动漂移，以文本锚点为准。

## 4. 落位后的验收

1. 页面源码含 `href="/channel/dispatch"`、`aria-label="调度台"`、`v1.5.0 UI`，且无 `v1.4.0 UI`。
2. 浏览器点击后 URL 为 `http://127.0.0.1:8788/channel/dispatch#/dispatch`，页面 200。
3. 无需 8790：`/channel/dispatch.js`、`/channel/dispatch.css`、`/channel/api/channel/tasks` 都由 8788 提供。
4. 截图交阿构/阿策；机制层验收见 `docs/evidence/v1.5.0/channel-embed/README.md`。
