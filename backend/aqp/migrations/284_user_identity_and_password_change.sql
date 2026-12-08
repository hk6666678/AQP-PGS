ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN student_id INTEGER REFERENCES students(id);
ALTER TABLE users ADD COLUMN mentor_id INTEGER REFERENCES mentor_directory(id);
CREATE UNIQUE INDEX user_student_identity ON users(student_id) WHERE student_id IS NOT NULL;
CREATE UNIQUE INDEX user_mentor_identity ON users(mentor_id) WHERE mentor_id IS NOT NULL;
