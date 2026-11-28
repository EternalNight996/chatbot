# v1.7.7 记忆右侧栏 + 客户端私有记忆（2026-11-28）

## 私有记忆

- 客户端记忆引擎端口：**18794**
- DB：`%LOCALAPPDATA%\com.eternal.chatbot\memory-eternal\chatbot-memory.db`
- 与 8788 的 18792 / D:\Chatbot 数据完全独立
- 实测 `/api/health`：`ok=true, db=...\com.eternal.chatbot\memory-eternal\chatbot-memory.db, cards=0`
- 18794 与 18792 同时监听，互不共享

## 右侧栏

- 机器人头部新增「记忆」按钮；点击打开右侧抽屉，不离开当前页面
- 左侧工作栏/导航始终可见，可关闭抽屉或直接切换页面
- 抽屉内容：memory-eternal 记忆卡（标题/类型/摘要/路径）+ 刷新
- 实测 URL `#/bot/bot_7f25afe42d88/chat?drawer=memory`：
  - 页面左侧仍显示 会话/记忆/绑定/配置
  - 右侧显示「L4 · MEMORY-ETERNAL / 记忆库 / 记忆卡」
  - 私聊消息流仍在中间

## 其他

- 绑定页极简保留（官方已登录=解绑；个人=在线 QQ 列表）
- 私聊 AI 重试/降级/兜底保留
- 官方机器人 小梦 connected=true

## 包

- `Chatbot_1.7.7_x64-setup.exe` 72,167,041 B（68.82 MiB）
- SHA256：`4A80A3B3D1A34AEBD46C9F15639CD7C9A9B323CD3EDB8D5E2304CD1738BE16E8`
