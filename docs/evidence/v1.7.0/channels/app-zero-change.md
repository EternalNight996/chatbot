# 生产 app 零改动（可复现口径）

**旧 `tree_sha256` 已撤掉**：它的排序/编码口径没有随证据提交，且生产 app 正在运行，pycache/日志会让文件数/字节漂移（实测 15228→16094 files，而 `git status` 19 行不变）。因此不再用整体哈希或文件数/字节作签字项。

## 复现命令（判定用）

```powershell
git -C D:\Chatbot\app rev-parse HEAD
git -C D:\Chatbot\app rev-parse --abbrev-ref HEAD
git -C D:\Chatbot\app status --porcelain
```

## 实测值（2026-11-27 03:52）

| 项 | 值 |
|---|---|
| app HEAD | `dc6b1dab04bc087e4014cefe62358e4bf7bd32e1` |
| app branch | `HEAD`（detached） |
| `git status --porcelain` 行数 | 19 |
| 逐行全文 | `app-git-status.txt`（与基线 AC-19 的 19 行逐字一致） |
| 8787 PID | 22776（启动 2026-11-24 16:30:36，未重启） |

## 非判定快照（会随运行时变化）

| 项 | 值 |
|---|---|
| 当前文件数 | 16094 |
| 当前字节数 | 2081425919 |

`git status --porcelain` 全文：

```text
 M desktop/src-tauri/src/main.rs
 M schema/roles_v112.sql
 M schema/schema.sql
 M src/ccp/adapters/registry.py
 M src/ccp/ai_presets.py
 M src/ccp/api/routes.py
 M src/ccp/db.py
 M src/ccp/services/autoreply.py
 M src/ccp/services/persona_memory.py
 M src/ccp/services/personas_v112.py
 M src/ccp/services/shift_roles.py
 M src/ccp/web/index.html
 M src/ccp/web/live.js
 M tests/test_console_api.py
 M tests/test_persona_memory.py
 M tests/test_persona_seed.py
 M tests/test_qd_warm.py
 M tests/test_shift_roles.py
?? src/ccp/web/qq.png
```
