CREATE TABLE IF NOT EXISTS knowledge_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT '评审标准',
    source TEXT NOT NULL DEFAULT '研究生院 / 学院规范',
    file_name TEXT NOT NULL DEFAULT '',
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER,
    created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now'))
);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now'))
);

INSERT OR IGNORE INTO knowledge_documents (id, title, category, source, file_name, chunk_count) VALUES
(1, '研究生分阶段拔尖创新人才评价标准（试行）', '评审标准', '研究生院培养质量研究规范', 'builtin_stage_standard.md', 2),
(2, '学位论文双盲评审五维评分锚点与答辩准入规范', '评审标准', '学位评定委员会评阅办法', 'builtin_thesis_rubric.md', 2),
(3, '研究生培养过程异常预警与导师督导干预指南', '培养方案', '研究生培养过程监测细则', 'builtin_warning_guide.md', 1);

INSERT OR IGNORE INTO knowledge_chunks (id, doc_id, chunk_index, content) VALUES
(1, 1, 0, '培养中期阶段重点考察课程学习基础、开题与中期考核进展及早期高水平科研产出。模拟综合总分达到90分及以上且无逾期预警节点者可列为拔尖学生候选；60至89分为普通学生；低于60分或存在关键节点逾期未完成者纳入预警学生范围，需导师约谈并制定限期整改计划。'),
(2, 1, 1, '论文评阅期重点考察学位论文盲审质量与代表性科研成果，学位论文与科研成果合计权重应占主体。当规则综合分档与多特征分类模型（决策树/神经网络）出现分歧时，必须进入专家人工复核，重点核验代表作署名贡献、原始实验数据与开题中期整改闭环情况。'),
(3, 2, 0, '博士学位论文双盲评审重点审查原创性理论或方法贡献、与国际代表性工作的实质性增量以及完整证据链；硕士学位论文重点审查研究问题清晰度、研究方法适切性、实验论证完整度与写作规范。五维权重均衡分配，任何一维存在严重方法硬伤或结论超出证据支撑时，不得仅凭高总分直接同意答辩。'),
(4, 2, 1, '盲审模拟结论分为三档：总分85分及以上且无必须修改的硬伤建议「同意答辩」；70至84分或存在局部实验/推导待补充项建议「修改后答辩」；低于70分或存在核心方法与创新性硬伤建议「大修重审」。严格外审与导师预审意见仅供修改参考，不覆盖标准盲审计分。'),
(5, 3, 0, '培养过程异常预警覆盖课程挂科、开题报告超期、中期考核未通过或延期、科研产出长期停滞四类信号。导师组应针对拖累分最高的薄弱维度制定分阶段指导清单，明确交付物、时间节点与下次复核验收标准，实现过程监测到干预闭环。');
