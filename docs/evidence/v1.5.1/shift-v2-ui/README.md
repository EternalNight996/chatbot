# v1.5.1 班次模型 v2 · 客户端 UI 交付回执

- 日期：2026-11-25（Asia/Shanghai）
- 工作树：`D:\Chatbot\worktrees\shift-v2-ui`
- 分支：`feat/v151-shift-v2-ui`
- 基线：`4d6f129`（班次后端 `62f8778` 已在其上）
- 提交：`86d9770 feat(v151): shift v2 UI (wizard step, fixed shift detail, 409 inline, account timeline)`
- 改动文件：仅 `src/ccp/web/index.html`（+726 / −58）
- 页面 SHA256：`8958127EFE8A4100B39AB171374E75D10D7E15F26DB04FF8FF7FD3931040FF9C`
- 页面字节数：447,276 B
- push：未执行

## 结论

四块 UI 全部落地并在 8789 隔离实例上实拍验收：新建向导班次步（日班/夜班/自定义 24:00）、机器人详情固定班次、409 就地提示（同班/重叠）、账号级 00–24 班次编排（空档/重叠/同班不同账号颜色）。自动校验 **28 PASS / 0 FAIL**。后端代码、`D:\Chatbot\app`、生产 8787（PID 22776）均未改动。

## 交付与实例

