# AQP-PGS 余老师反馈 v2 深度架构与实施规划方案

> **基线提交**：`57a6f09`（FastAPI + SQLite WAL + React/Vite，60 人 / 6 课题组 / 12 导师真实感演示库，298 个后端 `pytest` + 45 个 Playwright E2E 回归基线）  
> **文档定位**：面向 `@Codex` 的无歧义工程实施蓝图（架构口径、SQL 迁移、API 契约、组件拆分、权限边界、测试回归保护与分批交付标准）  
> **领域与架构约束**：严格遵循 `GLOSSARY.md` 与 `docs/adr/0001-unified-student-records.md`、`0002-local-trial-architecture.md`、`0003-model-access-and-evidence.md`（统一学生档案、本机单体 SQLite、Agent 仅持只读受控工具且沿用会话权限、模拟口径与正式评定明确区分）。

---

## 零、需求全景与设计总原则

### 0.1 余老师 5 条核心需求与用户补充对照表

| 编号 | 原始需求 / 用户补充 | 架构落地映射 | 核心产出模块 |
| :--- | :--- | :--- | :--- |
| **R1** | 「重点：所有重点模块的结论数据（多源数据），都是汇总后去评价研究生拔尖程度。」 | 建立统一权威聚合引擎 `portrait_aggregator.py`，汇总 7 大重点模块结论，形成同一套评价口径供个人画像、课题组画像与 Agent 消费 | `backend/aqp/portrait_aggregator.py` |
| **R2** | 「学生点进去后，要有一个学生画像评价页面（这个是核心）」；用户补充：「学生评价页面放研究院总体画像上面吧（现在页面里其实有个人画像但在下面，手册也没截全）」 | 重塑 `EvaluationPanel.tsx`：将 `#student-portrait-card`（学生画像评价）**置顶**在 `<InstituteProfile />` 之上，未选人时展示 7 模块汇聚导览与代表学生一键直达，选人后展开「7 大模块多源结论矩阵 + 四维雷达 + 成长时间轴 + 三分类/RAG + AI 专家详评与 Word 导出」 | `EvaluationPanel.tsx`、`StagePortrait.tsx`、`MultiSourceSummaryMatrix.tsx` |
| **R3** | 「课题组也可以形成一个画像评价页面」 | 新增权威聚合接口 `/api/evaluation/group-profile`（及 Excel 导出）与 `GroupProfilePanel.tsx`，在「拔尖人才评价」顶层提供「学生画像评价与总体概览 / 课题组画像评价」双视图，按 6 个课题组呈现拔尖率、均分、盲审反推能力、人均顶刊/引用、预警概览、五维对比雷达与组内学生直达 | `portrait_aggregator.py`、`evaluation.py`、`GroupProfilePanel.tsx` |
| **R4** | 「这个模块要有训练页面、验证测试页面、以及模型训练后的使用分析页面」 | 新增 SQLite 持久化表 `triclass_model_runs`（`288_triclass_model_runs.sql`）固化可序列化模型权重，并将 `TriclassModelPanel.tsx` 重构为 **① 模型训练 / ② 验证测试 / ③ 使用分析** 三个清晰阶段页，支持跨重启推理与点击直达学生画像 | `288_triclass_model_runs.sql`、`triclass_model.py`、`TriclassModelPanel.tsx` 及 3 个子视图 |
| **R5** | 「Agent 通过对话，能使用软件里面各个模块的功能结果」 | 在 `agent.py` 新增 9 个只读受控工具、统一 Fast-Path 确定性路由、升级 `PLANNER_PROMPT` 与 SSE 流式响应，打通 7 大模块 + 课题组画像 + 三分类 + 知识库 RAG + 期刊与引用 + 参数与完整性总检，并支持前端回答卡片一键跳转对应页面 | `backend/aqp/agent.py`、`AgentPanel.tsx`、`AgentEvidence.tsx` |

### 0.2 四条不可妥协的工程底线（Anti-Regression Guardrails）

1. **单一真源（Single Source of Truth）**：个人画像、课题组画像、研究院总体画像、三分类特征提取、Agent 问答**全部复用** `stage_scoring.stage_portrait` + `stage_publication.live_stage_portrait` + `eval_params.thresholds` + `portrait_aggregator`，杜绝两套打分公式或口径漂移。
2. **零权限旁路（Strict AuthZ Everywhere）**：导师账号只能看自己有效指导/绑定学生及所属课题组内的授权子集；无 `basic.identity` 不暴露姓名/学号；无 `blind_reviews.view` 不泄露盲审分；Agent 沿用会话权限并执行工具前/后双重权限复核（ADR-0003）。
3. **诚实口径（Honest Provenance）**：导师组实力显式注明「培养平台条件，不代表学生个人能力」；模拟试算与正式发布严格区分；三分类小模型与大模型 RAG 附带 TRIPOD+AI 治理声明，不冒充正式学位/评审决定。
4. **298 pytest + 45 Playwright 零破坏**：所有现有路由路径、参数校验、关键 DOM 标识（`#student-portrait-card`、首个 `<h3>学生个人画像</h3>`、`aria-label="学生研究编号"`、`region[aria-label="研究院总体画像"]`、`include_attribution=false` 请求、`目前系统多少学生？` 芯片、`ReliabilityDiagram` 校验守卫）100% 保留兼容。

---

## 一、全局多源结论汇总架构（「所有重点模块结论汇总 → 评价研究生拔尖程度」）

### 1.1 总体数据汇聚流图

```mermaid
flowchart LR
    M1["1. 课程与学分进展\ncourse_records + pass_rules\n+ credit_requirements"] --> AGG
    M2["2. 选题与中期里程碑\nmilestone_records\n+ simulation_warning_nodes"] --> AGG
    M3["3. 科研成果 + 期刊知识库 + 引用\n4类 outputs + research_citations\n+ journal_knowledge + research_scoring"] --> AGG
    M4["4. 学位论文质量\nexternal_assessments(正式盲审优先)\n+ paper_thesis_reviews(五维AI盲审)"] --> AGG
    M5["5. 导师与课题组学术能力\nresearch_groups + mentor_group_relations\n+ thesis_insights(盲审反推)"] --> AGG
    M6["6. 单生培养过程监测\nstudent_process_insights\n(预警/拔尖信号/时间轴/同届归因)"] --> AGG
    M7["7. 三分类模型与 RAG 推理\ntriclass_model_runs(持久化权重)\n+ triclass_llm_results + knowledge_base"] --> AGG

    P["统一配置源\neval_params(最新权重与阈值)\n+ stage_publication(发布更正)"] --> AGG

    AGG["权威聚合层\nbackend/aqp/portrait_aggregator.py\n(统一权限过滤 + connection级 memo 缓存)"]

    AGG --> C1["学生画像评价页面\nGET /api/evaluation/students/{id}/multi-source\n+ GET /api/students/{id}/stage-evaluation"]
    AGG --> C2["课题组画像评价页面\nGET /api/evaluation/group-profile\n+ /export.xlsx"]
    AGG --> C3["研究院总体画像\nGET /api/evaluation/institute-profile"]
    AGG --> C4["Agent 全模块只读工具\nPOST /api/agent/query(/stream)"]
```

### 1.2 七大重点模块结论数据口径精确映射

每个模块在聚合输出中统一遵循结构：`status`（`"ok" | "partial" | "not_applicable" | "missing" | "restricted"`）、`headline`（一句话结论摘要）、`badge_tone`（`"top" | "ok" | "normal" | "warning" | "pending" | "restricted"`）、`metrics`（结构化指标）、`score_contribution`（对综合拔尖评价的得分/权重贡献或辅助信号说明）、`evidence_ref`（下钻页面/接口锚点）。

| # | 重点模块 | 复用底层数据源与函数 | 权限判定谓词（缺权即降级为 `restricted`，绝不越权） | 汇总产出的核心结论字段 | 如何支撑「拔尖程度评价」 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **课程与学分进展** | `course_records`、`pass_rules`、`credit_requirements`；复用 `analysis.outcome`、`analysis.credit_progress`、`stage_review_facts._course_summary` | `allowed(db, actor, "courses", op, college, major)` for `op in ("view", "analyze")` | `total_courses`、`passed_count`、`failed_count`、`unknown_count`、`pass_ratio`、`mean_score`、`failed_courses[:5]`、`credit_progress_percent`、`progress_score`、`progress_weight` | 构成「课程成绩与培养进展」核心基础分（培养中期 35% / 论文评阅期 20%）；挂科触发异常预警；均分输入三分类特征 `course_mean` |
| **2** | **选题与中期里程碑** | `milestone_records`、`simulation_warning_nodes`、`simulation_warning_completions`；复用 `analysis.reminder`、`stage_review_facts._milestone_comments`、`candidate_warning_portrait` | 分别校验 `topic`、`midterm` 的 `view` + `analyze`；若仅一项授权，返回 `partial` | `topic_status/score/planned/actual/overdue/comment`、`midterm_status/score/planned/actual/overdue/result/comment`、`warning_nodes`、`overdue_count`、`on_time_rate` | 参与「课程成绩与培养进展」维度；节点逾期直接触发 `warning_triggered`；按期率输入多特征候选模型 |
| **3** | **科研成果 + 期刊重要性知识库权重 + 引用量** | `research_outputs`、`patents_outputs`、`awards_outputs`、`conferences_outputs`、`research_citations`、`journal_knowledge`；复用 `research_scoring.research_scores` | 按四类分别校验 `view` + `identity` + `analyze` 及 `current_participant(...)`；受限类别写入 `restricted_categories` | `research_score`、`research_weight`、`confirmed_points`、`score_cap`、`counts: {papers, patents, awards, conferences}`、`journal_matches`（匹配 `journal_knowledge` 的 `cas_quartile`/`ccf_rank`/`impact_factor`/`importance_points`/`catalogue`）、`top_journal_count`（中科院一区或 CCF-A 或重要度 ≥ 80）、`total_citations`、`max_citation`、`cited_paper_count` | **核心拔尖区分维度**（培养中期 50% / 论文评阅期 35%）；保留现有 `research_scoring` 计分口径不破坏回归，同时叠加权威期刊级别与 OpenAlex/Crossref 引用量作为高质量拔尖佐证 |
| **4** | **学位论文质量** | `paper_versions`、`external_assessments`（`category='blind_reviews'` 且 `template.simulation=0`）、`paper_thesis_reviews`（`review_role in (None, '', 'standard')` 计分）；复用 `thesis_review.thesis_portrait` | `papers` (`view`,`identity`,`analyze`) + `covered_student_ids` 全员可见 + `blind_reviews` (`view`,`analyze`) | `thesis_status`、`source_priority`（`"formal_blind_review" > "approved_model_5dim" > "simulation_fallback" > "none"`）、`thesis_score`、`thesis_weight`、`verdict`、`summary`、`paper_meta`、`verified_items_count`、`total_items_count`、`blind_review_count`、`has_reference_reviews`（是否存在严格外审/导师预审参考） | 论文评阅期占 **30%** 权重（培养中期 0% 标为本阶段不适用）；正式专家匿名盲审严格优先于大模型五维盲审；缺失或待核则暂缓出分 |
| **5** | **导师与课题组学术能力画像** | `research_groups`、`mentor_directory`、`mentor_profiles`、`mentor_group_relations`、`stage_simulation_group_scores`；复用 `evaluation._student_mentor_group` 与抽离后的 `thesis_insights.compute_mentor_group_blind_ability` | `mentor_groups` (`view`,`identity`,`analyze`) + `relation_allowed`；盲审反推均分另校验 `blind_reviews.view` | `group_id`、`group_number`、`group_name`、`mentors`、`group_strength_score`、`mentor_weight`、`blind_ability_index`、`blind_mean_score`、`ability_rank`、`potential_tag`、`platform_notice`（显式声明为培养平台条件） | 占 **15%** 平台环境权重，并由盲审反推课题组学术能力指数评估成长潜力；文案与模型输入均清晰区分平台条件与学生个体能力 |
| **6** | **单生培养过程监测** | 复用抽离后的 `student_process_insights.build_student_process_insight(db, actor_id, student_id, include_attribution=...)` | `stage_read_allowed` + 内部课程/节点分项校验 | `risk_level`（`高风险/中风险/正常`）、`warnings`、`top_signals`、`top_positive_factor`（最大拉高维度及加权分）、`top_negative_factor`（最大拖累维度及加权分）、`attributions`、`timeline_count` | 揭示纵向过程趋势、异常预警归因与同届均值分差，回答「为什么拔尖 / 哪里拖后腿」 |
| **7** | **三分类模型与大模型 RAG 推理** | 新建 `triclass_model_runs`（最新激活持久化权重）+ `triclass_llm_results` + `candidate_warning_portrait`；复用 `triclass_model.infer_student_from_latest` | `stage_read_allowed`；不泄露训练集他人信息 | `model_available`、`model_id`、`model_version`、`algorithm`、`trained_at`、`params_stale`、`predicted_label`、`probabilities: {预警学生, 一般学生, 拔尖学生}`、`feature_contributions`（单生 5 维归因或决策路径）、`llm_rag: {llm_label, confidence, reason, rag_refs, updated_at} | null`、`three_way_consistency`、`binary_candidate: {recommended, disagreement, models}` | 与规则总分构成「规则 + 自训练小模型 + 大模型 RAG」三方交叉印证；一致时增强置信度，分歧时标红转专家人工复核 |

