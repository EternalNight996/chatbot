# P0.5 调度台并回主控制面（8788 单端口）

- 日期：2026-11-25
- 范围：只动 `D:\Chatbot\staging`；生产 `D:\Chatbot\app`、8787、`D:\Chatbot\data` 未碰。
- 状态：**未提交**（按任务要求）；8790 全程未启动。
- 验收对象：`http://127.0.0.1:8788`，version `1.5.0`。

## 结论

1. 主应用已挂载 channel 子应用：`/channel/dispatch`、`/channel/dispatch.js`、`/channel/dispatch.css` 均 200。
2. channel 库固定为 `CCP_DATA_DIR/channel.db`；`ccp.db` 不含 channel 表。
3. 控制台当前 4,757 行基线（阿构已替换）L2555 有「调度台」等价入口，首页标题为 `v1.5.0 UI`；点击后跳到 `/channel/dispatch#/dispatch`。导航最终落位归阿构，复用片段见 `docs/ops/console-nav-snippet.md`。
4. 真实审批链路：create 201 `waiting_approval` → approve 200 `queued`；审计含 `task.approve`、`task.transition`、`http.write`。
5. `pytest -q`：**331 passed, 18 skipped, 0 failed**；8790 未监听也能完成上述流程。

## 代码改动

| 文件 | 改动 |
|---|---|
| `src/ccp/api/app.py:526-530` | 主应用创建 channel 子应用并 `mount("/channel")`，DB 固定 `settings.data_dir/channel.db` |
| `src/ccp/api/app.py:432-436` | 主应用退出时关闭 channel store |
| `src/ccp/channel/web/dispatch.js:12,387,546,1155` | API/审批/深链/错误文案改为 `/channel/...`，移除 8790 文案 |
| `src/ccp/channel/web/dispatch.html:80` | 页脚 API 说明改为 `/channel/api/channel/tasks` |
| `docs/ops/console-nav-snippet.md` | 交接片段：4,492 行基线/旧页两种落位、3 行 diff、title 位置 |
| `src/ccp/web/index.html` | **本任务不再编辑**；阿构已替换为 4,757 行基线，L2555 已落等价「调度台」入口 |
| `tests/test_console_channel_embed.py` | 新增 3 条主应用集成测试（页面/资源、审批/审计/DB 隔离；导航/标题为当前基线检查） |

## 验收命令与输出

### 1. 页面与资源

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe -c "import httpx; [print(u, httpx.get('http://127.0.0.1:8788'+u,timeout=10).status_code) for u in ['/channel/dispatch','/channel/dispatch.js','/channel/dispatch.css','/channel/api/channel/tasks?limit=3']]"
```

输出（`live-check.txt`）：

```text
/channel/dispatch: HTTP 200 bytes=4037
/channel/dispatch.js: HTTP 200 bytes=75465
/channel/dispatch.css: HTTP 200 bytes=26927
/channel/api/channel/tasks?limit=3: HTTP 200 bytes=2157
```

### 2. 真实审批与审计（8790 未启动）

```text
system_info: HTTP 200 version=1.5.0 db=D:\Chatbot\staging\.preview-data\ccp.db
create: HTTP 201 state=waiting_approval risk=high
approve: HTTP 200 state=queued
audit_db: D:\Chatbot\staging\.preview-data\channel.db
audit_actions: ["task.create", "tools/call", "http.write", "task.transition", "task.approve", "http.write"]
audit_required: True
8790_listening: False
8788_listening: True pid=51848
```

审批 token 只放在请求头，未写入 URL、日志或证据；页面顶栏仍是 `type=password` + sessionStorage。当前 8788 是 staging `.preview-data` 预览实例（PID 51848），非生产；其 `channel.db` 与 `ccp.db` 同目录但独立。

### 3. 控制台导航与标题

```text
console_nav: HTTP 200 channel_link=True dispatch_text=True title_v150=True old_title=False
```

浏览器实际点击「调度台」后 URL 为：

```text
http://127.0.0.1:8788/channel/dispatch#/dispatch
```

截图：`console-8788.png`（左侧导航含调度台图标/标题）、`dispatch-8788.png`（任务看板）。

### 4. pytest

```powershell
cd D:\Chatbot\staging
$env:PYTHONPATH="D:\Chatbot\staging\src;D:\Chatbot\staging\scripts"
.\.venv\Scripts\python.exe -m pytest -q --basetemp="D:\Chatbot\staging\.cost-pytest-tmp" -p qa_pytest_wintmp -p no:cacheprovider
```

```text
331 passed, 18 skipped in 91.47s (0:01:31)
```

当前 4,757 行基线单独跑：`3 passed`（`pytest-embed-current-base.txt`）；机制层（去掉导航断言）：`2 passed, 1 deselected`（`pytest-mechanism.txt`）；主应用回归：`46 passed`（`pytest-main-regression.txt`）。18 个 skip 是依赖 8790/共享 channel DB 的旧 AC/smoke 用例，未伪造通过。

### 5. DB 隔离

- `channel.db` 存在 `channel_tasks` 表；
- `ccp.db` 不存在 `channel_tasks` 表；
- 测试 `test_main_app_serves_dispatch_page_and_assets` 断言这两点。

## 边界 / 未验证

- 未提交、未 push、未发版；按任务要求留在 staging 工作区。
- 验收时 8788 运行的是 staging `.preview-data` 预览实例（PID 51848）；该实例在验收后已释放，当前 8788 不常驻。需要复查时用 `powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\scripts\staging_start.ps1 -Port 8788` 启动。
- 8790 未启动，依赖 8790 的旧验收项显示 skip；主 8788 链路已独立走通。
- **协作边界**：`src/ccp/web/index.html` 已由阿构替换为 4,757 行基线（L2555 有等价「调度台」入口）；阿拓不再编辑该文件。导航最终落位与 4,492 行基线截图归阿构；复用片段已交 `docs/ops/console-nav-snippet.md`。
- 8790 独立页面的 API 前缀已改为 `/channel/...`，若还起 8790 打开 `/dispatch`，需再套一层网关/反向代理；8790 已不是本任务的验收路径。
- 审批 token 由页面密码框写入 sessionStorage，未做服务端登录态绑定；页面/接口仍按既有 P0 设计。
- 未接真实抖音账号、未真实发布；审批链路使用 staging 假适配器/任务。

## 生产零改动

`D:\Chatbot\app` 最后写入仍是 `2026-11-24 16:33:37`；8787 仍是 PID `22776` / `chatbot-ccp`，启动于 `2026-11-24 16:30:36`。
