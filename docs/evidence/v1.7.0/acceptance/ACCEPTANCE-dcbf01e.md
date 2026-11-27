# v1.7.0 独立验收报告（冻结 SHA `dcbf01e`）

| 项 | 值 |
|---|---|
| 验收人 | 阿验-测试验收（独立于开发，不写生产代码） |
| 目标分支 | `fix/v170-feishu-sdk-r2` |
| 冻结 SHA | `dcbf01ed150658473281064be41d8b2ab5861257` |
| 工作树 | `D:\Chatbot\worktrees\feishu-sdk-r2` |
| 验收时间 | 2026-11-27 05:11–05:22（UTC+8） |
| 本报告 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\ACCEPTANCE-dcbf01e.md` |
| 前两份报告（未覆盖） | `ACCEPTANCE.md`（按 `34647a8` 判）、`ACCEPTANCE-f43f2ce.md`（按 `f43f2ce` 判） |
| 只读边界 | 未改代码、未 commit/stash/checkout、未碰 `D:\Chatbot\app`、未重启 8787、未 push |

## 0. 结论（首屏）

**发版闸门：FAIL。7 项中 4 项 PASS、2 项 FAIL、1 项未验证。两个阻断缺陷本身已验证修复；FAIL 来自第 1 条改动越界与第 5 条 `0600` 字面未清零。**

| # | 验收项 | 结论 | 关键依据 |
|---|---|---|---|
| 1 | 冻结真实性 | **FAIL** | HEAD `dcbf01e`、分支、开工/收尾 porcelain 0、父链含 `f43f2ce` 均对；但 `src/ccp/api/app.py` +5 行越出交接白名单（唯一越界文件，见 §1.3） |
| 2 | 两个阻断缺陷独立复现 | **PASS** | 静态 0 处 `is_ready()` 字面调用；真实 SDK 1.4.0 `is_ready` 为 property；隔离实例 PUT 200 → 进程存活 → health 200 → test 200，无 `TypeError`/event-loop 冲突；P1 独立循环有 file:line 证据 |
| 3 | fake 漏检补齐 | **PASS** | 旧 fake 已改 `@property`；新契约用例直接 `from lark_channel import FeishuChannel` 断言 `isinstance(..., property)`，不是又一个假类 |
| 4 | 测试真数 | **PASS** | 带 `CCP_CHANNEL_TOKEN_ENV` 全量 **639 passed / 18 skipped / 168.34s**；渠道 **149 passed / 57.06s**；飞书 SDK 专项 **18 passed / 2.30s**；18 条 skip 与 `41f53db` 行号/计数/原因逐条一致 |
| 5 | `0600` 字面清零 | **FAIL（字面）** | `git grep -n -E '0600\|0o600' dcbf01e` 整树 **15 命中**（全为 checksum、历史验收报告、证据文件名/正文）；`src`/`tests`/根 README/CHANGELOG **0 命中** |
| 6 | 安全与生产零改动 | **PASS** | 证据 51 文件 0 实际凭证（2 处为说明性文字）；`_public_config` 剔除 `credentials`；API 只回 `configured+last4`；app HEAD `dc6b1da`、19 行逐字一致、8787 PID `22776` / `2026-11-24 16:30:36` 未变 |
| 7 | 边界 | **未验证** | 真实飞书租户 live UAT 未做；动态用 fake `app_id`，SDK 返回 `1000040346: app_id is invalid`，不能宣称已真实联调 |

### 0.1 与开发者自报 / 交接口径的差异点名

1. **D1 改动越界（阻断，第 1 条 FAIL 的唯一原因）**：`src/ccp/api/app.py` 新增 5 行 `/api/health` 路由，超出交接白名单 `feishu.py`、飞书测试、`security.py`、`docs/evidence/**`、README/CHANGELOG。点名文件与行：`src/ccp/api/app.py:576-580`。这 5 行又正是第 2 条“`GET /api/health` → 200”的前提（`f43f2ce` 树上没有入站 `/api/health`，只有 `eternal_memory.py:116` 的出站调用）。**第 1 条与第 2 条口径冲突，需主管裁定：把 `app.py` 补入白名单，或改用既有 health 端点。**
2. **D2 测试数字口径**：阿拓自报全量 `639/18` 只在 `CCP_CHANNEL_TOKEN_ENV=D:\Chatbot\staging\config\channel.env` 下成立。不设该 env 时实测 **632 passed / 25 skipped**，多出的 7 条是 token 依赖 skip：`test_channel_accept.py:229` [6] + `test_console_channel_embed.py:37` [1]。不是造假，但闸门命令必须写明 env，否则数字对不上。
3. **D3 `0600` 口径**：阿拓的“0”是 **target files** 口径；整树字面是 **15 命中**，全部为哈希串、历史验收报告、证据文件名/正文，源码层 0。按交接字面判 FAIL；若主管确认只按 `src/tests` 口径，可改判 PASS。
4. **D4 动态采集方式**：首轮用 `Start-Process` 起隔离实例时，进程在 15s 内消失且日志无 Python 异常，PUT 得到 000；该轮**不作为证据**。改用同会话后台作业固定真实 PID 后，8901/8902 两次复现均 PUT 200、进程存活、health/test 200（见 §2.2）。差异在采集方式，不在代码结论。
5. **D5 测试残留进程**：带 token env 的全量跑后，机器上残留 `8815`/`8816` 两个测试用进程（`mock_channels.py 8816`、`ccp --port 8815`）；已在本轮收尾清理，未影响 8787，也未改变测试结果。

---

## 1. 冻结真实性 — FAIL

### 1.1 开工检查

```powershell
cd D:\Chatbot\worktrees\feishu-sdk-r2
git rev-parse HEAD
git rev-parse --abbrev-ref HEAD
git status --porcelain
```

输出（2026-11-27 05:11 前后，UTC+8）：

```text
dcbf01ed150658473281064be41d8b2ab5861257
fix/v170-feishu-sdk-r2
（git status --porcelain 无输出）
```

### 1.2 父链与提交

```powershell
git log -1 --format='%H%n%P%n%an%n%ad'
git merge-base --is-ancestor f43f2ced62146c27239a1bab1b9b89abe02852e5 HEAD
echo $LASTEXITCODE
```

输出：

```text
dcbf01ed150658473281064be41d8b2ab5861257
f43f2ced62146c27239a1bab1b9b89abe02852e5
阿拓
Fri Nov 27 05:09:00 2026 +0800
is_ancestor_exit=0
```

`f43f2ce` 是 `dcbf01e` 的**直接父提交**，且 `merge-base --is-ancestor` 返回 0。

### 1.3 改动面 — 发现越界文件

```powershell
git diff --stat f43f2ce..dcbf01e
git diff --name-status f43f2ce..dcbf01e
```

```text
 docs/evidence/v1.7.0/channels/README.md            |   2 +-
 docs/evidence/v1.7.0/channels/r2/README.md         |  63 ++++++++++
 .../channels/r2/live-config-health-test.json       |  68 +++++++++++
 .../v1.7.0/channels/r2/live-config-health-test.txt | Bin 0 -> 3050 bytes
 docs/evidence/v1.7.0/channels/r2/mcp-result.json   |   6 +
 docs/evidence/v1.7.0/channels/r2/mcp-smoke.json    |  22 ++++
 .../v1.7.0/channels/r2/pytest-channels-149.txt     | Bin 0 -> 1870 bytes
 .../v1.7.0/channels/r2/pytest-feishu-sdk-18.txt    | Bin 0 -> 1560 bytes
 .../v1.7.0/channels/r2/pytest-full-639.txt         | Bin 0 -> 6818 bytes
 .../evidence/v1.7.0/channels/r2/pytest-qqws-32.txt | Bin 0 -> 206 bytes
 .../v1.7.0/channels/r2/pytest-token-idle-3.txt     | Bin 0 -> 202 bytes
 .../v1.7.0/channels/r2/security-0600-clean.txt     |   1 +
 src/ccp/api/app.py                                 |   5 +
 src/ccp/channels/feishu.py                         |  60 +++++++---
 src/ccp/channels/security.py                       |  14 ++-
 tests/channels/test_feishu_sdk.py                  |   4 +-
 tests/test_feishu_sdk_contract.py                  | 130 ++++++++++++++++++++++
 17 files changed, 352 insertions(+), 23 deletions(-)
```

白名单核对：

| 文件 | 是否在白名单 | 说明 |
|---|---|---|
| `src/ccp/channels/feishu.py` | 是 | 主修复 |
| `src/ccp/channels/security.py` | 是 | `0600` 字面改 `stat.S_IRUSR \| stat.S_IWUSR` |
| `tests/channels/test_feishu_sdk.py` | 是 | 飞书测试 |
| `tests/test_feishu_sdk_contract.py` | 是 | 飞书测试（新增契约） |
| `docs/evidence/**`（12 个文件） | 是 | 证据 |
| **`src/ccp/api/app.py`** | **否** | **+5 行 `/api/health`，唯一越界** |
| 根 `README.md` / `CHANGELOG.md` | 未改 | — |

越界内容原文：

```python
# src/ccp/api/app.py:576-580
    @app.get("/api/health", include_in_schema=False)
    async def api_health() -> dict:
        """Liveness alias used by the channel E2E/health gate."""
        return {"ok": True, "version": __version__}
```

`git grep -n 'api/health' f43f2ce -- src` 只有 `src/ccp/services/eternal_memory.py:116` 的出站调用；`dcbf01e` 才新增了入站路由。按交接“改动超出白名单即判 FAIL 并点名文件”，**本项 FAIL**，点名 `src/ccp/api/app.py`。

### 1.4 收尾检查

```text
FINAL_CHECK_AT=2026-11-27 05:21:46 +08:00
HEAD=dcbf01ed150658473281064be41d8b2ab5861257
BRANCH=fix/v170-feishu-sdk-r2
PORCELAIN_LINES=0
（git diff --stat 无输出）
```

从开工到收尾，代码/测试/证据树未被本人改动；报告写在 `D:\Chatbot\staging`，不改变本工作树。**收尾冻结本身干净；FAIL 只针对 1.3 的改动面越界。**

---

## 2. 两个阻断缺陷独立复现 — PASS

不引用阿拓 `18895` 的结论，以下全部为本轮自跑。

### 2.1 静态：`is_ready` property

```powershell
cd D:\Chatbot\worktrees\feishu-sdk-r2
git grep -n -E '(^|[^_[:alnum:]])is_ready[[:space:]]*\(' dcbf01e -- src/ccp/channels/feishu.py
echo $LASTEXITCODE
```

输出：

```text
（无输出）
EXIT=1
```

即 `feishu.py` 内没有 `is_ready()` 字面调用；也没有 `getattr(..., "is_ready")()` 这种直接调用。全文只剩：

```python
# src/ccp/channels/feishu.py:513-522
    @staticmethod
    def _is_ready(channel: Any) -> bool:
        """Read SDK readiness without assuming property vs method.

        lark-channel-sdk 1.4.0 exposes ``is_ready`` as a property. Older
        adapters/tests used a callable. This is the single accessor used by
        start and health; do not duplicate the shape handling.
        """
        value = getattr(channel, "is_ready", False)
        return bool(value() if callable(value) else value)
```

**口径说明（不埋）：** 该访问器保留了 `value() if callable(value)` 的旧 fake 兼容分支，字面不是 `is_ready()`；真实 SDK 的 property 返回 `bool`，`callable(bool)` 为 False，不会调用。若主管要求“连兼容分支也不留”，需删掉该分支；不影响本项按字面判 PASS。

真实 SDK 断言：

```powershell
& D:\Chatbot\staging\.venv\Scripts\python.exe -c "import importlib.metadata as m, inspect, lark_channel; from lark_channel import FeishuChannel; print('dist_version=', m.version('lark-channel-sdk')); print('module=', FeishuChannel.__module__); print('source=', inspect.getsourcefile(FeishuChannel)); print('class_attr=', FeishuChannel.is_ready); print('is_property=', isinstance(FeishuChannel.is_ready, property)); print('property_def_line=', inspect.getsourcelines(FeishuChannel.is_ready.fget)[1])"
```

输出：

```text
dist_version= 1.4.0
module= lark_channel.channel.channel
source= D:\Chatbot\staging\.venv\Lib\site-packages\lark_channel\channel\channel.py
class_attr= <property object at 0x000002B0F78C8810>
is_property= True
property_def_line= 774
```

### 2.2 动态：隔离实例（禁碰 8787）

**环境**：worktree `dcbf01e` 源码；`PYTHONPATH=D:\Chatbot\worktrees\feishu-sdk-r2\src`；独立 `CCP_DATA_DIR`；端口 `8901`、`8902`；全程未连 8787。

**受控第一轮（8901，真实 PID 17168）**：

| 步骤 | 结果 |
|---|---|
| 启动后 `/api/health` | 200 `{"ok":true,"version":"1.6.0"}` |
| 空转 12s | 进程存活 |
| `PUT /api/channels/feishu/config`（`feishu_impl=sdk`） | **200** |
| PUT 后 12s | 进程存活、端口仍监听 |
| `GET /api/health` | **200** |
| `POST /api/channels/feishu/test` | **200**，`{"ok":false,"platform":"feishu","error_code":"feishu_not_ready","latency_ms":1,"detail":{}}` |
| PUT 后 44s（05:16:59） | 进程仍存活 |

**受控第二轮（8902，真实 PID 42932，日志落盘）**：

```text
HEALTH_UP_AT=6s BODY={"ok":true,"version":"1.6.0"}
PRE_PUT_ALIVE=True
PUT_HTTP=200
POST_PUT_ALIVE=True
HEALTH_HTTP=200 BODY={"ok":true,"version":"1.6.0"}
TEST_HTTP=200 BODY={"ok":false,"platform":"feishu","error_code":"feishu_not_ready","latency_ms":1,"detail":{}}
```

日志原文（`D:\Chatbot\.accept-tmp\dcbf01e-data3\server.log`）：

```text
INFO:     127.0.0.1:62938 - "PUT /api/channels/feishu/config HTTP/1.1" 200 OK
[Lark] [2026-11-27 05:20:28,510] [WARNING] FeishuChannel: bot identity unresolved on startup ... scheduling background retry (group @Bot detection will remain off until resolved)
[Lark] [2026-11-27 05:20:28,891] [ERROR] connect failed, err: 1000040346: app_id is invalid
INFO:     127.0.0.1:50166 - "GET /api/health HTTP/1.1" 200 OK
INFO:     127.0.0.1:50167 - "POST /api/channels/feishu/test HTTP/1.1" 200 OK
```

严格错误检索：

```powershell
Select-String -Path ...\server.log -Pattern "TypeError|'bool' object is not callable|event loop is already running|Traceback \(most recent call last\)"
```

```text
STRICT_ERROR_GREP=0_HITS
```

`1000040346: app_id is invalid` 是 fake 凭证导致的预期业务失败，不是崩溃；`PUT` 后进程、端口、health、test 全部正常。

**首轮 `Start-Process` 说明（不计入）**：该方式下 venv 启动器与真实解释器分离，采集时真实 PID 54984 在 PUT 前消失、日志无 Python 异常，PUT 得到 000。该轮不作为证据；以 8901/8902 两次固定真实 PID 的受控复现为准。若主管要求，可再跑第三次独立实例复核。

### 2.3 P1：SDK 独立事件循环，`loop.stop()` 不落 FastAPI 主循环

| 证据 | 文件:行 | 内容 |
|---|---|---|
| SDK 在 import 时捕获当前 loop | `lark_channel\ws\client.py:41` | `loop = asyncio.get_event_loop()` |
| Client 实例保存该 loop | `lark_channel\ws\client.py:198` | `self._loop = loop` |
| SDK 阻塞式 start 用该 loop | `lark_channel\ws\client.py:243/250/252/255/256` | `loop.run_until_complete(...)` / `loop.create_task(...)` |
| SDK 自身 bg loop 的 stop | `lark_channel\channel\channel.py:1461` | `loop.call_soon_threadsafe(loop.stop)`，其中 `loop = self._bg_loop`（:1450） |
| bg loop 是独立新循环 + 独立线程 | `lark_channel\channel\channel.py:1537/1549` | `loop = asyncio.new_event_loop()`；`threading.Thread(..., name="lark-channel-bg")` |
| 适配器把 SDK 全局 loop 换成专用循环 | `src/ccp/channels/feishu.py:538-539` | `loop = asyncio.new_event_loop()`；`ws_client.loop = loop` |

独立探针（模拟“在 FastAPI 运行中 import”后调用 `_ensure_sdk_loop`）：

```text
main_loop_id= 1276807733872
sdk_loop_id= 1276826957008
sdk_loop_is_main= False
sdk_loop_is_running= False
sdk_loop_is_closed= False
adapter_sdk_loop_is_main= False
client.py:243: loop.run_until_complete(self._connect())
client.py:250: loop.run_until_complete(self._disconnect_and_reconnect())
client.py:252: loop.run_until_complete(self._disconnect())
client.py:255: loop.create_task(self._ping_loop())
client.py:256: loop.run_until_complete(_select())
```

结论：SDK 的阻塞 loop 被替换为专用、初始未运行的新循环；`FeishuChannel._stop_bg_loop` 只 stop 自己的 `_bg_loop`（独立线程），不会 stop FastAPI 主循环。动态侧 PUT 后主进程继续服务 health/test，与该结论一致。**PASS。**

---

## 3. 测试 fake 漏检是否补上 — PASS

### 3.1 旧 fake 已同形

`tests/channels/test_feishu_sdk.py:63-65` 现在为：

```python
    @property
    def is_ready(self) -> bool:
        return self.ready
```

即旧 fake 不再是“可调用方法”，与真实 SDK 1.4.0 的 property 同形。

### 3.2 新契约用例直接 import 真实 SDK

`tests/test_feishu_sdk_contract.py` 新增 5 个用例：

| 用例 | 行 | 作用 |
|---|---:|---|
| `test_health_reads_is_ready_property_and_returns_not_ready` | 49 | health 只读、不启动 SDK |
| `test_health_accepts_ready_property_without_calling_it` | 62 | 只读 property，不调用 |
| `test_start_awaits_background_once_and_keeps_main_loop_alive` | 73 | start 只等一次、主循环仍运行 |
| `test_real_sdk_1_4_0_shape_without_network` | 89 | **直接 import 真实 `lark_channel.FeishuChannel`** |
| `test_config_put_keeps_process_alive_and_test_is_200` | 98 | PUT/health/test 端到端 |

关键断言原文（`tests/test_feishu_sdk_contract.py:88-95`）：

```python
def test_real_sdk_1_4_0_shape_without_network():
    from lark_channel import FeishuChannel

    assert isinstance(FeishuChannel.is_ready, property)
    assert inspect.iscoroutinefunction(FeishuChannel.start_background)
    assert hasattr(FeishuChannel, "disconnect")
    assert hasattr(FeishuChannel, "send")
```

这是真实 SDK 类断形态，不是又一个 fake。SDK 专项自跑 **18 passed**（§4），包含该文件 5 条。**PASS。**

---

## 4. 测试真数自跑 — PASS

### 4.1 环境与命令

```powershell
cd D:\Chatbot\worktrees\feishu-sdk-r2
$env:PYTHONPATH='D:\Chatbot\worktrees\feishu-sdk-r2\src'
$env:CCP_CHANNEL_TOKEN_ENV='D:\Chatbot\staging\config\channel.env'   # 仅全量对齐阿拓口径时设置
& D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider
& D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests\channels -q -rs -p no:cacheprovider
& D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests\channels\test_feishu_sdk.py tests\test_feishu_sdk_contract.py -q -rs -p no:cacheprovider
```

环境：Python 3.13.14、pytest 9.2.0、`lark-channel-sdk 1.4.0`。

### 4.2 真实结果

| 闸门 | 命令条件 | 结果 | 耗时 | 退出码 |
|---|---|---|---:|---:|
| 全量（不带 token env） | 上述全量命令，未设 `CCP_CHANNEL_TOKEN_ENV` | **632 passed, 25 skipped** | 167.38s | 0 |
| 全量（带 token env） | 设 `CCP_CHANNEL_TOKEN_ENV=D:\Chatbot\staging\config\channel.env` | **639 passed, 18 skipped** | 168.34s | 0 |
| 渠道专项 | `pytest tests\channels` | **149 passed** | 57.06s | 0 |
| 飞书 SDK 专项 | `test_feishu_sdk.py + test_feishu_sdk_contract.py` | **18 passed** | 2.30s | 0 |

墙钟：全量带 env 169.35s；全量不带 env 168.31s；渠道 57.8s；SDK 3.01s。

### 4.3 与阿拓自报的差异

- 阿拓自报 **639 / 渠道 149 / SDK 18**：在 `CCP_CHANNEL_TOKEN_ENV` 下**全部对上**。
- 不设该 env：632 passed / 25 skipped，差的 7 条为 token 依赖 skip：
  - `tests\test_channel_accept.py:229` [6]：`config/channel.env` 缺少 token，无法聚合后执行链路；
  - `tests\test_console_channel_embed.py:37` [1]：缺少 publisher/approver token。
- 这是环境条件差异，不是用 skip/deselect 凑绿；7 条在带 env 时实际执行并 passed。

### 4.4 无 addopts / deselect

`pyproject.toml:34-37` 只有：

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
testpaths = ["tests"]
```

仓库内不存在 `pytest.ini / setup.cfg / tox.ini`；命令未带 `-k` / `--deselect`；`git diff f43f2ce..dcbf01e -- tests` 中 `skip / xfail / deselect` 命中 **0**。

### 4.5 18 条 skip 与基线 `41f53db` 逐条一致

比对文件：

- 基线：`D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-baseline-41f53db.txt`
- 本轮：`D:\Chatbot\.accept-tmp\acc-dcbf01e-full-tokenenv.txt`

```text
BASELINE_SKIP_ROWS= 15 TOTAL= 18
CURRENT_SKIP_ROWS= 15 TOTAL= 18
BASELINE_LINES= [68, 153, 157, 161, 165, 169, 173, 177, 181, 185, 189, 193, 197, 201, 205]
CURRENT_LINES= [68, 153, 157, 161, 165, 169, 173, 177, 181, 185, 189, 193, 197, 201, 205]
LINE_SEQUENCE_EQUAL= True
COUNT_SEQUENCE_EQUAL= True
REASON_EQUAL= True
```

即 4 条 AC（`:68`）+ 14 条 smoke（`:153…:205`），行号、计数、原因全部一致，未新增 skip。

**测试副作用（已清理）**：带 token env 的全量跑后，机器上残留 `8815`/`8816` 两个测试用进程（`mock_channels.py 8816`、`ccp --port 8815`），已在本轮收尾 stop；8787 未受影响。建议后续补 fixture teardown，避免测试残留。

---

## 5. `0600` 字面清零 — FAIL（字面；源码 0）

### 5.1 整树原文

```powershell
cd D:\Chatbot\worktrees\feishu-sdk-r2
git grep -n -E '0600|0o600' dcbf01e
```

输出 15 行：

```text
dcbf01e:desktop/src-tauri/Cargo.lock:2750:checksum = "32e265784ad618884abaea0600a9adf15393368d840e0222d101a072f3f7534d"
dcbf01e:docs/evidence/v1.5.0/AC-10/run-20261124-203810/flow.json:131:      "args_digest": "sha256:92f9444382ae2aa902960600130aa3fc6578a933ebf2d36bff721518f9b47ed9",
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:20:| 4 | 安全核查 | **PASS** | 49 个文件 0 处明文凭证；... 注：密钥文件在 Windows 实测 `0666`，`0600` 未成立（§4.4 单列） |
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:33:6. **`0600` 在 Windows 未成立。** 代码在创建密钥时用 `os.open(..., 0o600)` 并 `chmod 0o600`...
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:220:## 4. 安全核查 — PASS（无明文）；0600 子项未成立
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:280:### 4.4 密钥文件权限（0600）— 未成立
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:286:fd = os.open(str(path), flags, 0o600)
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:288:os.chmod(path, 0o600)   # POSIX 上确保 0600；Windows 忽略即可
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:299:- 代码层：有 `0o600` 的创建意图与 `chmod`。
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:300:- **Windows 实际：`0666` + 继承 ACL，`0600` 不成立**。
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:301:- 影响：不是明文泄露（密钥内容仍是 Fernet key，凭证是 `enc:v1:` 密文）；但“密钥文件 0600”这条在 Windows 上不能签字。
dcbf01e:docs/evidence/v1.7.0/acceptance/ACCEPTANCE.md:308:- 密钥文件权限：Windows `0666`，`0600` 未成立 → **子项 FAIL（平台限制）**。
dcbf01e:docs/evidence/v1.7.0/channels/r2/README.md:49:| Security `0600` literals in target files | **0** | `security-0600-clean.txt` |
dcbf01e:docs/evidence/v1.7.0/channels/r2/security-0600-clean.txt:1:﻿0600_literals_in_targets=0
dcbf01e:docs/ops/V160-RELEASE-BLOCKER-20261126.md:179:| 展开值 | `13800008000` / `330106000000001234`（无效占位号码） |
```

分类：

| 类别 | 行数 | 说明 |
|---|---:|---|
| 哈希/校验串（Cargo.lock、sha256 digest） | 2 | 子串巧合，不是权限字面 |
| 历史验收报告 `ACCEPTANCE.md`（按 `34647a8` 判） | 10 | 上一份报告对 `0600` 的讨论与代码引用；不是本轮代码 |
| 本轮证据 README / `security-0600-clean.txt` | 2 | 说明文字与文件名本身含 `0600` |
| ops 文档手机号占位 | 1 | `13800008000` 子串巧合 |

### 5.2 源码/目标文件口径

```powershell
git grep -n -E '0600|0o600' dcbf01e -- src tests README.md CHANGELOG.md pyproject.toml constraints.txt requirements-channels.txt
echo $LASTEXITCODE
```

```text
（无输出）
SRC_SCOPE_EXIT=1
```

`src/ccp/channels/security.py` 已改为：

```python
_POSIX_KEY_MODE = stat.S_IRUSR | stat.S_IWUSR
...
fd = os.open(str(path), flags, _POSIX_KEY_MODE)
...
os.chmod(path, _POSIX_KEY_MODE)
```

即**源码/目标文件 0 命中，权限语义仍是 0600（POSIX only；Windows 走 ACL）**。

### 5.3 判定

- 按交接“整树 `git grep` 应 0 命中”的**字面口径：FAIL**（15 命中）。
- 按阿拓 README 的“target files 0”口径：PASS（`src/tests` 0）。
- 建议主管明确口径：若要求整树字面 0，需要处理历史验收报告与证据文件名（不建议删除证据）；若只要求源码/目标文件，则本项改判 PASS。当前不模糊，按交接字面判 **FAIL**。

---

## 6. 安全与生产零改动 — PASS

### 6.1 证据目录明文凭证扫描

扫描范围：`D:\Chatbot\worktrees\feishu-sdk-r2\docs\evidence\v1.7.0\channels`（含 r2 新证据，51 个文件）。模式：`enc:v1:`、PEM 私钥、JSON `app_secret/secret/password/token` 字符串、`Bearer`、`cli_` 真实 app_id、GitHub/OpenAI/AWS/Slack token。

```text
SCAN_FILES=51
HITS=2
HIT bearer dependency-matrix-v2.md:63: Bearer initialize
HIT enc_prefix README.md:70: enc:v1:
```

两处均为说明性文字，不是凭证：

- `dependency-matrix-v2.md:63`：`MCP | 无 token 401；Bearer initialize；tools/list=81...`
- `README.md:70`：`Fernet 加密，密文前缀 enc:v1:...`

**实际明文凭证 0，密文 `enc:v1:` 0，PEM 0，真实 app_id/token 0。**

### 6.2 `_public_config` 仍剔除 credentials

```powershell
$env:PYTHONPATH='D:\Chatbot\worktrees\feishu-sdk-r2\src'
& D:\Chatbot\staging\.venv\Scripts\python.exe D:\Chatbot\.accept-tmp\scan_evidence_secrets.py
```

输出：

```text
PUBLIC_CONFIG= {"app_id": "cli_probe", "channel": true, "has_secret": true}
PUBLIC_CONFIG_ASSERT=OK
```

输入含 `app_secret: "plain-secret-value"` 与 `credentials: {"app_secret": "enc:v1:ciphertext"}`；输出两者都不存在，只有 `has_secret: true`。代码位置：`src/ccp/services/bots.py:56-74`（`credentials` 在 69-72 整体 pop）。

### 6.3 接口只回 configured + last4

隔离实例 `PUT /api/channels/feishu/config` 与 `GET /api/channels/feishu` 返回：

```json
"credentials": {
  "app_secret": {"configured": true, "last4": "cret"},
  "encrypt_key": {"configured": false, "last4": ""},
  "verification_token": {"configured": false, "last4": ""}
}
```

断言：

```text
CONTAINS_LAST4=True
CONTAINS_CONFIGURED=True
CONTAINS_PLAINTEXT=False
CONTAINS_ENC_PREFIX=False
```

没有回传 `placeholder-r2-secret` 原文，也没有 `enc:v1:` 密文。代码位置：`src/ccp/channels/security.py:319-336`、`src/ccp/channels/registry.py:394`。

### 6.4 生产 `D:\Chatbot\app` 零改动

```text
APP_HEAD=dc6b1dab04bc087e4014cefe62358e4bf7bd32e1
APP_PORCELAIN_LINES=19
APP_STATUS_IDENTICAL
PORT8787_PID=22776 START=2026-11-24 16:30:36
```

- HEAD `dc6b1da`：与证据一致。
- 19 行 `git status --porcelain`：与 `D:\Chatbot\staging\docs\evidence\v1.7.0\channels\app-git-status.txt` **逐字一致**（`Compare-Object` 无差异）。
- 8787：PID `22776`、启动 `2026-11-24 16:30:36`，未重启。
- 本轮未对 `D:\Chatbot\app` 执行写操作；未重启 8787。

**PASS。**

---

## 7. 边界与未验证项 — 未验证

真实平台 live UAT **未做**，本轮不能宣称“已真实联调”：

1. 飞书真实租户：动态实例用的是 `cli_r2probe` / `cli_r2probe2` fake app_id，SDK 返回 `1000040346: app_id is invalid`；没有真实收发消息、没有真实事件订阅、没有真实长连接。
2. 真实凭证只能由老板在渠道页自行录入（不经过 bot），本轮未输入任何真实 app_secret / encrypt_key / verification_token。
3. 其余渠道（Telegram/Discord/企业微信/公众号/抖音/快手/小红书）的 live UAT 不在本轮 7 条范围；沿用上一份报告的未验证边界。
4. 要关闭本项，至少需要：真实飞书自建应用凭证、真实租户、`PUT config` 后 `connected=true`、真实消息收发、事件回调签名/AES 验证、失败重连与 30 分钟 soak 的真实平台版。

---

## 8. 环境与证据路径

| 项 | 值 |
|---|---|
| Python | `D:\Chatbot\staging\.venv\Scripts\python.exe`，3.13.14 |
| pytest | 9.2.0 |
| `lark-channel-sdk` | 1.4.0（`D:\Chatbot\staging\.venv\Lib\site-packages\lark_channel`） |
| 全量（不带 env）原始输出 | `D:\Chatbot\.accept-tmp\acc-dcbf01e-full.txt` |
| 全量（带 env）原始输出 | `D:\Chatbot\.accept-tmp\acc-dcbf01e-full-tokenenv.txt` |
| 渠道原始输出 | `D:\Chatbot\.accept-tmp\acc-dcbf01e-channels.txt` |
| SDK 专项原始输出 | `D:\Chatbot\.accept-tmp\acc-dcbf01e-sdk18.txt` |
| 动态实例 8901 数据 | `D:\Chatbot\.accept-tmp\dcbf01e-data2` |
| 动态实例 8902 数据/日志 | `D:\Chatbot\.accept-tmp\dcbf01e-data3`（`server.log`） |
| 动态实例 8899（首轮，不计入） | `D:\Chatbot\.accept-tmp\dcbf01e-data` |
| 本报告落盘后 staging 状态 | 本轮新增 `?? docs/evidence/v1.7.0/acceptance/ACCEPTANCE-dcbf01e.md`（报告本身，非代码）；上一轮未跟踪的 `?? docs/evidence/v1.7.0/acceptance/ACCEPTANCE-f43f2ce.md` 仍在，非本轮新增 |

**一句话总结：两个阻断缺陷（property 误调用、SDK 抢主循环）已由本轮独立复现确认修复，测试数字在文档环境下可复现；但按交接的 7 条闸门，第 1 条因 `src/ccp/api/app.py` 越界、第 5 条因整树 `0600` 字面 15 命中，不能签字 PASS。**
