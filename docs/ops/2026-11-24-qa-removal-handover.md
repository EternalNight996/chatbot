# QA 岗撤销 · 阿验交接页

> 触发：老板 2026-11-24 20:57 指令「chatbot QA 去掉」；CEO 小梦 20:58 转派。
> 快照时间：2026-11-24 21:14（UTC+8），21:22 补删除回执；阿验最后一轮收尾于 21:00–21:01，其后验收线程卡住。
> 现场：`D:\Chatbot\staging`，HEAD `4b24ccb`（2026-11-24 20:45 `fix(v150): close AC-09/10/16/20 channel P0 gaps`），工作区**未冻结**（`git status --porcelain` 117 项）。
> 边界：只读 staging 文档与证据；生产 `D:\Chatbot\app`（HEAD `dc6b1da`，tag `prod-stable-v1.2.16`）、8787（PID 22776，16:30:36 启动）、`D:\Chatbot\data\ccp.db`（962,560B / 16:30:37）零改动；未重启、未发群、未改配置。

**结论：QA 岗已按老板指令撤销，编制改为 3 人；阿验 bot 已删除（applied，21:21 复核名单无此 id，见 §7）。v1.5.0 当前 17 PASS / 1 FAIL / 2 未执行：AC-19 因生产基线过期判 FAIL，AC-15 未执行（缺 approver token 成功路径），AC-18 未执行（前置 pytest 红）。四条闸门：pytest 红、smoke 绿、QA 报告已出但结论「不放行」、CEO 终验未启动。QA 职责改为阿策自检签字 + 小梦终验。**

## 一、验收现状（删除时点，按 21:00 最终口径）

