# v1.7.11 打开 8787 / 协议选择（2026-11-28）

## 打开 8787

- Tauri 新增 `open_8787_window`：创建独立 `manage8787` 窗口，直接加载 `http://127.0.0.1:8787/`。
- 若新窗口失败，前端回退 `window.location.href`，保证点击必有反应。
- 不再依赖 `target=_blank` 或系统默认浏览器。

## 新建个人 QQ 的协议选择

新建个人 QQ 时新增「协议端」下拉：

```text
已有 SnowLuma / OneBot（不部署）   ← 默认
SnowLuma（创建时按需启动）
外部 OneBot
```

- 启动时不部署 SnowLuma；
- 只有选「SnowLuma（按需）」才把 `driver_auto` 设为 true；
- 默认 `driver_auto=false`，不自动启动任何协议端。

## 包

- `Chatbot_1.7.11_x64-setup.exe` 72,185,171 B（68.84 MiB）
- SHA256：`99B9D40021A03EC73BC92BA0CC5F1F20A9A0244EB6C332A68C8CEA018270A109`
- 已安装；18787/18794；一号一机器人；个人 QQ 归 8787
