# v1.7.0 渠道全接入 · 独立验收报告

| 项 | 值 |
|---|---|
| 验收人 | 阿验-测试验收（独立于开发，不写生产代码） |
| 验收时间 | 2026-11-27 02:52–03:23（UTC+8） |
| 被验仓库 | `D:\Chatbot\staging` |
| 交接分支 / HEAD | `feat/channels-all` / `34647a8`（交接单写“最终 HEAD”） |
| 验收时实际 HEAD | `be01433`（2026-11-27 03:12:53，比交接版本多 3 个提交） |
| 代码/测试数字的固定快照 | `D:\Chatbot\.accept-tmp\v170-34647a8`（`git archive 34647a8`，不依赖会变动的工作树） |
| 生产区 | `D:\Chatbot\app`（只读；未改一字节、未重启 8787） |

## 结论（6 项）

| # | 验收项 | 结论 | 关键依据 |
|---|---|---|---|
| 1 | 提交与分支真实性 | **FAIL** | 分支、未推送、未合并、`62 files / +6794 / −5` 均对；但 HEAD 已到 `be01433`≠`34647a8`，工作树验收结束时仍有 7 个已跟踪文件改动 + 115 个未跟踪项 |
| 2 | 测试真数 | **PASS** | `34647a8`：621 passed / 18 skipped，渠道专项 136 passed / 0 skipped；基线 `41f53db` 独立复跑 483 passed / 18 skipped；639 collected，无 addopts/deselect；18 条 skip 全为既有 8790 验收项 |
| 3 | 证据文件机器读 | **PASS** | capability-matrix 13 平台、6 个要求字段齐备；fixtures-replay `passed=true` 且 6 项 `network_requests=0`；curl 成功/401/状态/矩阵一致；抖音/快手/小红书 `live=false` + `requires_approval=true`，小红书 `send_*` 返回 `not_supported` |
| 4 | 安全核查 | **PASS** | 49 个文件 0 处明文凭证；`_public_config` 整体剔除 `credentials`；接口只回 `configured`+`last4`；`enc:v1:` 前缀与解密实测通过。注：密钥文件在 Windows 实测 `0666`，`0600` 未成立（§4.4 单列） |
| 5 | 生产零改动 | **PASS** | PID 22776、启动 `2026-11-24 16:30:36`、exe 一致；app HEAD `dc6b1da` 与 19 行 `git status` 逐字对基线；`15228 / 2,069,525,440 B` 口径吻合。注：`tree_sha256=6189…` 无法复现，单列未验证（§5.3） |
| 6 | 边界与未验证项 | **未验证** | 无真实平台凭证，5 个真适配器只对 localhost mock 验证；飞书长连接在 `34647a8` 是手写 JSON 帧，未与官方 protobuf 帧 live 对拍；3 个半适配器未发真实请求 |

> 上表按交接单指定的 `34647a8` 判定。当前 HEAD `be01433` 的补充复验（633/18、148/0）见 §7，不改变上表。

## 首屏点名：与交接单/开发者自报不一致

1. **HEAD 不是 `34647a8`，且验收期间一直在动。** 02:52 首次核查时 HEAD 已是 `45cc384`；03:12:53 又前进到 `be01433`（飞书 SDK 迁移提交）。交接单 02:50 写的“最终 HEAD 34647a8”在交接时已过期。`34647a8` 只是当前 HEAD 的祖先。
2. **工作树不干净。** 02:52 时有 111 个未跟踪项、已跟踪文件 0 改动；02:54 起阿拓在同一工作树写 `feishu.py`（+288 行）与 `pyproject.toml`，导致我 02:56 跑渠道专项时出现一次 `ImportError: cannot import name 'FeishuAdapter'`（写盘中的瞬时状态）。03:23 验收结束时仍有 7 个已跟踪文件改动、115 个未跟踪项。
3. **README 自报数字在验收期间被改写。** 02:52 读到的是“621 passed / 136 passed”；03:12 提交后改成“633 passed / 148 passed”。两套数字我都重跑并各自对上（621/18、136/0 对应 `34647a8`；633/18、148/0 对应 `be01433`），但它们是两个不同提交，不能混为一次交付。
4. **“生产树 15228 files / 2,069,525,440 B”不是全树。** 它恰好等于“排除隐藏目录”后的结果（19 个 `.git`，含 18 个测试夹具里的嵌套仓库）；包含隐藏目录的全树是 **16094 files / 2,081,425,919 B**。两个口径差 866 files / 11,900,479 B，必须写明口径，否则数字会被误读。
5. **`tree_sha256=6189…` 无法复现。** 我用文件数/字节完全一致的文件集，试了行格式、sha256sum、JSON、Merkle、内容拼接等 1000+ 种聚合口径，均未得到该值；证据目录也没有生成脚本（§5.3）。这是证据可复现性缺口，不是生产被改。
6. **`0600` 在 Windows 未成立。** 代码在创建密钥时用 `os.open(..., 0o600)` 并 `chmod 0o600`，但 Windows 实测密钥文件 `st_mode=0o666`、ACL 继承（SYSTEM/Administrator FullControl）。密文本身是 `enc:v1:`，无明文泄露；若发版口径要求 Windows 也 0600，需要补 ACL 收紧（§4.4）。

