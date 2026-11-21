-- 首次初始化顺序（只跑一次）：
--   PRAGMA auto_vacuum = INCREMENTAL;   -- 建表前设置
--   VACUUM;                             -- 固化到数据库头
--   然后执行 schema.sql
-- 校验：PRAGMA auto_vacuum; 应返回 2
PRAGMA auto_vacuum = INCREMENTAL;
VACUUM;
