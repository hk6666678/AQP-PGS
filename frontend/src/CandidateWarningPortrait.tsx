export type CandidateWarningBlock = {
  candidate_mode: "simulation";
  candidate_recommended: boolean | null;
  candidate_model_disagreement?: boolean;
  candidate_models: Partial<Record<"decision_tree" | "neural_network", boolean>>;
  candidate_model_scores?: Partial<Record<"decision_tree" | "neural_network", number>>;
  candidate_evidence: { recorded_on: string; progress_score: number } | null;
  candidate_features?: { key: string; label: string; value: number; unit: string }[];
  candidate_tree_path?: { key: string; label: string; value: number; threshold: number; op: string; unit: string; text: string }[];
  candidate_feature_importance?: { key: string; label: string; importance: number }[];
  warning_mode: "simulation";
  warning_triggered: boolean;
  warning_nodes: { node: string; due_on: string; completed_on: string | null; overdue: boolean }[];
};

const modelNames = {
  decision_tree: "浅层决策树（3层）",
  neural_network: "小型神经网络（5→12→6→1）",
} as const;

export function CandidateWarningPortrait({ portrait }: { portrait: CandidateWarningBlock }) {
  const evidence = portrait.candidate_evidence;
  const statusLabel = portrait.candidate_model_disagreement
    ? "两模型分歧 · 交专家复核"
    : portrait.candidate_recommended
      ? "建议列为候选"
      : "未达候选条件";
  const statusClass = portrait.candidate_model_disagreement
    ? "sr-badge sr-badge--warn"
    : portrait.candidate_recommended
      ? "sr-badge sr-badge--ok"
      : "sr-badge sr-badge--muted";

  return <div className="portrait-section-card">
    <div className="sr-card-head">
      <h4>拔尖候选 · 多特征模拟模型</h4>
      {evidence && <span className={statusClass}>{statusLabel}</span>}
    </div>
    {evidence ? <>
      <div className="cw-model-grid">
        {(Object.keys(modelNames) as (keyof typeof modelNames)[]).map(model => {
          const rec = portrait.candidate_models[model];
          const score = portrait.candidate_model_scores?.[model];
          return (
            <div key={model} className="cw-model-tile">
              <div className="cw-model-head">
                <strong>{modelNames[model]}</strong>
                <span className={rec ? "sr-badge sr-badge--ok" : "sr-badge sr-badge--muted"}>
                  {rec ? "建议候选" : "未推荐"}
                </span>
              </div>
              {score != null && (
                <span className="cw-model-sub">模型分 {(score * 100).toFixed(1)}（阈值 50.0）</span>
              )}
            </div>
          );
        })}
      </div>

      {portrait.candidate_features && portrait.candidate_features.length > 0 && (
        <div className="cw-block">
          <strong className="cw-block-title">截止日前 5 维输入特征（记录日期 {evidence.recorded_on}）</strong>
          <div className="cw-feature-chips">
            {portrait.candidate_features.map(f => (
              <span key={f.key} className="cw-feature-chip">
                {f.label} <strong>{f.value}{f.unit}</strong>
              </span>
            ))}
          </div>
        </div>
      )}

      {portrait.candidate_tree_path && portrait.candidate_tree_path.length > 0 && (
        <div className="cw-block">
          <strong className="cw-block-title">决策树判断路径（逐层可复核）</strong>
          <ol className="cw-tree-path">
            {portrait.candidate_tree_path.map((step, idx) => (
              <li key={`${step.key}-${idx}`}>
                <span className="cw-step-idx">{idx + 1}</span>
                <span>{step.text}</span>
              </li>
            ))}
          </ol>
        </div>
      )}

      {portrait.candidate_feature_importance && portrait.candidate_feature_importance.length > 0 && (
        <div className="cw-block">
          <strong className="cw-block-title">神经网络全局特征重要性（验证集置换评估）</strong>
          <div className="cw-imp-list">
            {portrait.candidate_feature_importance.map(item => (
              <div key={item.key} className="cw-imp-row">
                <span className="cw-imp-label">{item.label}</span>
                <span className="cw-imp-track">
                  <span className="cw-imp-fill" style={{ width: `${Math.max(4, item.importance * 100)}%` }} />
                </span>
                <span className="cw-imp-val">{Math.round(item.importance * 100)}%</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <p className="sr-muted-note">
        两种模型意见一致时直接输出推荐；意见分歧时自动标为「两模型分歧 · 交专家复核」。当前为多特征模拟基准，正式效果待本校真实历史标签验证。
      </p>
    </> : <p>截止日内暂无模拟候选特征</p>}

    <h4 style={{ marginTop: 18 }}>培养进度预警 · 模拟口径</h4>
    <p><span className={portrait.warning_triggered ? "status-tag tier-badge--warning" : "status-tag"}>{portrait.warning_triggered ? "已触发预警" : portrait.warning_nodes.length ? "未触发预警" : "暂无适用节点"}</span></p>
    {portrait.warning_nodes.length ? <ul>{portrait.warning_nodes.map(node =>
      <li key={node.node}>{node.node} · 截止 {node.due_on} · {node.completed_on
        ? `已完成（${node.completed_on}）` : node.overdue ? "逾期未完成" : "期限内未完成"}</li>
    )}</ul> : null}
  </div>;
}
