# 首次使用法律声明门禁 · 验收报告

> 验收时间：2026-11-24 23:06:54–23:07:06（UTC+8）
> 范围：仅 `D:\Chatbot\staging`；未改 `D:\Chatbot\app`、未重启 8787、未提交、未推送、未发版。
> 结论：**L-01–L-10 全部 PASS；生产 8787 与 `D:\Chatbot\app` 零改动。**

## 1. 交付物

| 项 | 值 |
|---|---|
| 实现文件 | `D:\Chatbot\staging\src\ccp\web\index.html` |
| 变更规模 | 1 个文件，+286 / −17 行；2249 → 2518 行 |
| 变更前 SHA256 | `89BAC25928263068AD5B7C0B64FB1D477B10F12D2B2ACBCAAB73CA52E142366C` |
| 变更后 SHA256 | `0A90CA4EC967D85AFB4B85F6A451535F7FBB7762DE64E1E12B64547C87AD0079` |
| 版本 | `1.4.0`（`meta[name=app-version]`） |
| 法律版本 | `2026-11-24-v1` |
| 存储键 | `ccp.legal.acceptance.v1` |
| 回滚点 | `D:\Chatbot\staging\docs\evidence\oss-legal\index.html.before-legal-gate` |

README 未改动（按阿策要求）；未改 `desktop\src-tauri\src\main.rs`。

## 2. 实现要点

1. 门禁 DOM 放在 `#app` 之前，`role="dialog" aria-modal="true" aria-labelledby="legalTitle" aria-describedby="legalHint"`，全屏遮罩。
2. 启动顺序改为：`legalBind()` → 读 `ccp.legal.acceptance.v1` → 有本版本记录则 `bootApp()`；否则 `legalShow()`，**不调用 `applyLive()/renderApp()`**。
3. `live.js` 从静态 `<script>` 改为同意后动态加载。这是 L-08 的关键：旧代码在首屏就会请求 `/api/*`。
4. 同意前 `#app` 为空；全屏遮罩覆盖，`document.elementFromPoint(中心)` 命中门禁；文档级 click/keydown/popstate/hashchange 在门禁期间全部短路。
5. 未勾选时「同意并进入」disabled；勾选后姓名输入才可用；姓名 `trim()` 后 ≥2 字按钮才 enabled；错误写入 `#legalError[role=status][aria-live=polite]`。
6. 同意写入 `{version:"2026-11-24-v1",name,acceptedAt,appVersion:"1.4.0"}`，回读校验通过才关闭门禁并启动应用。
7. 拒绝：清空 `#app`，显示 `#legalBlocked` 阻断页；尝试 `__TAURI_INTERNALS__.invoke("quit")` / `__TAURI__.core.invoke("quit")` / `__TAURI__.tauri.invoke("quit")`，失败兜底 `window.close()`。
8. Esc 被门禁 keydown 拦截；Tab/Shift+Tab 在「正文 → 勾选 → 姓名 → 同意 → 拒绝」内循环；`focusin` 捕获把逃逸焦点拉回正文。
9. 设置 → 关于新增「法律声明」只读入口，复用同一份 `LEGAL_BODY`，`role=dialog` 只读弹窗。

## 3. L-01–L-10 结果

| ID | 结果 | 证据 |
|---|---|---|
| L-01 首次启动阻断 | **PASS** | 门禁可见；`#app` children=0；中心元素 `inGate=true`；`apiBeforeConsent=0`；法律全文逐字匹配 `true`。`L01-first-load-state.json` |
| L-02 勾选前禁用 | **PASS** | 点击同意后仍 disabled，`localStorage=null`，`#app` children=0。`L02-unchecked-disabled.json` |
| L-03 姓名校验 | **PASS** | 1 字 disabled、纯空白 disabled、2 字 enabled；错误文案正确。`L03-name-validation.json` |
| L-04 同意放行 | **PASS** | 记录写入 version/name/acceptedAt/appVersion；门禁隐藏、app shell 可见、splash 已消失；刷新不再弹。`L04-accept-and-refresh.json`、`L04-after-consent-1280x720.png` |
| L-05 拒绝退出 | **PASS（Web 分支）** | 阻断页可见、`#app` children=0、正文为「已拒绝，业务功能已阻断」；浏览器控制台记录 `Scripts may close only the windows that were opened by them.`，说明 `window.close()` 被策略拦下后正确停在阻断页。`L05-reject-blocked.json`、`runtime-errors.json` |
| L-06 版本失效 | **PASS** | 记录改为 `2026-11-23-v0` 后刷新，门禁重新出现，app children=0。`L06-version-mismatch.json` |
| L-07 记录损坏 | **PASS** | `localStorage="{bad"` 后刷新，门禁出现、app children=0、异常数 0→0。`L07-corrupt-record.json` |
| L-08 无网络前置 | **PASS** | 服务端访问日志：`23:06:54,607 GET /` → 同意 `23:06:57.106` → `23:06:57,122 GET /static/live.js` → `23:06:57,139 GET /api/system/info`；同意前 `/api/*` = 0。`server-access-before-consent.log`、`server-access.log` |
| L-09 键盘/无障碍 | **PASS** | Tab 序列 `legalText→legalAck→legalName→legalAgree→legalReject→legalText`；Shift+Tab 回 `legalReject`；Esc 后门禁仍在；外部焦点被拉回 `legalText`；role/aria 齐全。`L09-keyboard-a11y.json` |
| L-10 截图 | **PASS** | 1280×720 与 375×812 各一张，PNG 头尺寸复核一致。`L10-gate-1280x720.png`、`L10-gate-375x812.png` |

