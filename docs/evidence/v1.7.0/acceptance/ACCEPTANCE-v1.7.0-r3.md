# v1.7.0 独立验收结论（阿策兼任验收）

- 验收人：阿策（chatbot 开发主管，阿验离职后兼任）
- 时间：2026-11-27 08:50（中国时间 UTC+8）
- 被验产物目录：`F:\Desktop\验证\Chatbot-v1.7.0\`
- 机器原始输出：`D:\Chatbot\_verify_v170.json`（本验收脚本逐项记录，42 条）
- 结论：**通过（PASS）**。三包哈希/体量/版本/PE 与构建方申报一致；冻结区未动。

## 一、产物核对（逐项实测，非引用）

| 产物 | 字节 | SHA256 实测=申报 | 版本读回 | PE |
|---|---:|---|---|---|
| NSIS `Chatbot_1.7.0_x64-setup.exe` | 28,633,000 | 是 | 1.7.0 / 1.7.0 | 2 (GUI) |
| MSI `Chatbot_1.7.0_x64_en-US.msi` | 34,311,309 | 是 | — (非 PE) | — |
| 便携 `chatbot-desktop-1.7.0.exe` | 8,919,040 | 是 | 1.7.0 / 1.7.0 | 2 (GUI) |
| sidecar `ccp.exe` | 15,684,724 | 是 | — | — |

体量门禁：NSIS ≥ 20 MB、MSI ≥ 20 MB、便携 ≥ 8 MB，三项均过；同树 1.6.0 空壳 NSIS 仅 2,010,549 B，说明 `bundle.resources` 恢复生效。

## 二、代码与分支

| 项 | 值 |
|---|---|
| release 分支 | `release/v1.7.0` |
| 构建 SHA | `6273d90eeca332f2dc4a0dcb43c1fcfdff04b390` |
| 构建后 tip | `4767129273651b0b7ff9efc8b1afbdde3b4a701f` |
| 构建 SHA 是否为 release 祖先 | 是（merge-base --is-ancestor 返回 0） |
| `6273d90..release/v1.7.0` 的 src/desktop diff | 空（构建后台只增证据，未改代码） |
| 工作树 porcelain | 空 |

## 三、冻结区

| 项 | 值 |
|---|---|
| 生产树 `D:\Chatbot\app` HEAD | `dc6b1da`（未变） |
| 生产树 porcelain 行数 | 19（未变） |
| 8787 监听 PID | 22776（未变） |
| 进程启动时间 | 2026-11-24 16:30:36（未重启） |
| 进程路径 | `D:\Chatbot\app\.venv\Scripts\chatbot-ccp.exe` |

## 四、未验证（如实记录，不阻断本次发布）

1. 真实平台 live UAT：0 次，全部结论来自本地 mock；发布说明保留“真实平台 UAT 未做”。
2. MSI 未做静默安装 smoke（安装 smoke 针对 NSIS，10/10）。
3. 便携版未双击启动（避免其默认连 8787 影响生产），仅验 PE 与哈希。
4. 构建方自报的 NSIS 安装 smoke 10/10 为被验方数据，本次未重跑；哈希与版本读回已由本验收独立复现。

## 五、口径

- 上轮两条争议裁定继续有效：`/api/health` 5 行越白名单改判 PASS；`0600` 改为 src/tests/README/CHANGELOG 字面 0 命中，历史证据不改写。
- 未 push（release 分支无 upstream），未发群。

## 六、本次验收自跑的测试（阿策，2026-11-27 09:10）

用 staging 自带 .venv（Python 3.13.14，含 lark-channel-sdk / discord.py），在 release 分支工作树上跑：

| 范围 | 结果 | 耗时 |
|---|---|---|
| 全量 pytest | **639 passed, 18 skipped, 0 failed** | 168.34s |
| 渠道专项 tests/channels | **149 passed, 0 failed** | 85.97s |

原始输出：machine-pytest-full.txt、machine-pytest-channels.txt（同目录）。

过程留痕：首次用系统 Python 且缺 USERPROFILE 起进程，出现 67 failed / 50 errors（Path.home() 抛 Could not determine home directory.、缺 lark/discord）；换回 .venv 并补齐用户环境变量后全绿。该假红不计入结论，但记在这里以免下次重复踩。

机器校验原始记录：machine-artifacts-check.json（产物/分支/冻结区 42 项）、machine-tag-check.json（tag 与提交编码校验）。
