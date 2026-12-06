# 微信双开 / 多账号可行性评估

> 诊断时间：2026-12-07 · 微信 4.2.0.53 · wechatauto 1.3.0.3

## 1. 当前密钥问题诊断

```text
Python: 3.12.15 64-bit
Weixin PID 24492: OpenProcess OK
account dir: wxid_0zdszdtb65hc12_6094
master key candidates: 0
keys: 0 / 22
```

结论：

- 不是 32 位 Python 问题。
- 不是进程权限问题（OpenProcess OK）。
- 账号目录选择正确。
- 当前进程没有可提取的主密钥：优先确认微信是否真的已登录；若已登录仍为 0，则是 4.2.0.53 这版客户端布局/构建与当前 wechatauto 提取链不匹配，需要换已验证的 4.2.0.11 或等上游适配。

先做：

```powershell
Remove-Item "$env:LOCALAPPDATA\Temp\wechatauto_db" -Recurse -Force
python -m wechatauto.diagnose_keys
```

微信必须已登录且窗口保持打开。

## 2. 双开可行性

| 维度 | 可行性 | 说明 |
|---|---|---|
| 多账号数据读取 | 高 | wechatauto 有 list_accounts() / WeChatDB(account=...) |
| 多窗口发送 | 中高 | WeChatUIA(hwnd=...) 可绑定窗口；PR #37 已修多开窗口归属 |
| 多开微信进程 | 中 | 官方单实例；需要多开工具释放互斥锁，或独立 Windows 会话 |
| Chatbot 多机器人 | 高 | 一账号一 bot、一 Bridge、一端口 |
| 稳定性 | 中 | 窗口绑定、版本升级、端口隔离都要处理 |
| 风控 | 中高 | 多开 + UI 自动化比单账号风险高 |

## 3. 推荐架构

```text
微信账号 A                 微信账号 B
   │                          │
Bridge A :19501           Bridge B :19511
   │                          │
bot_wechat_a              bot_wechat_b
```

每个 Bridge 独立：

```text
WECHAT_ACCOUNT=wxid_xxx
WECHAT_BRIDGE_PORT=19511
WECHAT_HWND=<窗口句柄>
WECHAT_BRIDGE_READONLY=1
```

bot.config：

```json
{
  "protocol_id": "wechatauto",
  "account": "wxid_xxx",
  "bridge_port": 19511,
  "hwnd": 123456,
  "send_mode": "readonly"
}
```

## 4. 多开方式

| 方式 | 建议 | 风险 |
|---|---|---|
| 用户手动用多开工具启动多个微信 | 推荐 | 低，Chatbot 只绑定窗口 |
| Chatbot 内置 mutex 释放/多开 | 不建议 | 高，等于改客户端行为 |
| 独立 Windows 用户会话/虚拟机 | 稳定 | 资源高 |

Chatbot 不应自己破解微信单实例互斥锁；只管理 Bridge 和窗口绑定。

## 5. 实施顺序

1. 先修当前账号密钥：确认登录、清缓存、重跑 diagnose。
2. Bridge 增加 `WECHAT_ACCOUNT` 参数和账号级缓存。
3. 协议实例管理器：一账号一端口，停止/启动互不影响。
4. 绑定页增加「检测当前微信窗口」：按 PID/HWND 绑定账号。
5. P1 文本发送：必须显式 HWND，禁止按窗口标题猜账号。
6. 多账号验收：A/B 同时登录，分别读取、分别发送、互不串号。

## 6. 结论

- **读多账号：可行，wechatauto 已有多账号 API。**
- **双开：技术上可行，但多开本身依赖第三方释放单实例互斥锁，不建议 Chatbot 内置。**
- **写多账号：可行但要求每个 Bridge 绑定明确 HWND/账号，当前 P0 还没做发送。**
- 当前第一阻塞不是双开，而是 4.2.0.53 主密钥提取为 0。
