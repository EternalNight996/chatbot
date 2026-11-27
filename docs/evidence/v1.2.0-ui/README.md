# v1.2.0 客户端发版/测试闭环验收

- 分支：`feat/memory-roles`
- 代码提交：`a9ad9a6 feat(ops): release/test loop and desktop 1.2.0`
- 版本：`1.2.0`（`/api/system/info` 已实测）
- staging：`D:\Chatbot\staging`，控制面 `127.0.0.1:8788`，假 OneBot `127.0.0.1:13002`
- 生产：`D:\Chatbot\app` HEAD `e51d7ca`、tag `prod-stable-v1.1.4`、工作树干净；8787 仍是 1.1.4

## A. 对话页模型下拉

`1280×720` 实测（浏览器）：
- `.composer-model` 宽 `202px`，`#chatInput` 宽 `318px`，`#chatSend` 左边 `851px`
- 模型选择右边 `517px`，不覆盖输入框/发送按钮
- “模型”标签单行高度 `18.6px`，不换行
- `window.__uiErrors = []`

截图：`01-chat.png`。

## B. 发版 / 回滚

后端：
- `GET /api/ops/releases`：生产仓库 current/tags/status/history，tags 仅 annotated
- `POST /api/ops/releases`：确认词 `RELEASE <tag>`，匹配 `^prod-stable-v\d+\.\d+\.\d+$`，后台 Popen，202；活任务 409
- `GET /api/ops/releases/status`：直接返回 `release-status.json`
- `GET /api/ops/releases/log?lines=40`：日志尾部
- `POST /api/ops/releases/rollback`：确认词 `ROLLBACK <tag>`，目标必须是当前 HEAD 的祖先

实现位置：`src/ccp/services/releases.py`、`src/ccp/api/routes.py`。
执行器只调用老板提供的 `D:\Chatbot\ops\release.ps1`，未修改该文件。

实测 dry-run：
- API：`POST /api/ops/releases {"tag":"prod-stable-v1.1.3","confirm":"RELEASE prod-stable-v1.1.3","dry_run":true}`
- 返回 `202 {"id":"20261123-031335", ...}`
- 状态时间线：`starting -> done`，steps：`validate`、`dry-run`
- `previous=prod-stable-v1.1.4`，`exit_code=0`，`error=""`
- 状态文件归档：`release-status-dryrun.json`

> 说明：production 仓库当前只有到 `prod-stable-v1.1.4` 的 annotated tag，尚未创建 `prod-stable-v1.2.0`；因此 dry-run 使用真实存在的 `prod-stable-v1.1.3` 验证状态机链路，未做任何替换。

截图：`05-ops-release.png`。

## C. 测试闭环

- `GET /api/ops/tests`：读取 `docs/evidence/*/pytest.txt`、`smoke-isolated.txt` 与 `D:\Chatbot\run\test-status.json`
- `POST /api/ops/tests/run {"kind":"pytest"}`：staging 后台跑 `.venv\Scripts\python.exe -m pytest -q`，写 `D:\Chatbot\run\test-status.json`
- 生产实例（8787）返回 `read_only=true`，按钮禁用，POST 403 `production_read_only`

实测：
- 通过 API 跑全量 pytest：`227 passed in 39.68s`，状态 `passed`
- `test-status.json` 归档在 `test-status.json`
- 截图：`07-tests.png`（当前 227 passed；历史证据 pytest 227 / smoke 14）

## D. 桌面安装包

构建命令：

```powershell
cd D:\Chatbot\staging\desktop
npm install
npm run tauri build
```

构建结果（exit 0）：
- `D:\Chatbot\staging\desktop\src-tauri\target\release\chatbot-desktop.exe`（8,927,232 bytes）
- `D:\Chatbot\staging\desktop\src-tauri\target\release\bundle\nsis\Chatbot_1.2.0_x64-setup.exe`（1,967,353 bytes）
- `D:\Chatbot\staging\desktop\src-tauri\target\release\bundle\msi\Chatbot_1.2.0_x64_en-US.msi`（2,977,792 bytes）
- 构建日志：`desktop\tauri-build.log`

桌面壳截图：`06-desktop.png`（窗口标题 `Chatbot 总控台`，五页签可见）。
- 默认窗口 URL 仍是 `http://127.0.0.1:8787`
- 因为 8787 当前还是 v1.1.4，截图时用同一 exe 加 `CCP_DESKTOP_URL=http://127.0.0.1:8788` 打开 staging；v1.2.0 正式发版后默认 8787 会显示同一套五页签
- 未运行安装器，直接运行 `release\chatbot-desktop.exe`

## E. 版本与测试

- `/api/system/info`：`version=1.2.0`
- `pytest.txt`：`227 passed in 39.02s`
- `smoke-isolated.txt`：`SMOKE 14/14 passed`
- 新增 `tests/test_releases_api.py` 3 项：tag 列表、确认词/轻量 tag/活任务/回滚校验、tests API 与生产只读；subprocess 用 mock，不真发版
- 全量 pytest：`227 passed`

## 生产零改动

- 未修改 `D:\Chatbot\app`，HEAD/tag/工作树与任务前一致（`e51d7ca` / `prod-stable-v1.1.4`）
- 未执行真实发版；仅调用 `release.ps1 -DryRun`，它只写 `D:\Chatbot\run\release-status.json`、`release-*.log`、`releases\*.json`
- 8787 在 03:09 由既有 service wrapper 重启过一次，版本仍是 1.1.4；本次任务未向 8787 部署代码
- staging 自己的 pytest 子进程已剥离 `CCP_*` 环境，避免连到真实网关

## 截图

- `01-chat.png`：1280×720 对话，模型下拉不重叠
- `02-shift.png`：值班
- `03-memory.png`：记忆
- `04-persona.png`：人设（小梦/小粉对照区）
- `05-ops-release.png`：运维-发版卡片，dry-run 完成与 steps
- `06-desktop.png`：桌面 exe 窗口，五页签
- `07-tests.png`：运维-测试卡片，227 passed

## 回滚

- 代码：`git revert a9ad9a6`（仅 staging 分支，未 push）
- 桌面：删除 `desktop/src-tauri/target/release/bundle` 下的 1.2.0 产物即可，不影响生产安装
- 生产：本次没有真实发版，无需回滚
