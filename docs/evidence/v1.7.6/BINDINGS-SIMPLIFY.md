# v1.7.6 极简绑定页验证（2026-11-28）

- 包：`Chatbot_1.7.6_x64-setup.exe` 72,173,496 B（68.83 MiB）
- SHA256：`8CE4197399F07EF36E099B916CAC2640287768BEA7CE88CD1578B3146486C8B2`
- 控制面 18787 / 记忆 18792

## 绑定页

官方机器人 `bot_7f25afe42d88`（小梦）实测页面只保留：

```text
小梦  已绑定
QQ 官方  AppID 1906430979
连接  已登录
[解绑] [返回机器人矩阵]
官方机器人是扫码绑定的；解绑后会移除这台官方机器人，需要重新扫码。
```

已去掉：网关连接、模型路由、群白名单、连接检查、接入要求、预览大表单。

QQ 个人机器人页面只保留：当前 QQ + 在线 QQ 列表（点选绑定）+ 解绑。

## 名称持久化

`official_registry._install` 之前 `bot_id=None`，重启时 `_sync_bot` 会把本地名称覆盖成 QQ 平台 username（测试）。
已改为传 `bot_id=bot_id`；重启后实测名称仍为 **小梦**，official connected=true。

## 验证

- 客户端 1.7.6；官方连接 `connected=true`
- 页面截图/文本经 Chrome CDP 读取确认无冗余卡片
- 官方解绑走 DELETE bot；个人解绑只清 `uin/self_id/nickname`
- 上游无改动
