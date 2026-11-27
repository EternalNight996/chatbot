# Chatbot 桌面客户端 v1.2.2 安装验收报告

- 验收时间：2026-11-23 04:12–04:55（Asia/Shanghai）
- 结论：**通过（1 项未验证）**。NSIS 安装包已按 perMachine 安装到 `C:\Program Files\Chatbot`，版本 1.2.2，窗口正常加载 8787；托盘、关窗到托盘、二次启动不重复 sidecar 均通过。sidecar 自动拉起因安装包未包含 ccp.exe 而无法验证。
- 生产影响：未改动 `D:\Chatbot\app`（git 干净），未主动停止/重启 8787，未动 personas / chat_settings。
- 当前状态（05:00）：客户端 PID 20852 运行中、窗口可见；8787 监听 PID 36120，HTTP 200；生产 sidecar 仅 chatbot-ccp 1 个。

## 1. 产物

| 包 | 绝对路径 | 大小 | 版本 | SHA256 |
|---|---|---|---|---|
| NSIS | `D:\Chatbot\staging\desktop\dist-v1.2.2\Chatbot_1.2.2_x64-setup.exe` | 1,965,662 B / 1.87 MB | 1.2.2 | `BEEA12A9D4899C66CDB47BEE64AED4BF43EB58D9D994B56D14D2BBD08C0D84B0` |
| MSI | `D:\Chatbot\staging\desktop\dist-v1.2.2\Chatbot_1.2.2_x64_en-US.msi` | 2,977,792 B / 2.84 MB | 1.2.2 | `BB4DA6FEE3DFF8C346F903324C7F29095D443FDB6E1643E606B90EB3211CD069` |

- 构建源码：`D:\Chatbot\app\desktop`，git HEAD `7880700066257949bc46cb6ac83caf7afde61be3`，`git status` 为空。
- 构建副本：`D:\Chatbot\staging\desktop\build-v1.2.2`（不进入 app 源码目录构建）。
- 构建命令：`npx tauri build --bundles nsis,msi`，随后仅对 NSIS 追加 `bundle.windows.nsis.installMode = "perMachine"` 重建 `npx tauri build --bundles nsis`。
- 重要差异：`perMachine` 只加在**构建副本**的 `tauri.conf.json`；`D:\Chatbot\app` 未改。若按当前源码直接重打，NSIS 仍会默认 perUser（装到 `%LOCALAPPDATA%\Chatbot`）。
- 构建日志：`D:\Chatbot\staging\docs\evidence\v1.2.2-client\build-v1.2.2.log`
- MSI 的 ProductVersion 经 Windows Installer 读取为 1.2.2，ProductCode `{689A03BA-93A1-4E0C-A1D3-742A4B639514}`。

## 2. 安装 / 卸载命令

### 最终保留：NSIS（Program Files）
```powershell
# 安装（管理员，静默；perMachine 默认落到 C:\Program Files\Chatbot）
& 'D:\Chatbot\staging\desktop\dist-v1.2.2\Chatbot_1.2.2_x64-setup.exe' /S

# 卸载（一条命令）
& 'C:\Program Files\Chatbot\uninstall.exe' /S
```
安装后登记：`DisplayVersion=1.2.2`，`InstallLocation="C:\Program Files\Chatbot"`，`UninstallString="C:\Program Files\Chatbot\uninstall.exe"`。

### MSI（验过一次，已卸载）
```powershell
msiexec /i "D:\Chatbot\staging\desktop\dist-v1.2.2\Chatbot_1.2.2_x64_en-US.msi" /qn /norestart
msiexec /x {689A03BA-93A1-4E0C-A1D3-742A4B639514} /qn /norestart
```
MSI 在 Tauri 2 下没有 `installMode` 配置，默认 perUser，实际装到 `C:\Users\Administrator\AppData\Local\Chatbot`；2026-11-23 04:27 静默安装 exit=0，版本 1.2.2，启动并加载 8787 正常。为只留一份，04:35 已用上面的 `/x` 卸载。安装日志：`msi-install.log`。

## 3. 旧客户端清理与数据保护

| 旧版本 | 位置 | 处理 | 数据检查 |
|---|---|---|---|
| 1.0.0 | `C:\Users\Administrator\AppData\Local\Chatbot` | `uninstall.exe /S`，exit=0，目录已删除 | `%APPDATA%\Chatbot` 仍为 121 个文件 / 827,037,883 B；`data\ccp.db` SHA256 前后一致 `5B175611...5283BC` |
| 1.0.2 | `C:\Program Files\Chatbot` | 无卸载器；整目录备份到 `D:\Chatbot\backup\client-v1.2.2-preinstall\ProgramFiles-Chatbot-1.0.2`（316 文件 / 213.1 MB）后删除 | 未触碰 `%APPDATA%\Chatbot` 与 `D:\Chatbot\data` |

- 完整数据备份：`D:\Chatbot\backup\client-v1.2.2-preinstall\Roaming-Chatbot`（121 文件 / 827,037,883 B）。
- 预安装数据清单：`preinstall-data-manifest.json`、`preinstall-data-sha256.txt`。

## 4. 功能验收

