# 接入 MengBot（Pop Art 控制台 App）

> 形态：**独立 Python 项目**（本仓库）对外提供 MCP 接口；MengBot 只负责连接与渲染。
> 不修改 MengBot 源码，不依赖插件系统。

![pop](pop-dashboard.png)

## 1. 它在 MengBot 里长什么样

- 一个 **MCP server**（Streamable HTTP，`/mcp`）
- 一个 **MCP App**：`ui://control/dashboard.html`，Pop Art 风格，渲染在对话里
- 一个工具 `control_panel` 带 `_meta.ui.resourceUri`，MengBot 点开就是这张面板

## 2. 注册到 MengBot

编辑 `~/.mengbot/config.json`：

```json
{
  "mcpServers": {
    "control-plane": {
      "type": "http",
      "url": "http://127.0.0.1:8787/mcp",
      "enabled": true,
      "apps": true
    }
  }
}
```

然后给「总控台」这个 bot 授权（bot 设置里的 MCP 列表勾选 `control-plane`）。
MengBot 会拉取 `tools/list`，识别到 `control_panel._meta.ui.resourceUri`，在对话里渲染 App。

> 没有 remote 配置项时，也可以走 stdio：`{"command": "python", "args": ["-m", "ccp", "--stdio"]}`（当前版本只提供 HTTP，stdio 待加）。

## 3. 工具面（面向 App 的 6 个）

| 工具 | 用途 | 返回 |
|---|---|---|
| `control_panel` | 打开面板（触发 App 渲染） | 文本 |
| `control_employees` | 员工列表 | `{items,total}` |
| `control_commands` | 派活记录 | `{items,total}` |
| `control_dispatch` | 派活（自然语言 + @） | command |
| `control_set_work` | 上班/下班 | bot |
| `control_recall` | 防撤回档案 | `{items,stats}` |

原有观测工具（`observe_*`）与 harness 工具（`control_send_command` 等）保留，共 18 个。

## 4. App 的交互

- 面板内按钮通过 MCP Apps 桥 `tools/call` 回到同一批工具；
- 不在宿主里时，自动降级为 `fetch` 同源 API（方便 `/app` 直接预览）；
- 限流按宿主：`tools/call` 60 次/分、`ui/message` 20 条/时、高度 80–720px。

## 5. 启动与验证

```powershell
cd F:\MyApp\eternal\chatbot
.\.venv\Scripts\python.exe -m ccp
# 面板直开：http://127.0.0.1:8787/app
# MCP：      http://127.0.0.1:8787/mcp
```

验证结果：

```text
TOOLS 18
control_panel meta: {"ui": {"resourceUri": "ui://control/dashboard.html"}}
RESOURCE bytes: 23243 | mime: text/html;profile=mcp-app
employees: 3 ['小水','小水','小王']
dispatch: cmd_... queued -> latest news.publish dispatched
```

## 5.1 本地宿主测试台（已跑通）

在接真实 MengBot 之前，先用一个符合 MCP Apps 协议的本地宿主验证桥：

- 页面：`http://127.0.0.1:8787/host`
- 行为：把 `/app` 放进 iframe，实现 `ui/initialize` → `ui/notifications/initialized` → `tools/call` 的宿主侧
- 结果：`HOST CONNECTED · tools/call 6`，日志里能看到 initialize、initialized、control_employees / control_commands / control_dispatch 的请求与返回；面板在 iframe 里正常渲染、按钮能回调

![host](mcp-host-harness.png)

这一步证明：App 的客户端桥、工具名、返回结构是对的；剩下唯一变量是 MengBot 真实宿主的实现细节。

## 6. 现在还是模拟的

- 平台登录/扫码是模拟会话，真实接入要等平台 SDK；
- 被管机器人统一走 mock 适配器；
- MCP Apps 桥只在代码层实现，尚未在真实 MengBot 客户端里跑过（下一步）。

## 7. 下一步

1. 把本机 MengBot 指向 `http://127.0.0.1:8787/mcp`，验证面板在对话里渲染、按钮回调；
2. 给 App 加 `dry-run` 预览与「再发一次」；
3. 员工详情（人设编辑/绑定应用）做成第二张卡。