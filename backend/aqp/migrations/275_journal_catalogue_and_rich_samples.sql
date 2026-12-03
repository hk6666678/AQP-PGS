-- 1. Bind thesis review rubric to stage-demo-v2 so thesis-stage students score cleanly.
INSERT OR IGNORE INTO simulation_thesis_rubrics
    (stage_version, version, criterion_key, criterion_name, weight_percent, display_order)
SELECT 'stage-demo-v2', version, criterion_key, criterion_name, weight_percent, display_order
FROM simulation_thesis_rubrics
WHERE stage_version = 'stage-demo-v1';

-- 2. Populate well-known domestic & international journal catalogue (2024 & 2025).
INSERT OR IGNORE INTO simulation_catalogue_years (year, complete) VALUES ('2024', 1), ('2025', 1);

INSERT OR IGNORE INTO simulation_journals (name, issn) VALUES
    ('Nature', '0028-0836'),
    ('Science', '0036-8075'),
    ('IEEE Transactions on Pattern Analysis and Machine Intelligence', '0162-8828'),
    ('IEEE Transactions on Neural Networks and Learning Systems', '2162-237X'),
    ('ACM Transactions on Information Systems', '1046-8188'),
    ('IEEE Transactions on Intelligent Transportation Systems', '1524-9050'),
    ('Automation in Construction', '0926-5805'),
    ('Computer-Aided Civil and Infrastructure Engineering', '1093-9687'),
    ('中国科学：信息科学', '1674-7267'),
    ('计算机学报', '0254-4164'),
    ('软件学报', '1000-9825'),
    ('自动化学报', '0254-4156'),
    ('土木工程学报', '1000-131X'),
    ('建筑学报', '0529-1399'),
    ('经济研究', '0577-9154'),
    ('管理世界', '1002-5502'),
    ('电子学报', '0372-2112'),
    ('机械工程学报', '0577-6686'),
    ('同济大学学报（自然科学版）', '0253-374X'),
    ('清华大学学报（自然科学版）', '1000-0054'),
    ('浙江大学学报（工学版）', '1008-973X'),
    ('计算机研究与发展', '1000-1239'),
    ('中国公路学报', '1001-7372'),
    ('系统工程理论与实践', '1000-6788');

WITH y(year) AS (VALUES ('2024'), ('2025')),
j(journal, catalogue, points) AS (VALUES
    ('Nature', '国际顶刊（Nature/Science）', 100),
    ('Science', '国际顶刊（Nature/Science）', 100),
    ('IEEE Transactions on Pattern Analysis and Machine Intelligence', 'SCI 一区 / CCF-A', 90),
    ('IEEE Transactions on Neural Networks and Learning Systems', 'SCI 一区 / CCF-B', 85),
    ('ACM Transactions on Information Systems', 'SCI 一区 / CCF-A', 85),
    ('IEEE Transactions on Intelligent Transportation Systems', 'SCI 一区', 85),
    ('Automation in Construction', 'SCI 一区（工程顶刊）', 85),
    ('Computer-Aided Civil and Infrastructure Engineering', 'SCI 一区（土木顶刊）', 85),
    ('中国科学：信息科学', '中文权威顶刊（T1）', 80),
    ('计算机学报', '中文权威顶刊（CCF-A / T1）', 80),
    ('软件学报', '中文权威顶刊（CCF-A / T1）', 80),
    ('自动化学报', '中文权威期刊（T1）', 75),
    ('土木工程学报', '中文权威期刊（T1 / EI）', 75),
    ('建筑学报', '中文权威期刊（T1）', 75),
    ('经济研究', '中文权威顶刊（CSSCI）', 80),
    ('管理世界', '中文权威顶刊（CSSCI）', 80),
    ('电子学报', '中文权威期刊（EI）', 70),
    ('机械工程学报', '中文权威期刊（T1 / EI）', 75),
    ('同济大学学报（自然科学版）', '高水平核心（EI / CSCD）', 60),
    ('清华大学学报（自然科学版）', '高水平核心（EI / CSCD）', 65),
    ('浙江大学学报（工学版）', '高水平核心（EI / CSCD）', 60),
    ('计算机研究与发展', '高水平核心（CCF-B / EI）', 65),
    ('中国公路学报', '高水平核心（EI / CSCD）', 65),
    ('系统工程理论与实践', '高水平核心（EI / CSSCI）', 65)
)
INSERT OR IGNORE INTO simulation_journal_entries (year, journal, catalogue, points)
SELECT y.year, j.journal, j.catalogue, j.points FROM y CROSS JOIN j;

-- 3. Expand curated demo samples from 11 to 16 rich students across both stages.
CREATE TEMP TABLE demo_rich_samples (
    research_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    progress REAL,
    thesis REAL,
    research REAL,
    completed INTEGER NOT NULL
);

INSERT INTO demo_rich_samples VALUES
    ('R-178b4be2ec5a481ba3cbff779a840805', '论文评阅期', 92, 92.0, 94, 1),  -- 陈嘉宁 · 拔尖 92.4
    ('R-f9aa203bc35440d9ae060168c9386b33', '论文评阅期', 86, 85.0, 88, 1),  -- 林子墨 · 普通 87.0
    ('R-e759045572a049268c5067af8561f6ba', '培养中期',   94, NULL, 92, 1),  -- 赵婧怡 · 拔尖 90.9
    ('R-d3c80c091855429cbb29fc4da698091d', '培养中期',   76, NULL, 74, 1),  -- 孙博文 · 普通 75.6
    ('R-97ff6b50cc16401e82105e08af8bba71', '论文评阅期', 52, 55.0, 45, 0);  -- 陈晓萌 · 预警 56.15

INSERT INTO stage_simulation_students (student_id, cycle, stage, progress_score, thesis_score, research_score)
SELECT s.id, '2024–2025', x.stage, x.progress, x.thesis, x.research
FROM demo_rich_samples x JOIN students s ON s.research_id = x.research_id
WHERE NOT EXISTS (
    SELECT 1 FROM stage_simulation_students e WHERE e.student_id = s.id AND e.cycle = '2024–2025'
);

INSERT INTO simulation_candidate_progress (student_id, cycle, recorded_on, score)
SELECT s.id, '2024–2025', '2025-06-30', x.progress
FROM demo_rich_samples x JOIN students s ON s.research_id = x.research_id
WHERE x.progress IS NOT NULL
AND EXISTS (SELECT 1 FROM stage_simulation_students e WHERE e.student_id = s.id AND e.cycle = '2024–2025');

INSERT INTO simulation_warning_nodes (student_id, cycle, node, known_on, due_on)
SELECT s.id, '2024–2025', CASE WHEN x.stage = '论文评阅期' THEN '论文送审' ELSE '中期检查' END, '2025-06-01', '2025-06-20'
FROM demo_rich_samples x JOIN students s ON s.research_id = x.research_id
WHERE EXISTS (SELECT 1 FROM stage_simulation_students e WHERE e.student_id = s.id AND e.cycle = '2024–2025');

INSERT INTO simulation_warning_completions (student_id, cycle, node, recorded_on)
SELECT s.id, '2024–2025', CASE WHEN x.stage = '论文评阅期' THEN '论文送审' ELSE '中期检查' END, '2025-06-18'
FROM demo_rich_samples x JOIN students s ON s.research_id = x.research_id
WHERE x.completed = 1
AND EXISTS (SELECT 1 FROM simulation_warning_nodes n WHERE n.student_id = s.id AND n.cycle = '2024–2025');

DROP TABLE demo_rich_samples;
