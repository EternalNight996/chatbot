-- 表情发送反馈：下一条消息判定正/负，正反馈可自动收藏。
CREATE TABLE IF NOT EXISTS sticker_feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bot_id TEXT NOT NULL,
  session_id TEXT NOT NULL DEFAULT '',
  user_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  ref_id TEXT NOT NULL DEFAULT '',
  query TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  feedback TEXT NOT NULL DEFAULT '',
  feedback_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_sticker_feedback_pending
  ON sticker_feedback(bot_id, session_id, created_at DESC);