### 1.3 统一权威聚合接口设计（零重复计算、零口径打架）

#### 1.3.1 新增核心服务模块：`backend/aqp/portrait_aggregator.py`

对外提供 4 个纯 Python 服务函数（全部接受调用方传入的 `db: sqlite3.Connection` 和 `actor_id: int`，充分使用 `aqp.store.memo(db, ...)` 消除 N+1 查询）：

1. `load_effective_stage_portrait(db, actor_id, student_id, cycle=None) -> dict | None`
   - 统一封装 `stage_portrait` + `current_publication` + `live_stage_portrait` + `score_tier` 的**唯一权威逻辑**（目前这段逻辑在 `evaluation.py:350-358`、`evaluation.py:416-427`、`institute_profile.py:46-54` 重复出现了 3 处！抽入此函数后全部收口为一处，保证学生画像、课题组画像、研究院总体画像、三分类特征提取与 Agent 的得分 100% 严格相等！）。
2. `build_journal_citation_enrichment(db, actor_id, student_row, research_scores_list) -> dict`
   - 使用 `memo(db, "journal_knowledge_index", ...)` 一次加载 `journal_knowledge`（按 `LOWER(name)` 与标准化 `ISSN` 建双索引）和 `memo(db, "latest_citations_map", ...)` 一次加载每篇 `research_outputs` 的最新 `research_citations` 快照；
   - 为学生关联科研成果补充权威期刊分区（中科院分区/CCF/IF/重要度分值）及论文引用统计（严格仅统计 `research_papers` 授权可见的成果）。
3. `aggregate_student_multi_source(db, actor_id, student_id, *, include_attribution: bool = True) -> dict`
   - 汇总上述 7 大模块结论 + 顶层 `overall_verdict`：
     ```json
     {
       "student": {
         "id": 1, "research_id": "R-...", "name": "张明远",
         "student_number": "2310101", "college": "电子与信息工程学院",
         "major": "计算机科学与技术", "level": "博士", "entry_year": 2023
       },
       "cycle": "2024–2025",
       "stage": "论文评阅期",
       "cutoff": "2025-06-30",
       "params_version": 0,
       "top_threshold": 90,
       "warning_threshold": 60,
       "overall_verdict": {
         "total_score": 91.85,
         "rule_tier": "拔尖学生",
         "rule_label_triclass": "拔尖学生",
         "triclass_model_label": "拔尖学生",
         "triclass_top_probability": 0.892,
         "llm_rag_label": "拔尖学生",
         "three_way_consistency": "三方一致",
         "risk_level": "正常",
         "warning_triggered": false,
         "evidence_coverage": { "ready": 7, "total": 7, "restricted": 0, "missing": 0 },
         "summary_sentence": "综合得分 91.85（拔尖学生），7 大模块结论齐全；科研高水平产出与学位论文评阅均处同届前列，自训练小模型与规则分档一致。",
         "caliber_notice": "模拟口径 · 汇总 7 大重点模块结论辅助评价拔尖程度，最终定档以专家人工复核为准。"
       },
       "modules": {
         "courses": { "...": "..." },
         "milestones": { "...": "..." },
         "research": { "...": "..." },
         "thesis": { "...": "..." },
         "mentor_group": { "...": "..." },
         "process_monitoring": { "...": "..." },
         "triclass_inference": { "...": "..." }
       }
     }
     ```
4. `aggregate_group_profiles(db, actor_id, *, group_id: int | None = None, scope: Literal["evaluated", "due"] = "evaluated", exporting: bool = False) -> dict`
   - 聚合所有授权可见课题组画像（详细结构见第二章 2.3 节），同时返回 `institute_benchmark`（全院四维/五维均分基准）与 `scope_notice`（区分全校口径 vs 导师个人指导范围口径）。

#### 1.3.2 新增与增强 REST 端点

| 端点 | 方法 | 用途 | 权限要求 | 兼容说明 |
| :--- | :--- | :--- | :--- | :--- |
| `GET /api/evaluation/students/{student_id}/multi-source` | GET | 学生 7 大模块多源结论汇总（供学生画像评价页与 Agent 消费） | 同 `authorized_stage`（`stage_read_allowed` + 导师组关系校验）；无权返回 403，无阶段试算返回 404 | 新增端点，不破坏 `GET /api/students/{student_id}/stage-evaluation` 原结构 |
| `GET /api/evaluation/group-profile` | GET | 全库/授权范围内全部课题组画像评价列表（含排序、雷达均值、组内学生列表） | 同 `institute_portrait`（`basic`、`mentor_groups`、`talent_evaluation` 的 `view/identity/analyze`）；导师端仅返回其有效指导/绑定学生所属课题组 | 新增端点，内部 100% 复用 `thesis_insights` 盲审反推公式与 `portrait_aggregator` |
| `GET /api/evaluation/group-profile/{group_id}` | GET | 单个课题组深度画像详情 | 同上 + 目标课题组可见校验（无权或不存在返回 403/404） | 新增端点 |
| `GET /api/evaluation/group-profile/export.xlsx` | GET | 导出课题组画像评价汇总 Excel（每行一个课题组核心指标） | 同上 + `talent_evaluation.export` | 复用 `exports.table_excel_report` |

> **性能预算（护航 `test_perf_regression.py`）**：
> - `aggregate_student_multi_source` 在 `include_attribution=true` 时，单次请求利用 `memo(db, ...)` 共享课程均值、成果表、期刊知识库、引用快照、盲审表，60 人演示库单生聚合目标耗时 **< 45 ms**；
> - `aggregate_group_profiles` 一次遍历 60 名学生完成 6 组聚合 + 研究院均值计算，目标耗时 **< 90 ms**。

---

## 二、「拔尖人才评价」页面重塑（学生画像评价置顶 + 课题组画像评价页 + 研究院总体画像）

### 2.1 页面信息架构与布局顺序