| 项 | 状态 | 证据 |
|---|---|---|
| v1.5.0 20 条 AC | **17 PASS / 1 FAIL / 2 未执行** | `D:\Chatbot\staging\docs\evidence\v1.5.0\STATUS.md`（21:00:01 更新） |
| FAIL：AC-19 生产零变更 | **FAIL** | `...\AC-19\run-20261124-205956\`：APP HEAD `dc6b1da`≠基线 `ca01d3f`；PID 22776≠38252；启动 11-24 16:30:36≠11-23 14:37:00；DB 962,560B≠823,296B；git status 19 行≠11 行。根因是基线未随 v1.2.16 重采，不是本轮代码回归 |
| 未执行 1：AC-15 调度页交互 | **未执行**（blocked_token） | `...\AC-15\review.json`（20:45）：200 / 12 字段 / 20 卡 / 1280×720 无溢出 / console 0 error；正确 hash 可启用批准，但未输 approver token 时点击只显示本地错误、不提交 POST；真实批准成功路径未验证 |
| 未执行 2：AC-18 全量回归 | **未执行（前置红，未插队）** | `...\AC-18\run-20261124-205809\`：330 passed / **1 failed** / 14 skipped，76.29s，`EXIT=1`；唯一失败 `tests/test_channel_accept.py::test_ac19_production_zero_change` |
| 隔离 smoke | **14/14 PASS** | `...\SMOKE\run-20261124-205645\summary.json`：`pass=14 fail=0 blocked=0`，S11 用独立 8793（`CCP_FAKE_429_TIMES=2`） |
| QA 报告 | **已产出，结论「不放行」** | `D:\Chatbot\staging\docs\evidence\v1.5.0\QA-REPORT-20261124-4p.md`（21:00，阿验） |

**逐条 AC（21:00 STATUS）**

- PASS（17）：AC-01、02、03、04、05、06、07、08、09、10、11、12、13、14、16、17、20
- FAIL（1）：AC-19
- 未执行（2）：AC-15（BLOCKED：token）、AC-18（等前两条关闭）
- 备注：AC-05/07/08/09/10/11/12/13/14/16/17/20 为 20:41–20:58 本轮新跑，证据目录 `run-20261124-20*`；20:18 的 4 人版排期写「只 PASS 6 条」，该口径已过期。

**四条发版闸门现状**

| 闸门 | 现状 | 数字 / 证据 |
|---|---|---|
| 1 pytest 全绿 | **红** | 330 passed / 1 failed / 14 skipped，EXIT=1；失败 AC-19 基线用例 |
| 2 隔离 smoke 14/14 | **绿** | 14/14，`SMOKE\run-20261124-205645\summary.json` |
| 3 QA 报告 | **有报告，不放行** | `QA-REPORT-20261124-4p.md`：14 条装置 12 PASS / 1 BLOCKED / 1 未执行；三类阻断（pytest 红、AC-15、AC-18） |
| 4 CEO 终验 | **未启动** | 前置未满足，小梦未签字 |

## 二、未收口清单（交阿策）

| 序 | 事项 | 现状 | 接手 | 关闭判据 |
|---:|---|---|---|---|
| 1 | AC-19 生产基线 | 基线仍是 11-23 15:41 的 v1.0.x（`ca01d3f`/38252/823,296B），生产 11-24 16:30 已升 v1.2.16 | **阿策拍板** | 按 11-24 16:30 现状重采 `AC-19\baseline.txt`（旧值留历史），重跑 `--ac 19` + pytest；未确认前 pytest 不算全绿 |
| 2 | AC-15 真实批准 POST | 页面 12 项已验，缺 approver token 下的成功写请求 | 阿策（口径）/ 阿构（页面） | 二选一：受控窗口本地输入一次性 token 跑一次；或批准「本机回环免 token」安全设计后重验；未做前保持「未执行」 |
| 3 | AC-18 全量回归 | 未执行；pytest 已红，按排期不插队 | 阿策（组织）/ 阿拓（修） | 1、2 关闭后：`pytest -q` 0 failed + `--smoke` 14/14 + 19 条 `--ac all` + `--ac 18`；AC-08/09/16 分用 8793/8794/8795 注入实例 |
| 4 | QA 报告签字 | 阿验 21:00 已出报告，结论「不放行」；删除后无人复签 | 阿策 | 修复后由阿策出复检报告（逐条 PASS/FAIL、命令、绝对路径、未验证项），开发不自签 |
| 5 | 工作区未冻结 | `git status --porcelain` 117 项；`channel_accept_ext.py`、QA 脚本、`docs/evidence/v1.5.0/**` 未提交 | 阿构/阿拓提交，阿策复核 | 候选版先 commit + annotated tag，再跑闸门；证据与 SHA 绑定 |
| 6 | P0.5 真实 UAT | 未做，需老板逐次授权（抖音企业号/测试账号） | 阿策 | 单平台、单账号、单条内容，老板在场，失败即停 |
| 7 | 阿验名下线程 | `#@阿策 · work (on @阿验)` 线程 `2861e5a4` **卡在 running**（21:01 后无文件写入、无 python 进程，至 21:14 已 30+ 分钟）；另 2 条 idle | 老板/平台 | 由人在应用里停止该运行后，重试删除；删除后会话/记忆移除，磁盘证据与项目文件保留 |

## 三、四条发版闸门 · 现在谁看

| 闸门 | 原责任 | 删除后 | 证据要求（不变） |
|---|---|---|---|
| 1 pytest 全绿 | 阿验执行 | 阿拓/阿构执行，**阿策**读 exit code 与日志后签字 | `pytest -q` 输出 + 退出码 0 |
| 2 隔离 smoke 14/14 | 阿验执行 | 阿构执行 `--smoke`，**阿策**复核 `summary.json` | run 目录 `summary.json`，14/14 |
| 3 QA / 验收报告 | 阿验签字 | **阿策自检并签字**（阿策不写生产代码，只做证据复核） | `docs\evidence\v1.5.0\QA-REPORT-*.md` |
| 4 CEO 终验 | 小梦 | **小梦**（不变） | 签字/消息留档 |

- **规则不变：四项缺一不发**；发版窗口 02:00–04:00；失败回滚上一 tag。
- **新增约束**：闸门 1/2 的执行人与签字人必须分离（阿拓/阿构跑，阿策签）；阿策不得用自己的实现结果给自己签字。
- **当前判定：四项中仅闸门 2 绿，本轮不发版。**

## 四、新编制（3 人，已生效）

| 岗位 | 人 | 职责 | QA 相关接手 |
|---|---|---|---|
| 主管 / PM / 架构 / UI 决策 / 发版闸门 | 阿策 | 需求与 AC、跨部门流程、发版闸门、CEO 汇报 | **QA 流程 owner + 自检签字 + 证据复核** |
| 后端 / 控制面 / MCP / 平台适配 | 阿拓-后端与控制面 | 渠道 MCP、编排、官方与 RPA 适配器 | 写单测/契约测试，跑 pytest；修 F |
| 客户端 / 发版 / UI 实现 / 图标 | 阿构-客户端与发版 | `#/dispatch`、客户端、设备 agent、打包发版 | 跑隔离 smoke、E2E、发版包校验 |

- **QA 职责拆分**：测试设计与判定口径 → 阿策；用例实现 → 阿拓/阿构各自负责；独立复核 → 阿策 + 小梦抽检。
- **风险（必须报 CEO）**：撤销独立 QA 后，测试独立性下降，存在「开发自证」风险；阿策只做证据复核、不写生产代码，可部分补位，但不能替代原阿验的独立签字。若 P0 发版前出现分歧，以**小梦终验**为最终闸门。
- **工作量**：4 人版约 2.27 FTE → 3 人版约 **1.77 FTE**（阿拓 1.0 + 阿构 0.57 + 阿策 0.2）；原 13 人日 QA 工作量不消失，转为阿策流程 + 开发自测。**P0 12-05 日期需重算，本文不改既有排期文档。**

- **注**：阿验 bot 已于 21:16–21:21 删除生效；`list_bots` 复核仅剩阿拓、阿构（+ 阿策），chatbot 组 **3 人**。

## 五、证据索引（绝对路径）

| 内容 | 路径 |
|---|---|
| AC 总状态（21:00） | `D:\Chatbot\staging\docs\evidence\v1.5.0\STATUS.md` |
| QA 报告（21:00） | `D:\Chatbot\staging\docs\evidence\v1.5.0\QA-REPORT-20261124-4p.md` |
| smoke 14/14 | `D:\Chatbot\staging\docs\evidence\v1.5.0\SMOKE\run-20261124-205645\summary.json` |
| AC-19 FAIL | `D:\Chatbot\staging\docs\evidence\v1.5.0\AC-19\run-20261124-205956\compare.json` |
| AC-15 复核 | `D:\Chatbot\staging\docs\evidence\v1.5.0\AC-15\review.json` |
| AC-18 pytest | `D:\Chatbot\staging\docs\evidence\v1.5.0\AC-18\run-20261124-205809\pytest.txt` / `pytest-exit.txt` |
| 4 人版排期（旧口径） | `D:\Chatbot\staging\docs\ops\2026-11-24-chatbot-4p-plan.md` |
| 剩余缺口原始待办 | `D:\Chatbot\staging\docs\design\v1.5.0-channel\P0-REMAINING-TODO.md` |

## 六、复现命令（本次快照）

```powershell
cd D:\Chatbot\staging
git rev-parse --short HEAD                      # 4b24ccb
git status --porcelain | Measure-Object -Line   # 117
Get-Content docs\evidence\v1.5.0\STATUS.md      # 17 PASS / 1 FAIL / 2 未执行
Get-Content docs\evidence\v1.5.0\SMOKE\run-20261124-205645\summary.json
Get-Content docs\evidence\v1.5.0\AC-18\run-20261124-205809\pytest-exit.txt   # EXIT=1
```

## 七、删除回执

| 项 | 值 |
|---|---|
| 删除对象 | 阿验（测试工程师 / QA） |
| bot id | `ac79bdb6-2dcf-41ea-b808-9e9d19515312` |
| 动作 | `propose_bot_deletion`（20:59–21:14 共 6 次被运行态拒绝；老板停线程后平台执行删除） |
| 状态 | **applied（已生效）** |
| 报错原文 | 前 6 次：`Error: The deletion target changed or is working. Review a new deletion proposal.`；本次无报错 |
| 平台补充原文 | `Error: #@阿策 · work is still running — wait for it to finish (list_threads), or the person can stop it from the app`（前 6 次） |
| 阻塞原因 | 验收线程 `2861e5a4-6e5a-49a7-9e60-22c5732dcfa6` 卡在 running；21:16 老板停止后解除 |
| 名单复核 | 21:21 `list_bots` 已无 `ac79bdb6-2dcf-41ea-b808-9e9d19515312`；投递回执 `The addressed agent no longer exists`；chatbot 组 4 人 → **3 人** |
| 处置决定（21:16） | 小梦：名单按 4 人记、编制按 3 人执行；不绕过运行态强删；线程一结束立即重试 |
| 自动核查 | 22:00 一次性核查已 **暂停**（目标已达成；21:24 读回 `enabled=false`、`nextRunAt=null`） |
| applied 回执 | 删除对象 阿验（QA）；动作 `propose_bot_deletion`；状态 **applied**；报错原文 无（前 6 次见上）；名单复核 3 人 |
| 受影响证据 | 报告与证据均已落盘（见 §五），删除 bot 不影响磁盘文件 |
