-- Query-path indexes for hot lookup columns (idempotent, sessions.token_hash is already a PRIMARY KEY).
CREATE INDEX IF NOT EXISTS evaluation_snapshots_student ON evaluation_snapshots(student_id);
CREATE INDEX IF NOT EXISTS evaluation_snapshots_rule ON evaluation_snapshots(rule_id);
CREATE INDEX IF NOT EXISTS milestone_records_student ON milestone_records(student_id);
CREATE INDEX IF NOT EXISTS mentor_group_relations_student ON mentor_group_relations(student_id);
CREATE INDEX IF NOT EXISTS mentor_group_relations_mentor ON mentor_group_relations(mentor_id);
CREATE INDEX IF NOT EXISTS mentor_group_relations_group ON mentor_group_relations(group_id);
