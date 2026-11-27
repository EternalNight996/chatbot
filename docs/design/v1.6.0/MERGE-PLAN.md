# v1.6.0 r1 → v1.5.1 合并方案（技术核对）

- 日期：2026-11-26 00:10（UTC+8）
- 负责人：阿拓（后端与控制面）
- 分支：`feat/r1-on-v151`
- worktree：`D:\Chatbot\worktrees\r1-on-v151`
- 基线：shift-v2 `6a86f86`（`feat/v151-shift-v2`）
- r1 源：`D:\Chatbot\worktrees\r1`，`df5a2d1`（前序 `ed53483`，快照基底 `00c2752`）
- 生产：`D:\Chatbot\app` / 8787 / `D:\Chatbot\data\ccp.db` **未改动**
- staging：工作树 tracked 改动 **0**；只在 `staging\.git\worktrees` 下新增本次 worktree 元数据

## 0. 结论

1. rebase 完成，业务提交 `7ce98aa`，本文档提交在其上（最终 HEAD 以 `git rev-parse HEAD` 读回为准）。文本冲突只有 3 个文件，均已解决；没有为了“能编译”而改业务语义。
2. r1 原有测试 **95 passed**；shift-v2 测试 **52 passed**；全量 pytest **440 passed / 25 skipped / 3 failed**（100.62s）。
3. 3 个失败全部是基线测试的**运行时段依赖**：默认班次 12:00–24:00，本次在 00:0x 运行，入站被判 `off_shift`。同一组用例在 shift-v2 基线同样失败（见 §5.3），非本次合并引入。
4. 唯一为合并做的测试适配：`tests/test_r1_api.py` 建机器人断言由 `200` 改为 `in (200, 201)`，因为 v1.5.1 基线已统一返回 201（`routes.py:655`）。单独提交 `7ce98aa`，不混进业务提交。
5. `memory-eternal 0.55.5` **是最新版本**（老板 2026-11-26 00:04 确认；A-04 表里的 0.54 是笔误，不按 0.54 回退）。本地可得：`F:\MyApp\eternal\memory-eternal`，tag `v0.55.5`，commit `a8bdd75`；npm 尚未发布（registry latest 仍 `0.49.11`）。A-04 独立部署端口 8540、独立库建议 `memory-eternal-0555.db`。详见 `MEMORY-055-DIFF.md`。

## 1. 基线关系与 rebase 策略

```text
r1:       e6ac0cf -> 00c2752(snapshot) -> ed53483 -> df5a2d1
shift-v2: e6ac0cf -> ... -> d543f6f -> 62f8778 -> 4d6f129 -> ca7ae37 -> 6a86f86
```

- `git merge-base df5a2d1 6a86f86` = `e6ac0cf`。
- `00c2752` 是 r1 的“staging 工作树快照”，不是 r1 的业务提交；它与 `6a86f86` 的树相差 1113 个文件（重放它会把 shift-v2 已有文件删回旧快照）。因此只重放 `00c2752..df5a2d1` 两个业务提交。
- 采用 `git rebase --onto 6a86f86 00c2752 df5a2d1`，而不是把 `00c2752` 一起 replay。

## 2. 可复现命令

```powershell
cd D:\Chatbot\staging
git worktree add -b feat/r1-on-v151 D:\Chatbot\worktrees\r1-on-v151 6a86f86

cd D:\Chatbot\worktrees\r1-on-v151
git rebase --onto 6a86f86 00c2752 df5a2d1
# 冲突：pyproject.toml / src/ccp/__init__.py / src/ccp/api/app.py
# 解决后：
git add pyproject.toml src/ccp/__init__.py src/ccp/api/app.py
# 本机 GIT_EDITOR=true 会触发 cygwin signal pipe 错误，改用复用原提交信息：
git commit -C ed53483
git rebase --continue
# 第二个提交 df5a2d1 无冲突
git branch -f feat/r1-on-v151 53f8b2a
git checkout feat/r1-on-v151
```

> 说明：`git rebase` 在本 worktree 结束后停在 detached HEAD，已用 `git branch -f` 把 `feat/r1-on-v151` 指到 rebase 结果并重新 checkout；当前 `git status --short --branch` 干净。

