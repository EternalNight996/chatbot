-- 用户发来的 QQ 表情图片（PNG/GIF 等），用于“模仿”；只存本地文件路径和 hash。
CREATE TABLE IF NOT EXISTS native_media (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id TEXT NOT NULL,
  account_id TEXT NOT NULL DEFAULT '',
  session_id TEXT NOT NULL DEFAULT '',
  user_id TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL,
  file_path TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  last_seen INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_native_media
  ON native_media(bot_id, account_id, sha256);
CREATE INDEX IF NOT EXISTS idx_native_media_bot
  ON native_media(bot_id, last_seen DESC);
