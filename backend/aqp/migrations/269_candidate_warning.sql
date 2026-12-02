-- Simulation-only dated observations and milestone rules.
CREATE TABLE simulation_candidate_progress (
    student_id INTEGER NOT NULL, cycle TEXT NOT NULL,
    recorded_on TEXT NOT NULL, score REAL NOT NULL CHECK (score BETWEEN 0 AND 100),
    PRIMARY KEY (student_id, cycle, recorded_on),
    FOREIGN KEY (student_id, cycle) REFERENCES stage_simulation_students(student_id, cycle)
);
INSERT INTO simulation_candidate_progress
SELECT s.student_id, s.cycle, r.cutoff, s.progress_score
FROM stage_simulation_students s JOIN stage_simulation_rules r USING (cycle, stage)
WHERE s.progress_score IS NOT NULL;

CREATE TABLE simulation_warning_nodes (
    student_id INTEGER NOT NULL, cycle TEXT NOT NULL,
    node TEXT NOT NULL, known_on TEXT NOT NULL, due_on TEXT NOT NULL,
    PRIMARY KEY (student_id, cycle, node),
    FOREIGN KEY (student_id, cycle) REFERENCES stage_simulation_students(student_id, cycle)
);
INSERT INTO simulation_warning_nodes
SELECT student_id, cycle,
       CASE stage WHEN '培养中期' THEN '中期检查' ELSE '学位论文送审' END,
       '2025-06-01', '2025-06-20'
FROM stage_simulation_students WHERE cycle='2024–2025';

CREATE TABLE simulation_warning_completions (
    student_id INTEGER NOT NULL, cycle TEXT NOT NULL, node TEXT NOT NULL,
    recorded_on TEXT NOT NULL,
    PRIMARY KEY (student_id, cycle, node, recorded_on),
    FOREIGN KEY (student_id, cycle, node) REFERENCES simulation_warning_nodes(student_id, cycle, node)
);
INSERT INTO simulation_warning_completions
SELECT n.student_id, n.cycle, n.node, '2025-06-18'
FROM simulation_warning_nodes n JOIN students s ON s.id=n.student_id
WHERE s.research_id IN ('R-d088f93bf8384d09b740a01a85163ffd', 'R-c07b833aebfe4a61b0cc1367cb74fb90');
