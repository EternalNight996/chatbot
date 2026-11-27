# v1.6.0 staging 集成与 rc 包报告

- 日期：2026-11-26（UTC+8）
- 执行：阿构（客户端与发版）
- 范围：只动 `D:\Chatbot\staging`；生产 8787 / `D:\Chatbot\app` / `D:\Chatbot\data\ccp.db` 未动。

## 结论

- v1.6.0 已合入 staging：`git merge --no-ff b44c3f6`，无冲突，`b44c3f6` 仍是 HEAD 祖先。
- 版本统一 `1.6.0`（控制面 / 桌面 package(.json/lock) / Tauri / Cargo），无 `1.6.0-r1` 残留。
- 测试：compileall exit 0；v1.6 33 passed；全量 483 passed / 18 skipped / 0 failed；`smoke_isolated.py` 14/14 exit 0。
- rc 包：NSIS + MSI 均已产出，未安装、未覆盖生产。

## 提交链（feat/v150-channel-p0）

| 顺序 | SHA | 说明 |
|---|---|---|
| 1 | `4a98201` | merge(v160)：合入 b44c3f6（--no-ff） |
| 2 | `f0b216e` | release(v160)：版本 1.6.0 + CHANGELOG + recheck 归档 |
| 3 | `23f2d00` | test(v160)：smoke/seed 群断言改读 `/api/groups` |
| 4 | `465711c` | test(v160)：staging 集成证据 |
| 5 | 本次提交 | build(v160)：MSI ProductCode + 本报告 |

回滚点：`37f9357`（合入前 staging HEAD）。

## 版本读回

| 文件 | 值 |
|---|---|
| `pyproject.toml` | `version = "1.6.0"` |
| `src/ccp/__init__.py` | `__version__ = "1.6.0"` |
| `desktop/package.json` | `"version": "1.6.0"` |
| `desktop/package-lock.json` | root + packages[""] 均 1.6.0 |
| `desktop/src-tauri/tauri.conf.json` | `"version": "1.6.0"` |
| `desktop/src-tauri/Cargo.toml` | `version = "1.6.0"` |
| `desktop/src-tauri/Cargo.lock` | chatbot-desktop = 1.6.0 |

运行态：隔离实例 `/api/system/info` 读回 `version=1.6.0`（见 `smoke-isolated.txt` S04）。

## 测试与冒烟

| 项 | 结果 | 证据 |
|---|---|---|
| compileall | exit 0，无输出 | `staging-integration.txt` §1 |
| v1.6 33 条 | 33 passed | `staging-integration.txt` §2 |
| 全量 | 483 passed / 18 skipped / 0 failed | `staging-integration.txt` §3 |
| 隔离冒烟 | 14/14，exit 0（8790 + 3011 临时库） | `smoke-isolated.txt` |

全量总数 501 与夜间基线（476+25）同集：白天 shift 时段用例全部激活，故 483/18。

### harness 修正说明

v1.6 `GroupRegistry.migrate_legacy` 会把 `bot.config.groups` 迁入 `group_channels` 并从 config 删除。
`smoke_isolated.py` 的 S11 与 `seed_two_bots.py` 的 A/B 群断言仍读旧位置，首次运行 12/14（S10/S11 FAIL）。
已改为读 `/api/groups?bot_id=`，语义不变：A 必须有迁移后的群、B 必须为空、读回必须是 list。产品代码未改。

## rc 安装包

目录：`D:\Chatbot\staging\desktop\dist-v1.6.0\`

| 文件 | 大小 (B) | SHA256 |
|---|---:|---|
| `Chatbot_1.6.0_x64-setup.exe` | 2,010,549 | `04B884384DFD1EC892B937FD189B448B3B1807471D24E932B0530FDAA75617CC` |
| `Chatbot_1.6.0_x64_en-US.msi` | 3,010,560 | `FFDE67E463E59FE4D97DA5523355839080A97C0430E6E21F6920447AEC1CD41C` |

- `SHA256SUMS.txt`：两包校验
- `build.log`：本次完整构建输出
- exe 版本读回：FileVersion 1.6.0 / ProductVersion 1.6.0 / ProductName Chatbot
- MSI 读回：ProductVersion `1.6.0`、ProductName `Chatbot`、Manufacturer `eternal`、Language 1033
- MSI ProductCode `{AA588956-B01B-40A9-B42D-3E44C1C0DEFC}`（1.6.0 新码）；UpgradeCode `{234B8122-D306-539D-8DBB-AC8AC1093AF2}` 保持不变（rc.2 规则：每版换 ProductCode，UpgradeCode 不变）

构建命令（在 `desktop` 下）：

```
npm run tauri build
```

环境注记：WiX 的 `light.exe` 要在临时目录创建带 ACL 的目录，默认受限令牌下报
`LGHT0001: 客户端没有所需的特权（1314）`。本次把 `TMP`/`TEMP` 指到工作区并在放宽的执行权限下完成；
rc.2 的 MSI 也是同机构建成功，属于执行环境限制而非产品问题。

## 未做 / 未验证

- 未安装 rc 包，未做覆盖升级与干净机安装验证（按任务要求不安装）。
- 未签名（沿用内部发布口径，SmartScreen 会提示）。
- 未 push、未打 tag。
- 生产 8787 未重启、未读版本接口（该版本 `/health` 为 404）；只读核对 PID 与 mtime。
