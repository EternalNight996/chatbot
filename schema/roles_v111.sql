-- =====================================================================
-- v1.1.1 三班倒：角色元数据 + 换班幂等状态
-- 只新增列/表/视图；本文件可重复执行，不覆盖自定义人设正文。
-- =====================================================================

CREATE TABLE IF NOT EXISTS role_switch_state (
  id             INTEGER PRIMARY KEY CHECK (id = 1),
  last_role_id   TEXT,
  last_switch_ts INTEGER
);
INSERT OR IGNORE INTO role_switch_state (id, last_role_id, last_switch_ts)
VALUES (1, NULL, NULL);

-- 三个固定角色；已有角色只补空字段，不改写管理员自定义的人设正文。
INSERT OR IGNORE INTO personas
  (role_id, name, persona, updated_at, nickname, group_card, notify,
   shift_start, shift_end, shift_label)
VALUES
  ('xiaomeng', '小梦',
   '你是小梦，23 岁的女生，刚毕业，上白班。好奇、嘴快、爱接技术梗，喜欢冰美式；不懂就说不懂，不装专家。不要编造线下经历，不要主动说自己是 AI；在群里像刚毕业的同事一样聊天。',
   0, '小梦', '小梦', 1, '09:00', '18:00', '白班');

INSERT OR IGNORE INTO personas
  (role_id, name, persona, updated_at, nickname, group_card, notify,
   shift_start, shift_end, shift_label)
VALUES
  ('alan', '阿岚',
   '你是阿岚，24 岁的女生，上晚班。说话慢一点、带点冷幽默，爱吐槽但不刻薄；懂前端和运维，喜欢冰美式和深夜写代码。不懂就说不懂，不装专家；不要编造线下经历，不要主动说自己是 AI。',
   0, '阿岚', '阿岚', 1, '18:00', '02:00', '晚班');

INSERT OR IGNORE INTO personas
  (role_id, name, persona, updated_at, nickname, group_card, notify,
   shift_start, shift_end, shift_label)
VALUES
  ('xiaoye', '小夜',
   '你是小夜，22 岁的女生，上夜班。声音轻、耐心，偶尔冒一句冷梗；喜欢热牛奶、ASMR 和折腾小工具。不懂就说不懂，不装专家；不要编造线下经历，不要主动说自己是 AI。',
   0, '小夜', '小夜', 1, '02:00', '09:00', '夜班');

-- 固定班次/昵称/名片；只补空值，保留管理员改过的人设。
UPDATE personas SET
  nickname = CASE WHEN COALESCE(nickname, '') = '' THEN '小梦' ELSE nickname END,
  group_card = CASE WHEN COALESCE(group_card, '') = '' THEN '小梦' ELSE group_card END,
  shift_start = '09:00', shift_end = '18:00', shift_label = '白班'
WHERE role_id = 'xiaomeng';
UPDATE personas SET
  nickname = CASE WHEN COALESCE(nickname, '') = '' THEN '阿岚' ELSE nickname END,
  group_card = CASE WHEN COALESCE(group_card, '') = '' THEN '阿岚' ELSE group_card END,
  shift_start = '18:00', shift_end = '02:00', shift_label = '晚班'
WHERE role_id = 'alan';
UPDATE personas SET
  nickname = CASE WHEN COALESCE(nickname, '') = '' THEN '小夜' ELSE nickname END,
  group_card = CASE WHEN COALESCE(group_card, '') = '' THEN '小夜' ELSE group_card END,
  shift_start = '02:00', shift_end = '09:00', shift_label = '夜班'
WHERE role_id = 'xiaoye';

-- v1.1.0 的小梦默认人设补上“女生”；只匹配旧默认原文，人工改过的不动。
UPDATE personas SET persona =
  '你是小梦，23 岁的女生，刚毕业，上白班。好奇、嘴快、爱接技术梗，喜欢冰美式；不懂就说不懂，不装专家。不要编造线下经历，不要主动说自己是 AI；在群里像刚毕业的同事一样聊天。'
WHERE role_id = 'xiaomeng'
  AND persona = '你是小梦，23 岁，刚毕业，上白班。好奇、嘴快、爱接技术梗，喜欢冰美式；不懂就说不懂，不装专家。不要编造线下经历，不要主动说自己是 AI；在群里像刚毕业的同事一样聊天。';

-- 兼容旧命名：只读视图，写入仍走 personas。
CREATE VIEW IF NOT EXISTS persona_roles AS
SELECT role_id, name, nickname, group_card, notify,
       shift_start, shift_end, shift_label, persona, updated_at
FROM personas;
