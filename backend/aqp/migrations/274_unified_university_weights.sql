-- Unified 100% university-benchmark stage weights (stage-demo-v2).
-- Mid-stage: mentor group 15% + course/progress 35% + research outputs 50% + thesis 0%.
-- Thesis-review stage: mentor group 15% + course/progress 20% + research outputs 35% + thesis 30%.
CREATE TABLE stage_simulation_unified_weights (
    cycle TEXT NOT NULL,
    stage TEXT NOT NULL,
    version TEXT NOT NULL,
    mentor_weight INTEGER NOT NULL,
    progress_weight INTEGER NOT NULL,
    research_weight INTEGER NOT NULL,
    thesis_weight INTEGER NOT NULL,
    PRIMARY KEY (cycle, stage),
    CHECK (mentor_weight + progress_weight + research_weight + thesis_weight = 100)
);

INSERT INTO stage_simulation_unified_weights VALUES
    ('2024–2025', '培养中期', 'stage-demo-v2', 15, 35, 50, 0),
    ('2024–2025', '论文评阅期', 'stage-demo-v2', 15, 20, 35, 30);

ALTER TABLE stage_simulation_students ADD COLUMN research_score REAL;

-- Baseline simulated research scores (0-100 scale) for bundled demo students
-- when journal/patent catalogue entries have not yet been manually matched.
UPDATE stage_simulation_students SET research_score = 82
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-fa57f658ef034f6b9d6e85fbda60245c');
UPDATE stage_simulation_students SET research_score = 78
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-d088f93bf8384d09b740a01a85163ffd');
UPDATE stage_simulation_students SET research_score = 80
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-870a027c7c06427e91815074a2c954db');
UPDATE stage_simulation_students SET research_score = 84
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-c07b833aebfe4a61b0cc1367cb74fb90');
UPDATE stage_simulation_students SET research_score = 95
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-6f41ca5c01ba45d1bf7fd7c8711820e9');
UPDATE stage_simulation_students SET research_score = 92
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-63f8b81e862b4b9bae10acc8a38c0f9a');
UPDATE stage_simulation_students SET research_score = 76
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-904ff5f8b64d453c8dea8195f1ba5455');
UPDATE stage_simulation_students SET research_score = 66
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-d00a05afacff4002a55d9a5441ea7300');
UPDATE stage_simulation_students SET research_score = 48
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-d11f313ad3f94124954821863bfb11ec');
UPDATE stage_simulation_students SET research_score = 40
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-d90fad9668024d18b0dfdaaffb5e575d');
UPDATE stage_simulation_students SET research_score = 60
WHERE student_id IN (SELECT id FROM students WHERE research_id = 'R-7ba69ecc21eb44349111f6692107edc6');

INSERT OR REPLACE INTO simulation_research_rules
SELECT 'stage-demo-v2', version, 50, score_cap, other_author_factor, unlisted_points, invention_points
FROM simulation_research_rules WHERE stage_version = 'stage-demo-v1';
