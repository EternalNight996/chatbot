# Chatbot 桌面客户端 v1.2.3 返工验收报告

- 时间：2026-11-23 04:51–05:04（Asia/Shanghai）
- 结论：**返工完成**。受维护源码已固化 perMachine / PE GUI / 本地 splash 离线错误页；1.2.3 NSIS 已覆盖安装到 `C:\Program Files\Chatbot` 并逐项通过；`%APPDATA%\Chatbot\data\ccp.db` 哈希全程不变。
- 边界：本轮只发 NSIS；1.2.2 两个包原样保留；客户端仍是瘦客户端，不自带控制面。

## 1. 源码返工（只改 D:\Chatbot\staging\desktop）

| 文件 | 行号 | 改动 |
|---|---|---|
| `src-tauri/tauri.conf.json` | 4 | `version` = `1.2.3` |
| 同上 | 17 | 窗口 URL 改为本地 `index.html`（不再直连 8787） |
| 同上 | 27-28 | `targets` 只保留 `nsis` |
| 同上 | 31-32 | `bundle.windows.nsis.installMode` = `perMachine` |
| `src-tauri/src/main.rs` | 5 | `#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]` |
| 同上 | 57-73 | `probe_and_navigate()`：本地 splash → 探测端口 → 通了 `navigate`；不通每 2 秒调用 `showConnectError()`，继续探测 |
| 同上 | 132 | `main()` 启动探测线程；sidecar spawn / find_ccp / data_dir / 退出回收逻辑已删除 |
| `src-tauri/Cargo.toml` | 3 | `version` = `1.2.3` |
| `ui/index.html` | 78 | 错误标题“控制面未启动或 8787 无响应” |
| 同上 | 80 | “重试”按钮 |
| 同上 | 91-101 | `window.showConnectError()` 与重试处理（重载本地 splash，后台继续探测） |
| `scripts/build.ps1` | 13,26 | 版本一致性校验（package/conf/cargo 均 1.2.3）+ 仅 `npx tauri build --bundles nsis`，不再构建/拷贝 sidecar |
| `README.md` | 5-9,35,58 | 写明瘦客户端边界：不打包/不拉起 sidecar、不自带数据库、v1.3.0 再设计自带控制面 |

校验：`tauri.conf.json` 可被 `ConvertFrom-Json` 解析；三处版本均为 1.2.3（package.json 4 行、tauri.conf.json 4 行、Cargo.toml 3 行）。

## 2. 构建产物

| 项 | 值 |
|---|---|
| 路径 | `D:\Chatbot\staging\desktop\dist-v1.2.3\Chatbot_1.2.3_x64-setup.exe` |
| 大小 | 1,962,496 B / 1.87 MB |
| 版本 | 1.2.3 |
| SHA256 | `40573DCCD4A1B31DD2A06519EA370F5AD03CFC708CB10916A9073E4F760CD2A8` |
| 构建命令 | `cd D:\Chatbot\staging\desktop; npx tauri build --bundles nsis`（等价于 `.\scripts\build.ps1`） |
| 构建日志 | `build-v1.2.3.log`；`Finished 1 bundle ... Chatbot_1.2.3_x64-setup.exe (1.87 MiB)` |
| NSIS 脚本 | `!define INSTALLMODE "perMachine"` |

本轮**没有**生成 1.2.3 MSI；`dist-v1.2.2` 中的 NSIS/MSI 原样保留。

## 3. PE subsystem

`pe-subsystem.txt` 实测：

- release `src-tauri\target\release\chatbot-desktop.exe`：version=1.2.3，PE32+，**subsystem=2**（WINDOWS_GUI），8,900,608 B。
- 安装后 `C:\Program Files\Chatbot\chatbot-desktop.exe`：version=1.2.3，**subsystem=2**，同样 8,900,608 B。
- 对照：升级前的 1.2.2 安装 exe subsystem=3（CONSOLE）。

以 `explorer.exe`（ShellExecute，等同双击）启动后，`launch-check.txt` 记录：client PID 27404、窗口可见、**visible_console_windows=0**。测试早期用 `cmd /c start` 留下过一个标题为 `管理员: C:\Program Files\Chatbot\chatbot-desktop.exe` 的终端窗口（owner 为 WindowsTerminal PID 13316，不是客户端进程），已隐藏；PE=2 与双击验证均证明 1.2.3 自身不再弹黑框。

## 4. 安装 / 卸载 / 数据

### 覆盖安装 1.2.2 → 1.2.3
```powershell
& 'D:\Chatbot\staging\desktop\dist-v1.2.3\Chatbot_1.2.3_x64-setup.exe' /S
```
- 安装前 1.2.2，安装后 1.2.3；`C:\Program Files\Chatbot`，注册表 `DisplayVersion=1.2.3`。
- `%APPDATA%\Chatbot\data\ccp.db` 安装前后 SHA256 均为 `5B17561153514D726CD0B3E35AFDA8B2F82AE3595E4608EA5A1AFBFDFA5283BC`。
- 日志：`install-1.2.3.log`。

### 卸载 /S
```powershell
& 'C:\Program Files\Chatbot\uninstall.exe' /S
```
- exit=0，`C:\Program Files\Chatbot` 已删除，注册表条目已清除。
- `ccp.db` 卸载后哈希不变。
- 日志：`uninstall-1.2.3.log`。

### 重装 1.2.3（最终状态）
- 重新安装 1.2.3，PE subsystem=2，注册表 1.2.3，`ccp.db` 哈希仍为 `5B175611...5283BC`。
- 最终客户端 PID 27404 运行中（窗口可见），生产 8787 HTTP 200。

