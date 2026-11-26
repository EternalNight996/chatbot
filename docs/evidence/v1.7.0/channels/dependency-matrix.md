# v1.7.0 渠道依赖矩阵与网络实测（2026-11-27 02:45 +08:00）

结论先行：**Feishu 用 lark-channel-sdk 1.4.0、Discord 用 discord.py 2.7.1 可以装；Telegram PTB 22.8 因 license 口径冲突暂 HOLD；企业微信 SDK 拒绝（httpx 降级 + 仓库 404），继续手写。** 安装前等主管确认。

## 0. 本机环境

| 项 | 值 |
|---|---|
| Python | 3.13.14 |
| pip | 26.3 |
| 现有 httpx | 0.28.1 |
| 现有 pydantic | 2.14.4 |
| 现有 websockets | 17.4 |
| 现有 aiohttp | 未安装 |
| 依赖源 | 只有 `pyproject.toml`（`httpx>=0.27` / `pydantic>=2.7`，无 requirements/constraints 文件） |

## 1. 候选 SDK

| SDK | 精确 pin | required Python | License（PyPI） | License（GitHub LICENSE） | 结论 |
|---|---|---|---|---|---|
| lark-channel-sdk | `==1.4.0` | >=3.8 | `MIT AND BSD-3-Clause` | MIT（repo 2026-08-31 活跃） | **ADOPT** |
| python-telegram-bot | `==22.8` | >=3.10 | `LGPL-3.0-only` | **GPL-3.0** | **HOLD：口径冲突** |
| discord.py | `==2.7.1` | >=3.8 | MIT | MIT | **ADOPT** |
| wecom-sdk | `==1.0.0` | >=3.9,<4.0 | MIT | **仓库 404** | **REJECT** |
| lark-oapi | `==1.9.0`（可选） | >=3.8 | MIT | — | 不需要：lark-channel-sdk 依赖列表里没有它，FeishuChannel 自带 ws |

## 2. 装到当前环境会新增多少

| 组合 | 新增包 | 降级/变更 | 冲突 |
|---|---:|---|---|
| lark-channel-sdk 1.4.0 | 6（lark-channel-sdk、pycryptodome、requests、charset-normalizer、urllib3、requests-toolbelt） | `websockets 17.4 → 15.0.1` | 无（httpx 0.28.1 满足 `<1.0`） |
| discord.py 2.7.1 | 9（discord.py、aiohttp、aiohappyeyeballs、aiosignal、audioop-lts、frozenlist、multidict、propcache、yarl） | 无 | 无 |
| python-telegram-bot 22.8 | 1（自身） | 无 | 无技术冲突；license 待定 |
| **lark + PTB + discord 一起** | **16** | `websockets → 15.0.1` | 共 17 个变更；uvicorn 要求 websockets>=13，15.0.1 兼容 |
| wecom-sdk 1.0.0（不采用） | 7 | `httpx 0.28.1 → 0.27.2` | 降级控制面共享依赖；pytest/pytest-asyncio/isort 被当运行时依赖 |

精确 pin 提案见 `requirements-channels.proposed.txt`（未安装、未改 pyproject）。Telegram 行保持注释，等 license 结论。

## 3. 网络实测

| 检查 | 结果 |
|---|---|
| `curl -I --max-time 8 https://github.com` | **失败**，exit 35，schannel `SEC_E_NO_CREDENTIALS (0x8009030e)` |
| `curl -I --max-time 8 https://api.github.com` | 同上失败 |
| `curl -I --max-time 8 https://pypi.org` | 同上失败（curl schannel 问题） |
| `git ls-remote https://github.com/larksuite/channel-sdk-python` | **失败**，exit 128，同一 schannel 错误 |
| Python `httpx` + certifi → `https://api.github.com/repos/...` | **可用**，HTTP 200；已取到 4 个仓库的 license/pushed_at |
| Python `httpx` + certifi → `https://github.com` | ConnectTimeout（网页仍不可用） |
| DNS | github.com=20.205.243.166，api.github.com=20.205.243.168；hosts 无 github 条目 |
| `pip download --no-deps -d %TEMP%\pipprobe lark-channel-sdk==1.4.0` | **失败**：`PermissionError` 写 `%TEMP%\dsh-*\pip-unpack-*.whl.metadata`，不是网络错误 |
| 同上，TMP/TEMP 放工作区 + 修正 0700 目录 ACL | **成功**，wheel 633,320 B；PyPI 可达 |
| `pip install --dry-run --report` 解析 | **成功**，无安装；矩阵即来自该报告 |

补充：GitHub 网页和 `git clone` 不可用，但 `api.github.com` 可用；另外 SDK wheel 本身含 Python 源码，已解包核对 `FeishuChannel` 的 `connect/on("message")/send/upload_media/handle_webhook_request`，不依赖读网页源码。

## 4. 建议的落地顺序

1. 先只装 `lark-channel-sdk==1.4.0` + `discord.py==2.7.1`（16 个新包 + websockets 15.0.1），在隔离 venv 跑现有 621 条回归 + MCP/QQ 官方 WS 冒烟，确认 websockets 降级无回归。
2. Feishu 改为 `FeishuChannel` 包装：`start→connect`、`stop→disconnect`、`on("message")→InboundMessage`、`send→send_text/send_image`、`handle_webhook_request→回调路由`；保留现有验签/事件测试作为契约测试。
3. Discord 改为 `discord.py` Client/Intents，替换手写 Gateway；保留现有 429/重连/去重测试语义。
4. Telegram 等 license 结论：若接受 GPL 影响则装 PTB 22.8（只新增 1 包）；否则保留已通过 12 条单测的手写 getUpdates 实现。
5. 企业微信/公众号/抖音/快手/小红书继续手写；不引入 wecom-sdk。

## 5. 待确认

- 是否同意 `websockets 17.4→15.0.1` 的共享依赖降级？
- Telegram：接受 PTB 的 GPL-3.0/LGPL-3.0 口径冲突，还是保留手写？
- pin 文件放 `requirements-channels.txt`（新文件）还是并进 `pyproject.toml` 的 optional extra？
