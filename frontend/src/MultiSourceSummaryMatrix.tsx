export const moduleLabels = {
  courses: "课程与学分进展",
  milestones: "选题与中期里程碑",
  research: "科研成果、期刊与引用",
  thesis: "学位论文质量",
  mentor_group: "导师与课题组学术能力",
  process_monitoring: "单生培养过程监测",
  triclass_inference: "三分类模型与大模型 RAG",
};

type ModuleKey = keyof typeof moduleLabels;
type Module = {
  status: "ok" | "partial" | "not_applicable" | "missing" | "restricted";
  headline: string;
  badge_tone: string;
  metrics: Record<string, unknown>;
  evidence_ref?: { anchor: string } | null;
  score_contribution?: { score?: number | null; weight?: number };
};
export type JournalMatch = { key: string; cas_quartile?: string; ccf_rank?: string; impact_factor?: number | null; citation_count?: number | null };
export type MultiSource = {
  overall_verdict: {
    rule_tier: string | null;
    total_score: number | null;
    triclass_model_label?: string | null;
    llm_rag_label?: string | null;
    three_way_consistency?: string | null;
    evidence_coverage: { ready: number; total: number };
    caliber_notice: string;
  };
  modules: Record<ModuleKey, Module>;
};

const statuses = { ok: "已汇总", partial: "部分可用", not_applicable: "本阶段不适用", missing: "待补数据", restricted: "授权不足" };
const kpis: Record<ModuleKey, Record<string, string>> = {
  courses: { mean_score: "课程均分", passed_count: "已通过", credit_progress_percent: "学分进度 %" },
  milestones: { overdue_count: "逾期节点", on_time_rate: "按期率 %" },
  research: { top_journal_count: "顶刊论文", total_citations: "最新引用量", research_score: "科研得分" },
  thesis: { thesis_score: "论文得分", blind_review_count: "正式盲审份数", verified_items_count: "核验维度" },
  mentor_group: { group_strength_score: "导师组实力", blind_ability_index: "盲审能力指数" },
  process_monitoring: { risk_level: "风险等级", timeline_count: "过程事件" },
  triclass_inference: { model_version: "模型版本", predicted_label: "预测分档" },
};

export function MultiSourceSummaryMatrix({ data, onOpenGroup, onOpenTriclass }: {
  data: MultiSource;
  onOpenGroup?: (id: number) => void;
  onOpenTriclass?: () => void;
}) {
  const verdict = data.overall_verdict;
  const probabilities = data.modules.triclass_inference.metrics.probabilities as Record<string, number> | undefined;
  const confidence = probabilities && Math.max(...Object.values(probabilities));
  return <section className="portrait-section-card" aria-label="多源结论汇总矩阵">
    <h4>7 大模块多源结论汇总</h4>
    <div className="portrait-summary-strip">
      <strong>{verdict.rule_tier ?? "待补材料"} · {verdict.total_score == null ? "暂缓出分" : `${verdict.total_score} 分`}</strong>
      <span>{verdict.evidence_coverage.ready}/{verdict.evidence_coverage.total} 模块已汇总</span>
      <span className="sr-pill">规则 · {verdict.rule_tier ?? "待定"}</span>
      <span className="sr-pill">小模型 · {verdict.triclass_model_label ?? "未运行"}{confidence != null ? ` ${(confidence * 100).toFixed(1)}%` : ""}</span>
      <span className="sr-pill">RAG · {verdict.llm_rag_label ?? "未运行"}</span>
      <span className={verdict.three_way_consistency === "存在分歧" ? "tier-tone--warning" : "sr-pill"} aria-label="三方一致性">
        {verdict.three_way_consistency === "存在分歧" ? "存在分歧，建议专家复核" : verdict.three_way_consistency ?? "待比对"}
      </span>
    </div>
    <p className="muted">{verdict.caliber_notice}</p>
    <div className="portrait-module-grid">
      {(Object.keys(moduleLabels) as ModuleKey[]).map(key => {
        const module = data.modules[key];
        const groupId = module.metrics.group_id;
        const anchor = module.evidence_ref?.anchor;
        return <article className="portrait-module" key={key} id={`portrait-module-${key}`} data-portrait-module={key}>
          <h5>{moduleLabels[key]}</h5>
          <span className={`status-tag portrait-status-${module.badge_tone}`}>{statuses[module.status]}</span>
          <p>{module.headline}</p>
          <dl>{Object.entries(kpis[key]).map(([field, label]) => {
            const value = module.metrics[field];
            return typeof value === "string" || typeof value === "number"
              ? <div key={field}><dt>{label}</dt><dd>{typeof value === "number" ? Number(value.toFixed(2)) : value}</dd></div>
              : null;
          })}</dl>
          {anchor && key !== "mentor_group" ? <a href={`#${anchor}`} onClick={event => {
            event.preventDefault();
            document.getElementById(anchor)?.scrollIntoView({ block: "start" });
          }}>查看依据 ↓</a> : null}
          {key === "mentor_group" ? <>
            <p className="muted">{String(module.metrics.platform_notice ?? "")}</p>
            {typeof groupId === "number" && onOpenGroup ? <button type="button" onClick={() => onOpenGroup(groupId)}>查看课题组画像 →</button> : null}
          </> : null}
          {key === "triclass_inference" ? <>
            {module.metrics.params_stale ? <p className="portrait-status-warning">评价参数已更新，建议重新训练模型。</p> : null}
            {probabilities ? <>
              <div className="portrait-stack" aria-hidden="true">{Object.entries(probabilities).map(([label, probability], i) =>
                <span key={label} className={`portrait-stack-${i}`} style={{ flexGrow: probability }} />,
              )}</div>
              <p className="muted">{Object.entries(probabilities).map(([label, probability]) => `${label} ${(probability * 100).toFixed(1)}%`).join(" · ")}</p>
            </> : null}
            {onOpenTriclass ? <button type="button" onClick={onOpenTriclass}>前往三分类模型 →</button> : null}
          </> : null}
        </article>;
      })}
    </div>
  </section>;
}
