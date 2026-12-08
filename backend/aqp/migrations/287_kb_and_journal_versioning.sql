-- Versioning and effective-period governance for evaluation knowledge base and journal catalogue.

ALTER TABLE knowledge_documents ADD COLUMN version_label TEXT NOT NULL DEFAULT 'v1.0';
ALTER TABLE knowledge_documents ADD COLUMN effective_from TEXT NOT NULL DEFAULT '2025-01-01';
ALTER TABLE knowledge_documents ADD COLUMN effective_to TEXT NOT NULL DEFAULT '';
ALTER TABLE knowledge_documents ADD COLUMN superseded_by INTEGER;

ALTER TABLE journal_knowledge ADD COLUMN version_label TEXT NOT NULL DEFAULT '2025版';
ALTER TABLE journal_knowledge ADD COLUMN effective_from TEXT NOT NULL DEFAULT '2025-01-01';
ALTER TABLE journal_knowledge ADD COLUMN effective_to TEXT NOT NULL DEFAULT '';
ALTER TABLE journal_knowledge ADD COLUMN source_url TEXT NOT NULL DEFAULT '';
