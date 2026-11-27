# v1.5.0-rc.2 NSIS 安装验证包（桌面版）

- 生成：2026-11-25 23:20（中国时间）
- 用途：在**正常交互的 Windows 桌面**上，用管理员权限跑 NSIS 静默安装 → 校验 → 卸载的 14 项检查。
- 背景：DSH 沙箱会话里 NSIS 无法写入 `C:\Program Files`，已多次实测失败（exit 2 / 无落地），所以这一步必须搬到真实桌面或 CI。

## 一、文件清单

| 文件 | 大小 | SHA256 |
|---|---:|---|
| `Chatbot_1.5.0_x64-setup.exe` | 2,013,710 B | `B6573D9C617ABD5ACF434E5139E088192B58BC3CCC28A7A2552CBCD84D54C06B` |
| `Chatbot_1.5.0_x64_en-US.msi` | 3,010,560 B | `AD75C564088655FC4CA5D8D30C575F5AA15C375EC08D22027C3507490186A52A` |
| `verify-nsis-install.ps1` | 4,368 B | 见 `SHA256SUMS.txt` |
| `run-verify-admin.ps1` | 提权包装脚本 | 见 `SHA256SUMS.txt` |
| `RUN-VERIFY-ADMIN.cmd` | 双击入口 | 见 `SHA256SUMS.txt` |

## 二、一键执行

1. 先关闭已经打开的 Chatbot 客户端（脚本会结束 `chatbot-desktop` 进程；8787 服务不用停）。
2. 双击 **`RUN-VERIFY-ADMIN.cmd`**，UAC 弹窗选“是”。
3. 等待约 30–60 秒（安装 + 卸载各一次静默执行）。
4. 窗口最后应显示：`结果: PASS   pass=14  fail=0`，且 `退出码: 0`。
5. 把整个 `result` 文件夹发回；里面的 `nsis-verify-result.json` 是判定依据。
6. 如果脚本提前报错，`result` 里会有 `nsis-verify-error.json` 和 `transcript.txt`；同样把整个文件夹发回。

> 未签名内部包，SmartScreen 可能提示“Windows 已保护你的电脑”；点“更多信息 → 仍要运行”。这是 UAT 包，不是对外发布包。

## 三、通过标准

- `result\nsis-verify-result.json` 中 `conclusion` = `PASS`
- `pass` = 14，`fail` = 0
- 进程退出码 = 0

任一 FAIL 都不算通过；不要手改 JSON，把 `result` 文件夹和窗口截图一起发回。

## 四、14 项检查

| # | 检查 | 通过条件 |
|---:|---|---|
| 1 | admin | 当前进程是管理员 |
| 2 | installer_exists | 安装包路径存在 |
| 3 | install_exit_0 | `/S` 静默安装退出码 0 |
| 4 | install_dir_exists | `C:\Program Files\Chatbot` 存在 |
| 5 | main_exe_exists | `Chatbot.exe` 或 `chatbot-desktop.exe` 存在 |
| 6 | exe_version | 主程序 FileVersion = `1.5.0` |
| 7 | hklm_key_exists | `HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Chatbot` 存在 |
| 8 | hklm_display_version | 卸载项 DisplayVersion = `1.5.0` |
| 9 | hklm_install_location | InstallLocation 指向 `Program Files\Chatbot` |
| 10 | uninstaller_exists | `C:\Program Files\Chatbot\uninstall.exe` 存在 |
| 11 | uninstall_exit_0 | 静默卸载退出码 0 |
| 12 | install_dir_removed | 安装目录已删除 |
| 13 | hklm_key_removed | HKLM 卸载项已删除 |
| 14 | data_db_unchanged | `D:\Chatbot\data\ccp.db` 哈希前后一致 |

## 五、安全边界

- 只写 `C:\Program Files\Chatbot`、HKLM 的 Chatbot 卸载项，以及临时目录 `C:\ProgramData\ChatbotNsisVerify`；脚本结束会自动卸载。
- 不写 `D:\Chatbot\app`、不动 8787 生产进程、不改生产库；第 14 项只比对 `D:\Chatbot\data\ccp.db` 哈希。
- 如果卸载残留，管理员执行：`"C:\Program Files\Chatbot\uninstall.exe" /S`。
- 验证机不是发版机：不要在生产窗口（02:00–04:00）跑，也不要把这个包当正式版分发。

## 六、手动命令（不想双击时）

管理员 PowerShell：

```powershell
cd "C:\Users\Administrator\Desktop\验证"
.\verify-nsis-install.ps1 `
  -Installer .\Chatbot_1.5.0_x64-setup.exe `
  -ExpectedVersion 1.5.0 `
  -LogDir .\result
```

## 七、MSI 说明

`Chatbot_1.5.0_x64_en-US.msi` 是备用包，不在本脚本的 14 项内；MSI 的 About/调度台/卸载证据另列 D-03，不要用它替代 NSIS 结论。