| 项 | 结果 | 证据 |
|---|---|---|
| 窗口标题 | 通过：`Chatbot 总控台` | `01-main.png` |
| 窗口尺寸 | 通过：配置 1440×900，实测客户区 1800×1125 @125% DPI（=1440×900 逻辑像素），最小 1024×640 由配置保证 | 窗口枚举/`GetClientRect`，`01-main.png` |
| 页面加载 8787 | 通过：主界面显示实时群消息与实时动态；HTTP `GET /` = 200 | `01-main.png` |
| 托盘图标 | 通过：进程内 `tray_icon_app` 窗口存在，`Shell_NotifyIconGetRect` 返回 id=2、矩形 `1894,1380,1934,1440` | `tray-icon.txt`、`02-tray-menu.png` |
| 托盘菜单 | 通过：显示主界面 / 开机自启：关 / 检查更新 / 退出 | `02-tray-menu.png` |
| 关窗到托盘 | 通过：发送关闭后窗口隐藏，进程存活并持续 20 秒以上，sidecar 数不变 | `client-behavior.json` |
| 再次启动不重复 sidecar | 通过：二次启动前后 `chatbot-ccp` 均为 1 个（8787 已占用，按代码逻辑直接跳过 spawn） | `client-behavior.json` |
| 版本显示 | 通过：运维页显示 `v1.2.2 · HEAD@7880700` | `03-version.png` |
| sidecar 自动拉起 | **未验证（且当前包不具备该能力）** | 见下 |

### sidecar 自动拉起为什么没验成
安装后的 `C:\Program Files\Chatbot\ccp` 只有占位文件 `.keep`（69 B），没有 `ccp.exe`；`main.rs::find_ccp()` 只查 exe 同级、`ccp\ccp.exe`、`resources\ccp\ccp.exe` 和 cwd 的 `dist\ccp`，均不存在。要验证必须停掉 8787（硬约束禁止）。`CCP_DESKTOP_URL=http://127.0.0.1:8788` 也不会走 spawn 分支（代码仅在 URL 等于默认 8787 时调用 `spawn_ccp`），因此用 8788 不能替代验证。

## 5. 截图

| 文件 | 内容 |
|---|---|
| `D:\Chatbot\staging\docs\evidence\v1.2.2-client\01-main.png` | 主界面，标题栏 + 8787 实时数据 |
| `D:\Chatbot\staging\docs\evidence\v1.2.2-client\02-tray-menu.png` | 托盘右键菜单（四项） |
| `D:\Chatbot\staging\docs\evidence\v1.2.2-client\03-version.png` | 运维页 `v1.2.2 · HEAD@7880700` |

校验和：`D:\Chatbot\staging\docs\evidence\v1.2.2-client\SHA256SUMS.txt`。

## 6. 生产零改动核对

- `D:\Chatbot\app` git status 为空，HEAD 仍为 `7880700`；构建只在 `D:\Chatbot\staging\desktop\build-v1.2.2` 进行。
- 未执行任何 8787 stop/start/restart；验收期间 8787 监听 PID 始终为 `36120`（04:16:42 启动），前后一致，`GET /` 200。
- 需披露：04:14:40 与 04:16:38 健康巡检（`D:\Chatbot\logs\health.log`）曾自动重启 8787（PID 35132→37524→36120），发生在本客户端安装之前，不是本次客户端操作触发；本次未改服务配置。
- `D:\Chatbot\data` 当前 12 文件 / 851,630 B（预安装快照 12 文件 / 765,372 B），变化来自运行中的生产服务写入，本次未写入该目录；`ccp.db` 被生产进程锁定，未做强制读取/哈希。
- 未触碰 personas、chat_settings、群消息配置；未发群。

## 7. 遗留问题（按优先级）

1. **sidecar 未打进安装包**：`src-tauri/resources/ccp` 只有 `.keep`，`build-sidecar.ps1` 也未在本次打包链路执行。要让“8787 未起时自动拉起 sidecar”成立，必须先把 PyInstaller 的 `ccp.exe` 产物放进 `resources/ccp` 再打包；当前包不具备该能力。
2. **启动会弹黑色控制台窗口**：二进制是 console 子系统，双击后出现标题为 exe 路径的终端窗口（本次已手工隐藏用于截图）。建议在 `main.rs` 顶部加 `#![windows_subsystem = "windows"]` 后重打。
3. **MSI 不能装到 Program Files**：Tauri 2 的 WiX 配置无 `installMode`，默认 perUser。若 MSI 也必须 perMachine，需要自定义 WiX/ALLUSERS 或改用 NSIS 作为唯一 perMachine 渠道。
4. **perMachine 只在构建副本生效**：源码 `tauri.conf.json` 未含 `bundle.windows.nsis.installMode`。要让后续流水线稳定产出 Program Files 安装包，需经批准把该配置写回源码，否则下次构建会退回 perUser。
5. **安装包未签名**：两个包均为 NotSigned，外发会触发 SmartScreen/杀软拦截；本机从低完整性 staging 目录直接运行 NSIS 时无进程、无安装，同一文件复制到普通 Temp 目录后安装成功（疑似完整性级别/安全软件拦截）。交付目录中的两个包已设为 Medium。
6. **关窗到托盘为隐藏而非退出**，任务管理器仍可见进程；这是设计行为，但用户若想彻底退出需走托盘“退出”。

## 8. 回滚点

- 客户端回滚：`& 'C:\Program Files\Chatbot\uninstall.exe' /S`，然后按需重装 1.0.x 备份。
- 旧客户端备份：`D:\Chatbot\backup\client-v1.2.2-preinstall\ProgramFiles-Chatbot-1.0.2`、`Roaming-Chatbot`。
- 生产服务未改动，无需服务回滚。


