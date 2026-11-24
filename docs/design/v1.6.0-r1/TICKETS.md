# R1 工单拆分与状态（2026-11-25）

负责人：阿策（项目）/ 阿拓（后端与控制面）。本文件记录后端侧可验收项；
未完成的客户端/生产动作单独标出，不由后端代签。

| ID | 验收项 | 负责 | 状态 | 证据 |
|---|---|---|---|---|
| R1-A1 | 授权群表 + CRUD + 页面 | 阿拓 | DONE | `tests/test_r1_groups.py`、`tests/test_r1_api.py`、`/groups` 页面 |
| R1-A2 | ≥5 群并发、单群异常隔离 | 阿拓 | DONE | 5 群并发发送 5/5；`test_five_groups_are_independent` |
| R1-A3 | 全局<bot<群 分层，A 改 B 不变 | 阿拓 | DONE | `test_r1_config_layers.py`；两 bot 实测 B 零变化 |
| R1-A4 | 旧全局键迁移清单 + 脚本 | 阿拓 | DONE | `MIGRATION.md`、`scripts/migrate_r1_config.py` |
| R1-B1 | 禁用句式 ≥20，0 命中 | 阿拓 | DONE | 24 条用例；`tests/test_r1_humanize.py` |
| R1-B2 | 40/80 字口径 | 阿拓 | DONE | `test_normal_reply_is_capped_at_40`、步骤 80 |
| R1-B3 | 人设按 bot 独立 | 阿拓 | DONE | `BotService.ensure_persona_per_bot`；两 bot 人设实测 |
| R1-C1 | 0.54 独立端口/库名 | 阿拓 + 高级开发者 | DONE（端口 8792） | `/api/health` v0.54.1，DB `memory-eternal-r1.db` |
| R1-C2 | 每 bot host 标记 | 阿拓 | DONE | tag `host:<bot_id>`；`test_r1_eternal_memory.py` |
| R1-C3 | knowledge 共享/daily 隔离/type 过滤 | 阿拓 | DONE | 真实 0.54 双 host 冒烟 PASS |
| R1-C4 | 记忆界面嵌入 8787 | 阿拓 | DONE（8790 同源验证） | `/memory-eternal` 页面 |
| R1-C5 | core 标记/加权/可取消 | 阿拓 | DONE | `set_core`、core×1.5+2、页面按钮 |
| R1-D | 知识类推荐位、每 N 条 1 次、文案配置 | 阿拓 | DONE | `tests/test_r1_recommend.py`、`/api/recommend/config` |
| R1-E1 | 招募写个人资料 | 阿拓 | DONE | `/api/recruit/profile` → 假网关 `set_qq_profile` |
| R1-E2 | 群内话术 ≤2/小时、仅授权群 | 阿拓 | DONE | `test_r1_recruit.py`、`test_recruit_cap_two_per_hour` |
| R1-E3 | 拒绝短链/变形字绕审核 | 阿拓 | DONE | 合规测试 4 类；配置保存 400 |
| R1-UI | 控制面视觉验收/客户端打包 | 阿构 | 待接 | 本次只交后端 + 轻量页面 |
| R1-QA | 全量回归 / 上线验收 | 沈舟 | 待接 | 384 passed（AC-19 既有门禁失败另说明） |
| R1-CONTENT | daily/knowledge/core 内容规则 | 阿灯 | 对接中 | 后端已给可配置分类器，规则可覆盖 |
| R1-DEPLOY | 停 Health→备份→切 tag→启动→smoke 14/14 | 沈舟 | 未开始 | 生产零改动，等小梦批 |

## 生产线序（固定）

停 `Chatbot-QD-Health` → 备份 DB/config → 切 tag → `D:\Chatbot\scripts\start-chatbot.ps1`
→ 起 Health → smoke 14/14 → 线上复验。任何一步失败回滚到上一 tag + 备份库。
