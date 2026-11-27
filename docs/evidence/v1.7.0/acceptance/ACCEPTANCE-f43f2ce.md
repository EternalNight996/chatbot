# v1.7.0 独立验收报告（冻结 SHA `f43f2ce`）

| 项 | 值 |
|---|---|
| 验收人 | 阿验-测试验收（独立于开发，不写生产代码） |
| 目标分支 | `feat/channels-all` |
| 冻结 SHA | `f43f2ced62146c27239a1bab1b9b89abe02852e5` |
| 工作树 | `D:\Chatbot\staging` |
| 验收时间 | 2026-11-27 04:31–04:40（UTC+8） |
| 本报告 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\ACCEPTANCE-f43f2ce.md` |
| 上一份报告（未覆盖） | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\ACCEPTANCE.md`（按 `34647a8` 判） |

## 0. 结论（首屏）

**发版闸门：PASS（条件性）。7 项中 6 项 PASS、1 项未验证；代码包可出，但真实平台 live UAT 未验证，发布说明不得宣称已真实联调。**

| # | 验收项 | 结论 | 关键依据 |
|---|---|---|---|
| 1 | 冻结真实性 | **PASS** | 开工与收尾两次均 `HEAD=f43f2ce…`、`git status --porcelain` 0 行；报告落盘后唯一新增是本报告文件本身，无代码改动 |
| 2 | 测试真数 | **PASS** | 自跑全量 **634 passed / 18 skipped / 0 failed，168.24s**；渠道专项 **149 passed / 0 skipped，56.77s**；无 addopts、无 deselect，18 条 skip 与基线 `41f53db` 逐条一致 |
| 3 | 证据可读 | **PASS** | capability-matrix 13 平台 × 6 字段；fixtures-replay `passed=true`、6 条 `network_requests=0`；curl 8 项一致；soak JSON `1800s / 60 样本 / 0 异常断连` 字段自洽（本人未重跑 30 分钟 soak） |
| 4 | 口径修正 | **PASS** | `tree_sha256` 已撤，改 `app-zero-change.md` + 19 行 `app-git-status.txt`；Windows `0600` 误述已改为 `icacls` 实测（字面 "0600" 仍余 5 处，均为 POSIX 限定，见 §4.2） |
| 5 | 安全 | **PASS** | 54 份证据文件明文扫描 0 命中；947 个跟踪文本仅 1 处测试常量误报；`_public_config` 整体剔除 `credentials`；接口只回 `configured+last4`；`enc:v1:` 实测通过 |
| 6 | 生产零改动 | **PASS** | app HEAD `dc6b1da`；19 行 status 与证据逐字一致；8787 PID `22776`、启动 `2026-11-24 16:30:36`；文件数/字节与证据快照一致 |
| 7 | 边界与未验证项 | **未验证** | 5 个真适配器真实账号 live UAT、飞书真实租户路径、半适配器真实请求、企微群机器人收消息、公众号 48h 窗口均未验（见 §7） |

### 0.1 与开发者自报的差异点名

- **数字全部对上，无造假**：阿拓自报 `634/18`、渠道 `149`、矩阵 13、soak `1800s/60/0`，我重跑/核对结果一致。
- **描述差异 A（不阻断）**：`docs/evidence/v1.7.0/channels/README.md:109-110` 称 18 条跳过是「需 8790 或发布 token」；实测 4 条缺 8790 `/healthz`，14 条需 8790 **且** `CCP_CHANNEL_SMOKE=1`。跳过条目与基线 `41f53db` 的 18 条逐条相同，未新增。
- **描述差异 B（不阻断）**：`README.md:160` 写 soak `1801s`，`ws-soak-frozen.json` 是 `duration_seconds=1800`、60 个样本到 `t=1800`；1801 应为墙钟计时，字段本身自洽。
- **口径残留 C（见 §4.2）**：`0600` 字样仍见 `README.md:71`、`security.py:236/296/301/302`，均为 POSIX 限定；旧的「Windows 上 0600」结论已不存在。若主管要求字符串级清零，此项应按字面判 FAIL。
- **扫描文件数说明**：上一份报告写「49 个文件」，本轮同一脚本扫到 **54** 个（冻结后又新增证据文件），两轮均为 0 命中。

---

## 1. 冻结真实性 — PASS

### 1.1 开工检查

```powershell
cd D:\Chatbot\staging
git rev-parse HEAD
git rev-parse --abbrev-ref HEAD
git status --porcelain
(git status --porcelain | Measure-Object -Line).Lines
```

输出（2026-11-27 04:31 前后，UTC+8）：

