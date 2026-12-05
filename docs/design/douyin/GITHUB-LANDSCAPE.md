# 抖音自动化 GitHub 生态与官方接口（2026-12-05 调研）

> Star 数为调研时点近似值，会变化。只列与“自动化抖音”相关的项目，不把仿抖音 UI、支付 SDK 等算进来。

## 一、官方能力与项目

| 官方项目/接口 | 功能 | 现状/限制 |
|---|---|---|
| 抖音开放平台 OpenAPI | OAuth、用户信息、视频/图文发布、评论、私信、Webhook、数据 | 生产唯一稳定通道；需应用审核和 scope |
| douyin-open-cli 1.0.12 | 扫码登录、作品列表/逐字稿、收藏、版本检查 | **当前只读**；无发布/评论/搜索/历史/私信 |
| douyin-open-cli 1.0.6（旧版） | 9 组命令：video upload/publish、comment、search、history、avatar 等 | 官方 CDN 仍可下载，但非 latest、Windows 无自升级，不能作为生产依赖 |
| bytedance/douyin-openapi-sdk-go | 官方 Go SDK（Apache-2.0） | 约 24 star；官方仓库，适合 Go 服务参考 |
| 抖音开放平台文档 | 发布、评论、私信、Webhook、token | 与 CLI 不同，OpenAPI 才是服务端自动化 |

官方核心接口：

| 能力 | 接口 | 关键 scope/限制 |
|---|---|---|
| 授权 | /platform/oauth/connect/ → /oauth/access_token/ | access 15 天，refresh 30 天 |
| 应用 token | /oauth/client_token/ | 2 小时，无需用户授权 |
| 用户信息 | /oauth/userinfo/ | user_info |
| 上传视频 | /api/douyin/v1/video/upload_video/ 或 /video/upload/ | video.create.bind；>128MB 必须分片 |
| 创建视频 | /api/douyin/v1/video/create_video/ | 审核期仅自己可见 |
| 上传图片 | /api/douyin/v1/video/upload_image/ | video.create.bind |
| 创建图文 | /api/douyin/v1/video/create_image_text/ | 一次 ≤30 张，单张 ≤20MB |
| 评论列表 | /video/comment/list/ 或旧 /item/comment/list/ | video.comment / item.comment |
| 回复评论 | /video/comment/reply/ 或旧 /item/comment/reply/ | 只能回复自己作品 |
| Webhook | /platform/resource/docs/develop/webhooks/summarize/ | challenge、5s 超时、3 次重试、Msg-Id 去重 |
| 企业私信 | /enterprise/im/message/send/ | enterprise.im；企业号、频次限制严格 |

## 二、GitHub 高星项目

### 发布/运营类

