-- Previous releases materialized the entire mentor grant set per major.
DELETE FROM grants WHERE operation IN ('view', 'analyze', 'identity', 'review', 'export') AND category IN ('talent_evaluation', 'basic', 'courses', 'topic', 'midterm', 'papers', 'research_papers', 'patents', 'awards', 'conferences', 'blind_reviews', 'defenses', 'mentor_groups')
AND (user_id,college,major) IN (
 SELECT g.user_id,g.college,g.major FROM grants g JOIN users u ON u.id=g.user_id
 WHERE u.mentor_id IS NOT NULL AND g.operation IN ('view', 'analyze', 'identity', 'review', 'export') AND g.category IN ('talent_evaluation', 'basic', 'courses', 'topic', 'midterm', 'papers', 'research_papers', 'patents', 'awards', 'conferences', 'blind_reviews', 'defenses', 'mentor_groups')
 GROUP BY g.user_id,g.college,g.major HAVING COUNT(*)=65
)
AND NOT EXISTS (
 SELECT 1 FROM json_each((
   SELECT CASE a.action WHEN 'grants.replace' THEN json_extract(a.details,'$.after')
                        ELSE json_extract(a.details,'$.grants_after') END
   FROM audit a WHERE a.target=CAST(grants.user_id AS TEXT) AND a.outcome='success'
   AND (a.action='grants.replace' OR
        (a.action IN ('user.create','user.update') AND json_type(a.details,'$.grants_after')='array'))
   ORDER BY a.id DESC LIMIT 1
 )) explicit
 WHERE json_extract(explicit.value,'$.category')=grants.category
 AND json_extract(explicit.value,'$.operation')=grants.operation
 AND json_extract(explicit.value,'$.college')=grants.college
 AND json_extract(explicit.value,'$.major')=grants.major
);

CREATE VIEW effective_grants AS
WITH categories(category) AS (VALUES ('talent_evaluation'), ('basic'), ('courses'), ('topic'), ('midterm'), ('papers'), ('research_papers'), ('patents'), ('awards'), ('conferences'), ('blind_reviews'), ('defenses'), ('mentor_groups')),
operations(operation) AS (VALUES ('view'), ('analyze'), ('identity'), ('review'), ('export'))
SELECT user_id,category,operation,college,major FROM grants
UNION
SELECT u.id,c.category,o.operation,s.college,s.major
FROM users u JOIN mentor_group_relations r ON r.mentor_id=u.mentor_id
JOIN students s ON s.id=r.student_id CROSS JOIN categories c CROSS JOIN operations o
WHERE u.active=1 AND s.active=1 AND EXISTS (SELECT 1 FROM json_each(u.roles) WHERE value='mentor')
AND r.start_date<=date('now','localtime') AND (r.end_date IS NULL OR r.end_date>=date('now','localtime'));

ALTER TABLE login_attempts ADD COLUMN username TEXT;
CREATE TABLE student_feedback (
 id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(id),
 message TEXT NOT NULL, reply TEXT, handled_by INTEGER REFERENCES users(id)
);