遵循余老师要求与用户明确指示（「学生评价页面放研究院总体画像上面吧」+「课题组也可以形成一个画像评价页面」），对首页 **`拔尖人才评价`（`EvaluationPanel.tsx`）** 进行顶层重塑：

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│  拔尖人才评价                                                               │
│  [ 模拟演示 · 汇聚 7 大重点模块多源结论，按当前生效权重与分档阈值评价拔尖程度 ] │
│                                                                             │
│  ┌──────────────────────────────┐  ┌──────────────────────────────┐         │
│  │ ● 学生画像评价（核心）与总体  │  │ ○ 课题组画像评价（6 课题组）  │   (Tabs) │
│  └──────────────────────────────┘  └──────────────────────────────┘         │
├─────────────────────────────────────────────────────────────────────────────┤
│  【视图 A：默认首屏 — 学生画像评价（置顶） + 研究院总体画像（下方）】          │
│                                                                             │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │ #student-portrait-card  (严格置顶于 InstituteProfile 之上！)           │  │
│  │ <h3>学生个人画像</h3>  [核心评价视图 · 7 大模块多源结论汇总]            │  │
│  │ 选人栏：[选择学生(aria-label="学生研究编号")] [按课题组筛选] [姓名搜索]  │  │
│  │         <details>按专业缩小学生列表</details>                           │  │
│  │                                                                       │  │
│  │  • 未选人状态：展示「7大模块→拔尖评价」汇聚导览条 + 代表性学生一键直达   │  │
│  │    芯片（拔尖代表 / 预警重点 / 待补材料，来自已加载数据，点击即刻展开）   │  │
│  │  • 选人后状态（<StagePortrait /> 全面增强）：                          │  │
│  │    1. 总评 Hero Banner（ScoreGauge + 分档徽章 + 三方一致度 + Word导出） │  │
│  │    2. ★ 7 大重点模块多源结论汇总矩阵（7 张结构化卡片，2~4 列响应式）    │  │
│  │    3. 所属导师组卡片（附「查看该课题组画像 →」直达按钮）                │  │
│  │    4. 四维能力雷达图 + 权重/得分/加权贡献/拖累拆解表                    │  │
│  │    5. 科研成果明细表（增补权威期刊级别/IF + 最新引用量列）               │  │
│  │    6. 全周期纵向成长时间线（继续调用 ?include_attribution=false）       │  │
│  │    7. 学位论文五维盲审详情（正式盲审优先 / 千问五维核验）               │  │
│  │    8. 拔尖候选多特征模型路径 & 培养进度预警                             │  │
│  │    9. AI 评审专家详评报告（M/R/T/K 证据抽屉）+ 专家人工复核              │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
│                                                                             │
│  ─── 快捷锚点条：向下查看「研究院总体画像」↓ ｜ 切换「课题组画像评价」→ ───   │
│                                                                             │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │ <InstituteProfile onSelectStudent={selectStudent} />                  │  │
│  │ （保留全部现有统计范围/四类分档/分阶段表/Excel导出；点击任意学生芯片    │  │
│  │   平滑滚回顶部 #student-portrait-card 并立即渲染该生多源画像评价！）    │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
├─────────────────────────────────────────────────────────────────────────────┤
│  【视图 B：课题组画像评价页面（<GroupProfilePanel />）】                      │
│  • 顶部 KPI 条 + 课题组画像 Excel 导出按钮 + 导师端范围提示横幅              │
│  • 6 课题组综合画像排行总表（可排序：综合均分/拔尖率/盲审能力指数/人均科研） │
│  • 选中课题组深度画像卡：                                                   │
│    - 课题组概况与导师团队 + 拔尖/普通/预警/待补分档堆叠条                    │
│    - 课题组五维能力对比雷达图（实线=本组均值，虚线=全院均值）               │
│    - 盲审反推学术能力 + 人均顶刊/引用 + 过程风险与三分类预测分布            │
│    - 组内学生列表（筛选 + 点击姓名直接切回视图 A 置顶打开该生画像评价！）   │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 2.2 「学生画像评价页面」核心增强细节（`StagePortrait.tsx` + 新组件 `MultiSourceSummaryMatrix.tsx`）

1. **为什么保留 `<option value="">请选择已读取的授权学生</option>` 初始值（重要兼容性说明）**：
   - 后端集成浏览器测试 `backend/tests/test_stage_scoring.py#L155-L167` 在登录进入 `拔尖人才评价` 后，先安装 `page.route("**/api/process-insights/students/**", empty_timeline)`，再执行 `select.select_option("1")` 并断言收到 `include_attribution=false` 请求；
   - `frontend/tests/basic-only.spec.ts#L70` 执行 `selectOption({ index: 1 })` 期望选中第一位学生。
   - 因此 `<select aria-label="学生研究编号">` 初始保持 `value=""`（index 0 为占位项），**但**在 `#student-portrait-card` 未选人时不再只显示一行灰字，而是呈现高信息密度的 **「多源评价汇聚导览 + 一键快选代表学生卡片条」**（通过 `InstituteProfile` 回调 `onStudentsLoaded` 透出已加载的拔尖/预警/普通代表学生按钮），首屏即一眼可见核心评价入口且绝不提前触发无效 `process-insights` 请求！
2. **新增核心视觉组件 `MultiSourceSummaryMatrix.tsx`（7 大重点模块多源结论汇总矩阵）**：
   - 数据来源：`GET /api/evaluation/students/{studentId}/multi-source`（与 `GET /api/students/{studentId}/stage-evaluation` 并行请求，利用 `AbortController` 防止切人竞态；若该接口返回 404/403 则优雅降级，不阻断 `StagePortrait` 原有主内容渲染）。
   - **顶部「多源总评合成条」**：
     - 左侧：`综合拔尖判定`（如 `拔尖学生 · 91.85 分`）+ `结论覆盖度`（`7/7 模块已汇总`）
     - 右侧：`规则分档` vs `三分类小模型（含最高类概率）` vs `大模型 RAG 识别` 三枚并排胶囊 + `三方一致性` 徽标（一致绿色 / 分歧橙红提示「建议专家重点复核」）。
   - **7 张模块结论卡（CSS Grid：`repeat(auto-fit, minmax(260px, 1fr))`，375px 移动端单列零溢出）**：
     - 每张卡片统一布局：`模块编号与标题` + `结论状态徽标` + `核心 2–3 个量化 KPI` + `1 句人话结论` + `快捷操作/锚点链接`。
     - 卡片 5（导师与课题组能力）带按钮 **`查看课题组画像 →`**，触发 `onOpenGroup?.(groupId)` 直接切换至该课题组深度画像；
     - 卡片 7（三分类模型与 RAG 推理）内嵌迷你三色概率条（预警 / 一般 / 拔尖）并带按钮 **`前往三分类使用分析 →`**，跳转至 `#triclass` 的「阶段 3 · 使用分析」并高亮定位该生！
3. **跨页面联动直达学生画像评价**：
   - 以下 5 个入口点击任意学生时，均统一路由至 `evaluation` 页视图 A、选中该生并滚动至顶部 `#student-portrait-card`：
     1. 研究院总体画像（`InstituteProfile`）学生芯片
     2. 课题组画像评价页面（`GroupProfilePanel`）组内学生表格
     3. 学位论文质量工作台（`ThesisQuality`）快捷按钮（已有，保留）
     4. 三分类模型「使用分析页面」（`TriclassUseAnalysisView`）三方比对表格学生姓名（**新增**）
     5. Agent 智能问答（`AgentPanel`）回答卡片「打开学生画像评价页面」操作按钮（**新增**）
4. **Word 评审意见书同步增强（`GET /api/students/{student_id}/stage-evaluation/dossier`）**：
   - 在现有四章结构基础上，在「二、多维评分与模型对照」中补充 **7 大模块多源汇总摘要表** 与 **最新持久化三分类模型概率及大模型 RAG 识别结果**（保留标题 `"研究生阶段专家评审意见书（模拟归档版）"` 兼容 `test_stage_scoring.py:178`）。

### 2.3 「课题组画像评价页面」详细设计（`GroupProfilePanel.tsx` + `GET /api/evaluation/group-profile`）

#### 2.3.1 后端返回数据结构（`GET /api/evaluation/group-profile`）

```json
{
  "mode": "simulation",
  "cycle": "2024–2025",
  "scope": "evaluated",
  "top_threshold": 90,
  "warning_threshold": 60,
  "is_mentor_scoped": false,
  "scope_notice": "按当前授权范围内在读学生汇总；导师组能力分属培养平台条件。",
  "institute_benchmark": {
    "mean_total": 82.4,
    "top_rate": 21.7,
    "warning_rate": 13.3,
    "dim_means": {
      "mentor_score": 85.2,
      "course_mean": 84.1,
      "progress_score": 81.8,
      "research_score": 78.6,
      "thesis_score": 83.5
    }
  },
  "summary": {
    "group_count": 6,
    "total_students": 60,
    "evaluated_students": 58,
    "highest_top_rate_group": "可信人工智能与联邦学习组",
    "highest_ability_group": "可信人工智能与联邦学习组",
    "attention_group_count": 1
  },
  "items": [
    {
      "group_id": 1,
      "group_number": "RG101",
      "group_name": "可信人工智能与联邦学习组",
      "college": "电子与信息工程学院",
      "major": "计算机科学与技术",
      "mentors": [
        { "id": 1, "name": "陈建国", "title": "教授", "direction": "联邦学习与隐私计算" }
      ],
      "student_count": 10,
      "evaluated_count": 10,
      "pending_count": 0,
      "stage_breakdown": { "培养中期": 7, "论文评阅期": 3 },
      "tier_counts": { "top": 4, "normal": 5, "warning": 1, "pending": 0 },
      "top_rate": 40.0,
      "warning_rate": 10.0,
      "mean_total_score": 87.6,
      "median_total_score": 88.2,
      "group_tier_label": "卓越拔尖培育组",
      "dim_means": {
        "mentor_score": 91.0,
        "course_mean": 87.5,
        "progress_score": 86.2,
        "research_score": 86.8,
        "thesis_score": 88.3
      },
      "blind_ability": {
        "base_group_score": 91.0,
        "reviewed_count": 5,
        "mean_blind_score": 88.4,
        "excellent_rate": 80.0,
        "ability_index": 89.3,
        "rank": 1,
        "potential_tag": "高发展潜力导师组",
        "blind_restricted": false
      },
      "research_summary": {
        "avg_research_score": 86.8,
        "paper_count": 15,
        "patent_count": 4,
        "award_count": 3,
        "conference_count": 5,
        "top_journal_paper_count": 6,
        "per_capita_top_journal": 0.6,
        "total_citations": 148,
        "avg_citations": 14.8,
        "restricted_categories": []
      },
      "process_risk": {
        "overdue_student_count": 1,
        "failed_course_student_count": 0,
        "risk_high_count": 0,
        "risk_medium_count": 1,
        "warning_triggered_count": 1
      },
      "triclass_distribution": {
        "model_available": true,
        "counts": { "拔尖学生": 4, "一般学生": 5, "预警学生": 1 },
        "disagreement_count": 1
      },
      "students": [
        {
          "student_id": 1, "research_id": "R-...", "name": "张明远",
          "student_number": "2310101", "level": "博士", "entry_year": 2023,
          "stage": "论文评阅期", "total": 91.85, "tier": "拔尖学生",
          "research_score": 92.0, "thesis_score": 89.5,
          "warning_triggered": false, "risk_level": "正常",
          "triclass_label": "拔尖学生", "triclass_top_prob": 0.892,
          "llm_label": "拔尖学生"
        }
      ]
    }
  ]
}
```

#### 2.3.2 课题组画像评价判定规则与权限边界

- **课题组综合培育等级（`group_tier_label`，模拟口径）**：
  - `卓越拔尖培育组`：`top_rate >= 30%` 且 `mean_total_score >= 84` 且 `ability_index >= 85`
  - `重点督导帮扶组`：`warning_rate >= 25%` 或 `mean_total_score < 74` 或 `ability_index < 78`
  - 其余为 `稳健发展培养组`（无已评学生时为 `待补充评价数据`）
- **导师端隔离规则（必须严格测试！）**：
  - 导师账号（`roles` 含 `mentor` 且不具备 `school_view` 全校查看）仅可见包含其 `student_allowed(db, actor, sid)` 学生的课题组；
  - 课题组列表过滤掉 `student_count == 0` 的未授权课题组，绝不泄露同学院其他课题组名称或数据；
  - 返回 `is_mentor_scoped: true` 并附明确提示文案「当前为导师视角，仅汇总您指导及授权范围内的组内学生，不等同于课题组全员统计」；
  - 若 `blind_reviews.view` 未授权，`blind_ability.blind_restricted = true` 且 `mean_blind_score = null`，能力指数降级为 `base_group_score`。