| 项目 | Star | 实际功能 | 生产判断 |
|---|---:|---|---|
| [yikart/AiToEarn](https://github.com/yikart/AiToEarn) | 29k | AI 内容营销平台，支持抖音/小红书/快手/B站/视频号/公众号 + TikTok/YouTube 等；一键分发、日历排期、浏览器插件自动互动、AI 评论、MCP/API | 是完整产品，不是 SDK；抖音发布依赖 Relay/平台 OAuth/插件；适合参考产品形态，不适合直接嵌 Chatbot |
| [zhouxiaoka/autoclip](https://github.com/zhouxiaoka/autoclip) | 22k | 本地 AI 剪辑：链接/视频/直播回放 → 高光切片、字幕、封面、标题、9:16；导出/一键发布到抖音等；内置 MCP | 剪辑和内容生产强，不是抖音协议层；发布仍依赖目标平台授权/外部通道 |
| [dreammis/social-auto-upload](https://github.com/dreammis/social-auto-upload) | 17k | 浏览器自动化上传抖音/快手/小红书/视频号/TikTok/YouTube 等；视频/图文、定时发布、CLI、Agent Skill；抖音支持二次验证码 | 最实用的“非官方发布兜底/原型”；依赖登录 Cookie/浏览器，平台改版会坏，不适合作为生产主链路 |
| [WJZ-P/douyin-upload-mcp-skill](https://github.com/WJZ-P/douyin-upload-mcp-skill) | 93 | 浏览器自动化的抖音视频/图文上传 MCP & Skill | 小项目，适合参考 MCP 包装，不建议生产依赖 |
| [lancelin111/douyin-mcp-server](https://github.com/lancelin111/douyin-mcp-server) | 36 | MCP 自动上传视频 | 小项目，浏览器自动化 |
| [withwz/douyin_upload](https://github.com/withwz/douyin_upload) | 163 | 抖音自动发布助手 | 小项目，浏览器自动化 |

### 读取/采集/下载类

| 项目 | Star | 实际功能 | 生产判断 |
|---|---:|---|---|
| [Evil0ctal/Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API) | 21.7k | 自托管抖音/TikTok/B站数据 API：作品、作者、评论、音乐、话题、直播、热榜、搜索、无水印下载、离线转写；REST/MCP/CLI；PostgreSQL | 读取分析最完整之一；但基于网页/签名/身份池，非官方 OpenAPI，抓取合规风险；可自托管做“公开内容情报” |
| [JoeanAmier/TikTokDownloader](https://github.com/JoeanAmier/TikTokDownloader) | 17.9k | 抖音/TikTok 作品、图集、喜欢、收藏、合集、评论、搜索、热榜、直播流、Web API、SQLite/CSV/XLSX | 读取/下载强；无发布；Cookie/签名风险 |
| [jiji262/douyin-downloader](https://github.com/jiji262/douyin-downloader) | 12.7k | 单作品/主页批量下载、重试、SQLite 去重 | 下载工具，功能窄 |
| [Johnserf-Seed/TikTokDownload](https://github.com/Johnserf-Seed/TikTokDownload) | 8.9k | 抖音去水印批量下载主页/喜欢/收藏/图文/音频 | 下载；旧项目 |
| [Johnserf-Seed/f2](https://github.com/Johnserf-Seed/f2) | 2.8k | 多平台高速下载器（抖音/TikTok 等） | 下载库，适合做采集底座 |
| [NanmiCoder/MediaCrawler](https://github.com/NanmiCoder/MediaCrawler) | 72k | 曾是多平台爬虫（抖音/小红书/B站/微博等） | **已永久停更、代码清空、仓库归档，不能作为依赖** |
| [putyy/res-downloader](https://github.com/putyy/res-downloader) | 21.7k | 视频号/小程序/抖音/快手/小红书/直播流等资源下载 | 通用下载器，不是抖音运营自动化 |

### 评论/直播/互动类

| 项目 | Star | 实际功能 | 生产判断 |
|---|---:|---|---|
| [ihmily/DouyinLiveRecorder](https://github.com/ihmily/DouyinLiveRecorder) | 11.3k | 抖音等几十个平台直播录制、循环值守、状态推送、FFmpeg | 直播录制，不含评论/发布 |
| [saermart/DouyinLiveWebFetcher](https://github.com/saermart/DouyinLiveWebFetcher) | 1.9k | 抖音网页直播弹幕：进场、聊天、礼物、点赞、统计 | 直播弹幕读取；协议易变，学习/研究向 |
| [HanyuanWang/LiveStream-Agent-Studio](https://github.com/HanyuanWang/LiveStream-Agent-Studio) | 2.1k | 抖音直播电商 AI Agent：主播发现、直播洞察、复盘、短视频编导 | 直播电商分析，不是通用发布/评论 SDK |
| [qiutongxue/oba-live-tool](https://github.com/qiutongxue/oba-live-tool) | 1.8k | 直播带货工具：抖音小店/百应/团购等 | 直播电商运营，不是内容发布 |
| [wangshub/Douyin-Bot](https://github.com/wangshub/Douyin-Bot) | 9.6k | 2018 年 ADB 截屏 + 人脸识别 + 自动点赞/关注/评论 | 老项目、手机 UI 自动化、封号/失效风险，不可生产 |

### SDK/客户端类

| 项目 | Star | 实际功能 | 生产判断 |
|---|---:|---|---|
| [bytedance/douyin-openapi-sdk-go](https://github.com/bytedance/douyin-openapi-sdk-go) | 24 | 官方 Go OpenAPI SDK | 官方；Go 服务可参考/使用 |
| [fudiwei/DotNetCore.SKIT.FlurlHttpClient.ByteDance](https://github.com/fudiwei/DotNetCore.SKIT.FlurlHttpClient.ByteDance) | 323 | C# 全量字节跳动 SDK（抖音/抖店/巨量/TikTok 等） | 字段/接口参考价值高 |
| [zhangshuai/douyin-go](https://github.com/zhangshuai/douyin-go) | 188 | Go 抖音 OpenAPI SDK：OAuth、视频、评论等 | 社区 SDK，可参考 |
| [uimeet/douyin](https://github.com/uimeet/douyin) | 14 | 自动生成的 Python 客户端，README 只看到 devtool monitor | 不是完整官方 Python SDK，不要误用 |
| [LIghtJUNction/douyin](https://github.com/LIghtJUNction/douyin) | 12 | Rust CLI：公开采集、评论导出、媒体下载、点赞/收藏/评论/回复、原生私信、OpenAPI、MCP、直播/OBS | 功能很全但含 ADB/native/网页协议，风险高；适合研究，不适合生产主链路 |

## 三、关键结论

1. **高星项目绝大多数是“读取/下载/剪辑/浏览器发布”，不是官方发布 API。**
2. **官方稳定写能力只有 OpenAPI**：视频/图文发布、评论回复、企业私信、Webhook。
3. **当前官方 CLI 1.0.12 只读**；1.0.6 的写命令是旧版，不能作为生产依赖。
4. **没有高星项目提供“官方评论/私信自动回复”完整 SDK**；评论/私信要么 OpenAPI，要么浏览器/ADB/协议逆向，后者风险高。
5. **MediaCrawler 已归档停更**；不要基于它做产品。
6. **social-auto-upload 是最实用的发布兜底/原型**；AiToEarn 是完整产品参考；autoclip 是内容生产，不是抖音协议层。
7. 如果做 Chatbot/Mengbot：
   - 读取分析：官方 CLI 1.0.12 + OpenAPI；公开竞品数据可评估自托管数据 API，但要做合规审查。
   - 发布/评论/私信：官方 OpenAPI；浏览器自动化只做 fallback，不做主链路。
   - 不要把高星下载器/爬虫直接当“官方接口”接进生产。