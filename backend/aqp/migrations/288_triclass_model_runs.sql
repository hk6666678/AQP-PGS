CREATE TABLE IF NOT EXISTS triclass_model_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL,
    scope_key TEXT NOT NULL DEFAULT 'school',
    algorithm TEXT NOT NULL,
    train_ratio REAL NOT NULL,
    seed INTEGER NOT NULL,
    params_version INTEGER NOT NULL DEFAULT 0,
    sample_size INTEGER NOT NULL,
    train_size INTEGER NOT NULL,
    test_size INTEGER NOT NULL,
    feature_keys_json TEXT NOT NULL,
    model_artifact_json TEXT NOT NULL,
    training_summary_json TEXT NOT NULL DEFAULT '{}',
    metrics_json TEXT NOT NULL,
    calibration_json TEXT NOT NULL,
    temporal_validation_json TEXT NOT NULL,
    group_validation_json TEXT NOT NULL,
    feature_importance_json TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id),
    created_by_name TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_triclass_runs_scope_active
    ON triclass_model_runs(scope_key, is_active, id DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_triclass_runs_scope_version
    ON triclass_model_runs(scope_key, version);
CREATE UNIQUE INDEX IF NOT EXISTS idx_triclass_runs_one_active
    ON triclass_model_runs(scope_key) WHERE is_active=1;
