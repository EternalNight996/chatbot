# v1.7.1 Patch Runbook（DRAFT · 未执行）

> 状态：**等业主明文批准**。本文件只写步骤，不执行；批准前不得建 tag、不得发稳定版。
> 背景：v1.7.0 存在“飞书群 @ 有入站、无出站”的真实缺陷；修复已在 `fix/v170-channel-test` 验证。

## 0. 范围与前置

- 修复范围：3 个叠加缺陷（`event_group_id` / SDK 回调桥接 / `TransportRouter` 发送分流）+ 回归测试。
- 基线：`release/v1.7.0` = `469c38e`；修复分支 `fix/v170-channel-test` 最新 `e06d037`（含审计/证据/测试提交）。
- 前置闸门：
  - [ ] 业主在 `docs/evidence/v1.7.1/OWNER-APPROVAL-v1.7.1.md` 明文批准（模板见 `docs/ops/templates/OWNER-APPROVAL-TEMPLATE.md`）
  - [ ] 工作树干净（只允许 `.verify-8788/` 未跟踪）
  - [ ] 全量 pytest 绿（当前 658 passed / 18 skipped；p2p 测试后 +1）
  - [ ] 飞书真实租户群 @ 复测通过（真实收发，非 mock）

## 1. 建 release 分支

```powershell
cd D:\Chatbot\staging
git switch -c release/v1.7.1 469c38e
git merge --ff-only fix/v170-channel-test
git log --oneline -6
```

- `release/v1.7.0` 是修复分支祖先，预期可 fast-forward；若不能 ff，停下核因，不要强合。
- 不移动 `v1.7.0` tag；不改 `release/v1.7.0` 历史。

## 2. 版本号 1.7.0 → 1.7.1

逐文件（沿用 v1.7.0 清单）：

```text
desktop/package.json
desktop/package-lock.json
desktop/src-tauri/tauri.conf.json   # 2 处 version
desktop/src-tauri/Cargo.toml
desktop/src-tauri/Cargo.lock
pyproject.toml
src/ccp/__init__.py
src/ccp/web/index.html
src/ccp/web/v160-admin.html
CHANGELOG.md                        # 新增 v1.7.1 段（只写修复项）
```

- 改完执行 `scripts/preflight.ps1`；`git add -u` + `CHANGELOG.md`；提交 `chore(release): 1.7.1`。
- 不允许 `--no-verify`。

## 3. 回归

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --no-header -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest tests/channels -q --no-header -p no:cacheprovider
```

- 期望：全量 ≥659 passed / 18 skipped；渠道专项全绿。
- 飞书真实 UAT：在「海格SOP助手服务群」@ 一条，确认 assistant 行 + `sent=true` + 静默解除；补 p2p 私聊一条。
- 证据落 `docs/evidence/v1.7.1/`（pytest 原始输出、消息 ID、截图/日志）。

## 4. 构建三包

```powershell
cd D:\Chatbot\staging\desktop
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build.ps1 -Bundles nsis,msi
```

- 预期产物：NSIS、MSI、便携 exe；sidecar 必须进包（不能只跑 `tauri build --bundles nsis`）。
- 记录三包 bytes/SHA256；体积门禁沿用 v1.7.0（NSIS ≥20MB、MSI ≥20MB、便携 ≥8MB）。
- 产物与证据统一放 `F:\Desktop\验证\Chatbot-v1.7.1\`（业主硬约束：EXE 安装验证打包到该目录）。

## 5. 隔离安装验收

```powershell
$Target = 'F:\Desktop\验证\Chatbot-v1.7.1'
powershell -NoProfile -ExecutionPolicy Bypass -File "$Target\run-verify-admin.ps1" -Version 1.7.1 -SourceDir <dist> -TargetRoot $Target
```

- 必过：`passed=true`、core 15/15、extras 2/2、版本读回 1.7.1、PE Subsystem=2、卸载 exit 0、目录删除、遗留清理。
- 任一失败：不 tag、不发版、保留现场。

## 6. tag 与发布

- **tag 打在最终证据提交之后**（不要重犯 v1.7.0：tag 早于 r3 验收文档）。
- 本地 annotated tag `v1.7.1`；记录 `git rev-parse v1.7.1^{commit}` 与 tree。
- GitHub：
  - 先推源码（含 `src/ccp/adapters/router.py`、新测试、CHANGELOG）；沿用 v1.7.0 的 OSS 树流程。
  - 再上传三包 + `SHA256SUMS.txt`；资产 SHA 与本地一致。
  - **稳定版 Release 必须有业主批准记录**；无批准只能发 beta/rc，`latest` 不得指向未批准版本。
- 不移动/不重打 `v1.7.0` tag；在 v1.7.1 release notes 写清“修复飞书群 @ 无回复”。

## 7. 回滚

- 代码/发布回滚点：`v1.7.0`（本地 tag 4767129 / GitHub 25e9ca5）与 v1.7.0 三包资产。
- 保留 `F:\Desktop\验证\Chatbot-v1.7.0\` 与 `v1.7.1` 现场，不覆盖。
- 生产 8787 不在本 runbook 内；升级另开维护窗口。

## 8. 明确不做

- 不在批准前创建 `v1.7.1` tag、不发稳定版。
- 不把 8788 指向 3000（避免和 8787 抢 QQ 事件）。
- 不改 `v1.7.0` 历史 tag / release 资产。
- 不动生产 8787。
- 不把“阿策独立验收”当业主批准。