- **前端组件 `GroupProfilePanel.tsx` 视觉结构**：
  1. **顶部工具栏**：统计范围切换（`仅看已评 / 全部应评`）、排序方式（`按综合均分 / 按拔尖率 / 按盲审能力指数 / 按人均科研分`）、导出 Excel 链接（`/api/evaluation/group-profile/export.xlsx?scope=...`）。
  2. **KPI 概览带**（复用 `.cockpit-kpi-strip`）：覆盖课题组数、组均拔尖率、最高盲审能力指数课题组、需重点关注课题组数。
  3. **课题组对比总表 / 卡片切换**：一行一个课题组，展示排名、课题组名/院系专业、导师团队、在读/已评、综合均分、拔尖率（带绿色进度条）、盲审反推能力指数与潜力徽章、人均科研分与顶刊数、预警人数；点击任意课题组即切换下方深度画像。
  4. **选中课题组深度画像工作区（`aria-label="课题组深度画像"`）**：
     - **左栏**：**课题组五维能力对比雷达 SVG**（5 轴：导师组实力、课程均分、培养进展、科研成果、学位论文；实线填充 = 本课题组均值，虚线轮廓 = 研究院授权样本均值，纯 SVG 零依赖）；
     - **右栏**：分档结构堆叠条（拔尖/普通/预警/待补）+ 盲审反推能力详情卡 + 科研与顶刊/引用统计卡 + 过程风险与三分类预测分布卡；
     - **底部**：**组内学生拔尖评价清单表**（支持按分档/预警过滤；每行点击学生姓名或「查看学生画像」按钮直接调用 `onSelectStudent(student_id)` 切回视图 A 并置顶聚焦 `#student-portrait-card`）。

---

## 三、「三分类模型与三方比对」重构为 3 个阶段页面（训练 / 验证测试 / 使用分析）

### 3.1 模型持久化数据库迁移：`backend/aqp/migrations/288_triclass_model_runs.sql`

```sql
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
```

### 3.2 可序列化模型权重与单生特征归因引擎（`backend/aqp/triclass_model.py`）

将当前仅存在于内存闭包中的三个训练函数改造为「**返回纯 JSON `artifact` + 独立推理器 `predict_from_artifact` + 单生归因器 `explain_prediction`**」：

1. **Softmax 逻辑回归 (`softmax_logistic`)**：
   - `artifact`: `{"type": "softmax_logistic", "mean": [5 floats], "std": [5 floats], "W": [[3 floats] x 5], "b": [3 floats]}`
   - `training_summary`: `{"epochs": 400, "learning_rate": 0.15, "l2_reg": 0.01, "loss_history": [{"epoch": 1, "loss": ...}, ... (采样 20 个点)], "weights_matrix": [{"feature": ..., "label": ..., "预警学生": w0, "一般学生": w1, "拔尖学生": w2}]}`
   - **单生特征归因**：对预测类别 $c = \arg\max p$，特征 $j$ 的线性 logit 贡献为 $\Delta z_j = \frac{x_j - \mu_j}{\sigma_j} \cdot W_{j,c}$，展示方向（正向推高 / 负向拉低）与占比。
2. **三分类浅层决策树 (`decision_tree`)**：
   - `artifact`: `{"type": "decision_tree", "max_depth": 2, "tree": { "leaf": bool, "f": int, "t": float, "probs": [3 floats], "samples": int, "left": ..., "right": ... }}`
   - `training_summary`: `{"max_depth": 2, "rules": ["若 科研成果分 < 76.5 且 培养进展分 < 68.0 → 预警学生 (p=0.88)", ...]}`
   - **单生特征归因**：返回该生从根节点到叶节点的精确分裂路径 `decision_path: [{feature, label, value, threshold, op, text}]` + 全局特征重要性。
3. **三分类小型神经网络 (`mlp`)**：
   - `artifact`: `{"type": "mlp", "mean": [5], "std": [5], "W1": [[10] x 5], "b1": [10], "W2": [[3] x 10], "b2": [3]}`
   - `training_summary`: `{"architecture": "5 → 10 (tanh) → 3 (softmax)", "epochs": 450, "loss_history": [...20 点...]}`
   - **单生特征归因**：采用单特征均值置换敏感度（Occlusion / Perturbation Attribution）：将第 $j$ 维特征替换为训练集均值 $\mu_j$，计算预测类别概率变化 $\Delta p_j = p(c \mid x) - p(c \mid x_{-j \leftarrow \mu_j})$，精确量化每个特征对该生预测概率的实际拉高/拖累！

### 3.3 作用域与权限治理（`scope_key` 规则）

- **如何确定 `scope_key`**：
  - 若当前账号具有全校分析/管理权限（`school_operation_allowed(db, actor_id, "analyze")` 且非纯受限导师）：`scope_key = "school"`；
  - 否则（学院分析员 / 导师等受限范围账号）：`scope_key = f"user:{actor_id}"`；
- **读取生效模型顺序（`load_active_model(db, actor_id)`）**：
  - 优先读取该用户自身 `scope_key` 下 `is_active = 1` 的最新记录；
  - 若受限账号自己尚未单独训练模型，但存在 `scope_key = 'school'` 的已保存激活模型，则**允许只读复用全校模型的权重 `artifact` 对其自身授权学生做推理**（仅暴露模型元数据与对本账号授权学生的推理结果，**绝不暴露全校测试集混淆矩阵以外的任何未授权学生名单或导师组明细**！）。
- **参数过期检测（`params_stale`）**：
  - 比较模型记录的 `params_version` 与当前 `evaluation_param_versions` 最大版本号；若不一致则标注 `params_stale: true`，提示管理员在「阶段 1 · 模型训练」重新训练以同步新权重/阈值。

### 3.4 后端分阶段 API 契约

| 接口 | 方法 | 所属阶段 | 请求/查询参数 | 响应要点与兼容保障 |
| :--- | :--- | :--- | :--- | :--- |
| `POST /api/triclass/train` | POST | 阶段 1 · 训练 | `algorithm`、`train_ratio` (0.5–0.85)、`seed` (1–9999)、可选 `persist: bool = True`（`extra="forbid"` 保持 422 校验！） | 100% 保留原有全部返回字段（`algorithm`, `sample_size`, `train_size`, `test_size`, `metrics`, `calibration`, `temporal_validation`, `group_validation`, `governance_notice`, `feature_importance`, `predictions`, `notice`）；**新增** `model_id`, `version`, `persisted`, `trained_at`, `params_version`, `training_summary`, `class_distribution`。当 `persist=True` 时在事务内将同 `scope_key` 旧记录置 `is_active=0`、写入新记录并写审计 `triclass.train`。 |
| `GET /api/triclass/models` | GET | 阶段 1 · 训练 | 无 | 返回当前作用域已持久化模型版本列表 `items`（按 `id DESC`）及 `active_model_id`。 |
| `GET /api/triclass/models/latest` | GET | 阶段 1/2/3 共用 | 可选 `model_id: int` | 返回当前激活（或指定）持久化模型的完整训练与验证报告（不含学生个人名单）；若尚未保存任何模型，返回 `{"model": null}`。 |
| `POST /api/triclass/models/{model_id}/activate` | POST | 阶段 1 · 训练 | 无（需 CSRF） | 将同 `scope_key` 下的历史版本切换为 `is_active = 1`，写审计 `triclass.activate`。 |
| `GET /api/triclass/predict` | GET | 阶段 3 · 使用分析 | 可选 `model_id`、`major`、`group_id`、`student_id`、`only_disagreement: bool = False` | 读取持久化模型权重对当前用户授权学生执行推理，并关联 `triclass_llm_results` 返回：`model_meta`、`summary`（预测三类计数、三方一致率、分歧数、按专业分布、按课题组分布）、`predictions`（每生含 `student_id`, `student_number`, `name`, `major`, `group_id`, `group_name`, `stage`, `total`, `rule_label`, `model_label`, `probs`, `llm_result`, `three_way_status`, `disagreement`, `feature_attributions`, `decision_path`）。 |
| `POST /api/triclass/llm-classify/{student_id}` | POST | 阶段 3 · 使用分析 | `custom_prompt` (≤ 1200) | 保持 100% 原契约（脱敏返回 `research_id`、交付前复核权限、写入 `triclass_llm_results`）。 |
| `GET /api/triclass/llm-results` | GET | 阶段 3 · 使用分析 | 无 | 保持 100% 原契约。 |
| `GET /api/triclass/export.xlsx` | GET | 阶段 3 · 使用分析 | 保留 `algorithm`, `train_ratio`, `seed`（422 校验不变），新增可选 `model_id: int` | 传 `model_id` 时使用已持久化模型预测结果导出；不传 `model_id` 时沿用确定性参数推理，确保 `test_triclass_export_labels_match_training_params` 100% 通过！ |

### 3.5 前端三阶段工作台设计（`TriclassModelPanel.tsx` + 3 个阶段子页面）

#### 3.5.1 容器与三阶段切换（`TriclassModelPanel.tsx`）

- 新增 props：`onOpenPortrait?: (studentId: number) => void`（由 `main.tsx` 注入，复用 `setPortraitTarget(studentId); navigate("evaluation", HOME_LABEL)`）；支持可选初始 tab / URL hash（`#/triclass`、`#/triclass/train`、`#/triclass/validate`、`#/triclass/analyze`）。
- 顶部固定呈现：
  1. **三阶段工作流步骤导航（`role="tablist"`, `aria-label="三分类模型三阶段"`）**：
     - Tab 1：**`① 模型训练`**（参数配置 · 权重学习 · 模型持久化）
     - Tab 2：**`② 验证测试`**（测试集评估 · 混淆矩阵 · TRIPOD+AI 校准 · 跨届与分组检验）
     - Tab 3：**`③ 使用分析`**（模型推理预测 · 单生特征归因 · 三方比对与分歧聚焦）
  2. **当前生效模型状态条**：显示版本号（如 `v2`）、算法、训练/测试样本数、训练时间、是否已持久化及 `params_stale` 警告。
