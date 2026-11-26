# V1.7.0 全量包 — 可执行清单（HOLD，未执行）

> 当前状态：**压住，不执行**。上游验收期间仍在提交，独立验收第 1 项 FAIL，工作树不干净。
> 禁止：合 `9cda834` 进 release 线、打 v1.7.0 包、提前改版本号、push、改 `D:\Chatbot\app`、重启 8787。
> 本文件只写步骤；所有命令均为放行后执行。

## 0. 当前事实（2026-11-27 03:2x）

| 项 | 当前值 |
|---|---|
| staging 仓库 | `D:\Chatbot\staging` |
| `feat/channels-all` 当前 HEAD | `e69754d9e85c54fbe72a85639cf32eb74cdda044`（**不是冻结 SHA**；工作树有大量 untracked） |
| 验收漂移 | 验收开始时的 `34647a8` 已漂到 `be01433`，现又到 `e69754d`；独立验收 FAIL |
| `feat/channels-ui` | `9cda834dbe203540669171210dffa84ce7e123be`（固定；不移动、不 push） |
| 1.6.0 tag | `v1.6.0` → `ca6585b9492a45e74dca0788ea43330168dcbb3d`（annotated；回滚点） |
| 1.6.1 发布线 | `release/v1.6.1` = `a8962e9`（独立 hotfix 线，不动；不是 v1.7.0 全量线） |

### 2,010,407 B NSIS 读回

- 文件：`D:\Chatbot\worktrees\channels-ui\desktop\src-tauri\target\release\bundle\nsis\Chatbot_1.6.0_x64-setup.exe`
- 大小：`2,010,407 B`
- 安装器/内嵌目标版本：`FileVersion=1.6.0`、`ProductVersion=1.6.0`
- 性质：**UI-only NSIS**（构建日志只有 `tauri build --bundles nsis`，15.42s；没有 sidecar，因此约 2 MB）。**不是全量包**，不能作为 v1.7.0 交付物，也不能拿它证明 5+3 渠道后端已进包。
- 结论：该包目标版本 **1.6.0**；全量 v1.7.0 必须走 `build.ps1`（含 sidecar）三产物重打。

## 1. 放行闸门（未满足前 Stop）

必须同时满足：

1. 阿策给出 **冻结 backend SHA** `$BACKEND_SHA`，且 `feat/channels-all` 在该 SHA 上 worktree 干净（无 untracked/修改）。
2. `feat/channels-ui` 仍为 `9cda834`，未 push、未被改动。
3. 阿验在冻结 SHA 上独立验收通过：全量回归、WS 回归、30 分钟 soak、飞书 `lark-channel-sdk 1.4.0` 连接层、`channels` extra pin/constraints 全部有报告。
4. 本清单第 2–7 步只读核对通过。

```powershell
$Staging = 'D:\Chatbot\staging'
$BackendSha = $env:V170_BACKEND_SHA  # 阿策冻结后才填
$UiSha = '9cda834dbe203540669171210dffa84ce7e123be'
git -C $Staging rev-parse feat/channels-all
git -C $Staging status --short
git -C $Staging rev-parse feat/channels-ui
git -C $Staging cat-file -t $BackendSha
```

- 若 `$BackendSha` 为空、不是 commit、或 `status --short` 非空 → **不要继续**。
- 不得用当前 `e69754d`/`be01433`/`45cc384` 当发布 SHA。

## 2. 从冻结 SHA 建 v1.7.0 release 线（放行后才做）

```powershell
cd $Staging
git switch -c release/v1.7.0 $BackendSha
git merge --no-ff $UiSha -m "merge(v170): channels UI 9cda834"
```

- 这是 **staging 仓库内的同一仓库 merge**；不要跨仓库 `git merge` 到 app 的 `release/v1.6.1`。
- 合并后 `git log --oneline $BackendSha..HEAD` 应只多出 `9cda834` 的 3 个 UI 提交；记录 `git rev-parse HEAD` 为 `$MergeSha`。
- 冲突立即停；不要强推/跳过。
- 未放行前不要创建 `release/v1.7.0`。

