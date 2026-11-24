# GitHub About 区文案

## Description（≤350 字符，可直接粘贴）

🦆 一个总控台接管 QQ 官方 / QQ OneBot / 抖音 / MCP 多平台机器人：统一对话、值班、长期记忆、人设与审批发布。🛡 内容 hash 审批 · 🔁 发版回滚 · 🧠 群事实/人物画像 · 🖥 Tauri 桌面端 · 📦 本地优先。Apache-2.0 开源（允许商用）。

## Topics（20 个，GitHub 只接受小写字母 / 数字 / 连字符）

```text
chatbot
ai-agent
bot-platform
qq-bot
onebot
napcat
mcp
fastapi
tauri
sqlite
self-hosted
local-first
multi-agent
control-plane
chatops
llm
workflow-automation
douyin
wechat
apache-license
```

> 说明：GitHub Topics 不接受 emoji，也不接受大写；emoji 已全部放在 Description。这不是漏写，是平台限制。

## 一键设置命令（gh CLI）

```bash
gh repo edit EternalNight996/chatbot \
  --description "🦆 一个总控台接管 QQ 官方 / QQ OneBot / 抖音 / MCP 多平台机器人：统一对话、值班、长期记忆、人设与审批发布。🛡 内容 hash 审批 · 🔁 发版回滚 · 🧠 群事实/人物画像 · 🖥 Tauri 桌面端 · 📦 本地优先。Apache-2.0 开源（允许商用）。" \
  --add-topic chatbot,ai-agent,bot-platform,qq-bot,onebot,napcat,mcp,fastapi,tauri,sqlite,self-hosted,local-first,multi-agent,control-plane,chatops,llm,workflow-automation,douyin,wechat,apache-license \
  --homepage "https://github.com/EternalNight996/chatbot"
```

## Social preview

GitHub 仓库 → **Settings → Social preview** → 上传：

```text
D:\Chatbot\staging\docs\oss\assets\hero-v1.5.0.png
```

建议尺寸 1280×640；当前实机图是 1280×720，GitHub 会自动裁切。

## 发布前检查

- [ ] 仓库根 `README.md` 替换为 `docs/oss/README.md`
- [ ] `LICENSE` 使用 `docs/oss/LICENSE`（Apache-2.0）
- [ ] `docs/oss/assets/` 随 README 一起提交
- [ ] 确认 `config/`、`data/`、`logs/`、`backup/`、`*.db` 不在提交里
- [ ] 确认 `docs/evidence/`、`docs/ops/` 不进入公开仓库
- [ ] 把 `com.eternal.chatbot` 改成中性的 `com.chatbot.controlplane`（可选）
- [ ] 用 `gh repo edit --visibility public` 前，先做一次 secret scan
