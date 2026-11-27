# v1.5.0 RC1 安装包构建与安装冒烟报告

> **状态：HOLD / 仅作 RC1 记录（2026-11-25 19:35 起，RC1 不作为发布候选）**
> 原因：主控制台无调度台入口；channel 页仅由 8790 独立提供；安装包不启动 8790、也没有 `/dispatch` 路由；title/rail/About 仍是 v1.4.0。
> 下一步：阿拓完成单端口 `/channel/dispatch` 合并后，补控制台导航入口、title 改 1.5.0，重打 rc.2 并重新做安装冒烟。
>
> **更正（2026-11-25 20:35）**：本文早期把 MSI 写成 **perUser**，事实错误。MSI Property 表是 `ALLUSERS=1`，按 **perMachine** 注册（HKLM 卸载项）；落到 `%LOCALAPPDATA%` 是旧 `HKCU\Software\eternal\Chatbot\InstallDir` 代入 `INSTALLDIR`。干净机默认 Program Files 路径未验证。下文相关表述已按此更正，RC1 结论仍为 HOLD/作废。
>
> 时间：2026-11-25 19:35（UTC+8）
> 执行：阿构（客户端与发版）
> 范围：只动 `D:\Chatbot\staging` 与构建 worktree；生产 `D:\Chatbot\app`、8787、`D:\Chatbot\data\ccp.db` 零改动；未 commit / 未 push / 未发版。

## 结论

**两个安装包已产出并记录 SHA256；MSI 在干净配置下完成“安装 → 法律门禁 → 签署 → 控制台 → 卸载”全流程，有截图与 MSI 日志。NSIS exe 已产出，但本机无法完成安装验证（安装器需要交互桌面，且继承的 TEMP 无效），按“未验证”上报，不冒充 PASS。**

- **重要基线异常**：任务给的 `eb6b345` 在 18:35 被 `c166db5`（版本号 bump 到 1.5.0）覆盖为 tag `v1.5.0-rc.1` 的目标，18:36 又出现 `aebcf4b`（UAT 清单）。`eb6b345` 的源码版本仍是 **1.4.0**；若从它直接打 1.5.0 包，会出现“安装包 1.5.0、源码 1.4.0”的错配。最终产物从 **tag 当前目标 `c166db5`** 构建（`__version__=1.5.0`，控制台读回 tag `v1.5.0-rc.1` / 提交 `c166db5`）。
- **产物**：
  - NSIS：`D:\Chatbot\staging\desktop\dist-v1.5.0\Chatbot_1.5.0_x64-setup.exe`，2,010,560 B，`85359110669791640BD837F30DC12AA5D8692ED6F0BD52C510D510FB8A74F2C3`
  - MSI：`D:\Chatbot\staging\desktop\dist-v1.5.0\Chatbot_1.5.0_x64_en-US.msi`，3,010,560 B，`7212ECDF413F374FB7BB31DC310C33D9B88A25F706875F461CB0032515B603E6`
- **MSI 冒烟**：安装 1.09s、门禁签署→控制台 0.49s、卸载 7.11s；退出码全 0；门禁版本 `v2026-11-24-v1`；控制台显示 `127.0.0.1:8796`、版本 1.5.0。**但 About 验收在 tag 原样下是 FAIL（显示 `UI v1.4.0`）**；加 5 处版本字符串补丁后 About 显示 `UI v1.5.0`，补丁未提交，见第六节。
- **NSIS 冒烟**：向导能打开到 Welcome / Choose Install Location / Installing；本机静默安装报 `Error writing temporary file`，SYSTEM 下退出码 2；1.4.0 对照包同样退出码 2。判定为**构建机环境限制**，未完成安装，需在正常交互桌面/CI runner 复验。

## 一、基线核对与 tag 漂移