## 3. 版本号 1.6.0 → 1.7.0（逐文件）

当前 staging 分支为 1.6.0；必须同步：

```text
desktop/package.json
desktop/package-lock.json
desktop/src-tauri/tauri.conf.json        # 2 处 version
desktop/src-tauri/Cargo.toml
desktop/src-tauri/Cargo.lock
pyproject.toml
src/ccp/__init__.py
src/ccp/web/index.html                   # app-version / 标题
src/ccp/web/v160-admin.html              # 管理台标题/页头
CHANGELOG.md                             # 新增 v1.7.0 条目
```

```powershell
cd $Staging
$files = @(
  'desktop\package.json','desktop\package-lock.json',
  'desktop\src-tauri\tauri.conf.json','desktop\src-tauri\Cargo.toml',
  'desktop\src-tauri\Cargo.lock','pyproject.toml','src\ccp\__init__.py',
  'src\ccp\web\index.html','src\ccp\web\v160-admin.html'
)
foreach ($f in $files) {
  (Get-Content $f -Raw) -replace '1\.6\.0','1.7.0' | Set-Content $f -Encoding UTF8 -NoNewline
}
# CHANGELOG.md 手工新增 v1.7.0 段；不要用替换覆盖历史。
.\scripts\preflight.ps1
git add -u
git add CHANGELOG.md
git commit -m "chore(release): 1.7.0"
```

- 不得提前改版本号；上一步 merge 之后再改。
- 不要 `--no-verify`；preflight 必须实际执行。

## 4. sidecar 与三产物构建

`build.ps1` 会先跑 `build-sidecar.ps1`（PyInstaller `--clean`，含 schema/config），把 `desktop\dist\ccp` 复制到 `desktop\src-tauri\resources\ccp`，再 `tauri build`。  
**不能只跑 `npx tauri build --bundles nsis`**：那会得到 2 MB UI-only 包，没有 sidecar（即上面那个 2,010,407 B 包）。

```powershell
cd $Staging\desktop
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1 -Bundles nsis,msi
```

- 必须在完整访问令牌会话运行（WiX 在低完整性下报 1314）。
- 记录 build 日志（建议 `D:\Chatbot\logs\build-v1.7.0-*.log`）。
- 预期三个产物：

```text
D:\Chatbot\staging\desktop\src-tauri\target\release\bundle\nsis\Chatbot_1.7.0_x64-setup.exe
D:\Chatbot\staging\desktop\src-tauri\target\release\bundle\msi\Chatbot_1.7.0_x64_en-US.msi
D:\Chatbot\staging\desktop\src-tauri\target\release\chatbot-desktop.exe   # 便携源
```

组装交付目录：

```powershell
$Dist = 'D:\Chatbot\staging\desktop\dist-v1.7.0'
New-Item -ItemType Directory -Force $Dist | Out-Null
Copy-Item 'src-tauri\target\release\bundle\nsis\Chatbot_1.7.0_x64-setup.exe' $Dist -Force
Copy-Item 'src-tauri\target\release\bundle\msi\Chatbot_1.7.0_x64_en-US.msi' $Dist -Force
Copy-Item 'src-tauri\target\release\chatbot-desktop.exe' (Join-Path $Dist 'chatbot-desktop-1.7.0.exe') -Force
Copy-Item 'dist-v1.6.0\README-验证说明.md','dist-v1.6.0\run-verify-admin.ps1','dist-v1.6.0\run-verify-admin.cmd','dist-v1.6.0\verify-nsis-install.ps1' $Dist -Force
# README 以 1.6.0 为模板，必须改成 1.7.0 的包名/字节/SHA，不得保留旧数字。
Get-ChildItem $Dist -File | Where-Object Name -match '\.(exe|msi)$' | ForEach-Object {
  $h = (Get-FileHash $_.FullName -Algorithm SHA256).Hash
  "{0} {1} {2}" -f $h,$_.Length,$_.Name
} | Set-Content (Join-Path $Dist 'SHA256SUMS.txt') -Encoding UTF8
```

