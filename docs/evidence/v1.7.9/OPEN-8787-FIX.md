# v1.7.9 打开 8787 无反应修复

## 现象

18787 绑定页「打开 8787 管理个人 QQ」点击无反应。

## 原因

原链接是 `<a target="_blank">`；Tauri WebView 不处理外部 `target=_blank`，所以看起来没反应。

## 修复

- Tauri 新增 `open_external` command：只允许 `http://127.0.0.1:8787` 或 https，调用系统默认浏览器打开。
- 页面改为按钮 `data-act="open-8787"`，通过 `__TAURI_INTERNALS__.invoke` 调用；浏览器环境回退 `window.open`。

## 包

- `Chatbot_1.7.9_x64-setup.exe` 72,170,650 B（68.83 MiB）
- SHA256：`1B498BC1C9A46AE3873DB85C21AF84D04C25A12D0615851219373B00A7041BE0`
- 已安装；18787/18794 正常，官方机器人 connected=true
