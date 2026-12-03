-- Preserve the earlier rubric for reading verified historical scores.
DELETE FROM simulation_thesis_rubrics
WHERE stage_version='stage-demo-v2' AND version='thesis-demo-v1';

INSERT INTO simulation_thesis_rubrics
    (stage_version, version, criterion_key, criterion_name, weight_percent, display_order)
VALUES
    ('stage-demo-v2', 'thesis-demo-v2', 'topic_significance', '选题与研究意义', 20, 1),
    ('stage-demo-v2', 'thesis-demo-v2', 'literature_foundation', '文献综述与理论基础', 20, 2),
    ('stage-demo-v2', 'thesis-demo-v2', 'methodology_rigor', '研究方法与技术路线', 20, 3),
    ('stage-demo-v2', 'thesis-demo-v2', 'innovation_contribution', '创新性与学术价值', 20, 4),
    ('stage-demo-v2', 'thesis-demo-v2', 'writing_structure', '写作规范与逻辑结构', 20, 5);
