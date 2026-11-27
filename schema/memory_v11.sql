-- =====================================================================
-- v1.1.0 记忆持久化 + 多角色（MVP1：单角色小梦）
-- 只新增表/索引，不改动既有表结构；本文件可重复执行。
-- 时间戳统一为 INTEGER epoch milliseconds。
-- =====================================================================

-- 角色人设：role_id 唯一；代码内置默认值，管理 API 可覆盖。
CREATE TABLE IF NOT EXISTS personas (
  role_id    TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  persona    TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  nickname   TEXT NOT NULL DEFAULT '',
  group_card TEXT NOT NULL DEFAULT '',
  notify     INTEGER NOT NULL DEFAULT 1,
  shift_start TEXT NOT NULL DEFAULT '',
  shift_end   TEXT NOT NULL DEFAULT '',
  shift_label TEXT NOT NULL DEFAULT ''
);

-- 群友档案：一个 role 下的一个人只有一条。
CREATE TABLE IF NOT EXISTS person_profiles (
  role_id            TEXT NOT NULL,
  person_id          TEXT NOT NULL,
  nickname           TEXT NOT NULL DEFAULT '',
  aliases            TEXT NOT NULL DEFAULT '[]',
  first_seen         INTEGER NOT NULL,
  last_seen          INTEGER NOT NULL,
  msg_count          INTEGER NOT NULL DEFAULT 0,
  relationship_stage INTEGER NOT NULL DEFAULT 0,
  summary            TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (role_id, person_id)
);
CREATE INDEX IF NOT EXISTS idx_person_profiles_seen
  ON person_profiles(role_id, last_seen DESC);

-- 个人事实：同 role+person+fact_key 唯一；近似事实由服务层按字符重叠合并。
CREATE TABLE IF NOT EXISTS person_facts (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  role_id       TEXT NOT NULL,
  person_id     TEXT NOT NULL,
  fact          TEXT NOT NULL,
  fact_key      TEXT NOT NULL DEFAULT '',
  tags_json     TEXT NOT NULL DEFAULT '[]',
  confidence    REAL NOT NULL DEFAULT 0.5,
  source_msg_id TEXT,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL,
  last_hit_at   INTEGER,
  hit_count     INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_person_facts_key
  ON person_facts(role_id, person_id, fact_key);
CREATE INDEX IF NOT EXISTS idx_person_facts_person
  ON person_facts(role_id, person_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_person_facts_hit
  ON person_facts(role_id, person_id, last_hit_at DESC);

-- 群事实：跨群友共享的稳定信息（群规、项目名等）。
CREATE TABLE IF NOT EXISTS group_facts (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id      TEXT NOT NULL,
  fact          TEXT NOT NULL,
  fact_key      TEXT NOT NULL DEFAULT '',
  tags_json     TEXT NOT NULL DEFAULT '[]',
  confidence    REAL NOT NULL DEFAULT 0.5,
  created_at    INTEGER NOT NULL,
  last_hit_at   INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_group_facts_key
  ON group_facts(group_id, fact_key);
CREATE INDEX IF NOT EXISTS idx_group_facts_group
  ON group_facts(group_id, created_at DESC);

-- 交互摘要：一轮回复后落一条，供后续摘要/审计使用。
CREATE TABLE IF NOT EXISTS interaction_summaries (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  role_id    TEXT NOT NULL,
  session_id TEXT NOT NULL,
  person_id  TEXT NOT NULL,
  summary    TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_interaction_summaries_person
  ON interaction_summaries(role_id, person_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_interaction_summaries_session
  ON interaction_summaries(session_id, created_at DESC);

-- 抽取任务流水：用于每群每小时 40 次、每天 300 次的硬限流。
-- 这里只存状态/计数，绝不存原始消息或抽取正文。
CREATE TABLE IF NOT EXISTS memory_extract_runs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  role_id       TEXT NOT NULL,
  group_id      TEXT NOT NULL DEFAULT '',
  person_id     TEXT NOT NULL DEFAULT '',
  session_id    TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'running', -- running|ok|failed|skipped
  facts_written INTEGER NOT NULL DEFAULT 0,
  error         TEXT,
  created_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_runs_group_time
  ON memory_extract_runs(group_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_memory_runs_time
  ON memory_extract_runs(created_at DESC);

-- 删除墓碑：DELETE 事实后记录关键词，回复前据此把历史里相关句子剔除，
-- 避免“事实删了但最近对话还留着”导致模型继续复述。
-- 只存被删事实的短文本，不存原始消息；读取时只导出关键词，不注入原文。
CREATE TABLE IF NOT EXISTS deleted_facts (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  kind       TEXT NOT NULL DEFAULT 'person', -- person|group
  role_id    TEXT NOT NULL DEFAULT '',
  person_id  TEXT NOT NULL DEFAULT '',
  group_id   TEXT NOT NULL DEFAULT '',
  fact       TEXT NOT NULL,
  deleted_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deleted_facts_person
  ON deleted_facts(role_id, person_id, deleted_at DESC);
CREATE INDEX IF NOT EXISTS idx_deleted_facts_group
  ON deleted_facts(group_id, deleted_at DESC);

-- 默认角色：只在小梦不存在时插入；管理 API 修改后重复迁移不会覆盖。
INSERT OR IGNORE INTO personas (role_id, name, persona, updated_at)
VALUES (
  'xiaomeng',
  '小梦',
  '你是小梦，23 岁，刚毕业，上白班。好奇、嘴快、爱接技术梗，喜欢冰美式；不懂就说不懂，不装专家。不要编造线下经历，不要主动说自己是 AI；在群里像刚毕业的同事一样聊天。',
  0
);
