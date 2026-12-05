# 多平台聚合分发：实用优先的设计

参考：

- AiToEarn：产品形态参考，跨平台内容日历、分发、互动运营
- social-auto-upload：浏览器发布兜底
- Douyin_TikTok_Download_API：公开内容读取/采集
- TikTokDownloader：批量下载/数据采集
- DouyinLiveRecorder：直播录制

结论：不要把发布做成一个巨大的一键按钮；把内容资产、平台变体、任务、审批和回读拆开。多平台真正的难点不是调 API，而是每个平台的约束、审核、失败语义和效果归因不同。

## 1. 核心模型

ContentAsset（母内容：标题、正文、图片、视频、话题）
  -> PlatformVariant（平台版本：裁剪、封面、话题、@、可见性）
       -> PublishJob（平台任务：账号、目标、审批、幂等键、状态）
            -> PublishResult（作品 ID、审核状态、URL、指标快照）

- 母内容只编辑一次；平台变体负责尺寸、标题长度、图片数量、话题格式。
- PublishJob 每个平台/账号一条，不能一个任务混发多平台后只记一个成功/失败。
- PublishResult 必须能回读；发布成功不等于审核通过，审核通过不等于有流量。

## 2. 适配器接口

统一但不是假装平台一样：

- capabilities(account)：publish_image / publish_video / comment / dm
- preflight(account, variant)：平台限制、素材、敏感词、时段
- publish(account, variant)：返回任务/外部 ID，不阻塞
- readback(result)：审核、可见性、指标
- list_comments / reply_comment / send_dm

不支持的能力返回 unsupported_capability，不要静默降级。官方 API 与浏览器/CLI 兜底是不同 transport，必须在任务上标记，不能混为 official。浏览器兜底只用于原型/兜底，平台改版或验证码要显式失败，不自动重试写操作。

## 3. 任务与审批

- 每个 PublishJob 有 idempotency_key；同一内容重复提交只产生一个平台作品。
- 发布、评论、私信先进入 waiting_approval；人看的是平台变体预览和内容 hash，不是一段 JSON。
- 审批按平台/账号分别通过；不能一个全选把多平台一起发出去。
- 超时或断网先 readback，不自动重发；结果不确定显示已提交待核实，不能伪造成功。

## 4. 统一收件箱

- 统一 CommentEvent / DmEvent，字段包含平台、账号、作品、父评论、正文、时间、去重 ID。
- 平台能力不同：抖音只能回复自己作品评论；企业私信有 48 小时/频次限制；没有能力的平台显示只读。
- 评论回复走分类、草稿、审批/规则放行、发送、回读，不做全自动刷评论。
- 直播弹幕/录制是另一条流，放直播模块，不混入评论任务。

## 5. 调度与效果

- 队列按账号/平台限流，配额独立；一个平台 429 不应拖垮其他平台。
- 发布后 T+0 回读审核状态，T+3/T+7 拉指标；统一 views/likes/comments/shares/follows，缺失就标空。
- 效果看板按内容、平台、账号对比；不要只统计发布成功数。
- 失败队列保留平台错误码、LogID、原始响应摘要。

## 6. 优先级

1. P0：内容资产、平台变体、预览/预检、假任务；先不写平台。
2. P1：一个平台（建议抖音图文）官方 OpenAPI 发布 + 回读，跑通审批、幂等、失败。
3. P2：第二平台；官方 API 优先，浏览器兜底单独开关。
4. P3：评论收件箱 + 自己作品回复；私信最后。
5. P4：多平台效果对比、排期、内容复用。

## 7. 明确不做

- 不为全平台一键发牺牲平台预览和逐项审批。
- 不把浏览器自动化当主链路，不基于 Cookie 做核心发布。
- 不把公开采集数据包装成官方授权数据。
- 不在没有 readback 的情况下自动重试发布、评论或私信。

## 8. 对 Chatbot/Mengbot 的落点

- Chatbot：账号、凭证、平台适配、任务、审批、回读、审计、MCP。
- Mengbot：内容理解、文案/图片/视频生成、平台变体建议、效果分析。
- 共享 ContentAsset / PlatformVariant / PublishJob；Mengbot 不直接持有平台 token。
- MCP 按平台领域工具暴露（douyin.publish、xhs.publish 等），不把任意 dispatch.create_task 的 DAG 直接交给 Mengbot。