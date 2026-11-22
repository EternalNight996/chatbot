# OneBot 中文写入与读回审计（2026-11-22）

## 事故结论

22:18 的 `nickname="??"` / `card="??"` 不是机器人代码把中文写坏，而是那次临时测试的客户端
把中文按单字节编码发出，协议端只能收到 `?`。提交里的 Python 脚本已用 UTF-8 字节体或
`httpx json=`，但“写入成功=retcode 0”不能证明原文正确；必须再用读接口逐字比对。

## 当前调用点清单

| 文件 | 写接口 | 请求体编码 | 读回断言 | 状态 |
|---|---|---|---|---|
| `scripts/verify_onebot_utf8.py` | `set_qq_profile` / `set_group_card` / `send_group_msg` | `httpx json=`（UTF-8） | `get_login_info` / `get_group_member_info` / `get_msg`，逐字相等 | 已补 |
| `scripts/e2e_roles.py` | 经 `set_qq_profile` / `set_group_card` / 群消息 | `httpx json=` | 每次切班后读回昵称、每群名片、每条消息正文 | 已补 |
| `scripts/verify_qq.py` | 经 `/api/commands` 触发群消息 | `urllib` + `json.dumps(ensure_ascii=False).encode("utf-8")` | `get_msg` 与 `/_sent` 原文逐字相等 | 已补 |
| `scripts/fake_onebot.py` | 假网关写接口 | 严格 `decode("utf-8")`，非 UTF-8 返回 400 `invalid_utf8` | 保存 nickname/card/message，提供三个读接口 | 已补 |
| `scripts/smoke_isolated.py` | `httpx json=`，发送 ASCII 文本 | UTF-8 | 目前只比对 `/_sent` 与入库文本；无中文写入 | 无中文风险 |
| `scripts/connect_qq.py` | 控制面建员工，不直接写 OneBot | `json.dumps(ensure_ascii=False).encode("utf-8")` | 建员工返回体，不是 OneBot 读回 | 无 OneBot 写 |
| `scripts/onebot_ws_bridge.py` | WebSocket 转发动作 | `json.dumps(ensure_ascii=False)` + `send_str` | 依赖对端回执，无中文原文读回 | 未验证（非 HTTP 路径） |
| `scripts/*.ps1` | 只读 GET（system/fleet/status/openapi） | 无请求体 | 不适用 | 无写风险 |

## 风险点

1. **Windows PowerShell 5.1 字符串 body**：`Invoke-RestMethod -Body $json` 默认可能按
   ANSI/单字节编码发送，中文变 `?`。仓库现有 `.ps1` 没有 OneBot 写请求；以后新增写请求必须：
   ```powershell
   $bytes = [Text.Encoding]::UTF8.GetBytes($json)
   Invoke-RestMethod -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes
   ```
2. **`json.dumps` 默认 `ensure_ascii=True`** 本身仍是合法 JSON（`\uXXXX`），不会丢中文；
   真正的风险是 `.encode()` 时未指定 UTF-8 或 PowerShell 先转成了单字节。统一用
   `json.dumps(..., ensure_ascii=False).encode("utf-8")` 或 `httpx json=`。
3. **只看 `retcode=0`**：网关可能已把 `?` 落库。必须读回 `get_login_info` /
   `get_group_member_info` / `get_msg`，比较完整字符串。
4. **假网关只回显请求体**：此前 `get_login_info` 固定返回 `FakeOneBot`，无法发现写入丢失。
   现在假网关持久化昵称/名片/消息，非 UTF-8 请求体直接 400。
5. **PowerShell 控制台显示乱码不等于数据坏**：判断以读回字符串为准，不以终端显示为准。

## 验收命令

```bash
python scripts/verify_onebot_utf8.py --gateway http://127.0.0.1:13002 --group 984074316
python scripts/e2e_roles.py --fake http://127.0.0.1:13002 --ccp http://127.0.0.1:8788
```