| 时间（11-25） | 事件 | 证据 |
|---|---|---|
| 18:32:17 | `eb6b345` “freeze RC1” 提交；当时 HEAD 与 tag 都指向它 | `git show -s eb6b345`；开工时 `git describe --tags --exact-match` = `v1.5.0-rc.1` |
| 18:34:40 | 第一轮构建开始（HEAD 仍为 eb6b345） | `build-v1.5.0.log` 首行 |
| 18:35:25 | `c166db5` “chore(release): bump to v1.5.0 and add changelog”；tag 对象 `866e327` 移到该提交 | `git show -s c166db5`；`git show-ref --tags` |
| 18:36:32 | `aebcf4b` “docs(ops): add v1.5.0 UAT checklist for RC1”；staging HEAD 移到该提交 | `git show -s aebcf4b` |
| 18:58 / 19:13 / 19:17 | 三次重建（eb6b345 覆盖版、eb6b345 原版、c166db5 最终版） | `build-rc1-*.log` |

**版本事实**：`eb6b345` 的 `src/ccp/__init__.py` = `1.4.0`；`c166db5` = `1.5.0`。但 `c166db5` 只把 `index.html` 的 `<meta name="app-version">` 改成 1.5.0，title、CSS 注释、侧栏 `rail-ver`、About 文案仍是 `v1.4.0`（5 处）；装完 About 会显示 1.4.0。
**决策**：以 tag 当前目标 `c166db5` 作为发布基线，避免把 1.4.0 源码标成 1.5.0；`eb6b345` 仅作为“冻结点”记录，不作为最终产物来源。**这是对任务书 `eb6b345` 的显式偏离，原因如上。**

## 二、最终产物

| 项 | 值 |
|---|---|
| 构建提交 | `c166db5cd5028cd74cf9a5993598ea642c1d12e0` |
| tag | `v1.5.0-rc.1`（tag 当前目标） |
| 版本 | PE / MSI = 1.5.0；控制台 meta=1.5.0，但 About/侧栏在 tag 原样下为 1.4.0（见第四节） |
| NSIS | 2,010,560 B；SHA256 `85359110669791640BD837F30DC12AA5D8692ED6F0BD52C510D510FB8A74F2C3` |
| MSI | 3,010,560 B；SHA256 `7212ECDF413F374FB7BB31DC310C33D9B88A25F706875F461CB0032515B603E6` |
| 目录 | `D:\Chatbot\staging\desktop\dist-v1.5.0\` |
| SHA256SUMS | 同目录，格式 `<hash>  <filename>` |

## 三、构建

- 版本覆盖：`desktop\tauri.v1.5.0.build.json`（未跟踪，不提交）
  ```json
  { "version": "1.5.0", "bundle": { "targets": ["nsis", "msi"] } }
  ```
- 命令：
  ```powershell
  cd D:\Chatbot\staging-rc1-build\desktop
  .\node_modules\.bin\tauri.cmd build --config tauri.v1.5.0.build.json
  ```
- 关键处理：`desktop\src-tauri\resources\ccp` 里残留上一版 1.4.0 sidecar（`ccp.exe` 11 MB + `_internal`，合计约 50 MB），已整体移到 `desktop\build-artifacts\ccp-1.4.0-20261125-183421`，按瘦客户端约定只保留 `.keep`。否则会把旧后端打进 1.5.0 包（1.4.0 包 23.6 MB 就是因为它带了 sidecar）。
- 工具链：tauri-cli 2.12.6、Rust 1.100、Node 24.19、WiX 3.14.1、NSIS 3.13（Tauri 缓存）。
- 构建日志：`desktop\build-rc1-c166db5.log`；MSI 需完整权限（WiX Light 在低完整性令牌下报 `LGHT0001`），TEMP 固定到 `desktop\build-artifacts\temp`。
- 说明：这是**瘦客户端**，安装包不内置控制面；客户端默认连 `127.0.0.1:8787`，冒烟用 `CCP_DESKTOP_URL=http://127.0.0.1:8796` 指向隔离控制面。

## 四、MSI 安装冒烟（干净配置）

