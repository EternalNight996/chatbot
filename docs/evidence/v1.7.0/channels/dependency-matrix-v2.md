# v1.7.0 渠道依赖矩阵 v2（最终拍板，已按此安装）

结论：**混合方案**——Feishu 用 `lark-channel-sdk==1.4.0`；Discord 用 `discord.py==2.7.1`；Telegram / 企微 / 公众号 / 半适配器手写。**不装 lark-oapi**（lark-channel-sdk 的依赖列表里没有它，FeishuChannel 自带 ws）。

本机：Python 3.13.14 / pip 26.3；最终 `websockets==15.0.1`、`httpx==0.28.1`、`pydantic==2.14.4`。

## 1. pin 位置

| 位置 | 内容 |
|---|---|
| `pyproject.toml` `[project.optional-dependencies].channels` | `lark-channel-sdk==1.4.0`、`discord.py==2.7.1`（唯一来源） |
| `constraints.txt` | `websockets==15.0.1`（唯一钉死处）、`httpx<1.0`、`pydantic<3.0` |
| `requirements-channels.txt` | `pip freeze` 冻结产物（67 行），给打包脚本读，不手写 |

## 2. 实际变更（装到当前环境）

| 项 | 数量/内容 |
|---|---|
| 新增包 | **15**：lark-channel-sdk、discord.py、pycryptodome、requests、requests-toolbelt、charset-normalizer、urllib3、aiohttp、aiohappyeyeballs、aiosignal、audioop-lts、frozenlist、multidict、propcache、yarl |
| 共享降级 | `websockets 17.4 → 15.0.1` |
| 项目重装 | `chatbot-cp==1.6.0`（`-e .[channels]` dry-run 报告） |
| 全新/变更合计 | 16 个包变更 + 项目重装 |

## 3. 精确版本 / license / Python

| 包 | 版本 | Python | license |
|---|---|---|---|
| lark-channel-sdk | 1.4.0 | >=3.8 | MIT AND BSD-3-Clause |
| discord.py | 2.7.1 | >=3.8 | MIT |
| pycryptodome | 4.6.0 | >=3.9 | BSD-2-Clause AND Unlicense AND MIT |
| requests | 2.34.2 | >=3.10 | Apache-2.0 |
| requests-toolbelt | 1.0.0 | >=2.7 | Apache-2.0 |
| charset-normalizer | 3.5.3 | >=3.7 | MIT |
| urllib3 | 2.8.0 | >=3.10 | MIT |
| aiohttp | 3.14.5 | >=3.10 | Apache-2.0 AND MIT |
| aiohappyeyeballs | 2.7.1 | >=3.10 | PSF-2.0 |
| aiosignal | 1.4.0 | >=3.9 | Apache-2.0 |
| audioop-lts | 0.2.2 | >=3.13 | PSF-2.0 |
| frozenlist | 1.8.0 | >=3.9 | Apache-2.0 |
| multidict | 7.2.1 | >=3.11 | Apache-2.0 |
| propcache | 0.5.4 | >=3.10 | Apache-2.0 |
| yarl | 1.25.1 | >=3.10 | Apache-2.0 |
| websockets | 15.0.1 | >=3.9 | BSD-3-Clause |

## 4. 冲突/兼容核对

- `lark-channel-sdk` 要求 `websockets>=11,<16`；当前 17.4 不满足，已降 15.0.1。`uvicorn[standard]` 要求 `>=13`，15.0.1 兼容；MCP 未 pin websockets。
- `httpx 0.28.1` 满足 lark `<1.0`；`pydantic 2.14.4` 未被新 SDK 依赖；`pip check` 返回 **No broken requirements found.**
- `discord.py` 在 py3.13 带 `audioop-lts==0.2.2`，已计入。
- **不装 lark-oapi**：lark-channel-sdk 1.4.0 的 PyPI requires_dist 不含它；FeishuChannel 自带 ws。若额外装只会多 1 个包，无收益。
- **拒绝 PTB**：PyPI `LGPL-3.0-only` vs GitHub `GPL-3.0`；客户桌面安装包合规风险。
- **拒绝 wecom-sdk**：`httpx<0.28` 降级 + GitHub 仓库 404 + 2024-03 停更。
- **拒绝 wechatpy**：2021 停更，license 空。

## 5. 验证结果

| 项 | 结果 |
|---|---|
| `pip install --dry-run --report -c constraints.txt -e ".[channels]"` | exit 0，无冲突；`dependency-install-report.json` |
| 实际安装 | `lark-channel-sdk 1.4.0`、`discord.py 2.7.1`、`websockets 15.0.1` |
| `pip check` | No broken requirements found |
| 全量 pytest | 634 passed / 18 skipped（pytest-full-after-sdk.txt） |
| MCP | 无 token 401；Bearer initialize；tools/list=81；`fleet_list_bots` 调用成功（mcp-smoke.json） |
| QQ 官方 WS 回归 | 32 passed（test_multibot + shift_v2 + shift_v2_runtime） |
| 30 分钟 soak | 1801s，60/60 connected，0 unexpected disconnects（`ws-soak-30m.json`） |
