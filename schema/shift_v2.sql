-- =====================================================================
-- v1.5.1 班次模型 v2（只加列/索引；数据回填在 ccp.db._migrate_shift_v2）
-- 一个 bot = 一个固定班次 = 一个人设 = 一份记忆。
-- =====================================================================

-- 一个 bot 只允许一条 active persona；role_id 仍保留作历史模板兼容。
CREATE UNIQUE INDEX IF NOT EXISTS uq_personas_bot
  ON personas(bot_id)
  WHERE bot_id IS NOT NULL AND bot_id <> '';

CREATE INDEX IF NOT EXISTS idx_bots_shift ON bots(shift_id);
CREATE INDEX IF NOT EXISTS idx_bots_shift_active ON bots(shift_active);
