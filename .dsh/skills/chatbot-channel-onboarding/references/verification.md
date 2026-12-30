# 验收：命令、断言、证据格式

## 1. 三条必跑命令

```powershell
# 接线体检（FAIL 必须归零）
.\.venv\Scripts\python.exe scripts\channel_wiring_check.py --all
.\.venv\Scripts\python.exe scripts\channel_wiring_check.py -p telegram      # 单平台 13 项

# 渠道专项（2026-12 基线：155 passed / 67s）
.\.venv\Scripts\python.exe -m pytest tests\channels -q

# 全量（回归别人的测试）
.\.venv\Scripts\python.exe -m pytest -q -x
```

`channel_wiring_check.py` 的 14 项（每个平台固定输出 14 条：C1–C13 + C7b）：

| id | 检查 | FAIL 意味着 |
|---|---|---|
| C1 | capability 有条目 | 平台连口径都没有 |
| C2 | registry 没硬拦截 | `_require_supported()` 直接抛 `not_supported/not_implemented` |
| C3 | `PLATFORM_ADAPTERS` 已登记且类找得到 | `configure/status/test` 看不见它 |
| C4 | 六件事齐全（含 HalfAdapter 继承） | 抽象方法缺一个就实例化不了 |
| C5 | `SECRET_FIELDS` 声明密文键 | 凭证落盘明文 |
| C6 | `REQUIRED_CREDENTIALS` 声明必填 | 半配置也被当 configured |
| C7 | UI 字段后端能接收 | 填了等于没填（最隐蔽） |
| C7b | 适配器读的键可落库 | 读到的永远是默认值 |
| C8 | 入站路由存在 | 平台回调 404 |
| C9 | 渠道页卡片 | 用户看不到这个平台 |
| C10 | 渠道页表单字段 | 点开填不了凭证 |
| C11 | 改的是真源（不是快照） | 改了不生效 |
| C12 | 适配器单测 ≥12 条 | 回归无保护 |
| C13 | 有接入文档 | 下次还得口述一遍 |

## 2. 单测基线（每个真适配器 ≥12 条，全部打本机 mock server，不出网）

必测：验签失败、验签通过 + 归一化、重复幂等、空内容拒绝（且不发请求）、429 按 `Retry-After` 退避、5xx 重试后成功、重试耗尽返回稳定错误码、断线指数重连、`health()` 不含 token。

`tests/channels/` 现状：telegram 12 / discord 16 / feishu 15+13（raw+sdk）/ wecom 16 / wechat_mp 16 / half_adapters 36 / api、registry 若干。

## 3. 个人 QQ 端到端（无真号也能跑）

```powershell
# 窗口1：假 OneBot 网关（实现 get_login_info/send_group_msg/send_private_msg/get_msg/群公告/注入器）
.\.venv\Scripts\python.exe scripts\fake_onebot.py serve --port 3000 --token demo-token `
  --ccp http://127.0.0.1:8787/api/onebot/event --ccp-token demo-token --self-id 10001
# 窗口2：总控台（token 必须与网关一致）
$env:CCP_ONEBOT_URL="http://127.0.0.1:3000"; $env:CCP_ONEBOT_TOKEN="demo-token"
.\.venv\Scripts\python.exe -m ccp
# 窗口3：13 项断言，全绿退出码 0
.\.venv\Scripts\python.exe scripts\verify_qq.py
```

`verify_qq.py` 实际断言（文档写 11 项，代码 13 项）：控制面可访问 → OneBot 已配置 → 存在 onebot 员工 → 入站被接收 → 事件进动态流 → 撤回上报 → 撤回进档案 → 派活创建 → 指令 `done` → `send_group_msg` 真下发 → 群消息读回逐字一致 → 兜底文本下发 → 兜底消息读回一致。

假网关已知缺口：只实现 `get_group_member_info`，没实现 `get_group_member_list`（生产代码会调），联调时可能落 `404 unknown_action`。

## 4. 真实平台最小联调（拿得到凭证时）

```powershell
# 保存配置（自动建 bot + 热加载）
curl -X PUT http://127.0.0.1:8787/api/channels/telegram/config `
  -H "content-type: application/json" `
  -d '{"config":{"bot_token":"<token>"},"name":"Telegram 机器人"}'
# 只读探活
curl -X POST http://127.0.0.1:8787/api/channels/telegram/test -d '{}'
# 看状态（凭证只回 last4）
curl http://127.0.0.1:8787/api/channels
```

期望：`test` 返回 `{ok:true, platform, error_code:null, latency_ms, detail:{account:{...}}}`；`/api/channels` 里 `configured:true`、`credentials.<field>={configured,last4}`。
反例必须验证一次：错 token → `{ok:false, error_code:"unauthorized"}`，页面文案落在「凭证错」而不是「网络不通」。

## 5. 证据留档格式

放 `docs/evidence/<version>/channels/`，最少四件：

1. `wiring-check.json` — `channel_wiring_check.py --json` 输出
2. `pytest-channels.txt` — 原始输出（含 passed 数）
3. `curl-*.json` — 保存 / 测试成功 / 测试失败 / 状态 四份原文
4. `<平台>-onboarding.md` — 接入步骤 + 未验证点 + 回滚方法

README 索引里写清：范围、`live` 口径、未验证项（真实凭证有没有 UAT）、回滚方式（删 bot 行 / revert commit）。

## 6. 交付前自检 6 问

1. `channel_wiring_check` 对该平台 0 FAIL？
2. 故意填错凭证，页面说的是「凭证错」而不是「网络不通」？
3. 保存后机器人矩阵立刻出现新 bot？
4. 半适配器真的没发外网请求？（`network_requests=0`）
5. capability 的 `notes` 有没有夸大？
6. 文档里提到的每个端点都 curl 通？
