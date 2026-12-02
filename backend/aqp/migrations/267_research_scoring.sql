-- Synthetic catalogues and point bands for research-demo-v1.
CREATE TABLE simulation_research_rules (
    stage_version TEXT PRIMARY KEY, version TEXT NOT NULL,
    weight_percent INTEGER NOT NULL CHECK(weight_percent BETWEEN 0 AND 100),
    score_cap REAL NOT NULL CHECK(score_cap > 0), other_author_factor REAL NOT NULL,
    unlisted_points REAL NOT NULL, invention_points REAL NOT NULL
);
INSERT INTO simulation_research_rules VALUES ('stage-demo-v1','research-demo-v1',10,100,0.5,0,6);
CREATE TABLE simulation_journals (
    name TEXT PRIMARY KEY, issn TEXT NOT NULL UNIQUE
);
CREATE TABLE simulation_catalogue_years (
    year TEXT PRIMARY KEY,
    complete INTEGER NOT NULL DEFAULT 1 CHECK(complete IN (0, 1))
);
CREATE TABLE simulation_journal_entries (
    year TEXT NOT NULL REFERENCES simulation_catalogue_years(year),
    journal TEXT NOT NULL REFERENCES simulation_journals(name),
    catalogue TEXT NOT NULL, points REAL NOT NULL,
    PRIMARY KEY (year, journal, catalogue)
);
CREATE TABLE simulation_authorship_factors (
    version TEXT NOT NULL,
    rank INTEGER NOT NULL CHECK(rank >= 1),
    factor REAL NOT NULL CHECK(factor >= 0),
    PRIMARY KEY (version, rank)
);
INSERT INTO simulation_journals VALUES ('模拟信息研究','0000-0019'), ('模拟工程通讯','0000-0027');
INSERT INTO simulation_catalogue_years VALUES ('2024', 1), ('2025', 1);
INSERT INTO simulation_authorship_factors VALUES
    ('research-demo-v1', 1, 1.0),
    ('research-demo-v1', 2, 0.5),
    ('research-demo-v1', 3, 0.25);
INSERT INTO simulation_journal_entries VALUES
    ('2024','模拟信息研究','模拟 SCI 目录',8),
    ('2024','模拟信息研究','模拟核心目录',6),
    ('2025','模拟信息研究','模拟核心目录',4);
