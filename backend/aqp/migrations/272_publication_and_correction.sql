CREATE TABLE IF NOT EXISTS stage_evaluation_publications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    cycle TEXT NOT NULL,
    version INTEGER NOT NULL,
    is_current INTEGER NOT NULL DEFAULT 1,
    mode TEXT NOT NULL,
    caliber TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    total REAL,
    research_weighted_total REAL,
    snapshot TEXT NOT NULL,
    published_by_id INTEGER REFERENCES users(id),
    published_by TEXT NOT NULL,
    published_at TEXT NOT NULL DEFAULT (datetime('now')),
    parent_id INTEGER REFERENCES stage_evaluation_publications(id),
    correction_reason TEXT NOT NULL DEFAULT '',
    corrected_by TEXT NOT NULL DEFAULT '',
    corrected_at TEXT NOT NULL DEFAULT '',
    diff_summary TEXT NOT NULL DEFAULT '{}',
    UNIQUE(student_id, cycle, version)
);

CREATE INDEX IF NOT EXISTS idx_stage_pub_current
    ON stage_evaluation_publications(student_id, cycle, is_current);
