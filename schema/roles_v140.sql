-- =====================================================================
-- v1.4.0 两班班次校正
--
-- 只改 personas 的 shift_start / shift_end / shift_label，让
-- GET /api/personas 与 GET /api/roles/state（SHIFT_ROLES）一致：
--   xiaomeng 12:00–24:00 日班
--   xiaofen  00:00–12:00 夜班
--
-- 不写 persona、name、nickname、group_card、updated_at；
-- 人工修改的人设正文必须原样保留。可重复执行。
-- =====================================================================

UPDATE personas
SET shift_start = '12:00',
    shift_end = '24:00',
    shift_label = '日班'
WHERE role_id = 'xiaomeng';

UPDATE personas
SET shift_start = '00:00',
    shift_end = '12:00',
    shift_label = '夜班'
WHERE role_id = 'xiaofen';
