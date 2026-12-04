CREATE TABLE IF NOT EXISTS journal_knowledge (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    issn TEXT NOT NULL DEFAULT '',
    discipline TEXT NOT NULL DEFAULT '管理科学与工程 / 交叉学科',
    cas_quartile TEXT NOT NULL DEFAULT '',
    ccf_rank TEXT NOT NULL DEFAULT '',
    impact_factor REAL,
    importance_points REAL NOT NULL DEFAULT 50,
    catalogue TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now'))
);

INSERT OR IGNORE INTO journal_knowledge (name, issn, importance_points, catalogue)
SELECT
    j.name,
    COALESCE(j.issn, ''),
    COALESCE(MAX(e.points), 50),
    COALESCE(GROUP_CONCAT(DISTINCT e.catalogue), '')
FROM simulation_journals j
LEFT JOIN simulation_journal_entries e ON e.journal = j.name
GROUP BY j.name;