- **初始化加载逻辑（同时完美满足「跨重启持久化」与 `test_stage_scoring.py#L188-L192` 零改动契约！）**：
  1. 挂载时先请求 `GET /api/triclass/models/latest`（与 `GET /api/triclass/llm-results` 并行）；
  2. **若已存在持久化模型**（`data.model !== null`）：直接加载该持久化模型的训练/验证数据并触发 `GET /api/triclass/predict`，重启后零重训立即可用！
  3. **若尚未保存任何模型**（如新库首次进入或 `test_stage_scoring.py` 隔离库）：自动执行一次 `POST /api/triclass/train`（传 `{ algorithm, train_ratio, seed, persist: false }` 作为默认首屏试算预览，并校验 `calibration`、`temporal_validation.available`、`group_validation`、`governance_notice` 字段完整性，缺失时展示 `"训练接口缺少验证字段，无法展示或导出完整报告。"`）；同时顶部横幅提示「当前为默认预览试算，点击「训练并保存模型」即可固化入库供全系统复用」；
  4. 用户点击 **「开始训练并保存模型」** 时发送 `POST /api/triclass/train`（`persist: true`），持久化写入 SQLite 并刷新版本历史、验证测试与使用分析数据！

#### 3.5.2 阶段 1 · 模型训练页面（`TriclassTrainView.tsx`）

- **左侧配置卡**：
  - 算法选择（3 张可点击单选卡片：Softmax 逻辑回归 / 三分类浅层决策树 / 小型神经网络 5→10→3）
  - 训练集比例滑块（50%–85%，实时展示预计训练/测试人数）+ 随机种子输入（默认 42）
  - 主操作按钮：**「训练并保存模型版本」**（执行 `persist: true`）
- **右侧特征口径透明卡**：
  - 明确列出 5 维输入特征（导师组实力、课程均分、培养进展分、科研成果分、学位论文分）的来源模块与缺失回退口径 + 三类目标标签定义（来自当前 `eval_params` 拔尖线/预警线）。
- **训练过程与模型参数透视区**：
  - 若为 `softmax_logistic` / `mlp`：纯 SVG **训练损失下降曲线（Loss Curve）** + `softmax` 特征权重系数矩阵表（各特征对预警/一般/拔尖的正负权重热力底色）；
  - 若为 `decision_tree`：可读的 **2 层决策树分裂规则清单**；
  - 全局 **特征重要性排序条形图**；
  - **训练后校准速览卡**：简洁展示测试集准确率、Brier/ECE、紧凑版 `ReliabilityDiagram`（保留 `aria-label="概率校准可靠性曲线图（Reliability Diagram）"` 确保首屏可见！）及「进入阶段 2 · 验证测试查看完整混淆矩阵与分组检验 →」主按钮。
- **已保存模型版本历史表**：列出历史版本（版本号、算法、比例、样本数、准确率、Brier、参数版本、训练时间、状态），支持一键「切换为生效模型」。

#### 3.5.3 阶段 2 · 验证测试页面（`TriclassValidateView.tsx`）

- 顶部操作栏：当前评估模型徽章 + **「导出科研验证报告（Markdown）」** 按钮（增强报告头，写入 `模型版本 vX`、`训练时间`、`评价参数版本`）。
- **核心验证 KPI 条**：总样本 / 训练 / 测试、测试集三分类准确率、预警学生 F1（含 P/R）、一般学生 F1、拔尖学生 F1、多分类 Brier Score、期望校准误差 ECE。
- **3×3 混淆矩阵 + 各类 Precision / Recall / F1 / Support 明细表**（对角线绿底、错分格暖红提示，鼠标悬停显示具体错分流向说明）。
- **TRIPOD+AI 概率校准专区**：
  - 完整尺寸 `ReliabilityDiagram` SVG 图 + 5 分箱校准明细表（区间、样本数、平均置信度、实测准确率、偏差 `|acc - conf|`）。
- **跨届时间外泛化验证卡（Out-of-Time Validation）**：
  - 明确展示「早期年级训练（如 2022/2023 级）→ 最新年级验证（2024 级）」样本数、准确率、Brier、ECE，用于验证跨年级泛化能力而非过拟合。
- **按导师课题组分组验证表（Subgroup Validation）**：
  - 完整展示全部课题组（不再只截断前 6 条，全部显示），含样本数、准确率、Brier、ECE 及群体偏差提示，底部附「进入阶段 3 · 使用分析 →」主按钮。

#### 3.5.4 阶段 3 · 模型使用分析页面（`TriclassUseAnalysisView.tsx`）

- **推理范围与筛选工具栏**：
  - 范围筛选：按专业下拉、按课题组下拉、按姓名/学号检索、`仅看分歧样本` 勾选框；
  - 右侧操作：**「导出三方比对表（Excel）」**（指向 `/api/triclass/export.xlsx?model_id=...` 或当前参数）。
- **群体预测分布摘要区**：
  - 4 个概览 KPI（推理覆盖人数、模型预测拔尖人数与占比、模型预测预警人数与占比、三方一致率 / 分歧样本数）；
  - **按课题组 / 按专业预测分布切换条形图**（一眼看出哪个课题组/专业拔尖密集、哪个预警集中）。
- **单生深度预测与特征归因抽屉（点击任意行「查看归因」展开）**：
  - 三类预测概率水平条（预警% / 一般% / 拔尖%）；
  - **5 维特征贡献正负条形图**（Softmax logit 贡献 / MLP 置换概率增量 / 决策树命中路径）；
  - 大模型 RAG 识别结果 + 可点击核验的 `K1/K2` 知识库片段；
  - 主操作按钮：**「打开该生「学生画像评价页面」→」**（调用 `onOpenPortrait(student_id)`）。
- **自定义大模型 + RAG 附加提示语区**（可折叠/保留默认文案）+ **规则 / 自训练小模型 / 大模型 RAG 三方并排比对主表**：
  - 学生姓名设为可点击链接按钮（点击直达「学生画像评价页面」）；
  - 清晰标注课题组 / 专业 / 阶段、规则分档与总分、小模型类别与三类概率、大模型 RAG 类别/置信度/可点击 `K` 芯片，操作列提供「特征归因」+「大模型 RAG 识别 / 重新识别」。

---

## 四、Agent 全模块工具打通方案（「Agent 通过对话使用软件里各个模块的功能结果」）

### 4.1 现状缺口盘点（`backend/aqp/agent.py`）

当前 `agent.py` 虽已注册 27 个只读工具，但它们大部分对接早期模块（旧 `evaluation_snapshots`、旧论文语义特征、基础统计），与平台最新核心业务模块存在 **8 大断点**：

| 软件核心模块 | 当前 Agent 是否打通 | 缺口说明 |
| :--- | :---: | :--- |
| 拔尖人才评价 · 学生多源画像评价（7 模块汇总） | ❌ 缺失 | `evaluation_snapshot` 仅查已下线旧快照表，无法读取四维百分制评分、分档、7 大模块汇总与 AI 评审上下文 |
| 拔尖人才评价 · 研究院总体画像 | ❌ 缺失 | 无法查询当前周期全院/授权范围拔尖率、预警数、分阶段统计与重合名单 |
| 拔尖人才评价 · 课题组画像评价 & 盲审反推能力 | ❌ 缺失 | `mentor_group_facts` 仅查人数与成果件数，查不到课题组拔尖率、均分、盲审反推能力指数与排名 |
| 三分类模型与三方比对（训练/验证/使用分析） | ❌ 缺失 | 无法查询最新持久化模型准确率、混淆矩阵、Brier/ECE、跨届验证、单生预测概率与三方分歧样本 |
| 评价知识库（RAG） | ❌ 缺失 | 无法检索评价政策文档并给出版本/生效期出处 |
| 期刊重要性知识库与论文引用量 | ❌ 缺失 | 无法查 26 本权威期刊分区/CCF/IF/重要度分值及论文引用量统计 |
| 单生培养过程监测与同届归因 | ⚠️ 部分缺失 | `student_alerts` 走旧 `cultivation_models`，未接入 `student_process_insights` 风险等级、拔尖信号与同届均值拉高/拖累归因 |
| 学位论文五维盲审质量 | ⚠️ 部分缺失 | `paper_features` 仅查旧语义提取，未接入正式匿名盲审与千问五维核验盲审得分/分项 |
| 评价参数设置 & 多表导入完整性总检 | ❌ 缺失 | 无法查询当前生效阶段权重/拔尖线/预警线版本及数据导入完整性诊断评分 |

### 4.2 新增 9 个受控只读工具规格（严格遵守 ADR-0003）

在 `Tool` Literal 中新增以下 9 个工具（全部纯只读，无任何写操作），并在 `AgentPlan`（保持 `extra="forbid"`）中新增 5 个强校验可选字段：
- `query_text: str = Field(default="", max_length=200)`
- `journal_query: str = Field(default="", max_length=120)`
- `only_disagreement: bool = False`
- `scope: Literal["evaluated", "due"] = "evaluated"`
- `section: Literal["all", "params", "completeness"] = "all"`

