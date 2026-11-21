# Chatbot · 桌面端（Tauri 2）

把 chatbot 总控台打包成 Windows 桌面应用（WebView2 外壳 + 自动拉起 ccp）。

## 结构

```
desktop/
  src-tauri/
    Cargo.toml
    tauri.conf.json      # 窗口指向 http://127.0.0.1:8787
    src/main.rs          # 启动 ccp → 等端口 → 打开窗口 → 退出时回收
    icons/               # icon.png / icon.ico（茄子配色）
  ui/index.html          # 启动占位页
  scripts/build.ps1      # 一键构建
```

## 先构建 sidecar（已可用）

```powershell
.\desktop\scripts\build-sidecar.ps1
# → desktop\dist\ccp\ccp.exe（onedir，含 web/schema）
```

已验证：exe 启动后页面 200、MCP 40 工具、静态资源正常。

## 构建

```powershell
# 前置：Rust + WebView2（Win11 自带）
winget install Rustlang.Rustup
.\desktop\scripts\build.ps1
```

产物：`desktop/src-tauri/target/release/bundle/nsis/*.exe`、`msi/*.msi`。

## 两种形态

| 形态 | 启动方式 | 说明 |
|---|---|---|
| Web 服务端 | `python -m ccp` | 浏览器访问 http://127.0.0.1:8787，可部署到任意机器 |
| 桌面端 | Chatbot.exe | 双击即用，内部拉起 ccp 并开窗口 |

> 当前机器没有安装 Rust 工具链，所以本目录只完成了脚手架与图标；
> 装好 Rust 后执行上面的命令即可产出安装包。