| 步骤 | 结果 | 证据 |
|---|---|---|
| 基线 | 无任何 Chatbot 安装；旧 1.2.16 残留已备份后清理 | `pre-install.json`；备份 `build-artifacts\chatbot-appdata-20261125-185428` |
| 安装 | `msiexec /i ... /qn`，exit 0，**1.09s**（本轮） | `msi-install-about.log` |
| 安装落地 | `%LOCALAPPDATA%\Chatbot\chatbot-desktop.exe` 8,919,040 B，版本 1.5.0 | 同上 |
| 首次启动 | 全新 `WEBVIEW2_USER_DATA_FOLDER`，连 8796 | `launch-app-rc1-final.cmd` |
| 法律门禁 | 出现“法律声明与使用承诺 v2026-11-24-v1”，勾选框 + 签署输入 + 同意/拒绝 | `40-final-legal-gate.png` |
| 勾选+签署 | 勾选后输入可用；填 `Agou Final 1.5.` 后“同意并进入”变为可用 | `41-final-signed.png` |
| 进入控制台 | 点击后 **0.49s** 门禁消失；标题“总览 · Chatbot 指挥台”；“控制面在线 127.0.0.1:8796”；版本 1.5.0 | `43-final-console.png` |
| 持久化 | 之前一轮已验证：重启后不再弹门禁，直接进控制台 | `05-console-after-restart.png` |
| 关于页（c166db5 原样） | 显示 `Chatbot 指挥台 · UI v1.4.0`，**FAIL** | `54-about-before-patch.png` |
| 关于页（仅 5 处版本字符串补丁后） | 显示 `Chatbot 指挥台 · UI v1.5.0`，PASS | `55-about-after-patch.png`；`ui-version-fix.patch` |
| 卸载 | `msiexec /x ... /qn`，exit 0，**7.11s**；目录/注册表清空 | `msi-uninstall-about.log` |

> 说明：MSI 是 **perMachine 注册**（`ALLUSERS=1`，HKLM 卸载项），不是 perUser；本轮落 `%LOCALAPPDATA%\Chatbot` 是旧 `HKCU\Software\eternal\Chatbot\InstallDir` 代入 `INSTALLDIR`。本轮先清掉了旧 1.2.16 同目录安装，因此是“旧路径覆盖”，不是干净机 Program Files 验证；旧目录与卸载项已备份到 `build-artifacts`。

## 五、NSIS 安装（未验证，失败项）

| 尝试 | 结果 |
|---|---|
| 向导启动 | 能正常打开：`Welcome to Chatbot Setup` → `Choose Install Location` → `Installing` |
| 静默 `/S`（继承会话 TEMP） | 退出码 2；弹窗原文：`Error writing temporary file. Make sure your temp folder is valid.` |
| 固定有效 TEMP 后 `/S` | 退出码 0，但 `C:\Program Files\Chatbot` 未创建、注册表无项 |
| SYSTEM 计划任务 `/S` | 退出码 2；`Show details` 停在 `Output folder: C:\Program Files\Chatbot`，无文件 |
| 1.4.0 对照包（同 SYSTEM） | **同样退出码 2** |
| 向导停在 Installing | 长时间无文件落地；Program Files 从当前 shell 可写（`PF_WRITE=OK`） |

**判定**：不是 1.5.0 包体独有问题（1.4.0 同样失败），而是本构建机的会话/桌面隔离与 TEMP 继承问题，导致 NSIS 安装器无法完成写盘。**NSIS 安装未验证，不能按 PASS 交付。** 需在正常交互桌面或 CI runner 上复跑 `Chatbot_1.5.0_x64-setup.exe /S`，并核对 `C:\Program Files\Chatbot` 与 HKLM 卸载项。

证据：`21-nsis-temp-error.png`、`nsis-install-exit.txt`、`nsis-task2-exit.txt`、`nsis140-exit.txt`。

## 六、发现与风险