| 项 | 值 |
|---|---|
| 页面文件 | `D:\Chatbot\worktrees\shift-v2-ui\src\ccp\web\index.html` |
| 隔离实例 | `http://127.0.0.1:8789`（PID 33236） |
| 隔离库 | `D:\Chatbot\staging\.preview-data-v151-ui\ccp.db` |
| 实例日志 | `D:\Chatbot\staging\.preview-data-v151-ui\8789.log` |
| 状态文件 | `D:\Chatbot\staging\.preview-data-v151-ui\8789.status.json` |
| 证据目录 | `D:\Chatbot\staging\docs\evidence\v1.5.1\shift-v2-ui\` |
| 验收向量 | 3 bots：10001 日班 `bot_3bcea5c37f27`、10001 夜班 `bot_835f66480cd3`、10002 日班 `bot_b2cbd8e586a7` |

## 四块实现

1. **新建机器人向导「班次」一步**
   - 两步：`① 账号与平台` → `② 班次`；班次必填，默认日班。
   - 日班 `12:00–24:00`、夜班 `00:00–12:00`、自定义开始/结束（结束支持 `24:00`）。
   - 选中账号后实时请求 `/api/shifts/coverage?account=`，显示该账号已有班次 + 本机器人待创建班次的虚线预览、空档与预检结果。
   - 证据：`01-wizard-shift-step.png`。

2. **机器人详情「班次」页只显示固定班次**
   - 展示 label / start–end / 当前是否当班 / 下一次切换时间 / 00–24 单机器人时间线。
   - 已移除「发起切班」「切换人格/记忆体」「班次角色」等入口；保留「暂停接待 / 恢复接待」。
   - 证据：`02-detail-fixed-shift.png`、`08-detail-paused.png`。

3. **409 就地提示**
   - `account_shift_conflict`：`这个 QQ 已在日班绑定了值班小舟；同一账号不能同班。换班次，或换一个 QQ。`
   - `shift_overlap`：显示与哪个已有 bot、哪个班次、重叠时间段。
   - 409 直接渲染在班次步底部，弹层自动滚到错误处；修改班次后旧错误自动清除。
   - 证据：`06-409-account-shift-conflict.png`、`07-409-shift-overlap.png`。

4. **账号级班次编排**
   - `/duty` 改为「班次编排」：按账号分组，每个账号 00–24 覆盖条 + 每个 bot 一行。
   - 空档红色斜纹、重叠红色覆盖层、覆盖分钟数/百分比、无空档与无重叠状态。
   - 同班不同账号按账号取色（10001 琥珀 / 10002 紫），「同班不同账号」分组列出。
   - 证据：`04-duty-account-orchestration.png`、`05-duty-same-shift-colors.png`。

## 实拍证据（均 1280×720）

绝对路径前缀：`D:\Chatbot\staging\docs\evidence\v1.5.1\shift-v2-ui\`

| 文件 | 尺寸 | 字节 | SHA256 | 说明 |
|---|---|---|---|---|
| `00-bots-fixed-shifts.png` | 1280×720 | 80,528 | `DF234542E83FC4CA04702E2B0923D8DDEBFE7F72B42E3A82E6DB63427C98083D` | 机器人矩阵显示各自固定班次 |
| `01-wizard-shift-step.png` | 1280×720 | 117,434 | `6A5580E3246B0F8B420ACCFF40F4607B4F8E3D8D4DC154CDC5055B5536E00561` | 向导班次步：10002 已有日班 + 待建夜班，预检通过 |
| `02-detail-fixed-shift.png` | 1280×720 | 127,698 | `EF78914F41B1757538C17F2AAAA3DAE56C31E7FD1141E73197E7875F6E86FDB5` | 详情固定日班：当班中、下一切换、无切换入口 |
| `03-detail-account-24h.png` | 1280×720 | 85,568 | `BEB971B2CB5A1B444AE9CA25DD416E88FAE772F98D6717DB23023F1EEE3810C6` | 同账号日+夜：00:00–24:00 无空档、无重叠 |
| `04-duty-account-orchestration.png` | 1280×720 | 71,865 | `B16FA9F88386E3E10D20732ED41980DDFA82F2814DF6B3EEE5AAD450D8C99A9C` | 账号级编排：10001 全覆盖、10002 有空档 |
| `05-duty-same-shift-colors.png` | 1280×720 | 69,781 | `58622976320ECA6C394921E6195E3A6ECB83F035E18D8BA685EB7FFCADF41B4F` | 同班不同账号不同颜色（日班 10001/10002） |
| `06-409-account-shift-conflict.png` | 1280×720 | 106,683 | `1015F64E706526FF054381162D53CB25D2275B8633896AB0EE5C187D476F49F5` | 同账号同班 409 与规定文案 |
| `07-409-shift-overlap.png` | 1280×720 | 104,642 | `10A9D414628551B37D54F2D59C93E43B76C334A479579B182AFA6571C8F87DAD` | 自定义 11:00–13:00 与日班重叠，显示 12:00–13:00 |
| `08-detail-paused.png` | 1280×720 | 128,606 | `42F19D4E2580054E1B7798FCFD47204499B016BF857C4347C3A8F28D55D2E774` | 暂停接待后：状态、按钮、头部一致；随后已恢复 |
| `verify.txt` | — | 1,427 | `DD0D317B526FFF9B3E374BBDC2E7AEB11839238158D10E7E8C9F02E1AA76F3B6` | 28 项自动校验输出 |
| `SHA256SUMS.txt` | — | — | — | 上述文件校验和 |

## 自动校验（`verify.txt`）

`RESULT: PASS`，28 PASS / 0 FAIL，覆盖：

- `/api/fleet/bots` 200、3 个 bot、10001 同时有日班与夜班；
- `/api/shifts/coverage?account=10001`：`coverage=[[0,1440]]`、`gaps=[]`、`overlaps=[]`、`minutes_covered=1440`；
- `/api/bots/{id}/shift`：日班 12:00–24:00、`active=true`、`next_change_at` 有值；
- 同账号同日班 POST → 409 `account_shift_conflict`；
- 同账号 11:00–13:00 自定义 POST → 409 `shift_overlap`；
- 页面包含 `nbShiftPanel`、`账号级班次编排`、`nbShiftError`、`account_shift_conflict`、`shift_overlap`、`同班不同账号`；
- 页面不再包含 `发起切班`、`切换人格`、`记忆体`、`班次角色`；
- 页面包含 `24:00`。

后端回归：`pytest tests/test_shift_v2.py -q` → **11 passed**（5.07s）。

## 未改动 / 未验证

- 未改后端：提交只含 `src/ccp/web/index.html`。
- 未改生产：`D:\Chatbot\app` 未由本任务写入；8787 仍为 PID 22776。
- 未 push。
- 未启动真实 QQ 驱动（隔离实例 `CCP_DRIVER_AUTO_START=0`，`driver_auto=false`）；10001/10002 为隔离库测试账号，未做真实 QQ 上线与 12:00 实时刻度切换。
- 自定义 `24:00` 已在 UI 预检与后端解析中验证（输入 `22:00–24:00` 正确得到 24:00 边界），未单独保留一个 custom 24:00 的 bot 作为证据。
- 8789 为本地隔离实例，未做多浏览器/移动端适配验收。

## 复现与回滚

启动 8789：

```powershell
$root='D:\Chatbot\worktrees\shift-v2-ui'
$data='D:\Chatbot\staging\.preview-data-v151-ui'
$env:CCP_DATA_DIR=$data
$env:CCP_DB="$data\ccp.db"
$env:CCP_MOCK='0'
$env:CCP_AI_ENABLED='0'
$env:CCP_DRIVER_AUTO_START='0'
$env:CCP_GATEWAY_CMD=''
$env:PYTHONPATH="$root\src"
& 'D:\Chatbot\staging\.venv\Scripts\python.exe' -m ccp --host 127.0.0.1 --port 8789 --db "$data\ccp.db" --no-mock
```

回滚 UI：

```powershell
cd D:\Chatbot\worktrees\shift-v2-ui
git revert --no-edit 86d9770
```

或只回页面：

```powershell
git checkout 4d6f129 -- src/ccp/web/index.html
```

停 8789：结束 PID 33236；隔离库可整体删除 `D:\Chatbot\staging\.preview-data-v151-ui`（不影响生产）。
