-- =====================================================================
-- Chatbot Control Plane — SQLite schema (v1 draft)
-- 设计取向：单写者 + WAL + append-only 事件 + 汇总表 + 不可变记忆版本
-- 所有时间戳统一为 INTEGER epoch milliseconds (UTC)
-- =====================================================================

PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
PRAGMA journal_size_limit = 67108864;   -- 64 MiB, 防止 WAL 无限膨胀

-- 注意：incremental auto-vacuum 必须在"建任何表之前"设置，且对已有库需要 VACUUM。
-- 首次初始化请先执行 schema/init.sql，再执行本文件（顺序见 init.sql 注释）。

-- ---------------------------------------------------------------- meta
CREATE TABLE IF NOT EXISTS schema_meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- ---------------------------------------------------------------- fleet
CREATE TABLE IF NOT EXISTS bots (
  id             TEXT PRIMARY KEY,              -- uuid
  name           TEXT NOT NULL,
  platform       TEXT NOT NULL,                 -- langbot | kirara | telegram | discord | wechat | qq | generic
  adapter        TEXT NOT NULL,                 -- adapter 实现 id
  transport      TEXT NOT NULL DEFAULT 'mcp',   -- mcp | http | ws | sidecar
  endpoint       TEXT,                          -- 控制面调用地址（bot 自己的 MCP/HTTP）
  status         TEXT NOT NULL DEFAULT 'unknown', -- unknown|online|degraded|offline|error
  title          TEXT,                          -- 角色定位，如「QQ 群助手」
  work_state     TEXT NOT NULL DEFAULT 'working', -- working | paused（开关工作）
  antirevoke_enabled INTEGER NOT NULL DEFAULT 1, -- 防撤回开关
  avatar_color   TEXT,                          -- 头像底色（平台色）
  tags           TEXT NOT NULL DEFAULT '[]',    -- JSON array
  config         TEXT NOT NULL DEFAULT '{}',    -- JSON: 非敏感配置
  credential_ref TEXT,                          -- 仅引用，绝不存明文
  description    TEXT,
  duty           TEXT,                          -- 当前值班人（轮值）
  duty_since     INTEGER,                       -- 值班开始时间
  mode           TEXT NOT NULL DEFAULT 'official', -- official | dream（梦神模式：个人号 hook）
  last_seen_at   INTEGER,
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bots_platform ON bots(platform);
CREATE INDEX IF NOT EXISTS idx_bots_status   ON bots(status);

-- 平台 × 版本 × 能力：对应 RevokeMsgPatcher 的 StartVersion/EndVersion
CREATE TABLE IF NOT EXISTS bot_capabilities (
  bot_id     TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
  capability TEXT NOT NULL,                     -- message.send | memory.write | task.schedule | ...
  supported  INTEGER NOT NULL DEFAULT 1,
  source     TEXT NOT NULL DEFAULT 'probe',     -- probe | manifest | manual
  detail     TEXT NOT NULL DEFAULT '{}',        -- JSON: 版本区间、限制
  probed_at  INTEGER NOT NULL,
  PRIMARY KEY (bot_id, capability)
);

CREATE TABLE IF NOT EXISTS health_checks (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id     TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
  ts         INTEGER NOT NULL,
  ok         INTEGER NOT NULL,
  latency_ms INTEGER,
  detail     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_health_bot_ts ON health_checks(bot_id, ts DESC);

-- 定时公告幂等标记：同一 bot 同一计划日只允许一条，重启/多实例都不会重发
CREATE TABLE IF NOT EXISTS announce_fires (
  bot_id     TEXT NOT NULL,
  day        TEXT NOT NULL,                     -- 本地日期 YYYY-MM-DD
  plan_time  TEXT NOT NULL,                     -- 配置的 HH:MM
  status     TEXT NOT NULL DEFAULT 'sending',   -- sending|sent|failed
  sessions   TEXT NOT NULL DEFAULT '[]',        -- JSON array
  sent       INTEGER NOT NULL DEFAULT 0,
  error      TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (bot_id, day)
);
CREATE INDEX IF NOT EXISTS idx_announce_day ON announce_fires(day);

CREATE TABLE IF NOT EXISTS adapters (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  version       TEXT NOT NULL,
  transport     TEXT NOT NULL,
  capabilities  TEXT NOT NULL DEFAULT '[]',
  config_schema TEXT NOT NULL DEFAULT '{}',
  source        TEXT NOT NULL DEFAULT 'builtin' -- builtin | pack | remote
);

-- ---------------------------------------------------------------- observability
-- 会话汇总表：列表页只读这张表，不 join 历史（LangBot 的 session summary 边界）
CREATE TABLE IF NOT EXISTS sessions (
  id             TEXT PRIMARY KEY,              -- bot_id + platform session key
  bot_id         TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
  platform       TEXT NOT NULL,
  external_key   TEXT NOT NULL,
  title          TEXT,
  last_message_at INTEGER,
  message_count  INTEGER NOT NULL DEFAULT 0,
  token_in       INTEGER NOT NULL DEFAULT 0,
  token_out      INTEGER NOT NULL DEFAULT 0,
  created_at     INTEGER NOT NULL,
  UNIQUE (bot_id, external_key)
);
CREATE INDEX IF NOT EXISTS idx_sessions_bot_last ON sessions(bot_id, last_message_at DESC);

-- append-only 事件流：监控/回放/审计的统一底座
CREATE TABLE IF NOT EXISTS events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT, -- 单调递增 = 天然游标
  ts         INTEGER NOT NULL,
  bot_id     TEXT,
  platform   TEXT,
  kind       TEXT NOT NULL,                     -- message.received/llm.call/tool.call/error/command.ack/health...
  session_id TEXT,
  trace_id   TEXT,
  level      TEXT NOT NULL DEFAULT 'info',      -- debug|info|warn|error
  payload    TEXT NOT NULL DEFAULT '{}'         -- JSON
);
CREATE INDEX IF NOT EXISTS idx_events_ts        ON events(ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_bot_ts    ON events(bot_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_kind_ts   ON events(kind, ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_trace     ON events(trace_id);

CREATE TABLE IF NOT EXISTS chat_settings (
  session_id TEXT PRIMARY KEY,
  ai_enabled INTEGER NOT NULL DEFAULT 1,
  prompt     TEXT NOT NULL DEFAULT '',
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id          TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
  session_id      TEXT,
  platform_msg_id TEXT,
  role            TEXT NOT NULL,                -- user|assistant|system|tool
  sender          TEXT,                         -- 平台用户名/昵称
  content         TEXT NOT NULL,
  content_type    TEXT NOT NULL DEFAULT 'text', -- text|markdown|image|mixed
  tokens          INTEGER,
  ts              INTEGER NOT NULL,
  recalled_at     INTEGER,                      -- 被撤回时间（防撤回）
  meta            TEXT NOT NULL DEFAULT '{}',
  UNIQUE (bot_id, platform_msg_id)
);
CREATE INDEX IF NOT EXISTS idx_messages_session_ts ON messages(session_id, ts);

-- 指标滚动桶：面板读这里，不扫原始事件
CREATE TABLE IF NOT EXISTS metrics_rollup (
  bucket_ts INTEGER NOT NULL,                   -- 对齐到分钟/5分钟
  bot_id    TEXT NOT NULL,
  metric    TEXT NOT NULL,                      -- msg.count | llm.latency.p95 | err.count | ...
  value     REAL NOT NULL,
  PRIMARY KEY (bucket_ts, bot_id, metric)
);
CREATE INDEX IF NOT EXISTS idx_metrics_bot ON metrics_rollup(bot_id, bucket_ts DESC);

-- ---------------------------------------------------------------- control
CREATE TABLE IF NOT EXISTS commands (
  id              TEXT PRIMARY KEY,             -- uuid，也是 MCP 返回的 handle
  idempotency_key TEXT UNIQUE,                  -- 去重（RevokeMsgPatcher 的"已应用"检测）
  text            TEXT,                         -- 原始自然语言指令
  intent          TEXT,                         -- 解析出的意图（news.publish / bot.enable …）
  action          TEXT NOT NULL,                -- memory.write | bot.restart | prompt.set | task.run | ...
  args            TEXT NOT NULL DEFAULT '{}',
  target_selector TEXT NOT NULL DEFAULT '{"all":true}',
  mode            TEXT NOT NULL DEFAULT 'queue',-- now | queue
  dry_run         INTEGER NOT NULL DEFAULT 0,
  risk            TEXT NOT NULL DEFAULT 'write',-- read|write|high
  state           TEXT NOT NULL DEFAULT 'queued', -- queued|dispatched|acked|partial|done|failed|cancelled|timeout
  created_by      TEXT NOT NULL DEFAULT 'human',
  parent_task_id  TEXT,
  deadline_at     INTEGER,
  created_at      INTEGER NOT NULL,
  dispatched_at   INTEGER,
  completed_at    INTEGER,
  result          TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_commands_state ON commands(state, created_at DESC);

CREATE TABLE IF NOT EXISTS command_targets (
  command_id TEXT NOT NULL REFERENCES commands(id) ON DELETE CASCADE,
  bot_id     TEXT NOT NULL,
  state      TEXT NOT NULL DEFAULT 'pending',   -- pending|dispatched|acked|skipped|failed
  ack_at     INTEGER,
  error      TEXT,
  detail     TEXT NOT NULL DEFAULT '{}',
  PRIMARY KEY (command_id, bot_id)
);
CREATE INDEX IF NOT EXISTS idx_cmd_targets_bot ON command_targets(bot_id, state);

-- 防撤回档案：原始消息在被撤回时留档
CREATE TABLE IF NOT EXISTS recall_archive (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ts              INTEGER NOT NULL,             -- 原始消息时间
  bot_id          TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
  session_id      TEXT,
  platform_msg_id TEXT,
  sender          TEXT,
  content         TEXT NOT NULL,
  recalled_at     INTEGER NOT NULL,
  status          TEXT NOT NULL DEFAULT 'archived', -- archived | ignored
  detail          TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_recall_ts ON recall_archive(ts DESC);
CREATE INDEX IF NOT EXISTS idx_recall_bot ON recall_archive(bot_id, ts DESC);

-- ---------------------------------------------------------------- memory
-- 指针表：一个 (bot, scope, kind, key) 只有一个当前版本
CREATE TABLE IF NOT EXISTS memories (
  id               TEXT PRIMARY KEY,
  bot_id           TEXT NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
  scope_type       TEXT NOT NULL,               -- global|bot|session|user
  scope_key        TEXT NOT NULL DEFAULT '',
  kind             TEXT NOT NULL,               -- persona|fact|preference|procedure|constraint|episodic
  key              TEXT NOT NULL,
  current_revision INTEGER NOT NULL DEFAULT 0,
  ttl_at           INTEGER,
  created_at       INTEGER NOT NULL,
  updated_at       INTEGER NOT NULL,
  UNIQUE (bot_id, scope_type, scope_key, kind, key)
);
CREATE INDEX IF NOT EXISTS idx_memories_bot_scope ON memories(bot_id, scope_type, scope_key);

-- 不可变版本：每次写入新增 revision，永不 UPDATE
CREATE TABLE IF NOT EXISTS memory_revisions (
  id            TEXT PRIMARY KEY,
  memory_id     TEXT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
  revision      INTEGER NOT NULL,
  op            TEXT NOT NULL,                  -- replace|merge|append|patch|revert
  content       TEXT NOT NULL DEFAULT '{}',
  base_revision INTEGER,                        -- CAS：乐观并发
  source        TEXT NOT NULL DEFAULT 'human',  -- human|agent|task|import|adapter
  author        TEXT,
  comment       TEXT,
  created_at    INTEGER NOT NULL,
  UNIQUE (memory_id, revision)
);
CREATE INDEX IF NOT EXISTS idx_memrev_memory ON memory_revisions(memory_id, revision DESC);

-- ---------------------------------------------------------------- tasks
CREATE TABLE IF NOT EXISTS tasks (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  schedule      TEXT NOT NULL,                  -- RRULE / cron / once
  action_type   TEXT NOT NULL,                  -- command | memory.write | eval
  action_payload TEXT NOT NULL DEFAULT '{}',
  target_selector TEXT NOT NULL DEFAULT '{}',
  enabled       INTEGER NOT NULL DEFAULT 1,
  next_run_at   INTEGER,
  last_run_at   INTEGER,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_next ON tasks(enabled, next_run_at);

CREATE TABLE IF NOT EXISTS task_runs (
  id          TEXT PRIMARY KEY,
  task_id     TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  command_id  TEXT,
  state       TEXT NOT NULL DEFAULT 'running',  -- running|success|failed|timeout|cancelled
  started_at  INTEGER NOT NULL,
  finished_at INTEGER,
  log         TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_task_runs_task ON task_runs(task_id, started_at DESC);

-- ---------------------------------------------------------------- audit
CREATE TABLE IF NOT EXISTS audit_log (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  ts      INTEGER NOT NULL,
  actor   TEXT NOT NULL,                        -- human:<user> | mcp:<client> | task:<id> | system
  action  TEXT NOT NULL,
  target  TEXT,
  detail  TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC);

-- ---------------------------------------------------------------- credentials
-- 只存引用；真实密钥在 OS keychain / 环境变量 / 外部 secret store
CREATE TABLE IF NOT EXISTS credentials (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE,
  kind       TEXT NOT NULL,                     -- api_key|oauth|password|cert
  ref        TEXT NOT NULL,                     -- env:FOO | keychain:svc/name | file:...
  expires_at INTEGER,
  created_at INTEGER NOT NULL
);