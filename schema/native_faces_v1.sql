-- QQ 原生表情目录：face / mface / 收藏表情；按 bot + 账号隔离。
CREATE TABLE IF NOT EXISTS native_faces (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id TEXT NOT NULL,
  account_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL CHECK(kind IN ('face','mface','favorite')),
  face_id TEXT NOT NULL DEFAULT '',
  emoji_id TEXT NOT NULL DEFAULT '',
  package_id TEXT NOT NULL DEFAULT '',
  key TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  last_seen INTEGER NOT NULL,
  usable INTEGER NOT NULL DEFAULT 1,
  raw_json TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_native_faces
  ON native_faces(bot_id, account_id, kind, face_id, emoji_id, package_id);
CREATE INDEX IF NOT EXISTS idx_native_faces_bot
  ON native_faces(bot_id, kind, last_seen DESC);
