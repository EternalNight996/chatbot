# v1.5.0-rc.2 打包与安装报告

> 2026-11-25 20:30（UTC+8；20:35 文档更正）
> 执行：阿构（客户端与发版）
> 结论：**rc.2 的 exe/msi 已出包；MSI 在升级机上功能冒烟 PASS（About 1.5.0、调度台、pytest 0 failed）；NSIS 未验证；干净机默认 Program Files 路径未验证。MSI 是 perMachine 注册（ALLUSERS=1，HKLM 卸载项），本机落 `%LOCALAPPDATA%` 是旧 HKCU `InstallDir` 带入，不是 perUser。rc.2 只是 UAT 候选，发布闸门不打开。**

> 更正（20:35）：MSI 不是 perUser；Property 表 `ALLUSERS=1`，注册在 HKLM。`%LOCALAPPDATA%` 是旧 `HKCU\Software\eternal\Chatbot\InstallDir` 代入 `INSTALLDIR`。干净机默认 Program Files 未验证。两包 SHA256 不变。

## 一、产物（只放指定目录）

| 项 | 值 |
|---|---|
| 目录 | `D:\Chatbot\staging\desktop\dist-v1.5.0-rc2\` |
| NSIS | `Chatbot_1.5.0_x64-setup.exe`，2,013,710 B，SHA256 `B6573D9C617ABD5ACF434E5139E088192B58BC3CCC28A7A2552CBCD84D54C06B` |
| MSI | `Chatbot_1.5.0_x64_en-US.msi`，3,010,560 B，SHA256 `AD75C564088655FC4CA5D8D30C575F5AA15C375EC08D22027C3507490186A52A` |
| 校验 | `SHA256SUMS` 同目录 |
| 构建源 | 代码/构建源 commit `d543f6f`；tag `v1.5.0-rc.2` 已重指到其后的 **doc-only 更正提交**（仅文档，两包 SHA256 不变） |
| 构建命令 | `cd desktop; .\node_modules\.bin\tauri.cmd build`（config 同时含 nsis+msi） |

## 二、提交与 tag

- 代码/构建源 commit：`d543f6fbede86178c34fe81fd7c258487f97688c`，消息 `release(v150): rc.2 console baseline + fixed MSI product codes`。
- 文档更正 commit：本次 **doc-only** 提交（parent `d543f6f`；只含 CHANGELOG/报告/JSON，无代码、模板或构建配置变更）。
- annotated tag：`v1.5.0-rc.2` 已重指到该 doc-only 更正提交（本地，未 push）。
- 两包 SHA256 不变：`B6573D9C…D54C06B` / `AD75C564…86A52A`。
- 提交内容：控制台生产基线 + 法律门禁 + 调度台入口、`console-nav-snippet`、`tauri.conf.json`、`wix/main.wxs`、`CHANGELOG` rc.2、channel mount/测试。
- **未 push**；工作树只剩证据/构建产物未跟踪。

## 三、固定产品码（两次构建一致）

| 构建 | ProductCode | UpgradeCode |
|---|---|---|
| rc.2 build1（入 dist） | `{6F3C1E2A-9B7D-4C5E-8A21-3D4F5B6C7E80}` | `{234B8122-D306-539D-8DBB-AC8AC1093AF2}` |
| rc.2 build2（核对用） | `{6F3C1E2A-9B7D-4C5E-8A21-3D4F5B6C7E80}` | `{234B8122-D306-539D-8DBB-AC8AC1093AF2}` |

- `wix/main.wxs` 从 Tauri 默认模板提取，`<Product Id="*">` 改为固定 ProductCode；`<Package Id="*">` 保留随机 PackageCode。
- 配置：`bundle.windows.wix.upgradeCode` + `template`。
- 1.5.1 必须换新 ProductCode，UpgradeCode 保持不变。

## 四、MSI 功能冒烟（升级机 PASS；干净机未验证）

| 步骤 | 结果 | 证据 |
|---|---|---|
| 升级机功能安装（旧 InstallDir 存在） | exit 0，**12.85s**；`INSTALLDIR` 沿用旧 `HKCU\Software\eternal\Chatbot\InstallDir` → `%LOCALAPPDATA%\Chatbot`；MSI 为 **perMachine** 注册（ALLUSERS=1，HKLM `{6F3C1E2A-…}`）；**干净机默认 Program Files 路径未验证** | `install-clean2.log` |
| 首次门禁 | 出现 v2026-11-24-v1，勾选 + 姓名后可进入 | `01-rc2-legal-gate.png`、`02-rc2-signed.png` |
| 控制台 | “总览 · Chatbot 指挥台” | `03-rc2-console.png` |
| About | **`Chatbot 指挥台 · UI v1.5.0`** | `04-rc2-about.png` |
| 调度台 | 左侧入口 → `调度台 · CCP Channel`，`/channel/dispatch` 单端口 8788 | `05-rc2-dispatch.png` |
| 卸载 | exit 0，**8.08s**；目录/注册表清空 | `uninstall-clean.log` |

> 说明：8788 测试实例是隔离 mock 数据；页面头部仍显示生产基线硬编码的 `127.0.0.1:8787`，这是页面文案，不影响 8788 实际连接与 About 1.5.0。建议后续版本把该文案改为 `location.host`。

## 五、1.2.16 → 1.5.0 覆盖升级

| 项 | 结果 |
|---|---|
| 测试方式 | 用 1.2.16 旧目录/卸载项备份还原（`uninstall.exe`、`ccp\ccp.exe`、HKCU 1.2.16） |
| 安装 | rc.2 MSI exit 0，9.14s；**perMachine 注册**（HKLM 1.5.0）；`INSTALLDIR` 沿用旧 HKCU `InstallDir` → `%LOCALAPPDATA%\Chatbot` |
| 旧卸载项 | **HKCU `Chatbot` 1.2.16 残留** |
| 旧卸载器 | **旧 `uninstall.exe` 残留** |
| 卸载 | MSI exit 0，27.21s；新 HKLM 项移除；旧 HKCU/`uninstall.exe`/`ccp` 仍残留 |
| 清理 | 删 HKCU 旧项、删旧 `uninstall.exe`、清 `ccp\ccp.exe`/`_internal` |
| 缺口 | 备份里没有旧 `chatbot-desktop.exe`，这是“旧 1.2.16 目录/卸载项残留覆盖”测试；完整 1.2.16 安装包升级与干净机路径仍待补 |

证据：`rc2-upgrade-test.json`、`upgrade-install.log`、`upgrade-uninstall.log`。

## 六、pytest

`331 passed, 18 skipped, 2 warnings in 123.83s`，**0 failed**，exit 0。
证据：`pytest-summary.txt`、`..\RC2-PREFLIGHT\pytest-rc2.log`。

## 七、NSIS（BLOCKED，不算 PASS）

| 尝试 | 结果 |
|---|---|
| 直接 `/S`（继承会话 TEMP） | exit 2，`Error writing temporary file` |
| 固定 TEMP 后 `/S` | exit 0，但 Program Files 无落地 |
| SYSTEM 计划任务 `/S` | exit 2 |
| `RunAs` 提升 | 进程挂起，无落地 |
| 当前用户 `/IT` + HIGHEST 计划任务 `/S` | **exit 2**，Program Files 无落地、HKLM 无项 |
| 1.4.0 对照包 | 同样 exit 2 |

判定：本机是 DSH 低/中完整性会话，NSIS perMachine 安装器无法完成 Program Files 写入；**NSIS 安装链路未验证**。已备 `..\RC2-PREFLIGHT\verify-nsis-install.ps1` 与 `NSIS-VERIFY.md`，需在正常交互桌面或 CI 跑 `/S` + 核对 Program Files/HKLM，并跑 14/14 smoke；未过不算 PASS。

## 八、边界

- 生产 `D:\Chatbot\app`、8787（PID 22776）、`D:\Chatbot\data` 未动。
- 未 push、未发布；rc.2 只本地出包。
- 测试安装已卸载；本机 1.2.16 已从 `D:\Chatbot\work\va1216\pkg-extract` 还原：`chatbot-desktop.exe` SHA256 `904F5D064CBC8B1D11449BBDC17B3B4129CFAEBFD1DBE7F5C885804CEE712B7F`、`ccp\ccp.exe` SHA256 `D35F7536332DEDFCA9DBB42C3743431CEFF3D9A67A770A8FF4C3136D7F6A71E9`；HKCU 1.2.16 卸载项与桌面快捷方式已恢复。`C:\Program Files\Chatbot` 不存在。
- 旧 rc.1 两包在 `dist-v1.5.0-rc1-void`，已作废。

## 九、未达成/下一步

1. **NSIS 未验证**：本机不再运行 NSIS；需正常交互桌面或 CI 跑 `/S` + 核对 Program Files/HKLM，并跑 14/14 smoke；未过不算 PASS。
2. **干净机 Program Files 路径未验证**：本机只验证了旧 `InstallDir` 带入 AppData 的升级机路径。
3. **完整 1.2.16 安装包升级**：当前无该安装包，只有目录/卸载项残留覆盖；正式前补。
4. 未签名：内部发布需在说明标注 SmartScreen；证书由 CEO 定。
5. **rc.2 只是 UAT 候选，发布闸门不打开**；等阿策四项闸门终验。