## 3. 冲突清单与取舍

| 文件 | 冲突内容 | 取舍 | 理由 |
|---|---|---|---|
| `pyproject.toml` | `version = "1.5.0"` vs `"1.6.0-r1"` | 取 `1.6.0-r1` | 保留 r1 分支身份；正式发版号由阿策/沈舟在合入 staging 时再定 |
| `src/ccp/__init__.py` | `__version__` 同上 | 取 `1.6.0-r1` | 与 pyproject 保持一致 |
| `src/ccp/api/app.py`（AutoReply 构造） | shift-v2 的 `role_provider=lambda bot: bot["persona_role_id"]` vs r1 的 `role_provider=shift_manager.current_role_id` + `groups/eternal/recommend/recruit` | **保留 shift-v2 的 per-bot lambda，并追加 r1 的四个依赖** | `shift_manager.current_role_id()` 是全局当前角色，会回退 v1.5.1 的“按机器人班次人设”；两组参数并不互斥，合并后两类能力都在 |
| `src/ccp/api/app.py`（lifespan 关闭） | shift-v2 关闭 `channel_app.state.store` vs r1 `await eternal_memory.close()` | **两者都保留** | 两个资源都需要释放；顺序为 channel store → eternal → writer |

未解决冲突：无。`git status` 无 `UU`/`AA`。

## 4. 自动合并但已重点复核的文件

这些文件没有文本冲突，但两边都改过，测试重点覆盖：

- `src/ccp/api/routes.py`：r1 群授权路由 + shift-v2 单 bot 班次路由。
- `src/ccp/services/autoreply.py`：r1 的 groups/eternal/recommend/recruit 与 shift-v2 的入站/班次判定共存。
- `src/ccp/db.py`：r1 新表 + shift-v2 的 shift 列。
- `src/ccp/web/index.html`：两边都加导航入口。
- `src/ccp/services/shift_roles.py`、`strategies.py`、`onebot.py`：r1 与 shift-v2 各自改过，r1 测试与 shift 测试均通过。

## 5. 测试与证据

### 5.1 环境

```powershell
# 系统 python 没有 pytest；使用 staging 现有 venv
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest --version   # pytest 9.2.0
$env:PYTHONPATH='D:\Chatbot\worktrees\r1-on-v151\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -c "import ccp; print(ccp.__file__, ccp.__version__)"
# D:\Chatbot\worktrees\r1-on-v151\src\ccp\__init__.py 1.6.0-r1
```

> 必须设 `PYTHONPATH`：staging venv 的 editable install 指向 `D:\Chatbot\staging\src`，不设会测到 staging 代码而不是本 worktree。

### 5.2 分项结果

```powershell
# r1 原有 8 个测试文件
... -m pytest -q tests/test_r1_api.py tests/test_r1_config_layers.py tests/test_r1_eternal_memory.py tests/test_r1_groups.py tests/test_r1_humanize.py tests/test_r1_memory_rules.py tests/test_r1_recommend.py tests/test_r1_recruit.py
# 95 passed, 1 warning in 3.40s

# shift v2
... -m pytest -q tests/test_shift_roles.py tests/test_shift_v2.py tests/test_shift_v2_memory_copy.py tests/test_shift_v2_runtime.py tests/test_shift_journal.py
# 52 passed, 1 warning in 7.88s

# 全量
... -m pytest -q
# 3 failed, 440 passed, 25 skipped, 2 warnings in 100.62s (0:01:40)
```

编译检查：

```powershell
python -m compileall -q src
# exit 0
```

### 5.3 全量 3 个失败的原因（非合并引入）

失败用例：

1. `tests/test_onebot.py::test_onebot_inbound_and_recall`
2. `tests/test_onebot.py::test_event_alias_uses_same_handler_and_token`
3. `tests/test_inbound_resilience.py::test_paused_message_persisted_and_counted_but_not_sent`

现象：入站响应为 `{"ok": true, "skipped": "off_shift"}`，不是测试期望的 `event=message.received`。

原因：当前时间 00:0x，测试创建的 bot 默认班次为 `12:00–24:00`，`bot_shift_state()` 正确判定为非当班。基线复现：