- 三包实际 Bytes/SHA 记录到 `PACKAGE-HASHES-v1.7.0.json`；不沿用 1.6.0/1.6.1。
- NSIS/便携/MSI 都必须包含 sidecar；安装文件数/总字节预计会高于 1.6.1 的 193/60,099,922 B，按实测记。

## 5. F: 隔离安装验收

```powershell
$Target = 'F:\Desktop\验证\Chatbot-v1.7.0'
New-Item -ItemType Directory -Force $Target | Out-Null
Copy-Item 'D:\Chatbot\staging\desktop\dist-v1.7.0\*' $Target -Force
powershell -NoProfile -ExecutionPolicy Bypass -File "$Target\run-verify-admin.ps1" -Version 1.7.0 -SourceDir 'D:\Chatbot\staging\desktop\dist-v1.7.0' -TargetRoot $Target
```

必须提权；读 `F:\Desktop\验证\Chatbot-v1.7.0\result.json`：

| 判定项 | 期望 |
|---|---|
| `passed` | `true` |
| `version` | `1.7.0` |
| `core.passed/total` | `15/15` |
| `extras.passed/total` | `2/2` |
| `errors` | `[]` |
| `install.file_version/product_version` | `1.7.0` / `1.7.0` |
| `runtime.version` | `1.7.0`，`mock=false` |
| `install.files` | 实际值（与 193 比较，渠道文件可能增加） |
| `install.bytes` | 实际值（与 60,099,922 B 比较） |
| `package_pe.subsystem` | `2` |
| `install.pe.subsystem` | `2` |
| `uninstall.exit_code` | `0` |
| `uninstall.dir_removed` | `true` |
| `leftovers.legacy_uninstall_restored` | `true` |
| `leftovers.legacy_startmenu_restored` | `true` |

- D:/F: 三包逐文件 `copy_hash_match` 必须全 `true`。
- 任一失败：不 tag、不发版、保留日志与现场。

## 6. 回滚点

- **代码/发布回滚 tag**：`v1.6.0` → `ca6585b9492a45e74dca0788ea43330168dcbb3d`（annotated，已存在）。
- 1.6.1 hotfix 线：`release/v1.6.1` = `a8962e9`（若需要 1.6.1 客户端，使用其 `dist-v1.6.1`，不是 v1.7.0 回滚 tag）。
- 1.6.0 全量包：`D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0\`（三包）与 `F:\Desktop\验证\Chatbot-v1.6.0\`。
- 回滚必须保留上述目录，不覆盖、不删除。

## 7. 耗时预估（基于已有日志）

- 2 MB UI-only NSIS 的 `tauri build` 只用了 **15.42s**，不含 sidecar，不能作为全量包耗时。
- 1.6.1 全量：`build-v1.6.1.log` sidecar 完成 1:23:30 → `build-v1.6.1-final.log` 三包 1:32:17，**约 8 分 47 秒**；F: 验收 result 21s（21:54:27→21:54:48）。
- **预计 v1.7.0 全量重打：约 8–10 分钟**（PyInstaller `--clean` sidecar 是主要耗时；Tauri 增量约 16s，NSIS/MSI 约 30s 量级），加 F: 安装/12 接口/卸载 **约 20–30s**；总计 **约 9–10 分钟**。
- 若 sidecar/依赖缓存冷启、或 Rust 依赖重编，预留 **15 分钟**；不含合并、冲突解决、全量回归/soak（这些是发版前独立耗时）。

## 8. 明确不做

- 不现在创建 `release/v1.7.0`、不 merge `9cda834`、不 bump 1.7.0、不 build、不执行 F 验收。
- 不 push、不改 `D:\Chatbot\app`、不重启 8787。
- 2,010,407 B UI-only 包只作版本读回证据，不当全量包。
