> 更新（2026-11-25 20:30）：rc.2 已构建，最终结果见 docs\evidence\v1.5.0\RC2-FINAL\RELEASE-REPORT.md；本文件是 go 前的前置修复记录。**MSI 实际是 perMachine 注册（ALLUSERS=1，HKLM），不是 perUser；`%LOCALAPPDATA%` 是旧 HKCU `InstallDir` 带入。**

# RC2 打包前置修复报告（go 前记录；rc.2 已出包）

> 2026-11-25 20:08（UTC+8）
> 执行：阿构（客户端与发版）
> 状态：**本文件是 go 前记录；rc.2 已于 20:15 构建，最终见 RELEASE-REPORT。**

## 结论

- **基线裁定已执行**：`eb6b345` / `c166db5` 都不作 rc.2 发货基线；旧两包已移到 `dist-v1.5.0-rc1-void` 并标作废，不外发、不进 UAT。
- **ProductCode/UpgradeCode 已固定**：自定义 WiX 模板 + `tauri.conf.json`。两次预检构建 ProductCode 均为 `{6F3C1E2A-9B7D-4C5E-8A21-3D4F5B6C7E80}`，UpgradeCode 均为 `{234B8122-D306-539D-8DBB-AC8AC1093AF2}`；MSI 文件哈希不同是 PackageCode/时间戳，正常。
- **1.2.16→1.5.0 覆盖测试已做**：MSI 为 **perMachine 注册**（ALLUSERS=1，HKLM）；`INSTALLDIR` 沿用旧 `HKCU\Software\eternal\Chatbot\InstallDir` 到 `%LOCALAPPDATA%\Chatbot`，**干净机默认 Program Files 路径未验证**；**旧 HKCU `Chatbot` 1.2.16 卸载项与旧 `uninstall.exe` 会残留**，已记录清理命令。
- **NSIS 仍未 PASS**：本机会话/TEMP 限制，1.4.0 对照包同样失败；已写复验脚本与 14/14 清单，必须在正常交互桌面或 CI 跑，未验证不算 PASS。
- **未签名**：按内部发布走，发版说明标注 SmartScreen；证书由 CEO 定。

## 一、基线裁定与旧包封存

