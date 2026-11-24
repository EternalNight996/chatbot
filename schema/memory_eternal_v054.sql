-- =====================================================================
-- R1 · memory-eternal 0.54 记忆范围视图
-- 作用库：独立库 memory-eternal-r1.db（不是 chatbot 的 ccp.db）
-- 说明：0.54 的 cards 表没有 host/type 列，R1 用标签承载范围：
--   tags = ["host:<bot_id>", "memtype:daily|knowledge"]
--   kind = 'core' 表示核心记忆
-- 本文件只加索引和视图，不改 0.54 的表结构，可重复执行。
-- =====================================================================

CREATE INDEX IF NOT EXISTS idx_cards_status_kind ON cards(status, kind);

DROP VIEW IF EXISTS card_scope;
CREATE VIEW card_scope AS
SELECT
  c.id,
  c.path,
  c.kind,
  c.title,
  c.status,
  c.created_at,
  c.updated_at,
  COALESCE(
    (SELECT substr(j.value, 6) FROM json_each(c.tags) AS j
      WHERE j.value LIKE 'host:%' LIMIT 1),
    ''
  ) AS host,
  COALESCE(
    (SELECT substr(j.value, 9) FROM json_each(c.tags) AS j
      WHERE j.value LIKE 'memtype:%' LIMIT 1),
    'knowledge'
  ) AS memtype,
  CASE WHEN c.kind = 'core' THEN 1 ELSE 0 END AS is_core
FROM cards AS c;
