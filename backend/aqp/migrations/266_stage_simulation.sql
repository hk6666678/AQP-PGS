-- Frozen simulation inputs for the bundled synthetic archive only.
CREATE TABLE stage_simulation_rules (
    cycle TEXT NOT NULL, stage TEXT NOT NULL, version TEXT NOT NULL,
    cutoff TEXT NOT NULL, mentor_weight INTEGER NOT NULL,
    progress_weight INTEGER NOT NULL, thesis_weight INTEGER NOT NULL,
    PRIMARY KEY (cycle, stage),
    CHECK (mentor_weight + progress_weight + thesis_weight = 100)
);
INSERT INTO stage_simulation_rules VALUES
    ('2024–2025', '培养中期', 'stage-demo-v1', '2025-06-30', 20, 80, 0),
    ('2024–2025', '论文评阅期', 'stage-demo-v1', '2025-06-30', 20, 40, 40);

CREATE TABLE stage_simulation_students (
    student_id INTEGER NOT NULL REFERENCES students(id),
    cycle TEXT NOT NULL, stage TEXT NOT NULL,
    progress_score REAL, thesis_score REAL,
    PRIMARY KEY (student_id, cycle),
    FOREIGN KEY (cycle, stage) REFERENCES stage_simulation_rules(cycle, stage)
);
WITH samples(research_id, stage, progress, thesis) AS (VALUES
    ('R-fa57f658ef034f6b9d6e85fbda60245c', '培养中期', 80, NULL),
    ('R-d088f93bf8384d09b740a01a85163ffd', '培养中期', 70, NULL),
    ('R-870a027c7c06427e91815074a2c954db', '论文评阅期', 85, NULL),
    ('R-c07b833aebfe4a61b0cc1367cb74fb90', '论文评阅期', 85, 82.5)
)
INSERT INTO stage_simulation_students
SELECT s.id, '2024–2025', x.stage, x.progress, x.thesis
FROM samples x JOIN students s ON s.research_id=x.research_id;

CREATE TABLE stage_simulation_group_scores (
    cycle TEXT NOT NULL, group_id INTEGER NOT NULL REFERENCES research_groups(id),
    score REAL NOT NULL, basis TEXT NOT NULL, PRIMARY KEY (cycle, group_id)
);
INSERT INTO stage_simulation_group_scores
SELECT '2024–2025', id, 90, '模拟导师组认定记录 RG101'
FROM research_groups WHERE group_number='RG101'
AND EXISTS (SELECT 1 FROM stage_simulation_students);