| 项 | 值 |
|---|---|
| 旧包目录 | `D:\Chatbot\staging\desktop\dist-v1.5.0-rc1-void\` |
| NSIS | 2,010,560 B，SHA256 `85359110669791640BD837F30DC12AA5D8692ED6F0BD52C510D510FB8A74F2C3` |
| MSI | 3,010,560 B，SHA256 `7212ECDF413F374FB7BB31DC310C33D9B88A25F706875F461CB0032515B603E6` |
| 封存说明 | 同目录 `VOID.md`：作废、不外发、不进 UAT |
| rc.2 页面 | staging `src/ccp/web/index.html`：生产 4,491/4,507 行内容 + 法律门禁 + 调度台 + title/meta 1.5.0；10 平台卡、4 ready/6 禁用、右侧预览块，见 `docs/evidence/v1.5.0/RC2-UI/REPORT.md` |
| `dist-v1.5.0` | 已清空，rc.2 正式包将落在这里 |

> 说明：`c166db5` 的旧页只有协议下拉、无 PLATFORMS/预览/调度台，不能作为 rc.2；旧包只留档。

## 二、固定 ProductCode + UpgradeCode

### 配置

`desktop\src-tauri\tauri.conf.json`：
```json
"targets": ["nsis", "msi"],
"windows": {
  "nsis": { "installMode": "perMachine", ... },
  "wix": {
    "upgradeCode": "{234B8122-D306-539D-8DBB-AC8AC1093AF2}",
    "template": "wix/main.wxs"
  }
}
```

- `wix/main.wxs`：从 Tauri 内置默认 WiX 模板原样提取（389 行），仅把 `<Product Id="*">` 改为固定 `{6F3C1E2A-9B7D-4C5E-8A21-3D4F5B6C7E80}`；`<Package Id="*">` 保持随机 PackageCode（正常）。
- `wix/main.default.wxs` 保留默认模板，便于审计/后续升级。
- `tauri inspect wix-upgrade-code` 读回 `234b8122-d306-539d-8dbb-ac8ac1093af2`，与配置一致。

### 两次预检构建

| 构建 | 文件 | 大小 | 文件 SHA256 | ProductCode | UpgradeCode |
|---|---|---:|---|---|---|
| build1 | `build-artifacts\rc2-preflight\build1-fixed-code.msi` | 3,010,560 B | `10B65CAADE81D32A34C9FD12554A513D17D5E65ADBD1605EC9954B65F221D85B` | `{6F3C1E2A-…7E80}` | `{234B8122-…3AF2}` |
| build2 | `build-artifacts\rc2-preflight\build2-fixed-code.msi` | 3,010,560 B | `6239A69AFDBDB5B7EC03A18AA3126A130D8EB390F6150DF538A465A76B6F208C` | `{6F3C1E2A-…7E80}` | `{234B8122-…3AF2}` |

> 这两个 MSI 只是**产品码预检**，不放 `dist`、不作 UAT；rc.2 正式包会在 go 之后重打并记录新的 SHA256。
> ProductCode 固定的是 **1.5.0 这一版**；后续 1.5.1 必须换新的 ProductCode，UpgradeCode 保持不变，否则同版本重发/跨版本升级链会出错。

## 三、1.2.16 → 1.5.0 覆盖升级

| 项 | 结果 |
|---|---|
| 旧状态还原 | 用 2026-11-25 18:54 的 1.2.16 目录/卸载项备份还原：`uninstall.exe`、`ccp\ccp.exe`、HKCU `Chatbot` 1.2.16 |
| 缺口 | 备份里没有旧 `chatbot-desktop.exe`（此前已被 MSI 卸载）；本次是**旧 1.2.16 目录/卸载项残留覆盖**测试，不是从完整 1.2.16 客户端点升级 |
| 安装 | 预检 MSI，exit 0，1.05s；**perMachine 注册**（HKLM） |
| 落地 | `INSTALLDIR` 沿用旧 HKCU `InstallDir` → `%LOCALAPPDATA%\Chatbot`；`chatbot-desktop.exe` 1.5.0；新 HKLM 项 `{6F3C1E2A-…}` 1.5.0；**干净机默认 Program Files 未验证** |
| **旧卸载项** | **HKCU `Chatbot` 1.2.16 仍在**；旧 `uninstall.exe` 仍在；旧 `ccp\` 仍在 |
| 卸载 | MSI exit 0，8.15s；新 HKLM 项移除；旧 HKCU 项/`uninstall.exe`/`ccp` 仍残留 |
| 数据 | 安装/卸载未动生产 `D:\Chatbot\data` |

**清理命令（覆盖升级后）**：
```powershell
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Chatbot" /f
del "%LOCALAPPDATA%\Chatbot\uninstall.exe"
# 旧 sidecar 残留；MSI 只需 ccp\.keep
Remove-Item "$env:LOCALAPPDATA\Chatbot\ccp\ccp.exe" -Force
Remove-Item "$env:LOCALAPPDATA\Chatbot\ccp\_internal" -Recurse -Force
```

**建议**：正式升级优先让 1.2.16 的旧卸载器先跑一遍（若还能运行），再装 1.5.0；若走原地覆盖，按上面清掉旧 HKCU 项与旧 `uninstall.exe`，否则控制面板会出现两个 Chatbot，旧项会指向 1.2.16 卸载器。正式 rc.2 需要补一次**完整 1.2.16 安装包**的升级测试（当前无该安装包）。

## 四、未签名

`Get-AuthenticodeSignature`：`NotSigned`。内部发布按未签名走，发版说明标注 SmartScreen；证书采购由 CEO 决定，不阻塞 UAT。

## 五、NSIS 14/14 闸门

- 本机 NSIS 仍 BLOCKED：`/S` 报 `Error writing temporary file`；SYSTEM 退出码 2；1.4.0 对照包同样失败。
- 已准备：
  - `RC2-PREFLIGHT\verify-nsis-install.ps1`：正常桌面/CI 上跑 `/S`、核对 Program Files、exe 版本、HKLM 卸载项、卸载清理、生产 DB 哈希。
  - `RC2-PREFLIGHT\NSIS-VERIFY.md`：复验步骤 + `scripts/channel_accept.py --smoke` 的 14/14 命令。
- **未验证不算 PASS**；rc.2 的 NSIS 必须在正常交互桌面或 CI 上过 14/14 后才能进 UAT。

## 六、下一步（等 go）

1. 阿策验基线/UI（10 卡、4 ready、6 禁用、预览块、门禁、调度台）。
2. go 后：按当前 `tauri.conf.json` 打 NSIS + MSI 到 `dist-v1.5.0-rc2`，生成 SHA256SUMS。
3. MSI 升级机功能冒烟 → 门禁 → 控制台 → 卸载；干净机 Program Files 路径另验；记录 ProductCode/UpgradeCode/耗时。
4. NSIS 在正常桌面/CI 跑 `verify-nsis-install.ps1` + smoke 14/14。
5. 写 release 报告；未签名/SmartScreen 注明。
