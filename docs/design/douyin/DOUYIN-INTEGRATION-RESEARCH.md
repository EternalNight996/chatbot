# 抖音接入调研（2026-12-05）

## 结论先说

1. 抖音官方 CLI（douyin-open-cli）已经安装并实测。当前官方安装器拉到的 **1.0.12 是只读版**：只有 auth、video list/text/parse、user favorites、self。
2. 官方 CDN 仍能下载 **1.0.6**，它包含 video upload/publish、comment、search、history、avatar 等完整 9 组命令；但 1.0.6 不是当前最新版，Windows 不支持自升级，官方安装器不会装它。生产不能依赖旧版。
3. 因此：
   - **内容读取/分析/收藏/逐字稿**：现在就可以用官方 CLI 1.0.12。
   - **发布视频/图文、评论回复、私信、实时消息**：当前 CLI 1.0.12 做不到，应走抖音开放平台 OpenAPI + 应用权限审核；或等官方 CLI 重新开放写命令。
4. 新闻里说的“9 模块 37 命令、代发作品、回评论”对应 1.0.6 及更早版本，和今天安装到的 1.0.12 不是同一命令面。必须做版本/能力探测，不能照新闻写死命令。

## 一、官方 CLI 实测

安装（Windows，无需管理员/Node）：

- 官方安装指南：
  https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md
- 安装位置：`%LOCALAPPDATA%\douyin-open-cli\bin\douyin-open-cli.exe`
- 配套 Skill：`%USERPROFILE%\.agents\skills\douyin-open-cli`
- 版本查询：`https://open.douyin.com/api/douyin/v1/cli/version/`

本机实测：

```
douyin-open-cli version 1.0.12
Available Commands:
  auth   登录、授权状态与退出
  self   检查版本更新与升级
  user   查询收藏作品
  video  查询作品与文本
```

1.0.12 的 auth status 只请求三个 scope：

```
user_info
user.video.list.info
user.video.engagement.records
```

1.0.12 的全部业务命令：

| 命令 | 用途 | 端点/说明 |
|---|---|---|
| `auth login` / `--begin` / `--complete` | 扫码登录，非阻塞流程 | 返回 qr_image_path、expires_at、retry_after_seconds |
| `auth status` | 本地票据/scope 状态 | 不发起授权 |
| `auth logout` | 删除本地登录态 | 有副作用 |
| `video list` | 自己的作品列表 | `POST /dy_open_api/v1/doubao/video/publish_list/`，scope `user.video.list.info` |
| `video text` / `video parse` | 作品逐字稿 | `POST /dy_open_api/v1/search/video/high_quality_text/`，scope `user.video.engagement.records` |
| `user favorites` | 收藏作品 | `POST /dy_open_api/v1/doubao/video/collect_list/`，scope `user.video.engagement.records` |
| `self update` | 版本检查/升级 | Windows 不支持自升级，需重跑 install.ps1 -Force |

说明：

- CLI 返回统一 JSON；stdout 是业务结果，stderr 可能带升级提示。
- 凭据默认 Windows DPAPI/注册表；可用 `DOUYIN_OPEN_CLI_AUTH_DIR`、`DOUYIN_OPEN_CLI_CONFIG_DIR` 做每账号隔离。
- Agent 登录流程：`auth login --begin`，展示返回的 PNG，用户确认后 `auth login --complete`；不能把 pending 当成功。
- 官方指南写“登录有效期 1 天”；实际以 `auth status.expires_at` 为准，不要硬编码。
- 1.0.12 的二进制里没有 `video upload/publish`、`comment`、`search`、`history`、`avatar` 命令，也没有 `video.create`/`douyin_comment_write` scope。不是“隐藏命令”，是当前构建真的没有。

### 1.0.6 对照

官方 CDN 仍可下载：

```
https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-1.0.6-windows-amd64.zip
```

1.0.6 的九组命令：

```
auth, avatar, comment, help, high-code-avatar,
history, search, self, user, video
```

video 子命令：`get, list, parse, publish, text, upload, upload-image`。
comment 子命令：`create, list, reply, reply-list`。
auth status 请求 23 个 scope，包括 `video.create`、`douyin_comment_write`、搜索、历史、关注、AI 分身等。

但不能因此直接上 1.0.6：