| 工具名 | 参数规则 (`complete_tool` 校验) | 调用的底层权威函数 | 权限边界与脱敏策略 | `evidence_links` & `ui_actions` |
| :--- | :--- | :--- | :--- | :--- |
| **`student_portrait_evaluation`** | 须提供 `student_id`、`research_id` 或 `student_lookup` 其一 | `portrait_aggregator.aggregate_student_multi_source(db, actor, sid)` | `student_lookup` 须 `basic.view` + `basic.identity` + `student_allowed`（重名触发 `needs_student_number`）；结果按 7 模块各自权限降级脱敏 | `evidence_links`: `/api/evaluation/students/{id}/multi-source`, `/api/students/{id}/stage-evaluation`；`ui_actions`: `open_portrait(student_id)` |
| **`institute_evaluation_overview`** | 可选 `scope` (`"evaluated" \| "due"`) | `institute_profile.institute_portrait(db, actor, plan.scope)` | `basic` + `mentor_groups` + `talent_evaluation` 的 `view/identity/analyze`；导师端仅统计本人学生，不返回无权学生姓名 | `evidence_links`: `/api/evaluation/institute-profile?scope=...`；`ui_actions`: `open_page("evaluation")` |
| **`group_profile_evaluation`** | 可选 `group_id` / `group_name`（为空时返回全部可见课题组排行对比） | `portrait_aggregator.aggregate_group_profiles(db, actor, group_id=..., scope=plan.scope)` | 同上 + `relation_allowed`；导师端强制过滤至本人指导课题组及授权学生；无 `blind_reviews.view` 时屏蔽盲审分 | `evidence_links`: `/api/evaluation/group-profile`；`ui_actions`: `open_group_profile(group_id?)` |
| **`triclass_model_summary`** | 全部可选：`student_id`/`research_id`/`student_lookup`、`group_name`、`major`、`only_disagreement` | `triclass_model.load_active_model` + `triclass_model.predict_cohort` | 验证指标仅对具备 `talent_evaluation.analyze` 开放；预测列表按 `stage_read_allowed` 过滤；无 `basic.identity` 时仅输出 `research_id`；带 TRIPOD+AI 治理声明 | `evidence_links`: `/api/triclass/models/latest`, `/api/triclass/predict`；`ui_actions`: `open_page("triclass")` |
| **`student_process_attribution`** | 须提供 `student_id`、`research_id` 或 `student_lookup` 其一 | `student_process_insights.build_student_process_insight(db, actor, sid, include_attribution=True)` | `stage_read_allowed` + 内部课程/节点分项授权；同届均值仅聚合当前账号授权可见同阶段学生 | `evidence_links`: `/api/process-insights/students/{id}`；`ui_actions`: `open_portrait(student_id)` |
| **`thesis_blind_review_summary`** | 须提供学生定位参数或 `paper_version_id` / `paper_title` | `thesis_review.thesis_portrait` + `stage_scoring` | `papers` (`view`,`identity`,`analyze`) + `covered_student_ids` + `blind_reviews` (`view`,`analyze`)；严格区分正式匿名盲审与大模型模拟预审 | `evidence_links`: `/api/students/{id}/stage-evaluation`；`ui_actions`: `open_page("thesis_quality")` |
| **`knowledge_base_search`** | 须提供非空 `query_text` | `knowledge_base.retrieve_rag_context(db, plan.query_text, top_k=4)` | 禁止 `student` 角色越权调用内部评价策略（或仅限具备员工角色的登录账号）；返回文档标题、分类、版本、生效期与正文片段 | `evidence_links`: `/api/knowledge/search?q=...`；`ui_actions`: `open_page("knowledge_base")` |
| **`journal_citation_lookup`** | 可选 `journal_query`、学生定位参数（均为空时返回重要度分值 Top 10 期刊与高引论文 Top 10） | 查询 `journal_knowledge` 表 + `research_outputs` / `research_citations` | 查论文引用量必须校验 `research_papers` (`view`,`analyze`) 与 `current_participant`（非管理员仅见授权论文）；期刊目录对员工只读开放 | `evidence_links`: `/api/journal-knowledge`, `/api/journal-knowledge/citations/papers`；`ui_actions`: `open_page("journal_knowledge")` |
| **`platform_params_and_quality`** | 可选 `section` (`"params" \| "completeness" \| "all"`) | `eval_params.params_snapshot(db)` + `import_wizard.completeness_report(db)` | **`completeness` 严格限 `platform_admin`（非管理员请求 `completeness` 返回 403，请求 `all` 时仅返回授权部分的 `params` 并注明完整性总检需管理员权限）**；`params` 允许管理员及具 `talent_evaluation.view` 的分析员/导师只读查看当前权重与阈值 | `evidence_links`: `/api/evaluation/params`, `/api/import-wizard/completeness`（仅管理员）；`ui_actions`: `open_page("eval_params")` / `open_page("import_wizard")` |

### 4.3 `PLANNER_PROMPT` 更新与摘要治理约束

1. **工具路由优先级引导（写入 `PLANNER_PROMPT`）**：
   - 将工具清单更新为全量 36 个工具，并明确模块归属：
     - 问学生综合拔尖程度/多源画像/四维总分/分档 → 优先选 `student_portrait_evaluation`（不再误选旧 `evaluation_snapshot`！仅在明确问“历史模拟快照/规则草稿”时才选 `evaluation_snapshot`）；
     - 问研究院总体拔尖率/预警人数/分阶段统计 → 选 `institute_evaluation_overview`；
     - 问课题组画像/课题组拔尖率/盲审反推导师组学术能力 → 选 `group_profile_evaluation`；
     - 问三分类模型准确率/混淆矩阵/校准 Brier/ECE/跨届验证/某生模型预测概率/三方分歧 → 选 `triclass_model_summary`；
     - 问单生培养轨迹/异常预警与拔尖信号/同届拉高拖累归因 → 选 `student_process_attribution`；
     - 问学位论文五维盲审得分/正式盲审均分/评阅结论 → 选 `thesis_blind_review_summary`；
     - 问评价标准/政策文件/拔尖与预警判定依据 → 选 `knowledge_base_search`；
     - 问某期刊中科院分区/CCF/IF/重要度分值，或论文引用量 → 选 `journal_citation_lookup`；
     - 问当前生效阶段权重/拔尖预警阈值/数据导入完整性 → 选 `platform_params_and_quality`；
   - 继续保留 `1–3 步 JSON 数组` 多步组合规划能力（如同时查课题组画像 + 三分类分歧）。
2. **二阶段摘要指令增强**：
   - 凡包含 `triclass_model_summary` / `student_portrait_evaluation` / `group_profile_evaluation` / `institute_evaluation_overview` 时，强制摘要模型：① 所有数值严格取自 `tool_result`；② 声明「模拟口径，不构成正式评审或学位决定」；③ 明确导师组实力为培养平台条件；④ 若引用知识库须带出文档标题与版本。
3. **抽取统一 Fast-Path 分发器 `try_fast_path(...)`（消除 `/api/agent/query` 与 `/api/agent/query/stream` 重复代码）**：
   - 保留现有 4 条正则 100% 不变（系统学生总数、导师/课题组截至某日效能、学号预警、姓名培养进度跟进），新增 6 条高精度高频演示快捷正则：
     1. **研究院总体画像**：匹配 `研究院(当前|目前)?.*(总体画像|拔尖.*分布|分档分布|拔尖占比)` → 直接调用 `institute_evaluation_overview` 生成清晰结构化中文回答；
     2. **课题组画像排行/单组画像**：匹配 `(对比|查看)?.*课题组.*(画像|拔尖|盲审.*能力|排行)` 或 `查看([\u4e00-\u9fff\w]+组)的?(?:课题组)?画像` → 调用 `group_profile_evaluation`；
     3. **单生多源画像评价**：匹配 `(?:查看|查询)?\s*学号\s*([0-9A-Za-z\-]{3,20})\s*的?(?:学生)?(?:多源|综合|拔尖)?(?:画像|评价)` → 调用 `student_portrait_evaluation`；
     4. **三分类模型验证与分歧**：匹配 `(?:查看|查询)?.*三分类模型.*(?:准确率|校准|验证|分歧|三方比对)` → 调用 `triclass_model_summary`；
     5. **评价知识库检索**：匹配 `(?:检索|查询)评价知识库(?:中|里)?的?(.+)` → 调用 `knowledge_base_search`；
     6. **当前权重阈值 / 导入完整性**：匹配 `(?:当前|目前)(?:生效的?)?(?:阶段)?评价权重.*阈值` 或 `检查(?:当前)?数据导入完整性` → 调用 `platform_params_and_quality`。
   - **安全铁律**：所有新增 Fast-Path 在执行前必须先调用 `deny_unauthorized_question(db, actor["id"], body.question)`，且执行结果与 `/api/agent/query/stream` SSE 流式通道完全复用同一函数，写入相同审计日志 `agent.answer`！

### 4.4 前端 `AgentPanel.tsx` 与 `AgentEvidence.tsx` 联动升级

1. **回答卡片交互升级（`AgentPanel.tsx`）**：
   - 接收 `onOpenPortrait?: (studentId: number) => void`、`onOpenGroupProfile?: (groupId?: number) => void`、`onNavigatePage?: (page: string) => void`；
   - 解析返回体新增可选字段 `ui_actions?: { kind: "open_portrait" | "open_group_profile" | "open_page"; label: string; student_id?: number; group_id?: number; page?: string }[]`，在 `.agent-evidence` 区域渲染为高辨识度按钮，点击直接跳转到对应业务页面并定位到具体学生或课题组！
   - **示例提问芯片更新（必须保留 `"目前系统多少学生？"` 原文以兼容 `agent.spec.ts:32`！）**：
     - `"目前系统多少学生？"`（保留！）
     - `"研究院当前拔尖、普通和预警学生总体分布如何？"`
     - `"对比 6 个课题组的画像评价与盲审反推能力排行"`
     - `"查看最新三分类模型的验证准确率、校准指标与三方分歧样本"`
     - `"检索评价知识库中的拔尖学生识别与预警触发标准"`
     - `"查询当前生效的阶段评价权重与分档阈值"`
2. **结构化依据卡片增强（`AgentEvidence.tsx` & `EvidenceDetails.tsx`）**：
   - 在 `EvidenceDetails.tsx` 的 `labels` 字典中补齐新工具中文字段映射（`overall_verdict`, `three_way_consistency`, `blind_ability`, `top_rate`, `ability_index`, `brier_score`, `ece`, `completeness_score` 等）；
   - 在 `AgentEvidence.tsx` 中针对 `overall_verdict`（7 模块徽章速览）、`items` 含 `group_id`（课题组排行简表）、`calibration`（三分类准确率/Brier/ECE 摘要）增加友好视图渲染，其余回退 `<EvidenceDetails />`。

---

## 五、精确的文件变更清单与数据库迁移设计

### 5.1 数据库迁移清单

| 文件路径 | 操作 | 变更内容 |
| :--- | :--- | :--- |
| `backend/aqp/migrations/288_triclass_model_runs.sql` | **新增** | 创建 `triclass_model_runs` 表及 `idx_triclass_runs_scope_active` 索引，用于持久化三分类模型权重 `model_artifact_json`、训练过程、验证测试指标与版本激活状态（重启不丢）。 |

> 注：经核查 `store.py:migrate()` 按文件名顺序幂等执行 `migrations/*.sql`，当前最大编号为 `287_kb_and_journal_versioning.sql`，因此 `288_triclass_model_runs.sql` 会自动在所有现有数据库及测试临时库中平滑执行，无需手工脚本。

### 5.2 后端文件变更清单

