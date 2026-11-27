-- =====================================================================
-- R1 · 多群授权 + 单群策略（v1.6.0）
-- 目标：群白名单从 bot.config.groups（JSON 手改）迁到独立表，后台可增删改。
-- 幂等：每次启动可重复执行。
-- =====================================================================

CREATE TABLE IF NOT EXISTS group_channels (
  group_id          TEXT NOT NULL,                  -- QQ 群号
  bot_id            TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE, -- 绑定机器人
  name              TEXT NOT NULL DEFAULT '',
  enabled           INTEGER NOT NULL DEFAULT 1,     -- 0=停用，立即停止该群自动回复
  shift             TEXT NOT NULL DEFAULT '',       -- JSON {"weekdays":[1..7],"start":9,"end":23}；空=沿用 bot duty
  proactive_enabled INTEGER NOT NULL DEFAULT 1,     -- 单群主动发言开关
  hourly_cap        INTEGER NOT NULL DEFAULT 5,     -- 每小时主动消息上限
  daily_cap         INTEGER NOT NULL DEFAULT 30,    -- 每日主动消息上限
  recruit_enabled   INTEGER NOT NULL DEFAULT 0,     -- 招募话术只在我授权的群显式开启
  persona_override  TEXT NOT NULL DEFAULT '',       -- 单群人设覆盖；空=用机器人自己的
  note              TEXT NOT NULL DEFAULT '',
  created_at        INTEGER NOT NULL,
  updated_at        INTEGER NOT NULL,
  PRIMARY KEY (group_id, bot_id)
);
CREATE INDEX IF NOT EXISTS idx_group_channels_bot ON group_channels(bot_id, enabled);

-- 主动消息/招募发送台账：用于跨重启的小时/日上限，不存正文。
CREATE TABLE IF NOT EXISTS group_send_log (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id TEXT NOT NULL,
  bot_id   TEXT NOT NULL,
  kind     TEXT NOT NULL DEFAULT 'proactive', -- proactive | recruit
  ts       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_group_send_group_ts ON group_send_log(group_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_group_send_bot_ts   ON group_send_log(bot_id, ts DESC);

-- 推荐位台账：每 N 条知识类回复最多 1 次，跨重启生效。
CREATE TABLE IF NOT EXISTS recommend_log (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id   TEXT NOT NULL,
  group_id TEXT NOT NULL DEFAULT '',
  ts       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_recommend_bot_ts ON recommend_log(bot_id, ts DESC);

-- 推荐位计数：每 N 条知识类回复最多推荐 1 次，跨重启生效。
CREATE TABLE IF NOT EXISTS recommend_state (
  bot_id        TEXT NOT NULL,
  group_id      TEXT NOT NULL DEFAULT '',
  replies_since INTEGER NOT NULL DEFAULT 0,
  updated_at    INTEGER NOT NULL,
  PRIMARY KEY (bot_id, group_id)
);