```powershell
cd D:\Chatbot\worktrees\shift-v2
$env:PYTHONPATH='D:\Chatbot\worktrees\shift-v2\src'
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q `
  tests/test_onebot.py::test_onebot_inbound_and_recall `
  tests/test_onebot.py::test_event_alias_uses_same_handler_and_token `
  tests/test_inbound_resilience.py::test_paused_message_persisted_and_counted_but_not_sent
# 3 failed
```

结论：这是 shift-v2 基线测试的时段依赖（P2），不是 rebase 冲突或 r1 回归。修复建议（未做，避免改业务语义）：测试里把 bot 班次设为全天，或注入固定时钟。白天（12:00–24:00）重跑应恢复 443 passed。

## 6. Git 证据

```text
$ git status --short --branch
## feat/r1-on-v151

$ git log --oneline -5 7ce98aa
7ce98aa test(r1): accept 201 bot creation from v1.5.1 baseline
53f8b2a fix(r1): enforce memory content rules R1/R2/R4/R6-R10
da86e73 feat(r1): multi-group ACL, per-bot config/persona, humanize, memory-eternal 0.54, recommend and compliant recruit
6a86f86 fix(shift): allow same app id configure for non-overlapping shifts
ca7ae37 fix(shift): route inbound by active bot and share official app id

# 文档提交在其上，不改变业务内容
$ git diff --stat 6a86f86..HEAD
46 files changed, 4461 insertions(+), 100 deletions(-)
```

冲突文件清单：`pyproject.toml`、`src/ccp/__init__.py`、`src/ccp/api/app.py`。

## 7. 未解决项与风险

| 项 | 状态 | 说明 |
|---|---|---|
| 3 个时段依赖测试 | 未修（P2） | 基线 shift-v2 同样失败；白天窗口可过。需在 v1.6.0 测试治理里固定时钟或全天班次 |
| 版本号 | 暂定 `1.6.0-r1` | 正式合入 staging 时改为 `1.6.0`，需阿策确认 |
| 合并基线 | 以 `6a86f86` 为准 | staging 当前 HEAD `37f9357`，比 shift-v2 基底多 7 个 docs/asset 文件（`d543f6f..37f9357`，+381/−1）。`6a86f86` 不是 `37f9357` 的祖先；最终进 staging 还需 replay/merge 到 `37f9357`。预计仅 docs 与 `qq.png`，未验证 |
| A-05 host_id 拆分 | 仅方案 | 见 `MEMORY-055-DIFF.md` §6；本分支未改代码 |
| 0.55.5 的生产部署 | 未做 | npm 无 0.55.5；需按本地 tag 部署/打包，且不得直接改生产。A-04 端口 8540，独立库建议 `memory-eternal-0555.db`；0.54.1 库副本升级已验证（见 `MEMORY-055-DIFF.md` §1.5） |

## 8. 生产与 staging 零改动证据

```text
# 生产 8787
PID 22776, chatbot-ccp.exe, version 1.2.16
D:\Chatbot\data\ccp.db  LastWriteTime = 2026-11-25 18:51:27

# staging
git -C D:\Chatbot\staging status --porcelain 中 tracked 改动数 = 0
HEAD = 37f9357
```

本次未向 `D:\Chatbot\app`、`D:\Chatbot\data`、`D:\Chatbot\staging` 的工作树写入任何文件；未启动 8790/8792 长期实例。0.55.5 探针使用临时端口 8796，探针结束即停止。

## 9. 回滚

```powershell
cd D:\Chatbot\staging
git worktree remove D:\Chatbot\worktrees\r1-on-v151 --force
git branch -D feat/r1-on-v151
```

生产/staging 未改动，无需回滚生产；本次只新增独立 worktree 与分支。

## 10. 完成标准对照

| 标准 | 结果 |
|---|---|
| MERGE-PLAN.md 落盘 | 是（本文件） |
| MEMORY-055-DIFF.md 落盘 | 是 |
| 可复现命令与输出 | §2、§5、§6 |
| 冲突清单 | §3、§6 |
| 0.55.5 来源结论 | MEMORY-055-DIFF.md §1；本地 tag 可得，npm 不可得 |
| 生产/staging 未改动 | §8 |