---

## 1. 提交与分支真实性 — FAIL

### 1.1 命令与输出

```powershell
cd D:\Chatbot\staging
git rev-parse --abbrev-ref HEAD
# feat/channels-all

git rev-parse HEAD
# be01433cd41689dabd4a47d230f0a6a7cb3d79df

git log --oneline 3c30aa1..34647a8
# 34647a8 test(channels): record final production zero-change check
# fb7d915 test(channels): record 136 channel and 621 full pytest evidence
# 45ce32b fix(channels): stop token refresh busy loops in wecom/wechat_mp
# 8c5d960 feat(channels): v1.7.0 5 real + 3 half adapters, encrypted creds, capability matrix

git diff --shortstat 41f53db..34647a8
#  62 files changed, 6794 insertions(+), 5 deletions(-)

git branch -r --contains 34647a8
# （空）

git status --porcelain=v1
#  M docs/evidence/v1.7.0/channels/README.md
#  M docs/evidence/v1.7.0/channels/feishu-sdk-refactor.md
#  M docs/evidence/v1.7.0/channels/pytest-channels-final.txt
#  M docs/evidence/v1.7.0/channels/pytest-full-after-sdk.txt
#  M scripts/channel_ws_soak.py
#  M src/ccp/channels/feishu.py
#  M tests/channels/test_feishu_sdk.py
#  ?? … 115 个未跟踪项

git branch -vv
# * feat/channels-all  be01433 feat(channels): sdk feishu with raw fallback, pin channels dependencies
# （无 upstream，即未 push）
```

### 1.2 版本漂移时间线

| 时间（UTC+8） | HEAD | 事件 |
|---|---|---|
| 02:31:26 | `34647a8` | 交接单所称“最终 HEAD” |
| 02:40:37 | `d38f7a3` | docs：依赖矩阵与网络探测 |
| 02:48:57 | `45cc384` | docs：v2 选型、依赖、NAT/公网能力矩阵 |
| 03:12:53 | `be01433` | feat：飞书 SDK + raw 回退、channels 依赖 pin |

### 1.3 结论

- 分支是 `feat/channels-all`：PASS。
- 未 push：无 upstream，`git branch -r --contains 34647a8` 为空：PASS。
- 未合并：只有 `feat/channels-all` 包含 `34647a8`：PASS。
- `62 files / +6794 / −5`：与 `41f53db..34647a8` 完全一致：PASS。
- **HEAD 不是 `34647a8`、工作树不干净：FAIL。**

这不是代码缺陷，是“交接固定版本”与“开发继续提交”之间的口径冲突；但按交接单字面要求（最终 HEAD 34647a8、工作树干净）只能判 FAIL。

---

## 2. 测试真数 — PASS

### 2.1 复跑方式

为避免“边写边测”，把 `34647a8` 用 `git archive` 固定到 `D:\Chatbot\.accept-tmp\v170-34647a8`，复制本地 `config/channel.env`（仅本地测试 token），并在临时目录 `git init + git add -A` 让安全测试的 `git ls-files` 可用（只在临时快照，不动 staging 的 git 状态）。

```powershell
$dst='D:\Chatbot\.accept-tmp\v170-34647a8'
$env:PYTHONPATH="$dst\src"
cd $dst
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider
# 621 passed, 18 skipped, 0 failed in 175.89s (0:02:55)

D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests/channels -q -rs -p no:cacheprovider
# 136 passed, 0 skipped, 0 failed in 58.93s

D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest --collect-only -q -p no:cacheprovider | Select-Object -Last 1
# 639 tests collected in 0.93s（在 34647a8 快照内执行）
```

