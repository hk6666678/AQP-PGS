-- Persistent cache for LLM stage evaluation expert explanations.
-- Automatically invalidated whenever context_hash (facts/scores/rules/model) changes.
CREATE TABLE IF NOT EXISTS stage_explanations (
    id INTEGER PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES students(id),
    cycle TEXT NOT NULL,
    context_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    explanation TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(student_id, cycle, context_hash, model)
);

CREATE INDEX IF NOT EXISTS idx_stage_explanations_lookup
    ON stage_explanations(student_id, cycle, context_hash);
