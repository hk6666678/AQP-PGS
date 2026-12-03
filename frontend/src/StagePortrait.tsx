import { CandidateWarningBlock, CandidateWarningPortrait } from "./CandidateWarningPortrait";
import { useEffect, useState } from "react";
import { StageExpertReview, type StageExpertReviewBlock } from "./StageExpertReview";
import { StagePublicationPortrait, type StagePublicationBlock } from "./StagePublicationPortrait";
import { ThesisPortraitBlock, ThesisReviewPortrait } from "./ThesisReviewPortrait";

type Portrait = ThesisPortraitBlock & CandidateWarningBlock & StageExpertReviewBlock & StagePublicationBlock & {
  research_scores: { kind: string; key: string; title: string; role: string; status: string;
    base: number | null; personal: number | null; basis: string; matches: string[] }[];
  research_score?: number | null;
  research_confirmed_points: number | null;
  research_weighted_total: number | null;
  research_version: string | null; research_cap: number | null; research_weight: number | null;
  research_restricted: string[];
  cycle: string;
  stage: string;
  cutoff: string;
  rule_version: string;
  total: number | null;
  score_tier?: string | null;
  items: { name: string; score: number | null; weight: number; status: string; basis: string }[];
};

function getTierBadge(total: number | null) {
  if (total === null) return { label: "待补材料 · 暂缓分档", className: "tier-badge tier-badge--pending" };
  if (total >= 90) return { label: "拔尖学生（≥90分）", className: "tier-badge tier-badge--top" };
  if (total >= 60) return { label: "普通学生（60–89分）", className: "tier-badge tier-badge--normal" };
  return { label: "预警学生（<60分）", className: "tier-badge tier-badge--warning" };
}

export function StagePortrait({ studentId, csrf }: { studentId: number; csrf: string }) {
  const [portrait, setPortrait] = useState<Portrait | null>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api/students/${studentId}/stage-evaluation`, {
          signal: controller.signal,
        });
        if (!response.ok) throw Error(response.status === 403 ? "缺少阶段评价查看授权" : "阶段评价读取失败");
        const result: Portrait | null = await response.json();
        if (!controller.signal.aborted) setPortrait(result);
      } catch (err) {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "阶段评价读取失败");
      }
    }
    void load();
    return () => controller.abort();
  }, [studentId]);

  const researchItemScore = portrait?.research_score
    ?? portrait?.items.find((item) => item.name === "科研成果")?.score
    ?? null;

  return <section aria-label="阶段评分与个人画像">
    <h3>阶段评分与个人画像</h3>
    {error ? <p role="alert">{error}</p> : portrait ? <>
      <div className="score-hero-banner">
        <div>
          <div className="score-hero-main">
            <span className="score-hero-value">{portrait.total ?? "暂缓出分"}</span>
            <span className={getTierBadge(portrait.total).className}>{getTierBadge(portrait.total).label}</span>
          </div>
          <p className="score-hero-meta">综合评分 <strong>{portrait.total ?? "暂缓出分"}</strong> · 规则版本 {portrait.rule_version}</p>
          <p className="score-hero-meta">模拟评价 · {portrait.stage} · {portrait.cycle} · 截至 {portrait.cutoff}</p>
        </div>
        <div className="score-hero-metrics">
          <div className="hero-metric-item">
            <span className="hero-metric-label">培养阶段</span>
            <span className="hero-metric-val">{portrait.stage}</span>
          </div>
          <div className="hero-metric-item">
            <span className="hero-metric-label">科研成果得分</span>
            <span className="hero-metric-val">{researchItemScore ?? "—"}</span>
          </div>
          <div className="hero-metric-item">
            <span className="hero-metric-label">论文评阅得分</span>
            <span className="hero-metric-val">{portrait.thesis_score ?? "—"}</span>
          </div>
          <div className="hero-metric-item">
            <span className="hero-metric-label">进度预警状态</span>
            <span className="hero-metric-val">{portrait.warning_triggered ? "已触发预警" : "正常"}</span>
          </div>
        </div>
      </div>

      <div className="portrait-section-card">
        <h4>多维权重与分项得分</h4>
        <div className="evaluation-table"><div className="table-wrap"><table>
          <thead><tr>{["评价维度", "得分", "权重", "状态", "依据"].map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{portrait.items.map(item => <tr key={item.name}>
            <td><strong>{item.name}</strong></td>
            <td>
              {item.score !== null ? (
                <div className="score-bar-cell">
                  <span>{item.score}</span>
                  <div className="score-bar-track" aria-hidden="true">
                    <div
                      className={`score-bar-fill${item.score >= 90 ? " is-top" : item.score < 60 ? " is-warn" : ""}`}
                      style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }}
                    />
                  </div>
                </div>
              ) : "—"}
            </td>
            <td>{item.weight}%</td>
            <td><span className="status-tag">{item.status}</span></td>
            <td>{item.weight ? item.basis : "—"}</td>
          </tr>)}</tbody>
        </table></div></div>
      </div>

      <div className="portrait-section-card">
        <h4>科研成果明细 · 小论文与发明专利</h4>
        {portrait.research_version !== null ? <>
          <p>已核定成果明细小计 {portrait.research_confirmed_points ?? 0} 分 · 科研维度计分 {researchItemScore ?? "待核"} 分（满分 {portrait.research_cap ?? 100} 分，已直接计入上方综合分）</p>
          {portrait.research_restricted.length > 0 ? <p>{portrait.research_restricted.join("、")}评分查看权限不足</p> : null}
          {portrait.research_scores.length > 0 ? <div className="evaluation-table"><div className="table-wrap"><table><thead><tr>
            {["成果", "署名", "状态", "基础分", "个人实得分", "计分依据"].map(label => <th key={label}>{label}</th>)}
          </tr></thead><tbody>{portrait.research_scores.map(row => <tr key={row.kind + row.key}>
            <td>{row.title}<br/>{row.kind} · {row.key}</td><td>{row.role}</td><td>{row.status}</td>
            <td>{row.base ?? "待核"}</td><td>{row.personal ?? "待核"}</td>
            <td>{row.basis}{row.matches.length > 0 ? <div>目录命中 · {row.matches.join("、")}</div> : null}</td>
          </tr>)}</tbody></table></div></div> : <p>截至 {portrait.cutoff} 暂无可见计分成果明细</p>}
        </> : <p>当前阶段规则尚未配置科研成果模拟计分参数</p>}
      </div>

      <ThesisReviewPortrait portrait={portrait} />
      <CandidateWarningPortrait portrait={portrait} />
      <StageExpertReview key={portrait.review_context} portrait={portrait} studentId={studentId} csrf={csrf} />
      <StagePublicationPortrait
        portrait={portrait}
        studentId={studentId}
        csrf={csrf}
        onPublished={(next) => setPortrait((prev) => (prev ? { ...prev, ...next } : prev))}
      />
    </> : <p>{portrait === null ? "该档案暂无阶段试算材料" : "正在读取阶段评价…"}</p>}
  </section>;
}
