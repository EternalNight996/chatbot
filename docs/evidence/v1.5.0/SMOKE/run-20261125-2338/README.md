# v1.5.0-rc.2 隔离 smoke 14/14（2026-11-25 23:38）

- 代码：staging HEAD `37f9357`（tag `v1.5.0-rc.2`），版本 `1.5.0`，`mock=false`
- 隔离端口：控制面 `8796`，假 OneBot `13010`；独立 DB `D:\Chatbot\staging\.tmp-smoke\run-20261125-2338\ccp.db`
- 生产未动：8787 未参与；真实群消息 before=578 / after=578，delta=0
- 结果：**14/14 PASS，exit_code=0**

| 项 | 结果 |
|---|---|
| S01 隔离控制面监听 | PASS |
| S02 仅绑定回环 | PASS |
| S03 openapi 可读 | PASS |
| S04 实例身份/DB/版本 | PASS（1.5.0 / mock=False） |
| S05 MCP 无 token 401 | PASS |
| S06 MCP initialize + tools≥81 | PASS（81） |
| S07 假 OneBot 登录探针 | PASS |
| S08 假 OneBot 仅绑定回环 | PASS |
| S09 端口避开生产 | PASS |
| S10 fleet≥2 / duty≥1 / 无重复账号 | PASS（bots=2 duty=1 dup=0） |
| S11 群白名单为列表 | PASS |
| S12 新 bot 默认不公告 | PASS |
| S13 两个隔离进程存活 | PASS |
| S14 假 OneBot 收发往返 | PASS（prod_delta=0） |

## 环境注意

必须在 UTF-8 输出下跑（`PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`）。不设时，smoke 脚本在 GBK 控制台打印 seed 的中文/符号会抛 `UnicodeEncodeError`，表现为 **13/14** 的假阴性；seed 本身实际成功（bots=2、duty=1、dup=0）。这是验收脚本的环境依赖，不是产品缺陷；CI 需固定 UTF-8。

## 复跑命令

```powershell
cd D:\Chatbot\staging
$env:TEMP='D:\Chatbot\staging\.tmp-smoke'; $env:TMP=$env:TEMP
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONUTF8='1'
$env:PYTHONPATH="D:\Chatbot\staging\src;D:\Chatbot\staging\scripts"
D:\Chatbot\staging\.venv\Scripts\python.exe scripts\smoke_isolated.py `
  --data-dir D:\Chatbot\staging\.tmp-smoke\run-20261125-2338 `
  --port 8796 --onebot-port 13010
```

证据：`smoke.txt`、`summary.json`、`exit-code.txt`。
