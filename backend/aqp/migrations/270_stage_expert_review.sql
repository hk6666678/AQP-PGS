CREATE TABLE simulation_stage_reviews (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL,
    cycle TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    reviewer_id INTEGER NOT NULL REFERENCES users(id),
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    snapshot TEXT NOT NULL,
    FOREIGN KEY (student_id, cycle) REFERENCES stage_simulation_students(student_id, cycle)
);
CREATE INDEX simulation_stage_reviews_student_cycle
ON simulation_stage_reviews(student_id, cycle, id);
