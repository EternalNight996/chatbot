# GitHub 仓库隐私体检 · EternalNight996/chatbot

- 体检时间：2026-11-25 00:20（中国时间）
- 仓库：https://github.com/EternalNight996/chatbot
- 可见性：public；创建 2026-11-21；默认分支 main；3 个提交；最新 v1.0.2
- 方法：拉取 main 快照 2,536,839 B / 123 个文件，文本全量正则扫描 + 截图逐张目检 + 提交元数据核对

## 结论

有暴露，但都是"标识类"，没有密钥、数据库、聊天记录。且邮箱与两个 QQ 号在 2020 年博客、crates.io 上早已公开，本仓库是多一份公开副本，不是首次泄露。

## 一、确认暴露项

| # | 项 | 位置 | 说明 | 是否本次新增 |
|---|---|---|---|---|
| 1 | 邮箱 `eternalnightyeah2@yeah.net` | 3/3 提交的 author + committer | 每个 commit 页面可见 | 否，博客/crates 已公开 |
| 2 | QQ 群 `984074316` | `docs/13-轮值闭环.md`(3)、`scripts/duty_agent.py`(3)、`src/ccp/api/mcp_server.py`(3)、`src/ccp/web/index.html`(2) | 含 `config.groups:[984074316]` 实例 | 群号在 crates.io 已公开 |
| 3 | 个人 QQ `2472674814` | `src/ccp/api/routes.py:1310` 默认 session、`:1340` 示例用户；`mcp_server.py:386` 注释 | 接口默认值直接写死 | 否，2020 博客公开 |
| 4 | 二维码 `docs/qq-qr.png` | 解码为 `txz.qq.com/p?k=...&f=1600001615`，302 到 im.qq.com | 疑似加好友/登录入口，链接含 token | 未知 |
| 5 | 值班名 `小梦`、bot_id `bot_f8d0f666c473` | `docs/13-轮值闭环.md` | 低敏感 | 否 |

## 二、未发现

- 无 `sk-` / `ghp_` / `AKIA` / 私钥 / Bearer 实值
- 无 `.env`、`config/`、`data/`、`*.db`、聊天记录
- 无手机号、身份证号
- 截图均为 mock 数据（`U-2048`/`U-5120` 等假会话 ID，无真实头像与聊天）
- 仅 main 分支；0 star / 0 fork / 0 issue；安装包各被下载 1 次

## 三、处置建议

1. 想立即止损：仓库 Settings → 最下方 Change visibility → Private（0 fork，影响面小）。
2. 清理：5 个文件里的两串号码换 `100000000`/`100000001`，删 `docs/qq-qr.png`，`docs/13` 示例改占位。
3. 历史：只有 3 个提交，最干净是删库重建；用 filter-repo 重写后旧 SHA 仍可能被 API 取到，彻底清除需删库。
4. 邮箱：GitHub Settings → Emails 勾选 Keep my email addresses private，以后提交用 `<id>+<user>@users.noreply.github.com`；旧提交里的邮箱需重写历史才能消失。
5. QQ：群设置关闭"通过群号搜索"、开启加好友验证；`2472674814` 按已公开处理。
6. 发布前补根 `LICENSE`（README 写 MIT，仓库 license 为空）。

## 四、与 v1.5 的关系

公开仓库是 2026-11-21 的 v1.0.2 快照，不含 v1.5.0 控制台，也不含首次使用法律门禁（该提交 `e6ac0cf` 只在本地 staging，未推送）。

## 证据

- 快照解包：`D:\Chatbot\.qa-tmp\gh-audit\chatbot-main`
- 提交元数据：`https://api.github.com/repos/EternalNight996/chatbot/commits?per_page=100`
- 外部已公开旁证：`https://docs.rs/crate/license-system/0.1.1`、`https://www.cnblogs.com/eternalnight/p/archive/2020/11`
