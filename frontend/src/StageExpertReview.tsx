import { useState, type FormEvent } from "react";

type Comparison = {
  rule_total: number | null;
  rule_threshold: number;
  rule_pass_threshold?: number;
  rule_tier?: string | null;
  rule_recommended: boolean | null;
  candidate_recommended: boolean | null;
  candidate_evidence: { progress_score: number; recorded_on: string } | null;
  candidate_models: Record<string, boolean>;
  status: string;
};

type Review = {
  id: number;
  decision: string;
  reason: string;
  reviewer: string;
  reviewed_at: string;
  snapshot: { stage: string; cutoff: string; rule_version: string; comparison: Comparison };
};

export type StageExpertReviewBlock = {
  review_comparison: Comparison;
  review_context: string;
  review_can_write: boolean;
  review_history: Review[];
};

function recommendation(value: boolean | null) {
  return value === null ? "待核" : value ? "建议列为候选" : "不建议列为候选";
}

export function StageExpertReview({ portrait, studentId, csrf }: {
  portrait: StageExpertReviewBlock;
  studentId: number;
  csrf: string;
}) {
  const [history, setHistory] = useState(portrait.review_history);
  const [explanation, setExplanation] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const comparison = portrait.review_comparison;

  async function submit(action: "reviews" | "explanation", event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    const form = event?.currentTarget;
    const fields = form && new FormData(form);
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`/api/students/${studentId}/stage-evaluation/${action}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
        body: fields ? JSON.stringify({
          decision: fields.get("decision"), reason: fields.get("reason"), context: portrait.review_context,
        }) : undefined,
      });
      const data = await response.json();
      if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "请检查复核判断和理由");
      if (action === "reviews") {
        setHistory(data.review_history);
        form?.reset();
      } else {
        setExplanation(data.review_explanation);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  return <section className="portrait-section-card" aria-label="专家复核">
    <h4>AI 评审专家解读与专家复核 · 模拟口径</h4>
    <div className="table-wrap"><table>
      <thead><tr><th>规则综合分与分档</th><th>分类模型建议</th><th>对照结果</th></tr></thead>
      <tbody><tr>
        <td>{comparison.rule_total ?? "暂缓出分"} · {comparison.rule_tier ?? "待补材料（暂缓分档）"}（{recommendation(comparison.rule_recommended)}）</td>
        <td>{recommendation(comparison.candidate_recommended)}{comparison.candidate_recommended !== null ? "（拔尖模型预测）" : ""}</td>
        <td><span className="status-tag">{comparison.status}</span></td>
      </tr></tbody>
    </table></div>
    <p>分档标准 · 综合分 ≥{comparison.rule_threshold} 分为拔尖学生，{comparison.rule_pass_threshold ?? 60}–{comparison.rule_threshold - 1} 分为普通学生，&lt;{comparison.rule_pass_threshold ?? 60} 分为预警学生。</p>
    {comparison.candidate_evidence && <p>
      分类依据 · 截止日前的培养进展 {comparison.candidate_evidence.progress_score} 分
      （{comparison.candidate_evidence.recorded_on}）。
      决策树 {recommendation(comparison.candidate_models.decision_tree)}，
      神经网络 {recommendation(comparison.candidate_models.neural_network)}。
    </p>}
    <button type="button" disabled={busy} onClick={() => void submit("explanation")}>
      {busy ? "正在以评审专家视角生成解读…" : "生成模型解释"}
    </button>
    {explanation && (
      <div className="expert-explanation-box">
        {explanation.replace(/\*\*/g, "")}
      </div>
    )}
    {error && <p role="alert">{error}</p>}
    {portrait.review_can_write && <form onSubmit={event => void submit("reviews", event)}>
      <label>复核判断<select name="decision">
        <option>建议列为候选</option><option>不建议列为候选</option><option>待补充材料</option>
      </select></label>
      <label>复核理由<textarea name="reason" required maxLength={2000} /></label>
      <button disabled={busy}>保存专家复核</button>
    </form>}
    {history.length > 0 && <ul aria-label="专家复核历史">{history.map(entry => <li key={entry.id}>
      <strong>{entry.decision}</strong> · {entry.reviewer} · <time dateTime={entry.reviewed_at}>
        {new Date(entry.reviewed_at).toLocaleString()}
      </time>
      <p>{entry.reason}</p>
      <p>{entry.snapshot.stage} · 截至 {entry.snapshot.cutoff} · {entry.snapshot.rule_version} ·
        规则综合分 {entry.snapshot.comparison.rule_total ?? "暂缓出分"} ·
        分类 {recommendation(entry.snapshot.comparison.candidate_recommended)}</p>
    </li>)}</ul>}
  </section>;
}
