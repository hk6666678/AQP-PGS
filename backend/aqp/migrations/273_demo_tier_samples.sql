-- Synthetic tier samples for the bundled demo archive only (模拟口径).
-- Adds mid-stage students so the leadership demo shows all four typical cases:
-- 拔尖学生 (>=90) / 普通学生 (60-89) / 预警学生 (<60) / 待补材料 (no stage total).
-- Existing four samples (ids 73, 74, 49, 50) are left untouched.
INSERT INTO stage_simulation_group_scores
SELECT '2024–2025', id, 80, '模拟导师组认定记录 RG102'
FROM research_groups WHERE group_number='RG102'
AND EXISTS (SELECT 1 FROM stage_simulation_students)
AND NOT EXISTS (
    SELECT 1 FROM stage_simulation_group_scores g
    WHERE g.cycle='2024–2025' AND g.group_id=research_groups.id
);

CREATE TEMP TABLE demo_tier_samples (research_id TEXT PRIMARY KEY, progress REAL, completed INTEGER);
INSERT INTO demo_tier_samples VALUES
    ('R-6f41ca5c01ba45d1bf7fd7c8711820e9', 95, 1),   -- 陈宇谦 · RG101 · 拔尖 94
    ('R-63f8b81e862b4b9bae10acc8a38c0f9a', 96, 1),   -- 赵安然 · RG102 · 拔尖 92.8
    ('R-904ff5f8b64d453c8dea8195f1ba5455', 78, 1),   -- 孙昕妍 · RG102 · 普通 78.4
    ('R-d00a05afacff4002a55d9a5441ea7300', 65, 1),   -- 赵清越 · RG102 · 普通 68
    ('R-d11f313ad3f94124954821863bfb11ec', 50, 0),   -- 林泽言 · RG101 · 预警 58
    ('R-d90fad9668024d18b0dfdaaffb5e575d', 42, 0),   -- 赵舒宁 · RG102 · 预警 49.6
    ('R-7ba69ecc21eb44349111f6692107edc6', NULL, 0); -- 孙晨曦 · RG102 · 待补材料

INSERT INTO stage_simulation_students (student_id, cycle, stage, progress_score, thesis_score)
SELECT s.id, '2024–2025', '培养中期', x.progress, NULL
FROM demo_tier_samples x JOIN students s ON s.research_id=x.research_id
WHERE NOT EXISTS (
    SELECT 1 FROM stage_simulation_students e WHERE e.student_id=s.id AND e.cycle='2024–2025'
);

INSERT INTO simulation_candidate_progress (student_id, cycle, recorded_on, score)
SELECT s.id, '2024–2025', '2025-06-30', x.progress
FROM demo_tier_samples x JOIN students s ON s.research_id=x.research_id
WHERE x.progress IS NOT NULL
AND EXISTS (SELECT 1 FROM stage_simulation_students e WHERE e.student_id=s.id AND e.cycle='2024–2025');

INSERT INTO simulation_warning_nodes (student_id, cycle, node, known_on, due_on)
SELECT s.id, '2024–2025', '中期检查', '2025-06-01', '2025-06-20'
FROM demo_tier_samples x JOIN students s ON s.research_id=x.research_id
WHERE EXISTS (SELECT 1 FROM stage_simulation_students e WHERE e.student_id=s.id AND e.cycle='2024–2025');

INSERT INTO simulation_warning_completions (student_id, cycle, node, recorded_on)
SELECT s.id, '2024–2025', '中期检查', '2025-06-18'
FROM demo_tier_samples x JOIN students s ON s.research_id=x.research_id
WHERE x.completed=1
AND EXISTS (SELECT 1 FROM simulation_warning_nodes n WHERE n.student_id=s.id AND n.cycle='2024–2025');

DROP TABLE demo_tier_samples;
