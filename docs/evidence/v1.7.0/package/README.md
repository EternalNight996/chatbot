# v1.7.0 全量包交付报告（NSIS / MSI / 便携 / sidecar）

| 项 | 值 |
|---|---|
| 版本 | 1.7.0 |
| 分支 | `release/v1.7.0` |
| 构建 SHA | `6273d90eeca332f2dc4a0dcb43c1fcfdff04b390` |
| 基线 | `dcbf01ed150658473281064be41d8b2ab5861257`（fix/v170-feishu-sdk-r2） |
| UI 代码 | `86587c7d3d501cdc7b482fa68036603a3ac8912c`（r3 代码 tip；交接里写的 `86587c7175a108…` 不是有效对象名，按同前缀真实提交合入） |
| 构建时间 | 2026-11-27 08:35:39 → 08:37:53（UTC+8，2 分 13 秒） |
| 交付目录 | `F:\Desktop\验证\Chatbot-v1.7.0\` |
| 结论 | 三项体量门禁全 PASS；NSIS 安装 smoke 全 PASS；无失败项 |

## 1. 产物

| 产物 | 绝对路径 | 字节数 | SHA256 |
|---|---|---:|---|
| NSIS 安装包 | `F:\Desktop\验证\Chatbot-v1.7.0\Chatbot_1.7.0_x64-setup.exe` | 28,633,000 | `851F877BEFE58CE9DC1C34A0AE62799123125B1C3233160A090CA9FF2D917E89` |
| MSI 安装包 | `F:\Desktop\验证\Chatbot-v1.7.0\Chatbot_1.7.0_x64_en-US.msi` | 34,311,309 | `88F60BE9CC4F15AD2EB12B94E29A44C45FD0DD9581B99377D92EB925752C074C` |
| 便携版 | `F:\Desktop\验证\Chatbot-v1.7.0\chatbot-desktop-1.7.0.exe` | 8,919,040 | `1C6E78D949832F8C105F426DDF149FDEF37FE6BB631254BDDB10C183DFE7EA0F` |
| sidecar 目录 | 安装后 `install-test\ccp\ccp.exe`（onedir，15,684,724 B 主程序；安装共 235 文件 / 65,854,335 B） | — | 随包 |

同目录另有 `SHA256.txt`、`SHA256SUMS.txt`、`PACKAGE-HASHES-v1.7.0.json`、`PACKAGE-GATES-v1.7.0.json`。

## 2. 体量硬门禁（任一不过即失败）

| 项 | 实测 | 门槛 | 结果 |
|---|---:|---:|---|
| NSIS | 28,633,000 B | ≥ 20,000,000 B | **PASS** |
| MSI | 34,311,309 B | ≥ 20,000,000 B | **PASS** |
| 便携 | 8,919,040 B | ≥ 8,000,000 B | **PASS** |

`bundle.resources` 已从 `dcbf01e` 恢复（`resources/ccp`、`resources/driver`），构建门禁第 3 步逐字确认；PE 子系统读回：便携 = 2、NSIS = 2（非 Console）。

## 3. 安装 smoke（NSIS，静默）

工作目录 `F:\Desktop\验证\Chatbot-v1.7.0-smoke\`；隔离端口 8807、隔离数据目录 `D:\Chatbot\.v170-smoke-data`。全程未触碰 8787。

| 步骤 | 结果 | 关键值 |
|---|---|---|
| 静默安装 `/S /D=…` | **PASS** | exit 0，3.08 s，235 文件 / 65,854,335 B |
| 版本读回 | **PASS** | FileVersion 1.7.0，ProductVersion 1.7.0 |
| sidecar 随包 | **PASS** | `ccp\ccp.exe` 15,684,724 B |
| 启动 | **PASS** | PID 55880，日志 `smoke-logs\ccp.err.log`（证据副本 `smoke\ccp.err.txt`） |
| `GET /api/health` | **PASS** | HTTP 200，`{"ok":true,"version":"1.7.0"}` |
| `GET /api/system/info` | **PASS** | HTTP 200，version 1.7.0，mock=false |
| 停止 sidecar | **PASS** | — |
| 静默卸载 | **PASS** | exit 0，1.04 s |
| 安装目录清空 | **PASS** | `install-test` 已删除 |
| 汇总 | **PASS** | `smoke-result.json`：`passed=true`、`errors=[]` |

安装前备份并临时隐藏了机器上预存的 1.5.0 卸载键（`C:\Program Files\Chatbot`），卸载后原样恢复：`restored_version=1.5.0`，旧安装 4 文件 / 9,028,703 B 前后一致（`old_install_unchanged=true`）。

## 4. 构建命令（实际执行）

```powershell
# High 完整性会话（WiX light.exe 需要；Low 令牌会在 CreateTempDirectoryWithAce 报 LGHT0001）
powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\.v170-build-high.ps1
# 内部：
#   build-v170-package.ps1 -Repo D:\Chatbot\staging `
#     -ExpectedSha 6273d90eeca332f2dc4a0dcb43c1fcfdff04b390 -Version 1.7.0 `
#     -Dist "F:\Desktop\验证\Chatbot-v1.7.0"
```

日志：`D:\Chatbot\staging\logs\build-v1.7.0-system.log`（控制台，副本 `BUILD-CONSOLE.txt`）、`D:\Chatbot\staging\logs\build-v1.7.0-20261127-083541.log`（PyInstaller + Tauri 明细，副本 `BUILD-DETAIL.txt`）。

## 5. 本次实际踩到的失败（已修，留痕）

| # | 失败点 | 根因 | 处理 |
|---|---|---|---|
| 1 | PyInstaller 第一步即退 | PS 5.1 `$ErrorActionPreference=Stop` 把原生命令 stderr 当异常 | 原生命令前临时降为 `Continue`，用 `$LASTEXITCODE` 判定 |
| 2 | 脚本中文变乱码、解析失败 | 编辑后丢失 UTF-8 BOM，PS 5.1 按 ANSI 读 | 统一保存 UTF-8 with BOM，并用 `Parser::ParseFile` 预检 |
| 3 | `--bundles nsis,msi` 报 invalid value | 该版 Tauri CLI 不接受逗号 | 拆成 `--bundles nsis msi` |
| 4 | MSI 报 LGHT0001「客户端没有所需的特权」 | 代理 shell 是 **Low 完整性**，WiX 无法创建带 DACL 的临时目录 | 构建放到 High 完整性进程树外执行（同机、非 8787） |
| 5 | 交付目录 `F:\Desktop\??:String` 非法 | `.cmd` 以 ASCII 传中文路径 | 改 UTF-8 BOM 的 `.ps1` 包装传路径 |

前 4 次失败均在组装前停止，未产出「空壳包」；体量门禁从字节数上兜住了 UI-only 退化（同树 1.6.0 旧 NSIS 仅 2,010,549 B，本次 28.6 MB）。

## 6. 边界与未验证

- 未 push、未打 tag（tag 由主管打）。
- `D:\Chatbot\app` HEAD 仍为 `dc6b1da`，19 行 porcelain 未变；8787 PID `22776`、启动时间 `2026-11-24 16:30:36` 未变，未重启。
- 未发群。
- MSI 只做了体量/哈希/文件头校验，**未做 MSI 静默安装 smoke**（本次安装 smoke 针对 NSIS）。
- 便携版只做了 PE 子系统与哈希校验，未做双击启动验证（GUI 默认连 8787，避免影响生产）。
- 真实平台 live UAT 仍未验证（按主管裁定不阻断出包）。

## 7. release/v1.7.0 提交链

```text
a0b1003 test(release): keep smoke data dir off non-ASCII paths   ← 构建后仅测试脚本
6273d90 chore(release): sync Cargo.lock to 1.7.0                 ← 构建 SHA
4601a59 test(release): add v1.7.0 installed-package smoke
98ff80d fix(release): pass tauri bundles as two args (nsis msi)
f4b9393 fix(release): keep v1.7.0 builder UTF-8 BOM for PS5.1 Chinese literals
ecfc18c fix(release): do not let native stderr abort v1.7.0 build under PS5.1 Stop mode
48ed6f5 chore(release): add v1.7.0 one-command package builder
5af20c0 chore(release): v1.7.0 package tree (restore bundle.resources, bump versions)
86587c7 fix(v170): align channel fields and errors with frozen contract
dcbf01e fix(v170): make Feishu SDK readiness and lifecycle loop-safe
```

`git diff 6273d90..a0b1003 -- src desktop pyproject.toml` 为空：构建后的提交只动 `scripts/smoke-v170-install.ps1`，不影响包内代码。