```text
f43f2ced62146c27239a1bab1b9b89abe02852e5
feat/channels-all
--- porcelain ---
--- porcelain count ---
0
```

### 1.2 收尾检查（写报告前）

```powershell
cd D:\Chatbot\staging
$ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'
git rev-parse HEAD
git status --porcelain
git diff --stat
```

输出（`FINAL_CHECK_AT=2026-11-27 04:37:21 +08:00`）：

```text
f43f2ced62146c27239a1bab1b9b89abe02852e5
PORCELAIN_LINES=0
（git diff --stat 无输出）
```

### 1.3 报告落盘后的状态

本报告写入后 `git status --porcelain` 唯一新增为：

```text
?? docs/evidence/v1.7.0/acceptance/ACCEPTANCE-f43f2ce.md
```

即：**没有代码、测试、配置、证据文件被修改**；只有本报告这个交付物本身是未跟踪文件。上一轮 `34647a8` 判 FAIL 的「HEAD 漂移 + 工作树脏」在本轮未出现。

---

## 2. 测试真数 — PASS

### 2.1 环境与配置

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe -V          # Python 3.13.14
.\.venv\Scripts\python.exe -m pytest --version   # pytest 9.2.0
$env:PYTEST_ADDOPTS                     # 空
```

`pyproject.toml:34-37` 只有：

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
testpaths = ["tests"]
```

无 `addopts`；仓库内 `pytest.ini / setup.cfg / tox.ini` 不存在；命令未带 `-k` / `--deselect`；`git diff 41f53db..f43f2ce -- tests scripts` 中没有任何新增的 `pytest.mark.skip / skipif / xfail / deselect`。

### 2.2 自跑命令与结果

```powershell
cd D:\Chatbot\staging
.\.venv\Scripts\python.exe -m pytest -q -rs
.\.venv\Scripts\python.exe -m pytest tests\channels -q -rs
```

真实结果：

```text
634 passed, 18 skipped, 3 warnings in 168.24s (0:02:48)
FULL_EXIT=0   （墙钟 169.18s）

149 passed, 2 warnings in 56.77s
CHANNELS_EXIT=0 （墙钟 57.5s）
```

- 全量原始输出（会话临时文件）：`C:\Users\ADMINI~1\AppData\Local\Temp\dsh-prb9E3\acc-full-f43f2ce.txt`
- 渠道原始输出：`C:\Users\ADMINI~1\AppData\Local\Temp\dsh-prb9E3\acc-channels-f43f2ce.txt`
- 补充复跑安全/API 用例：`pytest tests\channels\test_security.py tests\channels\test_api.py -q` → **22 passed in 11.48s，exit 0**

### 2.3 skip 条目不新增（与基线逐条比对）

| 来源 | 条数 | 原因 | 基线 `41f53db` |
|---|---|---|---|
| `tests\test_channel_accept.py:68` | 4 | 8790 `/healthz` 不可达，AC 未执行 | 同 4 条 |
| `tests\test_channel_accept.py:153,157,…,205` | 14 | smoke 需 8790 + 写 staging `channel.db`，需 `CCP_CHANNEL_SMOKE=1` | 同 14 条 |
| **合计** | **18** | | **18，逐条相同** |

基线原始输出：`D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-baseline-41f53db.txt:9-24`（末行 `483 passed, 18 skipped in 114.18s`）。

### 2.4 已声明的阈值放宽

`README.md:111-113` 声明：`scripts/channel_accept.py:ps_json` 的 PowerShell 采集超时从 30s 放宽到 **60s**，原因是本机并发 Tauri 构建导致采集超时；代码见 `scripts\channel_accept.py:1015-1016`，注释明确「只放宽采集超时，不改变任何判定条件」。本轮该组 18 条仍全部 skip，**没有用它凑绿**。

> 警告说明：1 条 `lark_channel` 的 `datetime.utcfromtimestamp` DeprecationWarning；另有 pytest 写 `.pytest_cache` 权限被拒的警告（目录只读），均不影响任何用例判定。

---

## 3. 证据可读 — PASS