- 不是当前 latest_version；Windows 无自升级。
- 官方安装器只装 1.0.12；旧版可能随时被服务端拒绝。
- 用旧版写操作等于绕过官方当前发行策略，生产不可接受。
- 新闻/第三方 Skill 大多按 1.0.6 甚至 1.0.1 写命令，直接照抄会在 1.0.12 上失败。

## 二、官方 OpenAPI（真正可做发布/评论的路径）

### 1. 授权与 token

| 能力 | 接口 | 说明 |
|---|---|---|
| 授权码 | `GET/POST /platform/oauth/connect/` | 网站/扫码授权 |
| 换 token | `POST /oauth/access_token/` | code 10 分钟有效 |
| 刷新 access_token | `POST /oauth/refresh_token/` | access_token 15 天，refresh_token 30 天 |
| 续期 refresh_token | `POST /oauth/renew_refresh_token/` | 需 client_key 有该权限 |
| 应用级 token | `POST /oauth/client_token/` | 2 小时，不需要用户授权 |
| 用户公开信息 | `POST /oauth/userinfo/` | scope `user_info` |

注意：重复消费 refresh_token 会让 refresh_token 失效；不要并发刷新。

### 2. 发布视频

| 步骤 | 接口 | scope/权限 |
|---|---|---|
| 上传视频 | `POST /api/douyin/v1/video/upload_video/`（旧文档也写 `POST /video/upload/`） | `video.create.bind`；能力实验室“代替用户发布内容到抖音” |
| 创建视频 | `POST /api/douyin/v1/video/create_video/` | 同上 |
| 上传图片 | `POST /api/douyin/v1/video/upload_image/` | `video.create.bind` |
| 创建图文 | `POST /api/douyin/v1/video/create_image_text/` | `video.create.bind` |

约束：

- 视频 ≤4GB、≤15 分钟；>50MB 建议分片，>128MB 必须分片；单视频建议 20MB/片。
- 图片单张 ≤20MB，图文一次 ≤30 张；图片上传接口文档写 ≤300MB，以实际接口为准。
- 创建后进入审核，审核期间仅自己可见。
- 发布能力仅可用于企业内部或签约账号的内容管理；实时/预设发布必须由用户在第三方应用内操作并明确确认同步目标。
- 官方审核约 5 个工作日；个人号/企业号能力不同，个人号自动挂载组件受限制。

### 3. 评论

两套文档并存，以账号实际权限和当前文档为准：

| 版本 | 接口 | scope |
|---|---|---|
| 新版视频评论管理 | `GET /video/comment/list/`、`GET /video/comment/reply/list/`、`POST /video/comment/reply/`、`POST /video/comment/top/`（置顶仅企业号） | `video.comment` |
| 旧版互动管理 | `GET /item/comment/list/`、`POST /item/comment/reply/` | `item.comment` |

限制：

- 只能回复授权用户自己发布的视频。
- 图集目前不支持评论。
- 需要申请“互动管理/视频评论”权限；审核通过后才能调用。
- 回复评论是写操作，要做用户确认、幂等和结果核对；超时不能自动重试。

### 4. Webhook / 实时消息

- 文档：`/platform/resource/docs/develop/webhooks/summarize/`
- 配置回调地址时会先收到 `verify_webhook`，需原样返回 challenge。
- 事件需在管理中心订阅；5 秒超时，重试 3 次；用 `Msg-Id` 去重。
- 事件包括新评论、新私信等；具体事件名以管理中心/事件管理 API 为准，不能猜。
- 私信：企业号 `POST /enterprise/im/message/send/`，scope `enterprise.im`；主动私信限制严格（陌生人 3 条、1 小时 40 人、1 天 100 人；用户主动消息后 48 小时 6 条），且官方曾标注内测名额已满。现有代码里的 `/api/douyin/v1/im/send_msg/` 需按当前企业号文档重新核对。

## 三、GitHub 资源

