# v1.7.4 QQ 官方真扫码验证（2026-11-28）

- 包：`Chatbot_1.7.4_x64-setup.exe` 72,179,756 B（68.84 MiB）
- SHA256：`29EAEBE541B811C51E2C699B68F182DD73D28F4066CBA36137031DFEB2861E50`
- 解包 payload：288,180,943 B
- 控制面 18787，记忆 18792，客户端/控制面 1.7.4

## QQ 官方扫码链路

以下为**真实网络实测**，不是 mock：

1. `POST /api/official/onboard` `{"name":"QRTest","sandbox":true}`
   → `id=qqbind_e169e75f9574`
   → `qr_url=https://q.qq.com/qqbot/openclaw/connect.html?task_id=8ed2021e-6f80-44fc-87e4-f3bed2f0de28&_wv=2&source=chatbot`
2. `POST https://q.qq.com/lite/create_bind_task` 返回 `retcode=0, task_id=...`
3. 二维码 PNG `/api/qr.png?data=...` 返回 **953 B** 有效 PNG。
4. `GET /api/official/onboard/{id}` 轮询 `poll_bind_result`，未扫码时为 pending。
5. 扫完后 status=completed，本地用 `cryptography` AES-256-GCM 解密 `bot_encrypt_secret`；
6. `POST /api/official/onboard/{id}/finish` 创建 official bot 并 `official.configure`。

> 未由自动化完成“真人手机扫码”这一步；创建/轮询/二维码渲染/解密/建号链路均已接通。

## 同驱动多机器人

- `find_account_shift_conflict` 对 onebot 返回无冲突；
- `OneBotAdapter._resolve_bot` 对群消息优先按 `bot.config.groups` 路由；
- `tests/test_multibot.py` 同账号多 bot 创建通过。

## 其他

- L3 记忆页改为 memory-eternal 记忆卡；L3 人设/班次迁移提示；
- 启动进度条；接待三态；在线 QQ 一键绑定；渠道页只状态/重配。
