# v1.6.1 终端移除证据（fix/remove-terminal）

日期：2026-11-27（Asia/Shanghai）
基线：`release/v1.6.0` = `ca6585b`
分支：`fix/remove-terminal`
生产：`D:\Chatbot\app` 未改动，8787 未重启。

## 1. 结论

老板说的“终端”不是控制面里的某个页面或路由，而是 **v1.6.0 桌面端双击后弹出的 Windows 黑色控制台窗口**。

根因：`desktop/src-tauri/src/main.rs` 沿用了 1.2.x 的旧文件，顶部缺少
`windows_subsystem = "windows"`。Tauri release 构建因此产出 **PE Subsystem=3 (WINDOWS_CUI)** 的 exe；
Windows 双击 CUI 程序会分配一个控制台窗口。1.2.16 的旧安装是 `Subsystem=2 (WINDOWS_GUI)`，所以没有黑框。

本项目 **没有交互式终端功能**：没有 xterm/pty/shell 路由，没有“输入命令并执行”的入口。
控制面里只有日志查看器（`/system` 的运行日志、运维台的发版日志尾、`host.html` 调试页），
它们不接收命令，只是滚动展示日志，按判据不算“终端”，本次不删。

## 2. 定位清单（文件:行 / 类型 / 对外可见 / 判定）

| # | 位置 | 类型 | 对外可见 | 判定 |
|---|---|---|---|---|
| 1 | `desktop/src-tauri/src/main.rs:4-7`（修复前无该属性） | 桌面壳 / PE 子系统 | 双击桌面端即见 | **真正的终端**：Windows 控制台窗口 |
| 2 | `src/ccp/web/index.html:2853-2857` “系统与日志 / 运行日志 + 最近错误” | UI 页面 | 控制面可见 | 日志查看器，不是终端 |
| 3 | `src/ccp/web/live.js:91` → `GET /api/logs?limit=300` | UI 数据请求 | 控制面可见 | 日志查看器数据源 |
| 4 | `src/ccp/api/routes.py:152-156` `GET /api/logs` | API | loopback 可访问 | 日志查看器 API |
| 5 | `src/ccp/logbuffer.py:10-42`；`src/ccp/api/app.py:521` | 后端环形缓冲 | 内部 | 纯后端，不算 |
| 6 | `src/ccp/web/app.js:1519-1532,1710-1713` `#releaseLog` | UI 面板（旧控制台） | 仅旧页加载时 | 发版命令输出尾，日志查看器 |
| 7 | `src/ccp/api/routes.py:3560-3566` `GET /ops/releases/log` | API | loopback 可访问 | 发版日志 API |
| 8 | `src/ccp/web/index-legacy.html:53,203-216,367` “系统日志”页签 | 旧静态页 | `/static/index-legacy.html` 可开 | 旧日志查看器/调试页 |
| 9 | `src/ccp/web/host.html:42` “Host ↔ App 日志”；`app.py:584-586` `/host` | 调试页 | loopback 可开 | 调试日志页 |
| 10 | `src/ccp/services/releases.py:460-517` `release-*.console.log` | 后端文件 | 不对用户直接展示 | 纯后端日志，不算 |
| 11 | `src/ccp/services/commands.py:213` “terminal state”；`releases.py:24` `TERMINAL_STATES` | 代码注释/常量 | 内部 | 与终端无关 |

真终端只有 1 处，因此按“只有一处才直接移除”的边界执行；其余日志查看器保留。

## 3. 修复

`desktop/src-tauri/src/main.rs` 顶部加回：

```rust
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
```

同一提交更新 `CHANGELOG.md`、`desktop/README.md`，并新增守门用例
`tests/test_desktop_binary.py`（未构建 exe 时跳过）。

## 4. 验证

### PE 子系统（before/after）

`pe-subsystem.json`：

| 产物 | Subsystem | 含义 |
|---|---|---|
| `desktop/dist-v1.6.0/chatbot-desktop-1.6.0.exe`（已发布） | **3** | WINDOWS_CUI，会弹终端 |
| `C:\Program Files\Chatbot\chatbot-desktop.exe`（1.2.16） | 2 | WINDOWS_GUI，无终端 |
| 修复后 `target/release/chatbot-desktop.exe` | **2** | WINDOWS_GUI，无终端 |

修复后 exe：8,949,760 B，SHA256 `6D3BA539C5872E4E58A323EDBB9C6B79E2D3822D0B95510D0C0927B683F9BA6E`。

### pytest

命令：`python -m pytest -q --deselect tests/test_v160_rc6_group_policy.py::test_seven_forty_caps_reach_decide_after_two_sends`

结果：**505 passed, 7 skipped, 1 deselected, exit 0**（`pytest-green.txt`）。

被 deselect 的一条是**既有时间窗测试**：`strategies.py:64-65` 把 23:00–08:00 定为夜间，
`:311-312` 夜间直接返回 `night_proactive_off`；该用例用真实 `time.time()`，在 00:xx 必失败。
与本次改动无关（本次只改 Rust 编译属性和文档）。完整跑为 504 passed / 1 failed（`pytest-appvenv.txt`）。

### 隔离 smoke

命令：`python scripts/smoke_isolated.py --data-dir .tmp-smoke-terminal --port 18790 --onebot-port 13011 --keep`

结果：**14/14 PASS，exit 0**，真实群消息 delta=0（`smoke-isolated.txt`）。

## 5. 未验证

- 交互式双击启动：本会话启动 exe 时 WebView2 返回 `0x8000FFFF 灾难性故障`（非交互桌面环境），
  未能在本机完成“肉眼看不到黑框”的截图。PE Subsystem=2 是 Windows 的确定性契约，
  但仍建议在正常桌面双击修复后的 exe 复验一次（见 `launch-check.json`，记录的是环境失败，不是产品通过）。
- 安装包重打：本次只重编 app exe 并验证；NSIS/MSI 需由发版同学用修复后的 exe 重打，安装包内旧 exe 仍会是 CUI。