证据根目录：`D:\Chatbot\staging\docs\evidence\v1.7.0\channels\`
校验脚本：`D:\Chatbot\.accept-tmp\acc_f43f2ce_checks.py`（只读，27 项检查全 PASS，`CHECKS_EXIT=0`）

### 3.1 capability-matrix.json

`D:\Chatbot\staging\docs\evidence\v1.7.0\channels\capability-matrix.json`

| 检查 | 结果 |
|---|---|
| `count` / 实际 items | 13 / 13 |
| 平台唯一性 | 13 个唯一：`qq_onebot, qq_official, telegram, discord, feishu, wecom, wecom_bot, wechat_mp, wechat_personal, douyin, kuaishou, xiaohongshu, mock` |
| 每项 6 字段 | `official_api / requires_approval / can_send_text / can_send_image / can_receive / notes` 全部存在，0 缺失 |
| `live` 类型 | 13 项均为 bool |

### 3.2 fixtures-replay.json

`D:\Chatbot\staging\docs\evidence\v1.7.0\channels\fixtures-replay.json`

```text
passed=true；items=6；每条 parsed=1、duplicate_parsed=0、network_requests=0、live=false
```

覆盖 douyin / kuaishou / xiaohongshu 各 2 条夹具，`network_requests` 实测值 `[0,0,0,0,0,0]`。

### 3.3 curl-*.json 一致性

| 检查 | 结果 |
|---|---|
| `curl-config-good.json` | `bot_token.last4=1234`、`configured=true`、响应只有 `configured/last4` |
| `curl-status.json` | 同一 `bot_id=bot_ef7d70d7c343`，`last4=9999` |
| `curl-config-bad.json` | 同一 bot，`last4=9999` |
| `curl-matrix.json` | `count=13`、items=13 |
| `curl-test-success.json` | `ok=true` |
| `curl-test-failure.json` | `ok=false`、`error_code=unauthorized` |
| `curl-wechat-personal.json` | `ok=false`、`error_code=not_supported` |
| 响应泄密检查 | 4 个 config/status/matrix 响应中无 8 位以上 secret/token 明文 |

### 3.4 soak 证据

`D:\Chatbot\staging\.channels-evidence\ws-soak-frozen.json`

```text
duration_seconds=1800
samples=60（t=30,60,...,1800，步长 30，网格连续）
connected=false 的样本 = 0
last_error 非空 = 0
unexpected_disconnects=0
passed=true
websockets_version=15.0.1
```

**本人未重跑 30 分钟 soak**：上表是对开发者证据的字段自洽核对，不当作我自己的实测。若要本人实测，运行
`D:\Chatbot\staging\scripts\channel_ws_soak.py`，真实时长与断连数需另记。

---

## 4. 口径修正 — PASS（附字面残留说明）

### 4.1 `tree_sha256=6189…` 已撤销

命令：

```powershell
cd D:\Chatbot\staging
git grep -n 'tree_sha256\|6189' -- docs/evidence/v1.7.0
Get-ChildItem docs\evidence -Recurse -Filter 'app-hash*'
```

结果：

- 全仓仅 2 处 **撤销声明**：`docs\evidence\v1.7.0\channels\README.md:9`、`docs\evidence\v1.7.0\channels\app-zero-change.md:3`；无任何 `app-hash-*.json` 文件残留（脚本 `evidence.no_app_hash_files` PASS）。
- 新口径文件已存在：
  - `D:\Chatbot\staging\docs\evidence\v1.7.0\channels\app-zero-change.md`
  - `D:\Chatbot\staging\docs\evidence\v1.7.0\channels\app-git-status.txt`（19 行全文）
- `app-zero-change.md` 写明：app HEAD `dc6b1dab04bc087e4014cefe62358e4bf7bd32e1`、`git status --porcelain` 19 行、8787 PID 22776 / 启动 `2026-11-24 16:30:36`。
- 我用脚本把 `app-git-status.txt` 与实时 `git -C D:\Chatbot\app status --porcelain` 逐行比对：`saved=19 live=19 equal=True`（脚本 `app.status_literal` PASS）。

### 4.2 `0600` → `icacls` 实测

冻结提交 `f43f2ce` 的实际 diff：

```diff
-    2. ``data_dir/credential.key``，首次自动生成并尽量设为 0600。
+    2. ``data_dir/credential.key``，首次自动生成。POSIX 上尝试 0600；
+       Windows 上 chmod 不改变 ACL，实际权限以 ``icacls`` 为准（见
+       ``docs/evidence/v1.7.0/channels/credential-key-acl.txt``）。
...
-    try:  # POSIX 上确保 0600；Windows 忽略即可
+    try:  # POSIX 上 0600；Windows 的 chmod 不改 ACL，实际权限以 icacls 为准
```

README 同样从「`data_dir/credential.key`（0600）」改为「POSIX 尝试 0600，Windows 为继承 ACL，实测口径见 `credential-key-acl.txt`」。

实测 ACL（我 04:36 重跑 `icacls`，与证据文件一致）：

```text
D:\Chatbot\staging\.channels-evidence\data\credential.key
  NT AUTHORITY\SYSTEM:(I)(F)
  WIN-20260731YJX\Administrator:(I)(F)
  Mandatory Label\Low Mandatory Level:(I)(NW)
