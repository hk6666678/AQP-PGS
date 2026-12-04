CREATE TABLE IF NOT EXISTS triclass_llm_results (
    student_id INTEGER PRIMARY KEY,
    rule_label TEXT NOT NULL,
    llm_label TEXT NOT NULL,
    confidence TEXT NOT NULL DEFAULT '中',
    reason TEXT NOT NULL DEFAULT '',
    rag_refs_json TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now'))
);
