# v1.7.8 个人 QQ 归属与一号一机器人（2026-11-28）

## 个人 QQ

- 18787 不再显示空的在线 QQ 列表，改为「个人 QQ 由主控 8787 托管」+ 打开 8787。
- 个人 QQ 的在线账号、绑定、机器人只在 8787 管理。
- 18787 只保留飞书 + QQ 官方。

## 一号一机器人

- 恢复 `find_account_shift_conflict`：同 transport/同账号/同班次再次创建 → **409 account_shift_conflict**。
- 删除 OneBot 多机器人按群路由的临时逻辑。
- `tests/test_multibot.py`、`tests/test_shift_v2.py` 共 28 项通过。

## 包

- `Chatbot_1.7.8_x64-setup.exe` 72,177,149 B（68.83 MiB）
- SHA256：`6AA22365ADFE2121F2148F9A4723BCF5C3ADEDEB103D26C0C531905A71AE972E`
- 18787 控制面 / 18794 私有记忆；官方机器人 connected=true