Successfully processed 1 files; Failed processing 0 files
```

证据文件：`D:\Chatbot\staging\docs\evidence\v1.7.0\channels\credential-key-acl.txt`（18 行，含 file/dir 两次 icacls）。

**字面残留（点名，供主管裁决）**：

| 文件 | 行号 | 内容性质 |
|---|---|---|
| `docs\evidence\v1.7.0\channels\README.md` | 71 | 「POSIX 尝试 0600，Windows 为继承 ACL」 |
| `src\ccp\channels\security.py` | 236 | docstring「POSIX 上尝试 0600」 |
| `src\ccp\channels\security.py` | 296 | `os.open(..., 0o600)` POSIX 模式参数 |
| `src\ccp\channels\security.py` | 301-302 | `os.chmod(path, 0o600)` + POSIX 注释 |

判定说明：**旧的「Windows 上 0600」结论已删除**，改写为 icacls 实测；残留 5 处均为 POSIX 限定或 POSIX 模式参数，不是旧口径。按「实质口径」判 **PASS**；若主管要求「0600 字符串必须从 README 与 docstring 清零」，这 5 处未满足，应按字面判 **FAIL**。

---

## 5. 安全 — PASS

### 5.1 明文凭证扫描

复用上一份验收的同一脚本：`D:\Chatbot\.accept-tmp\scan_secrets.py`

```text
roots = D:\Chatbot\staging\src\ccp\channels + D:\Chatbot\staging\docs\evidence\v1.7.0
类型 = .json/.md/.txt/.log
输出：scanned_files 54 hits 0
```

上一份报告在 `34647a8` 时是 49 个文件 0 命中；本轮证据目录增加了文件，故为 54，仍 0 命中。

补充高置信度扫描（我另写）：`D:\Chatbot\.accept-tmp\acc_secret_scan2.py`，覆盖 **947 个 git 跟踪文本文件**（.py/.json/.md/.txt/.toml/.ps1/.js/.html/.sql 等），规则含 Telegram/Discord token、私钥、AWS/GitHub/OpenAI/Slack token、`app_secret/client_secret/bot_token/...` 长赋值：

```text
scanned_text_files 947 hits 1
('tests/channels/test_feishu.py', 18, 'assign_secret', 18)
```

该命中是：

```python
ENCRYPT_KEY = "feishu-encrypt-key"   # tests/channels/test_feishu.py:18
```

测试常量，非真实凭证；**真实凭证 0 命中**。

### 5.2 `_public_config` 剔除 credentials

`D:\Chatbot\staging\src\ccp\services\bots.py:56-78`：

```python
for key in _SECRET_CONFIG_KEYS:   # ("app_secret", "client_secret")，第 43 行
    if key in cfg:
        cfg.pop(key)
        redacted = True
if "credentials" in cfg:
    # 渠道凭证只以 Fernet 密文存在于 config.credentials，绝不出 API。
    cfg.pop("credentials")
    redacted = True
```

### 5.3 接口只回 `configured + last4`

- `src\ccp\channels\registry.py:394` 调 `public_credential_fields(...)`；`src\ccp\channels\security.py:317` 起只组装 `{configured, last4}`。
- `curl-config-good.json` / `curl-status.json` 实测只含 `{"configured":true,"last4":"1234|9999"}`，无 token 原文。
- `tests\channels\test_security.py:68-70`、`tests\channels\test_api.py:56-82` 覆盖；上述 22 条安全/API 用例复跑全 passed。

### 5.4 `enc:v1:` 前缀与往返

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 -c "import sys; sys.path.insert(0,r'D:\Chatbot\staging\src'); from ccp.channels.security import CredentialVault; key=open(r'D:\Chatbot\staging\.channels-evidence\data\credential.key','rb').read(); v=CredentialVault(key=key); ct=v.encrypt('TEST-SECRET-1234'); print('prefix=',ct[:7],'roundtrip=',v.decrypt(ct),'is_encrypted=',v.is_encrypted(ct),'plaintext_in_ct=',('TEST-SECRET-1234' in ct))"
```

输出：

```text
prefix= enc:v1: roundtrip= TEST-SECRET-1234 is_encrypted= True plaintext_in_ct= False
ENC_EXIT=0
```

### 5.5 密钥文件

- 路径：`D:\Chatbot\staging\.channels-evidence\data\credential.key`
- 未被 git 跟踪：`git ls-files --error-unmatch …` 退出 1；`.gitignore:55` 命中 `.channels-evidence/`（`git check-ignore -v` 输出 `.gitignore:55:.channels-evidence/`）。
- 权限以 §4.2 的 icacls 实测为准（SYSTEM/Administrator 完全控制、继承 ACL），不再声称 0600。

