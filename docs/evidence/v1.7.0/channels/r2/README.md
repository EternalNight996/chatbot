# v1.7.0 飞书 SDK r2 fix evidence

- Base: `f43f2ce`（冻结树，作废）
- Fix branch: `fix/v170-feishu-sdk-r2`
- New freeze SHA: 见回执（本文件随提交落在新 SHA 上）
- No push, no tag, no production restart, no `D:\Chatbot\app` change.

## Defect A: is_ready property

`lark-channel-sdk 1.4.0` exposes `FeishuChannel.is_ready` as a **property**.
The adapter called it as `is_ready()`, raising `TypeError: 'bool' object is
not callable` in `start`/`health`. `health` also attempted to start the SDK,
which caused `POST /api/channels/feishu/test` to return 500.

Fixed by one accessor `FeishuSdkAdapter._is_ready()`: read property; call only
if the value is callable. `health` is now read-only and raises
`ChannelError("feishu_not_ready")`; the route returns HTTP 200 with
`ok:false`.

## Defect B: SDK owns control-plane loop

`lark-channel-sdk`'s `WSClient.start` captures a module-level loop and calls
`run_until_complete`; when imported inside the running FastAPI loop, the
SDK's cleanup called `loop.stop()` and killed the control plane.

Fixed by assigning the SDK's WS client a dedicated idle event loop before
`start_background` (`_ensure_sdk_loop`). The adapter still uses the SDK's
single `start_background` API and never stops the control-plane loop.

## Live isolated instance

`live-config-health-test.json` / `.txt`:
- initial `/api/health` 200
- `PUT /api/channels/feishu/config` (`feishu_impl=sdk`) 200
- process still alive after config
- `/api/health` 200 after config
- `POST /api/channels/feishu/test` 200, `ok:false`,
  `error_code=feishu_not_ready`

## Tests

| Gate | Result | File |
|---|---:|---|
| Feishu SDK contract/integration | 5 passed | `pytest-feishu-sdk-18.txt` (18 total with existing SDK tests) |
| Full suite | **639 passed, 18 skipped** | `pytest-full-639.txt` |
| Channel suite | **149 passed** | `pytest-channels-149.txt` |
| QQ official WS | **32 passed** | `pytest-qqws-32.txt` |
| MCP | 401 → Bearer → **81 tools** → `fleet_list_bots` OK | `mcp-smoke.json`, `mcp-result.json` |
| Security `0600` literals in target files | **0** | `security-0600-clean.txt` |

Full run used `CCP_CHANNEL_TOKEN_ENV=D:\Chatbot\staging\config\channel.env`
without copying the token file into the worktree; skipped count is the same
18 as the frozen baseline (4 AC + 14 smoke, no deselect).

## Notes

- The prior `f43f2ce` is invalid and was not reused.
- `D:\Chatbot\app` remains HEAD `dc6b1da`, 19 porcelain entries; 8787 PID 22776.
- The test fake in `tests/channels/test_feishu_sdk.py` now uses a property,
  matching the real SDK; the SDK shape contract imports the real
  `lark_channel.FeishuChannel` without network calls.

- Token idle: 3 passed (pytest-token-idle-3.txt) — Feishu/WeCom/WeChatMP 10s idle refresh 0.
