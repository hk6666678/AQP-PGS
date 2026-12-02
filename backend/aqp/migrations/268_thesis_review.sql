-- Synthetic thesis review rubric and immutable review runs for thesis-demo-v1.
CREATE TABLE simulation_thesis_rubrics (
    stage_version TEXT NOT NULL,
    version TEXT NOT NULL,
    criterion_key TEXT NOT NULL,
    criterion_name TEXT NOT NULL,
    weight_percent INTEGER NOT NULL CHECK(weight_percent BETWEEN 1 AND 100),
    display_order INTEGER NOT NULL,
    PRIMARY KEY (stage_version, criterion_key)
);

INSERT INTO simulation_thesis_rubrics
    (stage_version, version, criterion_key, criterion_name, weight_percent, display_order)
VALUES
    ('stage-demo-v1', 'thesis-demo-v1', 'topic_significance', '选题与研究意义', 25, 1),
    ('stage-demo-v1', 'thesis-demo-v1', 'methodology_rigor', '研究方法与论证', 30, 2),
    ('stage-demo-v1', 'thesis-demo-v1', 'innovation_contribution', '创新性与成果贡献', 25, 3),
    ('stage-demo-v1', 'thesis-demo-v1', 'writing_structure', '论文规范与结构', 20, 4);

CREATE TABLE paper_thesis_reviews (
    id INTEGER PRIMARY KEY,
    version_id INTEGER NOT NULL REFERENCES paper_versions(id),
    rubric_version TEXT NOT NULL,
    actor_id INTEGER REFERENCES users(id),
    created_at INTEGER NOT NULL,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    model TEXT NOT NULL,
    model_config_version INTEGER NOT NULL,
    parser_config TEXT NOT NULL,
    overall_score REAL,
    summary TEXT NOT NULL,
    result TEXT NOT NULL
);

CREATE INDEX idx_paper_thesis_reviews_version ON paper_thesis_reviews(version_id, rubric_version, id);

INSERT INTO paper_thesis_reviews (
    version_id, rubric_version, actor_id, created_at, status, source,
    model, model_config_version, parser_config, overall_score, summary, result
)
SELECT
    p.id,
    'thesis-demo-v1',
    NULL,
    p.created_at,
    'succeeded',
    'simulated_model_review',
    'synthetic-thesis-reviewer-v1',
    0,
    'thesis-review-v1-exact-page-quote',
    82.5,
    '模拟模型评阅总分 82.5（模拟口径，正式评定由专家确认）：选题与方法结构完整，分项均附带 PDF 页序原文依据。',
    json_object(
        'mode', 'simulation',
        'version_id', p.id,
        'file_version', p.version,
        'sha256', p.sha256,
        'rubric_version', 'thesis-demo-v1',
        'status', 'succeeded',
        'source', 'simulated_model_review',
        'model', 'synthetic-thesis-reviewer-v1',
        'model_config_version', 0,
        'parser_config', 'thesis-review-v1-exact-page-quote',
        'overall_score', 82.5,
        'summary', '模拟模型评阅总分 82.5（模拟口径，正式评定由专家确认）：选题与方法结构完整，分项均附带 PDF 页序原文依据。',
        'expert_evaluation', '模拟口径；正式评定由专家确认',
        'items', json_array(
            json_object(
                'key', 'topic_significance',
                'name', '选题与研究意义',
                'weight', 25,
                'score', 84.0,
                'comment', '选题围绕联邦学习非独立同分布优化展开，引言章节界定了研究背景（模拟评阅，待专家确认）。',
                'status', '已核验',
                'reason', '',
                'evidence', json_object('page', 1, 'section', '1 Introduction', 'quote', '1 Introduction')
            ),
            json_object(
                'key', 'methodology_rigor',
                'name', '研究方法与论证',
                'weight', 30,
                'score', 85.0,
                'comment', '实验方法章节结构清晰，具备可复核的方法设计框架（模拟评阅，待专家确认）。',
                'status', '已核验',
                'reason', '',
                'evidence', json_object('page', 1, 'section', '2 Experimental Method', 'quote', '2 Experimental Method')
            ),
            json_object(
                'key', 'innovation_contribution',
                'name', '创新性与成果贡献',
                'weight', 25,
                'score', 80.0,
                'comment', '结论部分凝练了核心发现，创新贡献度处于良好区间（模拟评阅，待专家确认）。',
                'status', '已核验',
                'reason', '',
                'evidence', json_object('page', 1, 'section', '3 Conclusion', 'quote', '3 Conclusion')
            ),
            json_object(
                'key', 'writing_structure',
                'name', '论文规范与结构',
                'weight', 20,
                'score', 80.0,
                'comment', '章节层次与参考文献结构完整，符合演示版论文格式规范（模拟评阅，待专家确认）。',
                'status', '已核验',
                'reason', '',
                'evidence', json_object('page', 1, 'section', 'References', 'quote', 'References')
            )
        )
    )
FROM students s
JOIN paper_versions p ON p.student_id = s.id AND p.version = 1 AND p.status = 'succeeded'
WHERE s.research_id = 'R-c07b833aebfe4a61b0cc1367cb74fb90'
  AND EXISTS (SELECT 1 FROM stage_simulation_students ss WHERE ss.student_id = s.id);
