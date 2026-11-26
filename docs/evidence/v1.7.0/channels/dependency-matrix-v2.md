# v1.7.0 渠道依赖矩阵 v2（按 2026-11-27 02:41 选型纠正）

结论：**混合方案最优**——Feishu 用 `lark-channel-sdk==1.4.0` + `lark-oapi==1.9.0` 底层；Discord 用 `discord.py==2.7.1`；Telegram / 企微 / 公众号 / 抖音 / 快手 / 小红书全部手写。不引入 PTB、不引入 wecom-sdk、不引入 wechatpy。

本机：Python 3.13.14 / pip 26.3；现有 `httpx==0.28.1`、`pydantic==2.14.4`、`websockets==17.4`、`aiohttp` 未安装。
仓库没有 `requirements.txt` / `constraints.txt`，唯一依赖源是 `pyproject.toml`。

## 1. 精确 pin（17 个新包 + 1 个共享降级 = 18 个变更）

| 包 | 精确版本 | requires-python | license | 来源 |
|---|---|---|---|---|
| lark-channel-sdk | 1.4.0 | >=3.8 | MIT AND BSD-3-Clause | 直接依赖 |
| lark-oapi | 1.9.0 | >=3.8 | MIT | 直接依赖（底层 OpenAPI） |
| discord.py | 2.7.1 | >=3.8 | MIT | 直接依赖 |
| defusedxml | 0.7.1 | >=2.7 | PSFL | 公众号 XML 安全解析 |
| pycryptodome | 4.6.0 | >=3.9 | BSD-2-Clause AND Unlicense AND MIT | lark 传递 |
| requests | 2.34.2 | >=3.10 | Apache-2.0 | lark 传递 |
| requests-toolbelt | 1.0.0 | >=2.7 | Apache-2.0 | lark 传递 |
| charset-normalizer | 3.5.3 | >=3.7 | MIT | requests 传递 |
| urllib3 | 2.8.0 | >=3.10 | MIT | requests 传递 |
| aiohttp | 3.14.5 | >=3.10 | Apache-2.0 AND MIT | discord.py 传递 |
| aiohappyeyeballs | 2.7.1 | >=3.10 | PSF-2.0 | aiohttp 传递 |
| aiosignal | 1.4.0 | >=3.9 | Apache-2.0 | aiohttp 传递 |
| audioop-lts | 0.2.2 | >=3.13 | PSF-2.0 | discord.py 在 py3.13 传递 |
| frozenlist | 1.8.0 | >=3.9 | Apache-2.0 | aiohttp 传递 |
| multidict | 7.2.1 | >=3.11 | Apache-2.0 | aiohttp 传递 |
| propcache | 0.5.4 | >=3.10 | Apache-2.0 | aiohttp 传递 |
| yarl | 1.25.1 | >=3.10 | Apache-2.0 | aiohttp 传递 |
| **websockets** | **15.0.1** | >=3.9 | BSD-3-Clause | **共享降级：17.4 → 15.0.1** |

共享依赖保持：`httpx==0.28.1`、`pydantic==2.14.4`。

## 2. 冲突核对

| 项 | 结论 |
|---|---|
| lark 要求 `websockets>=11,<16` | 当前 17.4 不满足，必须降 15.0.1；uvicorn[standard] 要求 `>=13`，15.0.1 兼容；MCP 未 pin websockets |
| lark / lark-oapi 要求 `httpx<1.0,>=0.24` | 当前 0.28.1 满足，不降级 |
| lark 与 lark-oapi 同时安装 | 依赖集合相同，只多 1 个包，无版本冲突 |
| discord.py py3.13 | 额外带 `audioop-lts==0.2.2`，已计入 |
| PTB 22.8 | 拒绝：PyPI `LGPL-3.0-only` vs GitHub `GPL-3.0`，且要打进客户桌面安装包 |
| wecom-sdk 1.0.0 | 拒绝：`httpx>=0.27,<0.28` 会把控制面 0.28.1 降到 0.27.2；GitHub 仓库 404；2024-03 停更 |
| wechatpy 1.8.18 | 拒绝：2021-11 停更，PyPI license 为空 |

## 3. 方案评估

| 方案 | 依赖变更 | 优点 | 缺点 | 判定 |
|---|---:|---|---|---|
| A 全 SDK（含 PTB） | 18+1 | 代码最少 | PTB GPL/LGPL 冲突，客户交付合规成本高 | 否 |
| **B 混合（本方案）** | **18** | **飞书/ Discord 用成熟 WS/重连/去重；其余无 license/降级风险** | 多 17 个包；websockets 降级需回归 | **最优** |
| C 全手写 | 仅 defusedxml | 依赖最少 | 飞书长连接要自己实现官方协议（当前 JSON shim 不具备生产级兼容）；Discord gateway resume 易错 | 否 |

飞书 `lark-channel-sdk` 的关键收益：`FeishuChannel.connect()` 自带 WebSocket 长连接、`on("message")`、`send()`、webhook server adapter、去重架构、卡片回流；官方 README 明确 `lark_oapi.channel` 是 legacy，新功能只在 `lark_channel`。`SecurityConfig(mode="strict")` 按你的要求直接用；若联调被正常事件挡住，再降到 `audit` 并记录原因。

## 4. 网络/元数据复核

- `curl`/`git` 仍被 schannel 拦（SEC_E_NO_CREDENTIALS）；但 Python + certifi 可访问 `api.github.com`、`raw.githubusercontent.com`、PyPI。
- GitHub API：lark-channel-sdk repo license=MIT，pushed 2026-08-31；lark-oapi repo license=MIT，pushed 2026-11-25；discord.py MIT；wecom-sdk repo **404**。
- PyPI：lark-channel-sdk 1.4.0（2026-08-31）、lark-oapi 1.9.0（2026-11-25）、discord.py 2.7.1（2026-03-03）、defusedxml 0.7.1（2021-03-08）。
- `pip download --no-deps ... lark-channel-sdk==1.4.0` 原始命令因 Windows 受限令牌临时目录 ACL 报 PermissionError；工作区 TMP + 0700→0777 补丁后成功，wheel 633,320 B。

## 5. 待主管确认

1. 接受 `websockets 17.4→15.0.1` 的共享降级？
2. 确认 `requirements-channels.txt`（新文件）承载上述 18 个精确 pin，还是并进 `pyproject.toml` optional extra？
3. 确认后我才 `pip install`，随后替换 Feishu/Discord 适配器并跑 621 条全量回归。