## 5. 逐项验收

| 项 | 结果 | 证据 |
|---|---|---|
| 源码 conf perMachine + 版本 1.2.3 | 通过 | `tauri.conf.json` 4/27-32；JSON 解析 OK |
| release PE subsystem=2 | 通过 | `pe-subsystem.txt`：2；旧 1.2.2=3 |
| 双击无黑框 | 通过 | `launch-check.txt` console_windows=0；`05-desktop-no-console.png` |
| 版本 1.2.3 | 通过 | release/安装 exe VersionInfo=1.2.3；注册表 1.2.3 |
| 加载 8787 | 通过 | `01-main.png` 实时群消息；`GET /`=200 |
| 托盘四项 | 通过 | `02-tray-menu.png`：显示主界面/开机自启：关/检查更新/退出 |
| 关窗到托盘 | 通过 | `client-behavior.json`：2/5/10/20s 均 alive，窗口 hidden |
| 二次启动不重复 sidecar | 通过 | ccp 1 → 1；第二实例已停止 |
| 卸载 /S 干净 | 通过 | exit=0，目录/注册表清空，数据哈希不变 |
| 旧数据 hash 不变 | 通过 | 安装/卸载/重装三次均为 `5B175611...5283BC` |

## 6. 离线错误页

- `8788` 初次检查时被 PID 33804（python）占用，未直接杀；该端口在 05:03 释放后，按指令用真正的空端口 `8788` 重测。
- 启动：`$env:CCP_DESKTOP_URL='http://127.0.0.1:8788'; Start-Process 'C:\Program Files\Chatbot\chatbot-desktop.exe'`
- 结果：**1.52 秒**内出现可读错误页，标题“控制面未启动或 8787 无响应”，提示计划任务 `Chatbot-QD-Start` / `D:\Chatbot\app`，含“重试”按钮；UIA 找到按钮并点击成功（点击后进程仍存活）。
- 截图：`04-offline-error.png`。
- 说明：错误页文案固定写 8787（产品默认端口）；本次用 8788 模拟端口不可用。

## 7. 生产影响 / 8787 PID 披露

- 未改 `D:\Chatbot\app`（git status 为空）；未写 `D:\Chatbot\data`；未发群；未动 personas/chat_settings。
- 客户端全程未启动 sidecar；生产 `chatbot-ccp` 始终只有 1 个（PID 27408）。
- **8787 PID 不是 36120**：现有健康巡检在 `04:54:29` 判定 down，`04:54:45` 启动新进程 `pid=27408 version=1.2.2`（`health.log`/`service.log`），这发生在 1.2.3 安装（04:55:10）之前；我没有执行 stop/start/restart 8787。04:54:29 正处于 1.2.3 构建窗口（构建约 04:53:37–04:54:34），不能排除构建负载导致健康检查超时；客户端安装/卸载命令本身未操作 8787。之后 8787 一直 HTTP 200，05:00:24 巡检记录 stable。
- 如需严格保持 36120，需另查巡检为何在 04:54 判定 down；本轮客户端返工未触碰该服务。

## 8. 产物与 1.2.2 回滚

- 1.2.3 NSIS：`D:\Chatbot\staging\desktop\dist-v1.2.3\Chatbot_1.2.3_x64-setup.exe`，SHA256 `40573DCC...CD2A8`。
- 1.2.2 回滚包（保留）：
  - `dist-v1.2.2\Chatbot_1.2.2_x64-setup.exe`（1,965,662 B，SHA256 `BEEA12A9...84B0`）
  - `dist-v1.2.2\Chatbot_1.2.2_x64_en-US.msi`（2,977,792 B，SHA256 `BB4DA6FE...D069`，perUser）
- 回滚：`& 'C:\Program Files\Chatbot\uninstall.exe' /S`，再运行 1.2.2 NSIS `/S`。

## 9. 边界与遗留

1. **sidecar 本轮不打包**：安装后 `C:\Program Files\Chatbot\ccp` 只有 `.keep`（69 B），无 `ccp.exe`；源码已移除 spawn 调用。README 第 5-9、35、58 行写明“不自带控制面”，v1.3.0 再定数据目录/端口冲突/计划任务共存。
2. **8788 初测被占用**：05:03 释放后已用 8788 完成复验（1.52s）；初次测试未杀 PID 33804。
3. **8787 巡检重启**：36120 在 04:54:45 被外部巡检替换为 27408；不是本次客户端操作，但导致“保持 36120”未能字面满足。
4. **客户端 UI 不显示客户端版本**：版本证据使用 PE VersionInfo + 注册表；生产 8787 的运维页仍显示服务端 v1.2.2，与客户端 1.2.3 不同属正常。
5. **MSI 未发**：Tauri 2 WiX 默认 perUser，1.2.3 只出 NSIS；1.2.2 MSI 仅作历史回滚保留。

## 10. 证据清单

- `01-main.png`（`418D64D9...F885`）
- `02-tray-menu.png`（`B63E162F...EACB`）
- `04-offline-error.png`（`C0AA27F0...455A`）
- `05-desktop-no-console.png`（`73D84C61...ECD8`）
- `pe-subsystem.txt`、`pe-check-v1.2.3.json`
- `install-1.2.3.log`、`uninstall-1.2.3.log`
- `data-hash-before.txt`、`data-hash-after-install.txt`、`data-hash-after.txt`
- `offline-test.txt`、`client-behavior.json`、`launch-check.txt`、`tray-icon.txt`
- `build-v1.2.3.log`
- `SHA256SUMS.txt`




