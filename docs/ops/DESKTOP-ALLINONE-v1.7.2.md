# v1.7.2 客户端 all-in-one（控制面 + memory-eternal）

## 组成

- Tauri 客户端：`chatbot-desktop.exe`
- 控制面 sidecar：`ccp\ccp.exe`（PyInstaller，v1.7.2）
- 记忆引擎：`memory-eternal\`（原版 0.55.5：`node.exe` + `lib` + `web` + `node_modules` + `assets`）
- 资源总量：约 272MB（安装后）；安装包 63.66MiB

## 启动顺序

1. 客户端启动时先探活 `127.0.0.1:18792`；未活则用内置 `node.exe` 启动原版 memory-eternal，vault 为
   `%LOCALAPPDATA%\com.eternal.chatbot\memory-eternal`，DB `chatbot-memory.db`。
2. 再探活控制面 `127.0.0.1:18787`；未活则启动内置 `ccp.exe`，数据为
   `%LOCALAPPDATA%\com.eternal.chatbot\control-plane\ccp.db`，并注入 memory-eternal 环境。
3. 客户端导航到 `http://127.0.0.1:18787`。
4. 退出客户端时停止它自己拉起的 sidecar；已有外部服务不杀。

专用端口：控制面 **18787**、记忆 **18792**；不占用生产 8787/3000。

## 资源路径

Tauri 资源在安装目录（例如 `C:\Program Files\Chatbot`）根下：

```text
ccp\ccp.exe
memory-eternal\node.exe
memory-eternal\lib\web.js
memory-eternal\web\
memory-eternal\node_modules\
memory-eternal\assets\
```

## 打包命令

```powershell
# 1) 重建控制面 sidecar（PyInstaller）
cd D:\Chatbot\staging\desktop
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-sidecar.ps1
# 复制 desktop\dist\ccp -> src-tauri\resources\ccp

# 2) 准备 memory-eternal 资源
#    node.exe / lib / web / node_modules / assets / package.json
#    放到 src-tauri\resources\memory-eternal

# 3) 出 NSIS
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

`src-tauri\resources\memory-eternal` 已在 `.gitignore`，避免 198MB 二进制入库。

## 验证

- 安装包：`Chatbot_1.7.2_x64-setup.exe` 66,747,473 B，FileVersion 1.7.2。
- 7z 解包：272,678,348 B；`ccp.exe` 1.7.2；`memory-eternal\node.exe` 92,825,416 B。
- 解包后以默认 URL 启动：客户端拉起 `ccp.exe` 到 18787，`/api/system/info` = 1.7.2。
- 清空 18792 后启动解包客户端：内置 node 成功拉起 18792，DB =
  `%LOCALAPPDATA%\com.eternal.chatbot\memory-eternal\chatbot-memory.db`，cards=0。
- 已有 18792 服务时客户端跳过内置记忆引擎，不抢端口。
- `/memory-eternal` 302 → 18792 原版 UI。

## 注意

- 客户端专用 18787，不会覆盖现有 8787 生产控制面。
- 如果 18787 已被另一个 Chatbot 占用，客户端会复用它（无法强制换端口；可用 `CCP_DESKTOP_URL` 覆盖）。
- 静默安装需要显式 `/D=<安装目录>`；仅 `/S` 在当前机器上没有实际落盘。
- 上游 memory-eternal 源码未改；只打包原版运行文件。