1. **冻结失效**：构建期间 tag 被移动、HEAD 被推进；按 tag 名构建不可复现。发版必须锁定 commit hash（并在构建前 `git rev-parse HEAD` 断言），不要只锁 tag。
2. **版本矛盾**：任务书说“tag v1.5.0-rc.1 / commit eb6b345”，但 eb6b345 源码是 1.4.0；1.5.0 的 bump 在 c166db5。两者必须二选一并在发版单上写清，否则“1.5.0 包”无法自证来源。
3. **MSI 是 perMachine 注册**（`ALLUSERS=1`，HKLM）：落到 `%LOCALAPPDATA%` 是旧 `HKCU\Software\eternal\Chatbot\InstallDir` 代入 `INSTALLDIR`，不是 perUser。与旧 1.2.16 同目录升级会覆盖旧安装并留下旧卸载项（本轮已实际遇到并清理）。干净机默认 Program Files 路径未验证；建议正式前补干净机安装与完整 1.2.16 升级测试。
4. **MSI ProductCode 每次构建都变**：本轮三次构建得到 `{8244EC3B…}` / `{A3F8E27E…}` / `{A0EBE836…}`。同版本重发会被当成不同产品，升级/卸载链会断；发版应固定 ProductCode 或按版本派生。
5. **未签名**：`Get-AuthenticodeSignature` = `NotSigned`；外发会触发 SmartScreen。正式发布前需代码签名。
6. **瘦客户端边界**：安装包不含控制面；法律门禁由 8796 控制面提供。冒烟时 8796 运行 c166db5 源码（`__version__=1.5.0`），控制台读回 tag/提交一致。
7. **“拒绝”未测**：按任务说明，桌面端拒绝当前只进阻断页、不结束进程，是已知限制；本轮未把它当失败，也未做拒绝流程截图。
8. **版本显示未完全统一（About 验收失败）**：`c166db5` 只改了 `meta app-version`；title、CSS 注释、侧栏 `rail-ver`、About 文案仍是 `v1.4.0`。tag 原样安装后 About 显示 1.4.0，不满足“About 1.5.0”。最小修复是 5 处字符串（`ui-version-fix.patch`）；本轮只在验证用控制面应用，未提交 staging。发版前需提交补丁并重打 tag，否则安装包（1.5.0）与控制台 About（1.4.0）不一致。

## 七、边界与清理

- 生产：PID `22776` 仍在，8787 由它监听，`D:\Chatbot\app` tag `prod-stable-v1.2.16`；未重启、未写 app/data、未改配置。
- 未 commit / 未 push / 未发版；构建前 staging tracked diff 为 0。收尾时其他线程已在 staging 改动 4 个已跟踪文件（`src/ccp/api/app.py`、`channel/web/dispatch.html/js`、`src/ccp/web/index.html`），非本任务改动，未触碰。
- 临时计划任务（NSIS/安装/8796）已删除；8796 已关闭；测试安装已卸载，目录/注册表清空；旧 1.2.16 目录与卸载项已备份后清理。
- 临时构建 worktree：`D:\Chatbot\staging-rc1-build` 已从 git worktree 移除并删除物理目录；构建日志保留在 `desktop\build-rc1-c166db5.log`。验证用后端 worktree `D:\Chatbot\staging-rc1-backend` 也已停止并删除。

## 八、证据清单（`docs\evidence\v1.5.0\INSTALL-20261125\`）

| 文件 | 说明 |
|---|---|
| `40-final-legal-gate.png` | 门禁出现（勾选前） |
| `41-final-signed.png` | 勾选 + 签署姓名 |
| `43-final-console.png` | 进入控制台（8796 / 1.5.0 / tag / 提交） |
| `05-console-after-restart.png` | 重启后不再弹门禁（持久化） |
| `50-about-legal-gate.png` | 最终轮门禁出现 |
| `51-about-signed.png` | 最终轮勾选 + 签署 |
| `53-about-console.png` | 最终轮进入控制台 |
| `54-about-before-patch.png` | About 显示 1.4.0（tag 原样，FAIL） |
| `55-about-after-patch.png` | About 显示 1.5.0（5 处字符串补丁后，PASS） |
| `ui-version-fix.patch` | 5 处版本字符串补丁（未提交） |
| `21-nsis-temp-error.png` | NSIS 的 TEMP 错误弹窗 |
| `msi-install-final.log` | 最终 MSI 安装日志 |
| `msi-uninstall-final.log` | 最终 MSI 卸载日志 |
| `pre-install.json` | 安装前基线 |
| `SHA256SUMS` | 两个包的哈希 |

## 九、未验证

- tag `c166db5` 原样的 About 1.5.0 验收（FAIL）；补丁未提交、未重打 tag。
- NSIS perMachine 安装/卸载全流程（环境限制）。
- 1.2.16 → 1.5.0 的真实升级路径（旧安装已清理，未做升级保留测试）。
- 拒绝并退出的桌面端行为（已知限制，未截图）。
- 真实生产 8787 上的客户端连接（本轮只连隔离 8796，避免碰生产）。