| 文件路径 | 操作 | 精确职责与核心函数变更 |
| :--- | :--- | :--- |
| `backend/aqp/portrait_aggregator.py` | **新增** | **全局多源结论聚合引擎（核心真源）**：`load_effective_stage_portrait`、`build_journal_citation_enrichment`、`aggregate_student_multi_source`、`aggregate_group_profiles`、`group_profiles_excel_rows`。 |
| `backend/aqp/triclass_model.py` | **修改** | 1) 将 `_train_softmax`/`_train_mlp3`/`_train_tree3` 改造为返回可 JSON 序列化 `artifact` + `training_summary`；<br>2) 新增 `predict_from_artifact`、`explain_prediction`、`save_model_run`、`load_active_model`、`list_model_runs`、`predict_cohort`、`infer_student_from_latest`；<br>3) `TrainRequest` 新增可选 `persist: bool = True`（保持 `extra="forbid"`）；<br>4) 新增路由 `GET /api/triclass/models`、`GET /api/triclass/models/latest`、`POST /api/triclass/models/{model_id}/activate`、`GET /api/triclass/predict`；<br>5) 增强 `GET /api/triclass/export.xlsx` 支持可选 `model_id`（缺省时 100% 兼容原有参数行为）。 |
| `backend/aqp/student_process_insights.py` | **修改** | 抽离纯函数 `build_student_process_insight(db, actor_id, student_id, *, include_attribution=True)`，路由 `GET /api/process-insights/students/{student_id}` 改为薄封装调用，供 `portrait_aggregator` 与 `agent` 复用。 |
| `backend/aqp/thesis_insights.py` | **修改** | 抽离纯函数 `compute_mentor_group_blind_ability(db, actor_id)`，供 `/api/thesis-insights/mentor-groups` 与 `portrait_aggregator.aggregate_group_profiles` 共享同一套盲审反推算法（杜绝口径分叉）。 |
| `backend/aqp/evaluation.py` | **修改** | 1) 复用到 `portrait_aggregator.load_effective_stage_portrait`；<br>2) 新增 `GET /api/evaluation/students/{student_id}/multi-source`；<br>3) 新增 `GET /api/evaluation/group-profile`、`GET /api/evaluation/group-profile/{group_id}`、`GET /api/evaluation/group-profile/export.xlsx`；<br>4) 增强 `export_stage_dossier`（Word 意见书增补 7 大模块结论摘要表与最新三分类/RAG 结论）。 |
| `backend/aqp/institute_profile.py` | **修改** | 复用 `portrait_aggregator.load_effective_stage_portrait`，确保研究院总体画像与学生/课题组画像得分 100% 一致；不改变任何返回字段结构。 |
| `backend/aqp/agent.py` | **修改** | 1) `Tool` 新增 9 个只读受控工具，`AgentPlan` 新增 5 个受控可选字段；<br>2) 新增对应 9 个工具执行函数与 `ui_actions` 组装；<br>3) 抽离统一的 `try_fast_path(...)` 供 `/api/agent/query` 与 `/api/agent/query/stream` 共用，保留原有 4 条并新增 6 条高频演示快捷路由；<br>4) 更新 `PLANNER_PROMPT` 与摘要安全指令；<br>5) 全部新工具纳入双次 `recheck_result` 权限与一致性复核及审计日志。 |
| `backend/aqp/app.py` | **核对** | 路由均已在 `register_evaluation`、`register_triclass_model`、`register_agent` 中注册；若需注入新增 loader 至 `AgentLoaders`，同步补齐（多数新工具直接调用纯服务模块函数，可保持 `AgentLoaders` 签名向后兼容！）。 |

### 5.3 前端文件变更清单

| 文件路径 | 操作 | 精确职责与组件变更 |
| :--- | :--- | :--- |
| `frontend/src/MultiSourceSummaryMatrix.tsx` | **新增** | 「学生画像评价页面」核心多源汇总区：展示总评三方一致度横幅 + 7 大重点模块结论卡片矩阵（含迷你概率条、期刊/引用徽章、过程预警/拔尖亮点、课题组画像与三分类使用分析直达按钮）。 |
| `frontend/src/GroupProfilePanel.tsx` | **新增** | 「课题组画像评价页面」：KPI 汇总、排序与 Excel 导出、6 课题组对比总表、选中课题组深度画像（SVG 五维雷达对比研究院均值 + 分档堆叠条 + 盲审反推能力 + 科研顶刊/引用 + 过程风险与三分类分布 + 组内学生直达表 + 导师端范围提示）。 |
| `frontend/src/EvaluationPanel.tsx` | **修改** | 1) 增加顶层双视图切换 Tab（`学生画像评价与总体概览` / `课题组画像评价`）并支持 `focusGroupId` / `initialTab`；<br>2) **调整布局顺序**：将 `#student-portrait-card` 严格置顶于 `<InstituteProfile />` 之上；<br>3) 未选人时在 `#student-portrait-card` 展示 7 模块汇聚导览 + 代表学生一键直达条；新增按课题组筛选与姓名/学号搜索；<br>4) 点击 `InstituteProfile` 或 `GroupProfilePanel` 任意学生平滑置顶聚焦 `#student-portrait-card`。 |
| `frontend/src/StagePortrait.tsx` | **修改** | 1) 并行加载 `/api/evaluation/students/{id}/multi-source` 并在 Hero Banner 下方嵌入 `<MultiSourceSummaryMatrix />`；<br>2) 科研成果明细表补充「期刊知识库级别 / IF」与「引用量」列；<br>3) 导师组卡片新增「查看课题组画像 →」按钮；<br>4) 完整保留 `<LongitudinalTimeline />` 请求 `/api/process-insights/students/{id}?include_attribution=false` 与 `StageExpertReview` / `ThesisReviewPortrait` / `CandidateWarningPortrait`。 |
| `frontend/src/InstituteProfile.tsx` | **修改** | 新增可选回调 `onStudentsLoaded?: (students: TierStudent[]) => void`，把当前周期已加载的拔尖/预警/普通学生透传给 `EvaluationPanel` 的顶部快捷选人栏；原有 DOM、aria-label 与功能 100% 保持不变。 |
| `frontend/src/TriclassTrainView.tsx` | **新增** | 三分类模型 **阶段 1 · 模型训练页面**：算法卡片、训练集比例与种子、特征口径说明、训练并保存按钮、SVG Loss 曲线 / 权重系数矩阵 / 决策树规则、版本历史与切换、训练后校准速览卡（含紧凑版 `ReliabilityDiagram`）。 |
| `frontend/src/TriclassValidateView.tsx` | **新增** | 三分类模型 **阶段 2 · 验证测试页面**：测试集准确率与各类 P/R/F1、3×3 混淆矩阵、完整版 TRIPOD+AI `ReliabilityDiagram` 与分箱校准表、2024 级跨届时间外验证、按课题组分组验证、导出 Markdown 科研验证报告。 |
| `frontend/src/TriclassUseAnalysisView.tsx` | **新增** | 三分类模型 **阶段 3 · 使用分析页面**：按全库/专业/课题组/分歧筛选、预测分布统计、单生预测概率与 5 维特征归因抽屉、自定义大模型 RAG 提示语、三方并排比对表、导出 Excel、点击学生直达「学生画像评价页面」。 |
| `frontend/src/TriclassModelPanel.tsx` | **修改** | 重构为三阶段工作台容器（管理模型版本加载/持久化状态/3 阶段 Tab 切换/共享 `ReliabilityDiagram` 工具组件/向子页传递 `onOpenPortrait`）。 |
| `frontend/src/AgentPanel.tsx` | **修改** | 1) 接收 `onOpenPortrait` / `onOpenGroupProfile` / `onNavigatePage`，支持渲染回答中的 `ui_actions` 一键跳转按钮；<br>2) 更新示例提问芯片至 6 枚全模块高频问题（**保留 `"目前系统多少学生？"` 原文**）。 |
| `frontend/src/AgentEvidence.tsx` & `EvidenceDetails.tsx` | **修改** | 补充新工具返回字段的中文标签映射与结构化卡片渲染（7 模块多源摘要、课题组排行简表、三分类指标摘要）。 |
| `frontend/src/main.tsx` | **修改** | 1) 新增 `groupTarget` 与 `evaluationTab` 状态，打通 `EvaluationPanel`、`TriclassModelPanel`、`AgentPanel` 与 `ThesisQuality` 之间的跨页直达（直达指定学生画像或指定课题组画像）；<br>2) 支持 hash 子路径兼容（如 `#triclass/validate`、`#evaluation/group` 均正确解析主页面，不破坏 `initialRouteFor`）。 |
| `frontend/src/style.css` | **修改** | 新增多源 7 卡片矩阵（`.ms-matrix-grid`）、三阶段步骤导航（`.stage-stepper`）、课题组画像雷达与分档条（`.gp-*`）、单生特征归因正负条（`.attr-bar-*`）样式，严格复用现有暖米色/同济深绿/琥珀/砖红变量，并确保 **375px 移动端无横向滚动条**（`scrollWidth === 375`）。 |

### 5.4 现有 298 pytest + 45 Playwright 零破坏核对清单

| 测试文件与位置 | 断言契约 | 本方案的精确保护措施 |
| :--- | :--- | :--- |
| `frontend/tests/evaluation.spec.ts#L240-L336` | `学生研究编号` `<select>`、`按专业缩小学生列表`、`学生列表专业筛选`、`#student-portrait-card`、`heading "阶段评分与个人画像"`、375px `scrollWidth === 375` | 全部标签文本、ID 与响应式无溢出严格保留；置顶 `#student-portrait-card` 更利于首屏可见性 |
| `frontend/tests/thesis-quality.spec.ts#L131-L146` | `#student-portrait-card h3:first` 精确为 `"学生个人画像"`，且 `box.y >= 0 && box.y < viewport.height / 2` | 首个 `<h3>` 严格保持 `"学生个人画像"`；置顶后首屏即满足 `box.y < viewport.height / 2` |
| `frontend/tests/basic-only.spec.ts#L69-L73` | `学生研究编号` `selectOption({ index: 1 })` 选中首位学生并显示 `"阶段评分与个人画像"` | index 0 保留空选项 `"请选择已读取的授权学生"`，不自动预选改变选项索引 |
| `backend/tests/test_stage_scoring.py#L150-L193` | ① 首屏可见 `region "研究院总体画像"`；② 选学生 1 发出 `?include_attribution=false` 请求；③ 导出 `专家评审意见书_*.docx`；④ `#/triclass` 可见 `img "概率校准可靠性曲线图（Reliability Diagram）"`；⑤ mock `/api/triclass/train` 返回 `{"metrics": {}}` 后重载显示 `"训练接口缺少验证字段，无法展示或导出完整报告。"` | ① 默认视图 A 同时呈现 `#student-portrait-card`（上）与 `InstituteProfile`（下）；② `<LongitudinalTimeline />` 保持原请求；③ 意见书文件名与主标题不变；④ 阶段 1 训练完成后在「校准速览卡」展示紧凑版 `ReliabilityDiagram`；⑤ 新库无持久化模型时首屏自动预览发 `persist: false` 请求 `/api/triclass/train`，reload 仍触发并命中校验提示 |
| `backend/tests/test_boundary_conditions.py#L147-L248` | `/api/triclass/train` 422 参数与 `extra="forbid"` 校验；`/api/triclass/export.xlsx` 标签与同参数训练一致 | `TrainRequest` 保持 `extra="forbid"`（仅增加合法可选字段 `persist: bool = True`）；`export.xlsx` 无 `model_id` 时严格按请求参数推理 |
| `backend/tests/test_security_hardening.py#L111-L158` | `/api/triclass/llm-classify/{sid}` 交付前权限复核与返回 `name == research_id` 脱敏 | 该接口逻辑 100% 保持不动 |
| `frontend/tests/agent.spec.ts#L32-L33` | 点击精确按钮 `"目前系统多少学生？"` 回填输入框 | 保留 `"目前系统多少学生？"` 原文芯片 |
| `frontend/tests/agent-scope.spec.ts` & `backend/tests/test_agent*.py` | 4 条既有快捷路由、重名学号澄清、无身份权限 403、越权信息绝不出现在答案或 `tool_result` 中 | 既有 4 条正则与 27 个旧工具契约零改动；新增 9 个工具与 6 条快捷路由全部前置 `deny_unauthorized_question` 并走双次 `recheck_result` |
| `frontend/tests/navigation.spec.ts` & `mixed-role-nav.spec.ts` | 主导航所有按钮 `aria-current="page"` 唯一、无横向溢出、混合角色导航完整 | 不破坏既有主导航结构与角色可见性 |

