# Chatbot v1.6.0 正式版 Release Notes

- 版本：`1.6.0`
- 分支：`release/v1.6.0`，HEAD `ca6585b9492a45e74dca0788ea43330168dcbb3d`
- annotated tag：`v1.6.0`（type=`tag`，指向 `ca6585b`；仅本地，未 push）
- tag message：`Chatbot v1.6.0 — 群授权按群绑定(P0 allowed_features 修复)、/api/groups 只读投影 policy/reply_allowed、caps 双写 group_channels+authorized_groups`
- F: 隔离验收：`F:\Desktop\验证\Chatbot-v1.6.0\result.json`，`passed=true`，core 15/15，extras 2/2，errors=[]；193 files / 60,099,922 B；version 1.6.0；port 8807 mock=false；卸载 exit 0 / dir_removed=true；旧 1.2.16 卸载项与菜单 restored=true。

## 三包（D: 与 F: 逐字节一致）

| 包 | Bytes | SHA256 |
|---|---:|---|
| `Chatbot_1.6.0_x64-setup.exe` | 24,103,624 | `71C4CD60631818080DB002885634FFB7344B5F5642802238F94D6B3D44A2DFD3` |
| `chatbot-desktop-1.6.0.exe` | 8,947,712 | `05F5D1EFC96882D43E5C6A11D91614A30DA169DD4036C329FDAFF7C1F95B3140` |
| `Chatbot_1.6.0_x64_en-US.msi` | 29,456,359 | `0F7B70CB38FFECD64CFA3BAAD75DEECB339DD769C74BE695F93C6A11FCA5A816` |

- D: 目录：`D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0\`
- F: 目录：`F:\Desktop\验证\Chatbot-v1.6.0\`
- 三包 `copy_hash_match=true`（见 `PACKAGE-HASHES-v1.6.0.json`）。
- `D:\Chatbot\worktrees\port-v160-ui\desktop\dist-v1.6.0-rc.5\DO-NOT-SHIP.txt` 仍存在。

## 15 条核心结论（F: 实测）

1. system_info：1.6.0，mock=false，DB 指向隔离库。
2. admin_page：`/v160-admin` 200，版本标识 1.6.0。
3. admin_js：静态 JS 200。
4. groups 984074316：200，hourly/daily caps=2/12。
5. groups_reply_policy：`allowed_features=["reply"]`、`policy` 非 null、`reply_allowed=true`。
6. groups_put_caps_7_40_write_through：PUT 200，GET/db/authorized_groups 均为 7/40。
7. groups_put_reply_allowed_preserved：PUT 后 `reply_allowed=true`。
8. fleet_bots：200，2 bots。
9. billing_usage：200。
10. ai_local_models：200。
11. accounts_preview_get：200。
12. accounts_preview_post：200。
13. official_onboard：200（返回 QR/待接入）。
14. official_validate：400/200 均按接口预期。
15. preview_reply：HTTP 200（隔离环境可能返回 `llm_auth_failed`，仅接口可达）。

附加：qr_svg 200 image/svg+xml；openapi_contract 200、missing=[]。

## P0 前后对比

- **rc.5（作废）**：旧群桥接把 `allowed_features` 写成 `[]`，自动回复被静默；三包 DO-NOT-SHIP。
- **1.6.0**：`/api/groups` 行 `allowed_features=["reply"]`，`policy` 有实体，`reply_allowed=true`；caps PUT 7/40 同事务写穿 `authorized_groups` 与 `group_channels`。

## 已知残留

1. **NSIS 并列安装副作用**：在已有 per-user Chatbot 1.2.16 上并列安装/卸载，可能移除 1.2.16 的 HKCU 卸载项/开始菜单；F: 验证已备份并 restored=true。生产升级脚本已改为先卸载旧版，并备份/恢复这些项。
2. **MSI 未做实际安装验证**：1.6.0 MSI ProductVersion=1.6.0、ProductCode=`{AECCA1DD-E50A-4DD0-9028-D1FA3603D222}`（新）、UpgradeCode=`{234B8122-D306-539D-8DBB-AC8AC1093AF2}`（不变）；当前低完整性会话 `msiexec` 返回 1601，ProductState=-1，需 elevated 会话补装/读回。
3. **T-01c 托盘左键恢复**：程序化 UIA 无法展开任务栏溢出项，未闭环，需人工点击补证；不得记通过。
4. **preview_reply**：仅接口 HTTP 200 可达，隔离实例可能 `llm_auth_failed`。
5. 1.2.16→1.6.0 生产升级**未执行**；只有脚本与 `-WhatIf` 演练。

## 升级脚本

- `D:\Chatbot\staging\docs\ops\UPGRADE-1.2.16-to-1.6.0.ps1`
- `D:\Chatbot\staging\docs\ops\README-UPGRADE.md`
- 演练日志：`D:\Chatbot\staging\docs\evidence\v1.6.0\logs\upgrade-dryrun.log`
- 默认 `-WhatIf`；真实执行需 `-Execute` + 管理员。本轮未执行真实升级。

## 边界

- 未 push、未打远端 tag；本地 annotated tag `v1.6.0`。
- 未改 `D:\Chatbot\app`、未重启 8787（PID 22776 未变）；生产 DB 未被本流程写入，仍由运行中的 8787 正常写入（mtime 2026-11-26 20:12:34）。
- 未改 staging 运行态；只写 docs 脚本/证据。