---

## 6. 生产零改动 — PASS

生产区：`D:\Chatbot\app`（只读核查，未写入、未重启）

### 6.1 仓库状态

```powershell
git -C D:\Chatbot\app rev-parse HEAD
git -C D:\Chatbot\app rev-parse --abbrev-ref HEAD
git -C D:\Chatbot\app status --porcelain
```

```text
dc6b1dab04bc087e4014cefe62358e4bf7bd32e1
HEAD（detached）
19 行（全文见 app-git-status.txt）
```

19 行与 `D:\Chatbot\staging\docs\evidence\v1.7.0\channels\app-git-status.txt` 逐字一致（脚本 `saved=19 live=19 equal=True`），也与上一份验收 `ACCEPTANCE.md` 的基线 AC-19 一致。

### 6.2 进程

```text
PID 22776
ProcessName chatbot-ccp
StartTime   2026/11/24 16:30:36
Path        D:\Chatbot\app\.venv\Scripts\chatbot-ccp.exe
Listener    127.0.0.1:8787
```

启动时间未变，**未重启 8787**。

### 6.3 文件数/字节（非判定快照）

```text
app_files=16094  app_bytes=2081425919  at=2026-11-27T04:37:10+08:00
```

与 `app-zero-change.md` 的 03:52 快照 `16094 / 2,081,425,919` 完全一致；按新口径仍只作快照，不作签字项。

---

## 7. 未验证边界（不阻断代码包，但必须标注）

| # | 项 | 状态 | 现有证据 | 验它需要什么 |
|---|---|---|---|---|
| 7.1 | Telegram / Discord / 飞书 / 企微 / 公众号 5 个真适配器真实账号 live 收发 | **未验证** | 仅本机 mock server；渠道 149 条用例全绿；`capability.live=true` 是产品标记，不是 UAT 证明 | 老板在渠道页录入真实凭证，做一轮收/发 UAT |
| 7.2 | 飞书 `lark-channel-sdk` 真实租户路径（`SecurityConfig(strict)`、真实事件订阅/长连接） | **未验证** | 13 条 SDK 构造/单测；未连真实租户 | 真实飞书自建应用 + 事件订阅回调/长连接 |
| 7.3 | 飞书 `feishu_impl=raw` 手写 JSON 帧与官方 protobuf 帧 live 对拍 | **未验证** | raw 15 条单测；仅回退路径 | 真实租户下 raw 与 sdk 双跑对拍 |
| 7.4 | 抖音 / 快手 / 小红书真实请求 | **未验证** | `live=false`、`requires_approval=true`；6 条夹具回放 `network_requests=0` | 平台企业资质审核 + 真实应用凭证 |
| 7.5 | 企业微信群机器人收消息 | **未验证（设计不支持）** | `capability.can_receive=false`，仅 webhook 出站 | 无；如需收消息必须换应用消息模式 |
| 7.6 | 微信公众号 48 小时客服消息窗口 | **未验证** | 代码/文档已注明限制；无真实关注者会话 | 真实服务号 + 关注者交互 |

---

## 8. 复现清单（全部只读）

| 用途 | 命令/路径 |
|---|---|
| 冻结 HEAD/状态 | `cd D:\Chatbot\staging; git rev-parse HEAD; git status --porcelain` |
| 全量测试 | `.\.venv\Scripts\python.exe -m pytest -q -rs`（168.24s） |
| 渠道专项 | `.\.venv\Scripts\python.exe -m pytest tests\channels -q -rs`（56.77s） |
| 证据一致性 | `.\.venv\Scripts\python.exe -X utf8 D:\Chatbot\.accept-tmp\acc_f43f2ce_checks.py`（27/27 PASS） |
| 明文扫描（旧脚本） | `.\.venv\Scripts\python.exe -X utf8 D:\Chatbot\.accept-tmp\scan_secrets.py`（54 files / 0 hits） |
| 高置信扫描 | `.\.venv\Scripts\python.exe -X utf8 D:\Chatbot\.accept-tmp\acc_secret_scan2.py`（947 files / 1 test-constant hit） |
| 密钥 ACL | `icacls D:\Chatbot\staging\.channels-evidence\data\credential.key` |
| 生产只读 | `git -C D:\Chatbot\app rev-parse HEAD; git -C D:\Chatbot\app status --porcelain` |

**阿验本轮未改任何代码、未 commit/stash/checkout、未动 `D:\Chatbot\app`、未重启 8787。**