---

## 六、分批交付给 `@Codex` 的实施步骤与验收标准

建议严格按 **5 个独立可验证批次（Batch 1 → Batch 5）** 依次交付与验收，每批完成后立即跑对应单测 + 关联回归测试，确认全绿再进入下一批：

### Batch 1：三分类模型持久化与分阶段后端 API（底座优先）

- **目标文件**：`backend/aqp/migrations/288_triclass_model_runs.sql`、`backend/aqp/triclass_model.py`
- **关键实现点**：
  1. 新增迁移 `288_triclass_model_runs.sql`；
  2. 将 Softmax / 决策树 / MLP 重构为可序列化 `artifact` + `predict_from_artifact` + `explain_prediction`（含 Loss 曲线采样、权重矩阵、决策树规则）；
  3. 实现 `POST /api/triclass/train`（`persist: bool = True`）、`GET /api/triclass/models`、`GET /api/triclass/models/latest`、`POST /api/triclass/models/{id}/activate`、`GET /api/triclass/predict`，扩展 `GET /api/triclass/export.xlsx`；
  4. 实现 `scope_key` 作用域隔离与 `params_stale` 参数过期判定。
- **验收标准（新增单测 `backend/tests/test_triclass_v2.py`）**：
  - 训练后**重启新 `create_app(db)` 实例**，`GET /api/triclass/models/latest` 与 `GET /api/triclass/predict` 仍准确返回已保存版本及完全一致的预测概率；
  - 3 种算法（`softmax_logistic` / `decision_tree` / `mlp`）均可持久化、切换历史版本激活，并输出非空单生 `feature_attributions`（或 `decision_path`）；
  - 修改 `PUT /api/evaluation/params` 后，`GET /api/triclass/models/latest` 自动标记 `params_stale == True`；
  - 受限导师账号调用 `GET /api/triclass/predict` 仅返回授权学生，绝不泄露其他课题组学生；
  - 回归通过：`pytest backend/tests/test_boundary_conditions.py backend/tests/test_security_hardening.py backend/tests/test_three_role_login.py`。

### Batch 2：7 大模块统一聚合引擎 & 课题组画像评价后端

- **目标文件**：`backend/aqp/portrait_aggregator.py`（新增）、`backend/aqp/student_process_insights.py`、`backend/aqp/thesis_insights.py`、`backend/aqp/evaluation.py`、`backend/aqp/institute_profile.py`
- **关键实现点**：
  1. 抽离 `build_student_process_insight` 与 `compute_mentor_group_blind_ability`；
  2. 实现 `portrait_aggregator.py` 四大函数，利用 `memo(db, ...)` 确保 60 人聚合无 N+1 性能退化；
  3. 注册 `/api/evaluation/students/{id}/multi-source`、`/api/evaluation/group-profile`、`/api/evaluation/group-profile/{group_id}`、`/api/evaluation/group-profile/export.xlsx`；
  4. 升级 Word 评审意见书加入 7 大模块汇总摘要表。
- **验收标准（新增单测 `backend/tests/test_portrait_aggregation.py`）**：
  - 同一学生在 `stage-evaluation`、`multi-source`、`group-profile`、`institute-profile` 四个接口返回的 `total` 与 `tier` 100% 数值一致；
  - 60 人演示库下 `GET /api/evaluation/group-profile` 返回 6 个课题组、每组 10 人，且 `blind_ability.ability_index` 与 `GET /api/thesis-insights/mentor-groups` 完全相等；
  - 科研成果正确关联 `journal_knowledge`（分区/IF/重要度）与 `research_citations`（最新引用量）；
  - **导师端权限隔离测试**：仅绑定某课题组 1 名学生的导师访问 `/api/evaluation/group-profile` 仅见该 1 个课题组且 `student_count == 1`、`is_mentor_scoped == True`；撤掉 `blind_reviews.view` 后 `mean_blind_score is None`；
  - 回归通过：`pytest backend/tests/test_evaluation.py backend/tests/test_institute_profile.py backend/tests/test_stage_scoring.py backend/tests/test_stage_publication.py backend/tests/test_perf_regression.py`。

### Batch 3：「拔尖人才评价」前端重塑（学生画像置顶 + 课题组画像评价页）

- **目标文件**：`frontend/src/MultiSourceSummaryMatrix.tsx`（新增）、`frontend/src/GroupProfilePanel.tsx`（新增）、`frontend/src/EvaluationPanel.tsx`、`frontend/src/StagePortrait.tsx`、`frontend/src/InstituteProfile.tsx`、`frontend/src/main.tsx`、`frontend/src/style.css`
- **关键实现点**：
  1. `#student-portrait-card` 置顶在 `<InstituteProfile />` 之上，保留全部兼容选择器与未选人快捷直达导览；
  2. 选中学生后渲染 `<MultiSourceSummaryMatrix />`（7 大模块多源结论矩阵）+ 科研表期刊/引用增强 + 导师组直达课题组画像按钮；
  3. 上线 `<GroupProfilePanel />`（KPI + 6 课题组排行表 + SVG 五维对比雷达 + 分档分布 + 组内学生直达单生画像 + Excel 导出）。
- **验收标准（新增 Playwright `frontend/tests/portrait-and-group.spec.ts`）**：
  - 首屏断言 `#student-portrait-card` 的 `boundingBox().y` 严格小于 `region[aria-label="研究院总体画像"]` 的 `boundingBox().y`；
  - 选中学生后可见 7 大模块结论卡片、三方一致度徽标与成长时间线；
  - 切换至「课题组画像评价」Tab 后，可见课题组排行表、SVG 五维对比雷达图与组内学生列表；点击组内学生按钮自动切回学生画像视图并选中该生置顶展示；
  - 375px 移动端宽度下两视图均满足 `document.documentElement.scrollWidth === 375`；
  - 回归通过：`npx playwright test evaluation.spec.ts thesis-quality.spec.ts basic-only.spec.ts partial-access.spec.ts`。

### Batch 4：「三分类模型与三方比对」三阶段前端重构

- **目标文件**：`frontend/src/TriclassTrainView.tsx`（新增）、`frontend/src/TriclassValidateView.tsx`（新增）、`frontend/src/TriclassUseAnalysisView.tsx`（新增）、`frontend/src/TriclassModelPanel.tsx`、`frontend/src/main.tsx`、`frontend/src/style.css`
- **关键实现点**：
  1. 完成三阶段 Tab 切换与持久化状态横幅；
  2. 阶段 1 支持训练并保存、Loss 曲线/权重/树规则可视化、版本历史切换及校准速览；
  3. 阶段 2 呈现完整混淆矩阵、P/R/F1、TRIPOD+AI 可靠性曲线与分箱表、2024 级跨届验证、课题组分组验证与 Markdown 导出；
  4. 阶段 3 实现全库/专业/课题组/分歧筛选、单生特征归因抽屉、大模型 RAG 三方比对、Excel 导出与点击学生直达「学生画像评价页面」。
- **验收标准（新增 Playwright `frontend/tests/triclass-stages.spec.ts`）**：
  - 在「阶段 1 · 模型训练」选择决策树并点击「训练并保存模型版本」，刷新页面后仍保持已保存版本（重启/刷新不丢）；
  - 切换「阶段 2 · 验证测试」，3×3 混淆矩阵、可靠性曲线图、跨届验证与分组验证表均可见，导出 Markdown 成功；
  - 切换「阶段 3 · 使用分析」，筛选分歧样本、展开单生特征归因抽屉、点击学生姓名成功跳转至「拔尖人才评价」并置顶展示该生画像评价；
  - 回归通过：`pytest backend/tests/test_stage_scoring.py`（重点确认 `#L188-L193` 浏览器测试零改动通过！）。

### Batch 5：Agent 全模块只读工具打通与全量回归验收

- **目标文件**：`backend/aqp/agent.py`、`frontend/src/AgentPanel.tsx`、`frontend/src/AgentEvidence.tsx`、`frontend/src/EvidenceDetails.tsx`、`frontend/src/main.tsx`
- **关键实现点**：
  1. 落地 9 个新只读工具、统一 `try_fast_path`（4 旧 + 6 新快捷路由）、更新 `PLANNER_PROMPT` 与摘要安全指令、支持 `ui_actions`；
  2. 前端渲染 `ui_actions` 一键跳转按钮、6 枚全模块示例芯片与结构化依据展示。
- **验收标准（新增单测 `backend/tests/test_agent_full_modules.py` + Playwright `frontend/tests/agent-full-modules.spec.ts`）**：
  - 逐一覆盖全部 9 个新工具（正路径数值准确 + SSE `/api/agent/query/stream` 与 `/api/agent/query` 返回一致 + 双次权限复核 409/403）；
  - **专项权限边界测试**：
    - 导师账号通过 Agent 问课题组画像/三分类/单生画像，只返回本人授权学生与课题组，提问未授权学号/姓名返回 403；
    - 非管理员账号通过 Agent 查导入完整性总检被拒绝（403），查当前权重阈值按权限返回；
    - 写入/修改/删除/任意 SQL 请求仍触发 `refuse`；
  - 浏览器 E2E：在 `Agent 智能问答` 点击新示例芯片发送查询，回答卡片渲染「打开学生画像评价页面 / 打开课题组画像评价」按钮并验证点击正确跳转。
- **最终全量验收门禁（合并前必须 100% 通过）**：
  1. 后端全量：`.\.venv\Scripts\python.exe -m pytest backend/tests`（现有 298 + 新增约 35–45 用例全部 PASS）；
  2. 前端类型与构建：`cd frontend; npm run build` 零 TypeScript / Vite 错误；
  3. 前端全量 E2E：`cd frontend; npx playwright test`（现有 45 + 新增 3 个 spec 全部 PASS）。