### 2.2 基线独立复跑（41f53db）

```powershell
# 同样用 git archive 固定 41f53db 到 D:\Chatbot\.accept-tmp\v160-41f53db
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider
# 483 passed, 18 skipped, 0 failed in 114.18s (0:01:54)
```

与开发者自报“基线 483/18”一致；`621 − 483 = 138`，其中渠道新增 136 条 + `tests/test_shift_v2.py` 新增 2 条，数量对得上。

### 2.3 18 条 skip 的 id 与原因

全部在 `tests/test_channel_accept.py`（不是 `tests/channels/` 的渠道单测）：

| 数量 | 测试 id | 原因 |
|---|---|---|
| 4 | `test_ac02_tools_list`、`test_ac03_readonly_token_cannot_write`、`test_ac04_no_approval_no_execution`、`test_ac06_idempotency` | 8790 未起，`/healthz` 不 Ready；AC 记未执行 |
| 14 | `test_smoke_s01_migration` … `test_smoke_s14_dispatch_page` | smoke 需 8790 + 写 staging `channel.db`；要设 `CCP_CHANNEL_SMOKE=1` |

该文件在基线 `41f53db` 与 `34647a8` 的 blob 完全相同：

```powershell
git rev-parse 41f53db:tests/test_channel_accept.py
# 380c6147b16b39fa8d8e47176f4c87935ecde7fd
git rev-parse 34647a8:tests/test_channel_accept.py
# 380c6147b16b39fa8d8e47176f4c87935ecde7fd
```

说明 18 条 skip **不是本轮新增、不是把新用例改写成 skip**。

### 2.4 没有用 deselect / 改门槛凑绿

- `pyproject.toml` 的 `[tool.pytest.ini_options]` 只有 `asyncio_mode`、`asyncio_default_fixture_loop_scope`、`testpaths`，**没有 addopts、deselect、-k**。
- `639 collected = 621 passed + 18 skipped`，没有被排除的用例。
- `41f53db..34647a8` 的判定相关改动只有 3 个文件、32 insertions / 2 deletions：
  - `scripts/channel_accept.py:1011-1016`：PowerShell 采集超时 30s→60s（只放宽采集超时，不改判定）。
  - `src/ccp/services/shift_v2.py:130-140`：修 `16:00–00:00` 被误判 `shift_time_invalid`，按 24:00 处理。
  - `tests/test_shift_v2.py`：+22 行，新增该边界的回归用例。
- diff 中没有新增 `pytest.skip` / `pytest.mark.skip` / `xfail`。

**结论：PASS。**

---

## 3. 证据文件机器读 — PASS

### 3.1 capability-matrix.json

```powershell
cd D:\Chatbot\staging
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 -c "import json; d=json.load(open(r'docs/evidence/v1.7.0/channels/capability-matrix.json',encoding='utf-8')); print(d['version'], d['count'], len(d['items']))"
# 1.7.0 13 13
```

| 检查 | 结果 |
|---|---|
| 平台数 | 13：`qq_onebot / qq_official / telegram / discord / feishu / wecom / wecom_bot / wechat_mp / wechat_personal / douyin / kuaishou / xiaohongshu / mock` |
| 6 个要求字段 | 13 个平台全部具备：`official_api / requires_approval / can_send_text / can_send_image / can_receive / notes` |
| 实际字段数 | 每个平台 9 个（另有 `label / live / status`），与 README 的“6 字段”表述不完全一致，但不缺字段 |

半适配器实测值：

| 平台 | live | requires_approval | can_send_text | can_send_image | status |
|---|---|---|---|---|---|
| douyin | false | true | true | true | requires_approval |
| kuaishou | false | true | true | true | requires_approval |
| xiaohongshu | false | true | false | false | requires_approval |

`src/ccp/channels/xiaohongshu.py:22-30`：`send_text`/`send_image` 均返回 `SendResult(ok=False, error_code="not_supported", detail={"reason": "xiaohongshu_no_public_api"})`。

