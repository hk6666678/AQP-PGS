CREATE TABLE evaluation_param_versions (
    version INTEGER PRIMARY KEY,
    weights TEXT NOT NULL,
    top_threshold REAL NOT NULL,
    warning_threshold REAL NOT NULL,
    actor_id INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (0 <= warning_threshold AND warning_threshold < top_threshold AND top_threshold <= 100)
);
