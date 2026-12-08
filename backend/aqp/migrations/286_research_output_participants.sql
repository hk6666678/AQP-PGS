-- Indexed normalized participant table for research/patent/award/conference outputs.
-- Eliminates full-table JSON scans in student portal, reports, and per-student queries.

CREATE TABLE IF NOT EXISTS research_output_participants (
    table_name TEXT NOT NULL,
    output_id INTEGER NOT NULL,
    student_number TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    college TEXT NOT NULL DEFAULT '',
    major TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_rop_student_active
    ON research_output_participants(student_number, table_name, active);
CREATE INDEX IF NOT EXISTS idx_rop_table_output
    ON research_output_participants(table_name, output_id);

-- Backfill existing records from all 4 output tables.
DELETE FROM research_output_participants;

INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
SELECT 'research', o.id,
       COALESCE(json_extract(j.value, '$.student_number'), ''),
       COALESCE(json_extract(j.value, '$.name'), ''),
       COALESCE(json_extract(j.value, '$.college'), ''),
       COALESCE(json_extract(j.value, '$.major'), ''),
       COALESCE(json_extract(j.value, '$.role'), ''),
       o.active
FROM research_outputs o, json_each(o.payload, '$.participants') j
WHERE json_valid(o.payload);

INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
SELECT 'patents', o.id,
       COALESCE(json_extract(j.value, '$.student_number'), ''),
       COALESCE(json_extract(j.value, '$.name'), ''),
       COALESCE(json_extract(j.value, '$.college'), ''),
       COALESCE(json_extract(j.value, '$.major'), ''),
       COALESCE(json_extract(j.value, '$.role'), ''),
       o.active
FROM patents_outputs o, json_each(o.payload, '$.participants') j
WHERE json_valid(o.payload);

INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
SELECT 'awards', o.id,
       COALESCE(json_extract(j.value, '$.student_number'), ''),
       COALESCE(json_extract(j.value, '$.name'), ''),
       COALESCE(json_extract(j.value, '$.college'), ''),
       COALESCE(json_extract(j.value, '$.major'), ''),
       COALESCE(json_extract(j.value, '$.role'), ''),
       o.active
FROM awards_outputs o, json_each(o.payload, '$.participants') j
WHERE json_valid(o.payload);

INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
SELECT 'conferences', o.id,
       COALESCE(json_extract(j.value, '$.student_number'), ''),
       COALESCE(json_extract(j.value, '$.name'), ''),
       COALESCE(json_extract(j.value, '$.college'), ''),
       COALESCE(json_extract(j.value, '$.major'), ''),
       COALESCE(json_extract(j.value, '$.role'), ''),
       o.active
FROM conferences_outputs o, json_each(o.payload, '$.participants') j
WHERE json_valid(o.payload);

-- Triggers for research_outputs
CREATE TRIGGER IF NOT EXISTS trg_research_outputs_rop_ai AFTER INSERT ON research_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='research' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'research', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_research_outputs_rop_au AFTER UPDATE OF payload, active ON research_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='research' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'research', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_research_outputs_rop_ad AFTER DELETE ON research_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='research' AND output_id=OLD.id;
END;

-- Triggers for patents_outputs
CREATE TRIGGER IF NOT EXISTS trg_patents_outputs_rop_ai AFTER INSERT ON patents_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='patents' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'patents', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_patents_outputs_rop_au AFTER UPDATE OF payload, active ON patents_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='patents' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'patents', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_patents_outputs_rop_ad AFTER DELETE ON patents_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='patents' AND output_id=OLD.id;
END;

-- Triggers for awards_outputs
CREATE TRIGGER IF NOT EXISTS trg_awards_outputs_rop_ai AFTER INSERT ON awards_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='awards' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'awards', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_awards_outputs_rop_au AFTER UPDATE OF payload, active ON awards_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='awards' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'awards', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_awards_outputs_rop_ad AFTER DELETE ON awards_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='awards' AND output_id=OLD.id;
END;

-- Triggers for conferences_outputs
CREATE TRIGGER IF NOT EXISTS trg_conferences_outputs_rop_ai AFTER INSERT ON conferences_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='conferences' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'conferences', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_conferences_outputs_rop_au AFTER UPDATE OF payload, active ON conferences_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='conferences' AND output_id=NEW.id;
    INSERT INTO research_output_participants(table_name, output_id, student_number, name, college, major, role, active)
    SELECT 'conferences', NEW.id,
           COALESCE(json_extract(j.value, '$.student_number'), ''),
           COALESCE(json_extract(j.value, '$.name'), ''),
           COALESCE(json_extract(j.value, '$.college'), ''),
           COALESCE(json_extract(j.value, '$.major'), ''),
           COALESCE(json_extract(j.value, '$.role'), ''),
           NEW.active
    FROM json_each(NEW.payload, '$.participants') j
    WHERE json_valid(NEW.payload);
END;

CREATE TRIGGER IF NOT EXISTS trg_conferences_outputs_rop_ad AFTER DELETE ON conferences_outputs BEGIN
    DELETE FROM research_output_participants WHERE table_name='conferences' AND output_id=OLD.id;
END;