### 3.2 fixtures-replay.json

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 -c "import json; d=json.load(open(r'docs/evidence/v1.7.0/channels/fixtures-replay.json',encoding='utf-8')); print(d['passed'], len(d['items']), [(i['platform'], i['network_requests']) for i in d['items']])"
# True 6 [('douyin', 0), ('douyin', 0), ('kuaishou', 0), ('kuaishou', 0), ('xiaohongshu', 0), ('xiaohongshu', 0)]
```

- `passed=true`：PASS。
- 6 个回放项（3 平台 × 2 夹具）全部 `network_requests=0`：PASS。
- 顶层 `network="none"`、`live=false`：与半适配器口径一致。

### 3.3 curl 证据

| 文件 | 关键字段 | 判定 |
|---|---|---|
| `curl-test-success.json` | `ok=true, platform=telegram, error_code=null, latency_ms=370, detail.account.id=7001, mode=webhook` | PASS |
| `curl-test-failure.json` | `ok=false, error_code=unauthorized, detail.status=401` | PASS |
| `curl-status.json` | `configured=true, credentials.bot_token={configured:true,last4:"9999"}`，无 token 原文 | PASS |
| `curl-wechat-personal.json` | `ok=false, error_code=not_supported, reason=wechat_personal_no_official_api` | PASS |
| `curl-matrix.json` | `version=1.7.0, count=13, items=13`；三个半适配器 `live=false` / `requires_approval=true` | PASS |

### 3.4 README 引用路径

用脚本解析 `34647a8` 快照 README 的 51 个单行反引号 token：

- 41 个解析到真实文件/目录，全部存在（含 `capability-matrix.json`、`fixtures-replay.json`、`curl-*.json`、`pytest-full.txt`、`pytest-channels.txt`、`app-hash-*.json`、`src/ccp/channels/*`、`tests/channels/fixtures/*` 等）。
- 10 个不是文件路径，而是代码标识/分支名/行号锚点：`bot.enable/disable`、`channel*`、`data_dir/credential.key`、`feat/channels-all`、`feat/v150-channel-p0`、`scripts/channel_accept.py:ps_json`、`send_*`、`src/ccp/services/shift_v2.py:132-140`、`tests/test_shift_v2.py::test_shift_end_at_midnight_is_24_hours_boundary` 等；对应文件/测试本身存在。
- **没有发现 README 提到但缺失的证据文件。**

**结论：PASS。**

---

## 4. 安全核查 — PASS（无明文）；0600 子项未成立

### 4.1 明文 token/secret 扫描

```powershell
cd D:\Chatbot\staging
# 已知 token 形态
Get-ChildItem src\ccp\channels,docs\evidence\v1.7.0 -Recurse -File -Include *.py,*.json,*.md,*.txt,*.log |
  Select-String -Pattern 'AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|xox[bap]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJhbGciOi'
# 无匹配

git grep -n -E 'AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|xox[bap]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' 34647a8 -- src/ccp/channels docs/evidence/v1.7.0
# exit=1（无匹配）

# JSON key / 文本赋值扫描（token|secret|password|credential|api_key）
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 D:\Chatbot\.accept-tmp\scan_secrets.py
# scanned_files 49 hits 0
```

`curl-config-good.json` / `curl-config-bad.json` 里只有 `last4`（`1234` / `9999`），没有 token；`curl-status.json` 同样只回 `configured` + `last4`。

安全回归用例 `tests/test_no_hardcoded_secrets.py` 在 621/18 全量中通过（含 `test_desktop_sources_do_not_embed_gateway_password`、`test_no_legacy_prefixed_credential_in_tracked_files`）。

### 4.2 接口脱敏

`src/ccp/services/bots.py:56-78`：

```python
def _public_config(row: dict) -> dict:
    ...
    if "credentials" in cfg:
        # 渠道凭证只以 Fernet 密文存在于 config.credentials，绝不出 API。
        cfg.pop("credentials")
        redacted = True
    ...
```

- `credentials` 整体 `pop`（第 69-72 行），不按字段挑。
- `app_secret` / `client_secret` 也在 `_SECRET_CONFIG_KEYS`（第 43 行）里被剔除。

`src/ccp/channels/security.py:315-332`：

```python
def public_credential_fields(config, secret_fields, vault) -> dict:
    """只返回 configured + last4，绝不返回密文或明文。"""
    ...
    out[field] = {"configured": configured, "last4": last4}
```

调用点：`src/ccp/channels/registry.py:394`（`ChannelRegistry.status`，380-430 行）。状态输出只含 `configured`/`last4`，不含 `enc:v1:` 密文或原文。

### 4.3 密文前缀

```powershell
D:\Chatbot\staging\.venv\Scripts\python.exe -X utf8 -c "import sys; sys.path.insert(0,r'D:\Chatbot\staging\src'); from ccp.channels.security import CredentialVault; key=open(r'D:\Chatbot\staging\.channels-evidence\data\credential.key','rb').read(); v=CredentialVault(key=key); ct=v.encrypt('TEST-SECRET-1234'); print(ct[:7], v.decrypt(ct), v.is_encrypted(ct))"
# enc:v1: TEST-SECRET-1234 True
```

`security.py:227`：`_ENC_PREFIX = "enc:v1:"`。PASS。

### 4.4 密钥文件权限（0600）— 未成立

`security.py:287-303`：

```python
flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
fd = os.open(str(path), flags, 0o600)
...
os.chmod(path, 0o600)   # POSIX 上确保 0600；Windows 忽略即可
```

Windows 实测现有密钥 `D:\Chatbot\staging\.channels-evidence\data\credential.key`：

```text
Length 44
Python st_mode & 0o777 = 0o666
ACL（继承）：S-1-4-… Modify；NT AUTHORITY\SYSTEM FullControl；WIN-20260731YJX\Administrator FullControl
```

- 代码层：有 `0o600` 的创建意图与 `chmod`。
- **Windows 实际：`0666` + 继承 ACL，`0600` 不成立**。
- 影响：不是明文泄露（密钥内容仍是 Fernet key，凭证是 `enc:v1:` 密文）；但“密钥文件 0600”这条在 Windows 上不能签字。若发版口径要求 Windows 同等级保护，需补 ACL 收紧（只留运行账户 + SYSTEM）。

### 4.5 安全结论

- 明文凭证：0 命中 → PASS。
- 接口回传：只 `configured` + `last4`，`credentials` 整体剔除 → PASS。
- 密文前缀：`enc:v1:` 实测 → PASS。
- 密钥文件权限：Windows `0666`，`0600` 未成立 → **子项 FAIL（平台限制）**。

---

## 5. 生产零改动（只读）— PASS（tree_sha256 子项未验证）

### 5.1 进程

```powershell
Get-NetTCPConnection -LocalPort 8787 -State Listen | Select-Object -First 1
Get-Process -Id 22776 | Select-Object Id,Path,StartTime
```

| 项 | 实测 | 基线 | 判定 |
|---|---|---|---|
| 监听 | `127.0.0.1:8787` | 同 | PASS |
| PID | 22776 | 22776 | PASS |
| exe | `D:\Chatbot\app\.venv\Scripts\chatbot-ccp.exe` | 同 | PASS |
| 启动时间 | `2026-11-24 16:30:36.7080954 +08:00` | `2026-11-24 16:30:36` | PASS |

### 5.2 仓库状态

- app HEAD：`dc6b1dab04bc087e4014cefe62358e4bf7bd32e1`，与 `docs\evidence\v1.5.0\AC-19\baseline.txt` 一致。
- app `git status --porcelain`：19 行（18 M + 1 ??），与基线第 22-42 行逐字一致。
- AC-19 在 621/18 全量中连续跑两次均 PASS（`test_ac19_production_zero_change` 内部跑两遍），含 `ccp.db` 无 `channel_*` 表、schema_meta 三版本不变。

### 5.3 树文件数 / 字节 / SHA256

独立遍历 `D:\Chatbot\app`（只读，不写）：

| 口径 | files | bytes | 独立指纹（自定义算法） |
|---|---|---|---|
| 全树（含隐藏目录） | **16094** | **2,081,425,919** | `927ce4897bd2413a5c5973af9c01f2553c5af78a768ea4e1a96a9f8212d16c42` |
| 排除隐藏目录（开发者口径） | **15228** | **2,069,525,440** | `48f2460f4b323fa87d93081701067d902e62dcefd489df64fb9da74819baa800` |

- 开发者自报的 `15228 / 2,069,525,440 B` 与“排除隐藏目录”口径**逐字节吻合**。
- 差的 866 files / 11,900,479 B 全是隐藏目录：1 个生产 `.git` + 18 个测试夹具里的嵌套 `app\.git`（`.qa-tmp`、`.qa-tmp-final`、`.qa-tmp-lead`、`pytest-of-Administrator`、`_acl-recovery` 下）。
- 我自定的指纹算法：按相对路径（小写）排序，逐行 `relpath|size|sha256hex\n` 求 SHA256；上表两个值仅用于后续基线，**不是**开发者声称的 `tree_sha256`。

**`tree_sha256=6189203763b82bbb8aacd72b24bfb66220205020a61ecaf7824e373ada42d86e` 未能复现。** 已尝试：

- 每文件 `path+hash` / `hash+path` / `path|size|hash` / `sha256sum` / `hashdeep` 等行格式；
- 相对/绝对路径、`\` 与 `/`、大小写 hash、LF/CRLF、有无尾换行、UTF-8/UTF-8 BOM/UTF-16LE；
- JSON（`Get-FileHash` 对象数组）紧凑/缩进；
- 目录 Merkle（name+child hash、hash-only、raw digest）；
- 文件内容顺序拼接（排序/遍历序、带路径前缀）。

证据目录里没有生成脚本或命令记录（`grep tree_sha256` 只命中 README 与 app-hash-*.json 自身）。因此这一项只能记 **未验证**；生产是否零改动由 §5.1/§5.2 的进程与 git 状态支撑。

**结论：PASS（进程/仓库/文件数口径）；`tree_sha256` 子项未验证。**

---

## 6. 边界与未验证项 — 未验证

| # | 未验证项 | 现状 | 验它需要什么 |
|---|---|---|---|
| 6.1 | 5 个真适配器（Telegram / Discord / 飞书 / 企微 / 公众号）真实账号 live | 全部只对 localhost mock server 验证；无真实平台凭证 | 老板在渠道页录入真实凭证，做一轮收发 UAT |
| 6.2 | 飞书长连接帧格式 | `34647a8` 用手写 JSON 帧（`event_ws_url`），未与官方 protobuf 帧 live 对拍；webhook 验签/AES 解密有单测 | 用官方 SDK/真实飞书租户起长连接，抓帧对比 + 往返消息 |
| 6.3 | 抖音 / 快手 / 小红书真实请求 | `live=false`、`requires_approval=true`；只回放夹具，`network_requests=0`；小红书无公开开放平台 | 平台资质审核通过后，用真实应用凭证发请求 |
| 6.4 | 企业微信群机器人 | 只能出站，不能收 | 接受“只发不收”的产品口径即可，不按双向验 |
| 6.5 | 微信公众号客服消息 | 48 小时会话窗口限制 | 真实公众号 + 48h 内/外各测一次 |
| 6.6 | 30 分钟 WS soak（当前 HEAD） | 验收时开发者正在跑 `scripts\channel_ws_soak.py 1800`（03:16:28 启动，PID 31100/27620），报告落笔时未结束；我未采信其自报结果 | 等 soak 完整跑完，读它自己的退出码/日志，并由我重跑一次 |
| 6.7 | 当前 HEAD `be01433` 的飞书 SDK 路径 | 只有单测（`test_feishu_sdk.py` 12 条），无真实飞书租户 live | 同 6.1 + 6.2 |

**结论：未验证。** 不是“基本没问题”，是这些条件当前不具备，不能签字。

---

## 7. 补充复验：当前 HEAD `be01433`

> 这一节不改变 §1-§6 对 `34647a8` 的判定，只回答“开发者 03:12 新提交后，数字是否还对”。

### 7.1 提交与依赖

```powershell
cd D:\Chatbot\staging
git log -1 --format="%h %ci %s"
# be01433 2026-11-27 03:12:53 +0800 feat(channels): sdk feishu with raw fallback, pin channels dependencies

git diff --stat 34647a8..be01433
# 31 files changed, 2615 insertions(+), 8 deletions(-)
```

- 飞书默认走 `lark-channel-sdk` 的 `FeishuChannel`，`feishu_impl=raw` 保留手写 JSON 帧回退。
- `pyproject.toml` 新增 `channels = ["lark-channel-sdk==1.4.0", "discord.py==2.7.1"]`；`constraints.txt` 钉 `websockets==15.0.1`。
- 环境实测：`lark-channel-sdk 1.4.0`、`discord.py 2.7.1`、`websockets 15.0.1` 均已安装。

### 7.2 测试复跑

固定 `be01433` 到 `D:\Chatbot\.accept-tmp\v170-be01433`，同样复制本地 `config/channel.env`、临时 `git init`。

```powershell
$env:CCP_CHANNEL_BASE='http://127.0.0.1:1'   # 见下方说明
D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider
# 633 passed, 18 skipped, 0 failed, 1 warning in 169.92s (0:02:49)

D:\Chatbot\staging\.venv\Scripts\python.exe -m pytest tests/channels -q -rs -p no:cacheprovider
# 148 passed, 0 skipped, 0 failed, 1 warning in 57.79s
```

- 与 README 改写后的自报 **633 passed / 18 skipped、148 passed** 一致。
- 1 条 warning 是 `lark_channel` 自带 protobuf 的 `datetime.utcfromtimestamp()` DeprecationWarning，不是失败。
- 18 条 skip 仍是 `tests/test_channel_accept.py` 的 4 条 AC + 14 条 smoke，原因同 §2.3。

**关于 `CCP_CHANNEL_BASE=http://127.0.0.1:1`：** 第一次跑 `be01433` 时，`/healthz` 探针在 `127.0.0.1:8790` 出现 `SYN_SENT`（本机无监听、连接不被拒绝），日志约 1 分半没有新输出。为避免环境探针拖住全量，改为确定关闭的 `127.0.0.1:1` 复跑；既有的“8790 未就绪 → skip”分支立即生效。这只改变探针目标，不改变任何通过/失败判定。日志里 4 条 AC skip 的原因会显示 `127.0.0.1:1`。

### 7.3 当前 HEAD 仍不是冻结交付

验收结束时（03:23）`git status` 仍有 7 个已跟踪文件改动、115 个未跟踪项：

```text
 M docs/evidence/v1.7.0/channels/README.md
 M docs/evidence/v1.7.0/channels/feishu-sdk-refactor.md
 M docs/evidence/v1.7.0/channels/pytest-channels-final.txt
 M docs/evidence/v1.7.0/channels/pytest-full-after-sdk.txt
 M scripts/channel_ws_soak.py
 M src/ccp/channels/feishu.py
 M tests/channels/test_feishu_sdk.py
```

说明 `be01433` 之后开发仍在改 `feishu.py` 与测试；30 分钟 soak 也还在跑。**因此 `be01433` 只能算“当前提交的测试数字”，不能算最终发版状态；最终交付仍需在冻结提交上再验一次。**

---

## 8. 复现材料

| 材料 | 绝对路径 |
|---|---|
| 本报告 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\ACCEPTANCE.md` |
| 34647a8 全量日志 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-full-pinned3.txt` |
| 34647a8 渠道专项日志 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-channels-pinned.txt` |
| 41f53db 基线日志 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-baseline-41f53db.txt` |
| be01433 全量日志 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-full-be01433.txt` |
| be01433 渠道专项日志 | `D:\Chatbot\staging\docs\evidence\v1.7.0\acceptance\_pytest-channels-be01433.txt` |
| 34647a8 快照 | `D:\Chatbot\.accept-tmp\v170-34647a8` |
| 41f53db 快照 | `D:\Chatbot\.accept-tmp\v160-41f53db` |
| be01433 快照 | `D:\Chatbot\.accept-tmp\v170-be01433` |
| 生产逐文件清单（16094 行） | `D:\Chatbot\.accept-tmp\app-manifest.jsonl` |

复现顺序：

```powershell
# 1) 固定被验提交（不改 staging git 状态）
cd D:\Chatbot\staging
git archive --format=tar 34647a8 -o D:\Chatbot\.accept-tmp\v170-34647a8.tar
# 用 Python tarfile 解压（Windows tar 对中文路径会报 Invalid empty pathname）
D:\Chatbot\staging\.venv\Scripts\python.exe -c "import tarfile; tarfile.open(r'D:\Chatbot\.accept-tmp\v170-34647a8.tar').extractall(r'D:\Chatbot\.accept-tmp\v170-34647a8', filter='data')"
# 2) 复制本地 config/channel.env，临时 git init + git add -A（仅快照）
# 3) PYTHONPATH=<快照>\src，用 staging 的 .venv 跑 pytest
```

---

*验收人：阿验-测试验收。本报告只对上述提交/快照负责；仓库继续变动后需重新固定提交复验。*
