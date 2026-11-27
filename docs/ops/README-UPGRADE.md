# UPGRADE 1.2.16 -> 1.6.0

## 用法

默认只演练（不改任何状态）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\Chatbot\staging\docs\ops\UPGRADE-1.2.16-to-1.6.0.ps1" -WhatIf
```

真实执行（必须管理员，且明确 `-Execute`）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\Chatbot\staging\docs\ops\UPGRADE-1.2.16-to-1.6.0.ps1" -Execute
```

- 默认日志：`D:\Chatbot\staging\docs\evidence\v1.6.0\logs\upgrade-dryrun.log`
- 真实执行日志：`D:\Chatbot\staging\docs\evidence\v1.6.0\logs\execute\upgrade-execute-<stamp>.log`
- 备份：`D:\Chatbot\backups\upgrade-1.6.0\<stamp>\`（data、client、HKCU 卸载项 .reg、开始菜单/桌面快捷方式）

## 执行顺序

1. 校验包 SHA256 = `71C4CD60…DFD3`；校验 HKCU `Chatbot 1.2.16`、data `D:\Chatbot\data\ccp.db`、8787 监听 PID。
2. 备份 data/client：DB 用 SQLite online backup（`mode=ro`）复制，其余文件复制；导出 HKCU 卸载项，复制开始菜单/桌面快捷方式。
3. 停 8787（记录 PID）。
4. 运行 1.2.16 `uninstall.exe /S`，确认安装目录移除。
5. 静默安装 1.6.0：`Chatbot_1.6.0_x64-setup.exe /S /D=C:\Users\Administrator\AppData\Local\Chatbot`。
6. 启动 1.6.0 `ccp\ccp.exe --host 127.0.0.1 --port 8787 --db D:\Chatbot\data\ccp.db --no-mock`。
7. 版本读回 + 12 接口：
   - system_info（必须 1.6.0、mock=false）
   - admin_page / admin_js
   - groups_984074316_policy（`allowed_features` 含 `reply`、`policy` 非 null、`reply_allowed=true`）
   - fleet_bots / billing_usage / ai_local_models / accounts_preview_get
   - bot_config / bot_persona
   - qr_svg / openapi
8. 任一失败：停新 ccp、卸载 1.6.0、恢复 data/client/注册表/菜单、重启 1.2.16 后端，并 exit 非 0。

## 注意

- 真实执行会改生产 8787/数据，必须人工确认窗口；本仓库本轮只跑过 `-WhatIf`。
- NSIS 在已有 per-user 安装上并列安装/卸载可能改旧卸载项/菜单；脚本先卸载旧版，并已备份/恢复这些项。
- 1.2.16 的 data 目录是 `D:\Chatbot\data`；1.2.16 客户端目录是 `C:\Users\Administrator\AppData\Local\Chatbot`。
- 不 push、不 tag、不改 `D:\Chatbot\app`；真实升级是独立运维动作。
