export type CandidateWarningBlock = {
  candidate_mode: "simulation";
  candidate_recommended: boolean | null;
  candidate_models: Partial<Record<"decision_tree" | "neural_network", boolean>>;
  candidate_evidence: { recorded_on: string; progress_score: number } | null;
  warning_mode: "simulation";
  warning_triggered: boolean;
  warning_nodes: { node: string; due_on: string; completed_on: string | null; overdue: boolean }[];
};

const modelNames = { decision_tree: "决策树", neural_network: "深度学习" } as const;

export function CandidateWarningPortrait({ portrait }: { portrait: CandidateWarningBlock }) {
  const evidence = portrait.candidate_evidence;
  return <div className="portrait-section-card">
    <h4>拔尖候选 · 模拟口径</h4>
    {evidence ? <>
      <p>{portrait.candidate_recommended ? "建议列为候选" : "未达候选条件"}</p>
      <p>模拟培养进展分 {evidence.progress_score} · 记录日期 {evidence.recorded_on}</p>
      <ul>{(Object.keys(modelNames) as (keyof typeof modelNames)[]).map(model =>
        <li key={model}>{modelNames[model]} · {portrait.candidate_models[model] ? "建议列为候选" : "未推荐"}</li>
      )}</ul>
      <p>两种模型均推荐时列为模拟候选（拔尖候选，待专家复核）。识别效果待真实专家标注留出样本验证。</p>
    </> : <p>截止日内暂无模拟候选特征</p>}
    <h4>培养进度预警 · 模拟口径</h4>
    <p><span className={portrait.warning_triggered ? "status-tag tier-badge--warning" : "status-tag"}>{portrait.warning_triggered ? "已触发预警" : portrait.warning_nodes.length ? "未触发预警" : "暂无适用节点"}</span></p>
    {portrait.warning_nodes.length ? <ul>{portrait.warning_nodes.map(node =>
      <li key={node.node}>{node.node} · 截止 {node.due_on} · {node.completed_on
        ? `已完成（${node.completed_on}）` : node.overdue ? "逾期未完成" : "期限内未完成"}</li>
    )}</ul> : null}
  </div>;
}