| 资源 | 价值 | 注意 |
|---|---|---|
| https://github.com/fudiwei/DotNetCore.SKIT.FlurlHttpClient.ByteDance | C# 全量字节跳动 SDK，覆盖抖音开放平台 | 可读接口/字段参考，不是 Python |
| https://github.com/zhangshuai/douyin-go | Go 版抖音 OpenAPI SDK | OAuth/视频/评论接口参考 |
| https://github.com/uimeet/douyin | 社区 Python OpenAPI SDK | 星少，需读源码验证 |
| https://github.com/bxwyku/dsh-plugin-douyin | 把官方 CLI 包成 DSH MCP 工具（10 个） | 按 1.0.6 写命令；1.0.12 上 search/comment/history 会缺命令，需改造 |
| https://github.com/3441293738/creatorhub | 多账号 CLI 接入，独立 AUTH_DIR/CONFIG_DIR、write_uncertain、防重发 | 代码按 1.0.0 协议；架构可借鉴，不能直接当 1.0.12 依赖 |
| https://github.com/Wizane630/douyin-creator-open-cli-skills | 基于 CLI 的创作者运营 Skill 套件 | 同样受版本命令面影响，需能力探测 |
| https://github.com/Yohann1024/douyin-comment-hub | 多账号评论/发布/搜索/历史管理台 | 参考其多账号与 CLI 封装 |
| https://github.com/dreammis/social-auto-upload / https://github.com/jackwener/OpenCLI | 浏览器自动化/ Cookie 方案 | 非官方 OpenAPI，风控和封号风险，生产不建议 |

## 四、和当前 Chatbot 代码的衔接点

- `src/ccp/channels/douyin.py`：现有抖音企业号半适配器，走 IM send_msg，`live=false`，能力标注“需企业资质 + 评论/私信审核”。
- `src/ccp/channel/adapters/`：调度适配器协议是同步 `publish/readback/delete`，另有 `comment/reply_comment/send_dm`；当前只有 `FakeAdapter`。
- `src/ccp/channel/service.py`：任务步骤 `publish_image/publish_note/comment_note/reply_comment/send_dm/readback` 已经定义，真实适配器可以直接替换 FakeAdapter。
- CLI 不适合做入站聊天：没有 webhook/长连接、凭据 1 天、只读当前版。它适合“本机账号内容工具”，不适合“实时客服渠道”。
- 生产上建议拆两条线：
  1. **官方渠道**：OpenAPI OAuth + Webhook + 评论/私信，用于自动回复/客服；需要应用审核与 scope。
  2. **创作者工具**：CLI 只读能力（作品/逐字稿/收藏），用于内容分析、选题、复盘；写入等官方恢复后再接。
- 发布任务：如果拿到 `video.create.bind`，走 OpenAPI 上传/创建；没有审批就保持 Fake/浏览器回退，不要用 1.0.6 硬上。
- 多账号：每账号独立 `DOUYIN_OPEN_CLI_AUTH_DIR`/`CONFIG_DIR`；OpenAPI token 用 DPAPI 加密存储，禁止进日志/仓库；写操作记录 `write_uncertain`，超时先查结果，不自动重试。

## 五、建议的下一步

1. 先定目标：只做个人号内容读取/分析，还是做企业号评论/私信自动回复，还是两者都要。
2. 内容读取：先写 CLI 能力探测 + 只读封装（1.0.12 三条业务命令），不写死 1.0.6 命令。
3. 自动回复：申请开放平台应用，拿 `video.comment`（或 `item.comment`）+ `user_info`，配 webhook；实现 OAuth 回调、token 加密、评论去重/回复。
4. 发布：申请 `video.create.bind` + “代替用户发布内容到抖音”；通过后接 upload/create；未通过前不要发布。
5. 等官方 CLI 写命令恢复后再评估 CLI 写路径；当前不把 1.0.6 作为生产依赖。

## 官方来源

- CLI 安装指南：https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md
- CLI 版本接口：https://open.douyin.com/api/douyin/v1/cli/version/
- CLI 使用说明：https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/microapp/86028a46-aa98-44d8-96eb-7b6add11cbe9.html
- 内容发布方案：https://open.douyin.com/platform/resource/docs/ability/content-management/douyin-publish-solution/
- 上传视频：https://open.douyin.com/platform/resource/docs/openapi/video-management/douyin/create/upload/
- 创建视频：https://partner.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/video-management/douyin/create-video/video-create
- 创建图文：https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/video-management/douyin/create-image-text/create-image-text/
- 图片上传：https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/video-management/douyin/create-image-text/image-upload
- 评论列表/回复：https://open.douyin.com/platform/resource/docs/openapi/interaction-management/comment-management-user/comment-list/
- 视频评论管理方案：https://open.douyin.com/platform/resource/docs/ability/interaction-management/video-comment-management-solution/
- Webhook：https://open.douyin.com/platform/resource/docs/develop/webhooks/summarize/
- token 有效期：https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/sdk/mobile-app/permission/overall-permission/
- 企业私信：https://open.douyin.com/platform/resource/docs/ability/enterprise-account-open-ability/message-solution/
