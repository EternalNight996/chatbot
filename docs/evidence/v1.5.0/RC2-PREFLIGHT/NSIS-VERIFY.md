# NSIS 安装复验（当前 BLOCKED，不算 PASS）

> 2026-11-25 20:05
> 本机结论：NSIS 安装器无法在 DSH 会话里完成写盘；1.4.0 对照包同样失败。按环境问题记录，但**闸门未过**。

## 本机实测（不作为 PASS）

| 尝试 | 结果 |
|---|---|
| 向导启动 | 可到 Welcome / Choose Install Location / Installing |
| 静默 `/S`（继承会话 TEMP） | 退出码 2，弹窗 `Error writing temporary file. Make sure your temp folder is valid.` |
| 固定有效 TEMP 后 `/S` | 退出码 0，但 `C:\Program Files\Chatbot` 未创建 |
| SYSTEM 计划任务 `/S` | 退出码 2；`Output folder: C:\Program Files\Chatbot`，无文件 |
| 1.4.0 对照包 | 同样退出码 2 |
| Program Files 写权限 | 当前 shell `PF_WRITE=OK`，排除目录 ACL |

证据：`docs\evidence\v1.5.0\INSTALL-20261125\21-nsis-temp-error.png`、`nsis*-exit.txt`。

## 必须在正常交互桌面或 CI runner 复跑

前置：管理员 PowerShell；`TEMP`/`TMP` 指向真实可写目录；关闭已运行的 Chatbot 客户端。

```powershell
cd D:\Chatbot\staging
.\docs\evidence\v1.5.0\RC2-PREFLIGHT\verify-nsis-install.ps1 `
  -Installer D:\Chatbot\staging\desktop\dist-v1.5.0\Chatbot_1.5.0_x64-setup.exe `
  -ExpectedVersion 1.5.0
```

脚本检查：installer exit 0、Program Files 落地、主 exe 1.5.0、HKLM `Chatbot` 卸载项与 InstallLocation、uninstall.exe、卸载 exit 0、目录/键移除、生产 DB 哈希不变。结果写 `nsis-verify-result.json`，全 PASS 才退出 0。

## 14/14 smoke 闸门

安装/卸载通过后，再跑既有 14 项 smoke（8790 主实例 + 8793 用于 429）：

```powershell
$env:CCP_SMOKE_429_BASE = 'http://127.0.0.1:8793'
D:\Chatbot\staging\.venv\Scripts\python.exe scripts/channel_accept.py --smoke
```

判定：`summary.json` 的 `pass=14 / fail=0`，且 `exit_code=0`。**安装检查与 14/14 任一未过，NSIS 不得标 PASS。**

## 现状

- rc.2 正式包尚未构建（等阿策 go）。
- 本机不能完成 NSIS 安装，故状态为 **BLOCKED/UNVERIFIED**，不进入 UAT 结论。
