# WebView2 安装失败 / 404 排查与打包（2026-11-28）

## 现象

- 目标机没有 WebView2 Runtime；
- 第一次安装失败；
- 关掉安装器后再启动程序，不再提示安装 WebView2；
- 程序显示 404。

## 根因

1. **安装器默认 `downloadBootstrapper`**
   `tauri.conf.json` 未显式配置 `bundle.windows.webviewInstallMode`，Tauri 2 默认是
   `downloadBootstrapper`：安装时临时下载 WebView2 Bootstrapper，**必须有网**。
   网络受限/下载 404 时安装直接失败。
2. **失败后没有“自动重试安装”**
   Tauri 安装器只在安装阶段处理 WebView2；关闭后直接双击 `chatbot-desktop.exe`
   不会再次触发 WebView2 安装。此时机器上要么没有 Runtime，要么是半装状态。
3. **404 不一定是 WebView2**
   本桌面端是**瘦客户端**：`main.rs` 探测 `127.0.0.1:8787`，通了就导航到
   `http://127.0.0.1:8787`。如果 8787 上跑的不是 Chatbot 控制面（或 `/` 返回 404），
   WebView 就会显示 404。旧逻辑只看端口是否 open，不校验对端是不是控制面。

## 修复

### 1. 离线安装包（推荐给无 WebView2 / 无外网环境）

> 本轮实际交付采用“应用包 + WebView2 官方离线安装器”的双文件离线版
> （`F:\Desktop\验证\Chatbot-v1.7.1\离线版\`），因为构建机访问微软 CDN 不稳定，
> Tauri `offlineInstaller` 下载反复重置。下面的 `-OfflineWebView` 仍保留，
> 供网络正常的构建机产出单文件离线 NSIS。

新增 `desktop/tauri.offline.conf.json`：

```json
{
  "bundle": {
    "windows": {
      "webviewInstallMode": { "type": "offlineInstaller", "silent": true }
    }
  }
}
```

构建：

```powershell
cd D:\Chatbot\staging\desktop
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1 -OfflineWebView
```

- 会把 WebView2 **离线安装器**嵌进 NSIS，安装时不需要外网；
- 安装包体积增加约 **127MB**（属预期）；
- 目标机若已装 WebView2，安装器会跳过。

### 2. 普通在线包（体积小）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

仍用 `downloadBootstrapper`，目标机必须能访问微软下载源。

### 3. 已经半装/失败过的机器

1. 控制面板卸载 `Chatbot`（NSIS 与 MSI 都卸）；
2. 删除残留 `C:\Users\<user>\AppData\Local\Chatbot`（只删这个目录，不要删 `D:\Chatbot`）；
3. 用 **offline 包**重新安装；
4. 如仍缺 WebView2，先手动装 Windows 的 **Evergreen Standalone Installer**，再装普通包。

### 4. 404 守卫（已改代码，需重编译桌面端）

`desktop/src-tauri/src/main.rs` 现在不是“端口 open 就跳”：

- 请求 `GET /api/system/info`；
- 必须 `HTTP 200` 且响应包含 `chatbot-cp`；
- 否则停留 splash，显示具体原因：
  - `8787 返回 HTTP 404，可能不是 Chatbot 控制面`
  - `8787 有服务但不是 Chatbot 控制面`
  - `控制面未启动或 8787 无响应`

`desktop/ui/index.html` 的 `showConnectError(message)` 会把原因显示在错误页。
这样即使 8787 被别的程序占用、或控制面没起，也不会再直接跳到 404。

## 验收

- 无 WebView2、断网的干净机：offline 包安装成功，程序能启动到 splash/控制台；
- 8787 未启动：splash 显示“控制面未启动”，不出现 404；
- 8787 被非 Chatbot 服务占用：splash 显示“不是 Chatbot 控制面”，不跳 404；
- 8787 正常：自动进入控制台；
- 普通在线包在可联网机器上仍可用。

## 注意

- 本次只改配置/脚本/Rust 启动守卫，**没有重新出包**；需要重打 `v1.7.1` 或补丁包后才会生效。
- 打包产物按业主规范放 `F:\Desktop\验证\Chatbot-vX.Y.Z\`。
