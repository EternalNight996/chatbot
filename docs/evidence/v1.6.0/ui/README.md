# v1.6.0 A-01/02/03 UI 证据（a27bdd4 基线）

**结论：U-01–U-08 8/8 PASS。** 本轮在 8796 + 临时库重拍 U-01/U-03/U-03b/U-04；U-02、U-05–U-08 沿用 34ab3fb 的真实图（页面/JS SHA 未变）。

- HEAD：`a27bdd4`（含 `fc8aa85 fix(v160): enforce group caps in reply policy`）
- 页面 HTML：`66CDF916…A88249`，16,592 B
- 页面 JS：`2A4DA9DD…F72CC`，41,356 B
- 路由/入口：`8f3ef2f`（`GET /v160-admin` + “v1.6.0 管理台”）
- 默认真实 API；只有 `?demo=1` 显示演示数据。所有截图无 demo 徽标，1280×720。

## 本轮重拍

| # | 文件 | 字节 | 断言 |
|---|---|---:|---|
| U-01 | `U-01-groups-list.png` | 62,947 | UI 新建 555000111，限额 **2/10**；3 行；其余两行 5/30 |
| U-03 | `U-03-edit-locked.png` | 78,540 | 群号/机器人锁定；弹窗限额 2/10 |
| U-03b | `U-03b-rebind-confirm.png` | 69,284 | rebind 二次确认；可填理由 |
| U-04 | `U-04-approval-events.png` | 80,310 | 真实 create/submit/approve/revoke；detail 的 from→to 直接显示 |

rebind 真实 `POST .../rebind {new_bot_id, reason}` 200；旧行 revoked + 新行 pending，总行数 3→4（PRD 已拍板口径，不是缺陷）；事件 detail 含 `from_bot/to_bot`。

## 沿用（34ab3fb；页面/JS SHA 未变）

| # | 文件 | 字节 | 断言 |
|---|---|---:|---|
| U-02 | `U-02-duplicate-409.png` | 69,649 | duplicate 409 `group_bot_exists`，行数 3 不变 |
| U-05 | `U-05-config-effective-layers.png` | 74,306 | 五键 PUT 200；effective 五键齐全 |
| U-06a/b/c | `U-06a-config-409.png` / `U-06b-config-diff.png` / `U-06c-rollback-confirm.png` | 75,370 / 60,455 / 81,538 | 旧 base 409+diff；回滚 200 revision 5 |
| U-07 | `U-07-persona-raw-readonly.png` | 96,891 | 来源“机器人自定义”；拟人关闭只读“原始策略” |
| U-08 | `U-08-persona-preview.png` / `U-08b-persona-history.png` | 92,896 / 60,458 | 三档矩阵均承认 AI；发布 2→3；history 5（含别名测试） |

## 验证明细

`verify.txt` 含每项请求/响应码与断言；`REAL-U03-rebind.json`、`REAL-U04-events.json` 为 rebind/事件原始响应。末行 `FINAL_U01_U08=PASS`。

## 边界

- 未改后端代码、未改 `src/ccp/web`、未改生产/staging。
- 8796 已停；生产 8787 仍 PID 22776；`D:\Chatbot\data\ccp.db` 未动；staging 未动。
