-- v1.6.0 A-01/02/03/A-08：群授权、审批事件、群规、投诉、配置版本、人设版本。
-- 幂等：只新增表/索引，可重复执行。

CREATE TABLE IF NOT EXISTS group_auth (
  group_id         TEXT NOT NULL,
  bot_id           TEXT NOT NULL,
  owner_id         TEXT NOT NULL,
  status           TEXT NOT NULL CHECK(status IN ('pending','active','suspended','expired','revoked','rejected')),
  allowed_features TEXT NOT NULL DEFAULT '["reply"]',
  expires_at       INTEGER NOT NULL DEFAULT 0,
  approved_by      TEXT,
  approved_at      INTEGER,
  approval_reason  TEXT,
  revoked_by       TEXT,
  revoked_at       INTEGER,
  revoke_reason    TEXT,
  created_at       INTEGER NOT NULL,
  updated_at       INTEGER NOT NULL,
  PRIMARY KEY(group_id, bot_id)
);
CREATE INDEX IF NOT EXISTS idx_group_auth_owner ON group_auth(owner_id, status);
CREATE INDEX IF NOT EXISTS idx_group_auth_bot ON group_auth(bot_id, status);
CREATE INDEX IF NOT EXISTS idx_group_auth_expiry ON group_auth(status, expires_at);

CREATE TABLE IF NOT EXISTS group_auth_events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id   TEXT NOT NULL,
  bot_id     TEXT NOT NULL,
  action     TEXT NOT NULL,
  actor      TEXT NOT NULL DEFAULT '',
  reason     TEXT NOT NULL DEFAULT '',
  detail     TEXT NOT NULL DEFAULT '{}',
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_group_auth_events_lookup
  ON group_auth_events(group_id, bot_id, created_at DESC);

CREATE TABLE IF NOT EXISTS group_rules (
  group_id    TEXT NOT NULL,
  bot_id      TEXT NOT NULL,
  version     INTEGER NOT NULL DEFAULT 1,
  rules_text  TEXT NOT NULL,
  accepted_by TEXT NOT NULL DEFAULT '',
  accepted_at INTEGER NOT NULL,
  PRIMARY KEY(group_id, bot_id, version)
);
CREATE INDEX IF NOT EXISTS idx_group_rules_latest
  ON group_rules(group_id, bot_id, version DESC);

CREATE TABLE IF NOT EXISTS complaints (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id   TEXT NOT NULL DEFAULT '',
  bot_id     TEXT NOT NULL DEFAULT '',
  reporter   TEXT NOT NULL DEFAULT '',
  reason     TEXT NOT NULL,
  status     TEXT NOT NULL DEFAULT 'open',
  created_at INTEGER NOT NULL,
  handled_by TEXT,
  handled_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_complaints_status ON complaints(status, created_at DESC);

CREATE TABLE IF NOT EXISTS bot_config_versions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id      TEXT NOT NULL,
  revision    INTEGER NOT NULL,
  config_json TEXT NOT NULL,
  actor       TEXT NOT NULL,
  note        TEXT,
  created_at  INTEGER NOT NULL,
  UNIQUE(bot_id, revision)
);
CREATE INDEX IF NOT EXISTS idx_bot_config_versions
  ON bot_config_versions(bot_id, revision DESC);

CREATE TABLE IF NOT EXISTS persona_versions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id      TEXT NOT NULL,
  revision    INTEGER NOT NULL,
  persona     TEXT NOT NULL DEFAULT '',
  profile_json TEXT NOT NULL DEFAULT '{}',
  actor       TEXT NOT NULL DEFAULT '',
  created_at  INTEGER NOT NULL,
  UNIQUE(bot_id, revision)
);
CREATE INDEX IF NOT EXISTS idx_persona_versions
  ON persona_versions(bot_id, revision DESC);

CREATE TABLE IF NOT EXISTS official_entry (
  id           INTEGER PRIMARY KEY CHECK(id = 1),
  invite_url   TEXT NOT NULL DEFAULT '',
  profile_text TEXT NOT NULL DEFAULT '',
  author_name  TEXT NOT NULL DEFAULT '梦神',
  updated_at   INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO official_entry (id, invite_url, profile_text, author_name, updated_at)
  VALUES (1, '', '', '梦神', 0);
