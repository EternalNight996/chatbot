# v1.4.0 后端返工证据（2026-11-23）

结论：4 个返工项已完成；指定三套 23 passed，返工范围全量 254 passed、0 failed、0 xfail。当前字面全量另有 v1.5.0 QA 并发新增的 2 个失败（与本轮无关，详见下）。未 commit、未 push、未重启 8787、未接真 QQ。

## 改动

| 文件 | 改动 |
|---|---|
| `src/ccp/api/app.py` | 无论 `CCP_ONEBOT_URL` 是否为空都创建 `OneBotAdapter`（L244-250）；全局 URL 仅作缺省回落 |
| `src/ccp/adapters/onebot.py` | 端点为空时抛 `onebot_endpoint_missing`，不再发相对路径 `/send_group_msg`（L431） |
| `src/ccp/api/routes.py` | `POST /api/event` 与 `/api/onebot/event` 同一 handler（L818-819） |
| `schema/roles_v140.sql` | 新增；xiaomeng 12:00-24:00 日班、xiaofen 00:00-12:00 夜班，只改 shift_* |
| `src/ccp/db.py` | roles_v112 之后执行 roles_v140（L44-46）；roles_schema_version=3（L60） |
| `schema/roles_v112.sql` | 冲突更新时保护 v1.1.2 旧班次 / v1.4.0 新班次上的人工 persona |
| `src/ccp/seed.py` | 3 个演示 bot 显式 `transport=mock`、`mode=mock`（L14/24/34） |
| `tests/test_multibot.py` | 新增空 URL 双端点 chat/send+message.send、空 URL shift 两条测试 |
| `tests/test_onebot.py` | 新增 `/api/event` 别名 401/200 测试 |
| `tests/test_console_api.py` | 新增 personas 与 roles/state 班次字段一致性断言 |
| `tests/test_shift_roles.py` | 删除 strict xfail；新增旧班次升级保留人工 persona 测试 |
| `tests/test_core.py` | 新增全新 mock 库 official 计数为 0 测试 |

说明：`git diff --stat` 里还有此前未提交的 official 多 AppID 改动与桌面端改动；本表只列本轮返工文件。`schema/roles_v140.sql` 与 `tests/test_multibot.py` 是未跟踪新文件。

## 测试

```powershell
$env:TMP='D:\Chatbot\staging\tmp\v140-rework'; $env:TEMP=$env:TMP
.venv\Scripts\python.exe -m pytest tests/test_multibot.py tests/test_onebot.py tests/test_console_api.py -p no:cacheprovider -q
```

- 指定三套：23 passed in 36.02s（`pytest-three.txt`）
- 新增/修正用例：9 passed in 10.41s（`pytest-new.txt`）
- 返工范围全量（排除并发新增的 `tests/test_channel_accept.py`）：254 passed in 69.15s（`pytest-full.txt`），0 failed、0 xfail
- 当前字面全量（包含 v1.5.0 QA 15:55 新增的 `tests/test_channel_accept.py`）：258 passed、2 failed、14 skipped（`pytest-full-literal.txt`）。2 个 failed 是 AC-06（8790 健康检查后服务瞬断，BLOCKED）与 AC-19（硬比对 `D:\Chatbot\data\ccp.db`，生产库正被 8787 写入，SHA 每次变化），与本轮返工无关；未改其测试、未动生产库。
- 固定端口 3010/3011 现场探针：20001 → 3010、20002 → 3011，各自 token/text 正确（`probe-3010-3011.txt`）
- `tests/test_shift_roles.py` 已无 xfail（`xfail-check.txt`）

## 真实 staging DB 副本迁移

`migration-live-copy.txt`：复制 `data/ccp.db` 到临时目录后迁移（原库不动）。

- xiaomeng：18:00-24:00 晚班 → 12:00-24:00 日班
- xiaofen：00:00-06:00 夜班 → 00:00-12:00 夜班
- 两人 persona 迁移前后 sha256 前 16 位均为 `e22fbfc3f63653cd`，736 字符，未被覆盖

## 未验证

- 真实 QQ / 真实 SnowLuma 网关未接入；双端点 pytest 用随机端口，另用固定 3010/3011 假服务做现场探针。
- `/api/event` 只经 TestClient 验证，未在 8787/8788 活服务上做外网 webhook 回调。
- 真实 QQ 账号登录、真实群消息发送未验证。

## 回滚

未 commit（HEAD `bb269ba`）。按文件恢复本轮 12 个修改/新增文件即可；新增 `schema/roles_v140.sql` 删除。`tests/test_multibot.py` 本轮只新增了两条用例，回滚时删除这两个测试函数即可，不要整文件删除（它还包含上一轮 official 多 AppID 测试）。