汇总机读结果：`L01-L10-results.json`；纯文本：`L01-L10-results.txt`。

L-06 用「旧版本记录」模拟 `LEGAL_VERSION` 升级后的失效路径，没有临时改源码常量再改回，避免在验收过程中产生二次改动。

## 4. 关键日志摘录

```text
2026-11-24 23:06:54,607 INFO: 127.0.0.1:50244 - "GET / HTTP/1.1" 200 OK
2026-11-24 23:06:57,122 INFO: 127.0.0.1:50244 - "GET /static/live.js?v=perf2 HTTP/1.1" 200 OK
2026-11-24 23:06:57,139 INFO: 127.0.0.1:50244 - "GET /api/system/info HTTP/1.1" 200 OK
```

同意时间 `2026-11-24T15:06:57.106Z`（23:06:57.106 UTC+8）；`live.js` 在同意后 16ms 才请求，第一个 `/api` 在同意后 33ms 才出现；`23:06:54.607–23:06:57.106` 之间没有 `/api/*`。

## 5. 证据绝对路径

- 截图：`D:\Chatbot\staging\docs\evidence\oss-legal\L10-gate-1280x720.png`
- 截图：`D:\Chatbot\staging\docs\evidence\oss-legal\L10-gate-375x812.png`
- 同意后页面：`D:\Chatbot\staging\docs\evidence\oss-legal\L04-after-consent-1280x720.png`
- localStorage 前后值：`D:\Chatbot\staging\docs\evidence\oss-legal\localStorage-before-after.json`
- 服务端访问日志：`D:\Chatbot\staging\docs\evidence\oss-legal\server-access.log`
- 同意前日志：`D:\Chatbot\staging\docs\evidence\oss-legal\server-access-before-consent.log`
- 同意后日志：`D:\Chatbot\staging\docs\evidence\oss-legal\server-access-after-consent.log`
- 变更 diff：`D:\Chatbot\staging\docs\evidence\oss-legal\legal-gate.diff`
- 机读结果：`D:\Chatbot\staging\docs\evidence\oss-legal\L01-L10-results.json`
- 证据 SHA256 清单：`D:\Chatbot\staging\docs\evidence\oss-legal\evidence-sha256.txt`
- 生产守卫：`D:\Chatbot\staging\docs\evidence\oss-legal\production-guard.json`

## 6. 回滚

```powershell
Copy-Item "D:\Chatbot\staging\docs\evidence\oss-legal\index.html.before-legal-gate" "D:\Chatbot\staging\src\ccp\web\index.html" -Force
```

回滚后应复核 SHA256 为 `89BAC25928263068AD5B7C0B64FB1D477B10F12D2B2ACBCAAB73CA52E142366C`；只重启 staging 8788 即可，不涉及 DB/config/生产。当前改动未 commit，也可用 `git checkout -- src/ccp/web/index.html`（会丢掉本文件上此前的未提交 UI 改动，不推荐）。

## 7. 未验证与边界

1. **桌面端真实进程退出未跑**：Web 分支已验证阻断；`invoke("quit")` 只在代码层做了多入口尝试。当前 Tauri 外壳没有注册 `quit` 命令、远程页面也未开 IPC 权限，实际桌面端会走 `window.close()` + 阻断页，**不会真正结束进程**。要满足「桌面端进程退出」需另加重编译的 Tauri 命令/IPC 授权，本轮未改壳、未重打包。
2. 截图用本机 Chrome 158 无头模式 + CDP 设备模拟；375×812 是设备模拟尺寸，不是真机。挂载浏览器被沙箱挡在 host 回环外，无法直接访问 8788。
3. 未重打 NSIS/MSI，未安装到干净机；本轮只验 staging Web 客户端。
4. 生产 8787 PID 22776（启动于 16:30:36），`D:\Chatbot\app\src\ccp\web\index.html` 最后写入 19:11:09，均早于本轮 22:51 之后的操作；未触碰。
5. 临时 Chrome 配置目录 `_chrome3`（4.6 MB）因 Windows 文件锁未删除；无 chrome.exe 仍使用该 profile，重启后可删，不影响证据文件。
