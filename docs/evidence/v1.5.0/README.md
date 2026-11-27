# v1.5.0 证据目录规则

- 根目录：`D:\Chatbot\staging\docs\evidence\v1.5.0\`
- 每条 AC 一个子目录：`AC-01/` … `AC-20/`；冒烟：`SMOKE/`；真实 UAT：`UAT/`。
- 每次运行一个 `run-YYYYMMDD-HHMMSS/`，失败也保留，不覆盖。
- 每个 run 至少：
  - `command.txt`：完整命令（可复制复跑）
  - `stdout.txt`：原始输出
  - `exit_code.txt`：整数
  - `meta.json`：时间、HEAD、端口、操作者
  - 页面类加 `*.png`；接口类加 `*.json`
- `STATUS.md` 由阿验维护：每条 AC 只允许 `PASS` / `FAIL` / `未执行` 三态；`未执行` 不得写成 `PASS`。
- 证据里不得出现 token、cookie、真实手机号/身份证；用 `<redacted>`。
- 生产基线：`AC-19/baseline.txt` 由阿策在开工时固定，收尾逐项比对。

## 当前状态（2026-11-23 15:45）

| 项 | 状态 | 说明 |
|---|---|---|
| AC-19 基线 | 已采集 | `AC-19/baseline.txt` |
| AC-01/02/03/04/06 | 未执行 | 等 8790 骨架 |
| SMOKE 14/14 | 未执行 | 等页面 + 假适配器 |
| 真实 UAT | 未执行 | 等老板授权，P0.5 |

> 本文件只记录状态，不替代阿验的正式报告。
