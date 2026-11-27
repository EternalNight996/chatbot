# rc.2 新控制台基线复核（2026-11-25 19:5x）

对象：`D:\Chatbot\staging\src\ccp\web\index.html`
SHA256：`0C3F093805EC3F2D5B33DEAFB2237CAA4C95878760E37559FAC329AC57CEB011`
大小：415,449 B / 4,757 行，最后写入 2026-11-25 19:41:06

## 静态核对

| 项 | 结果 |
|---|---|
| `<title>` | Chatbot 指挥台 · v1.5.0 UI |
| `meta app-version` | 1.5.0 |
| `v1.4.0` 残留 | 0 处 |
| `v1.5.0` | 7 处 |
| `PLATFORMS` | 10 条 |
| 品牌图标 | 9 组内联 SVG（qq 复用给 QQ 个人/QQ 官方，其余 8 平台各 1 组） |
| 卡片渲染 | `platformTileHTML()` → `brandSVG(p.brand)`，无外链/CDN |
| 法律门禁 | `LEGAL_VERSION = '2026-11-24-v1'` |
| 调度台入口 | `href="/channel/dispatch"` |

## 运行核对（8788，隔离数据目录 `.preview-data`）

命令：

```powershell
$env:CCP_PORT='8788'; $env:CCP_DATA_DIR='D:\Chatbot\staging\.preview-data'
cd D:\Chatbot\staging; .\.venv\Scripts\python.exe -m ccp --host 127.0.0.1 --port 8788
```

结果：

- `GET /` → 200，4,757 行，含 `PLATFORMS`、`BRAND_SVG`、`/channel/dispatch`、`LEGAL_VERSION`
- `GET /channel/dispatch` → 200
- 首次打开出现法律门禁 v2026-11-24-v1；勾选 + 姓名后可进入
- 「新建机器人」弹窗标题「接入平台 10 个」，10 张平台卡：
  QQ 个人号（可用）、QQ 官方（可用）、企业微信（规划中）、飞书（规划中）、微信（规划中）、
  抖音（规划中）、小红书（规划中）、快手（规划中）、Telegram（可用）、Discord（可用）
- 右侧「账号预览」与「群里会这样出现」两块均在
- 控制台机器人列表版本显示 1.5.0

截图：

- `new-bot-10-platforms.png`
- `console-8788-v1.5.0.png`

## 未验证

- pytest 未在换页后重跑（换页前口径 331 passed / 18 skipped）
- 打包、安装冒烟、1.2.16→1.5.0 覆盖升级、NSIS 复验均未做
- 生产 8787 / `D:\Chatbot\app` 未动（PID 22776，1.2.16）
