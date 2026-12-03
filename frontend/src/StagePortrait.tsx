import { CandidateWarningBlock, CandidateWarningPortrait } from "./CandidateWarningPortrait";
import { useEffect, useState } from "react";
import { StageExpertReview, type StageExpertReviewBlock } from "./StageExpertReview";
import { ThesisPortraitBlock, ThesisReviewPortrait } from "./ThesisReviewPortrait";

type Portrait = ThesisPortraitBlock & CandidateWarningBlock & StageExpertReviewBlock & {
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
  if (total === null) return { label: "待补材料 · 暂缓分档", className: "tier-badge tier-badge--pending", accent: "#f59e0b" };
  if (total >= 90) return { label: "拔尖学生（≥90分）", className: "tier-badge tier-badge--top", accent: "#10b981" };
  if (total >= 60) return { label: "普通学生（60–89分）", className: "tier-badge tier-badge--normal", accent: "#38bdf8" };
  return { label: "预警学生（<60分）", className: "tier-badge tier-badge--warning", accent: "#f43f5e" };
}

function useAnimatedNumber(target: number | null, durationMs = 520) {
  const [display, setDisplay] = useState<number>(target ?? 0);
  useEffect(() => {
    if (target === null) {
      setDisplay(0);
      return;
    }
    const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setDisplay(target);
      return;
    }
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      const eased = progress === 1 ? 1 : 1 - Math.pow(2, -10 * progress);
      setDisplay(target * eased);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target, durationMs]);
  return display;
}

function ScoreGauge({ total }: { total: number | null }) {
  const animated = useAnimatedNumber(total);
  const { accent } = getTierBadge(total);
  const radius = 44;
  const circumference = 2 * Math.PI * radius;
  const ratio = total === null ? 0 : Math.max(0, Math.min(1, animated / 100));
  const dashOffset = circumference * (1 - ratio);
  const formatted = total === null
    ? "待补"
    : Number.isInteger(total)
      ? Math.round(animated).toString()
      : animated.toFixed(total * 10 % 1 === 0 ? 1 : 2);

  return (
    <div className="cockpit-gauge" aria-hidden="true">
      <svg viewBox="0 0 112 112" width="104" height="104">
        <circle cx="56" cy="56" r={radius} fill="none" stroke="rgba(148, 163, 184, 0.22)" strokeWidth="8" />
        <circle
          cx="56"
          cy="56"
          r={radius}
          fill="none"
          stroke={accent}
          strokeWidth="8"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          transform="rotate(-90 56 56)"
          style={{ filter: `drop-shadow(0 0 8px ${accent})` }}
        />
      </svg>
      <div className="cockpit-gauge-center">
        <span className="cockpit-gauge-num">{formatted}</span>
        <span className="cockpit-gauge-sub">{total === null ? "暂缓" : "/ 100"}</span>
      </div>
    </div>
  );
}

function DimensionRadar({ items }: { items: Portrait["items"] }) {
  const active = items.filter((item) => item.weight > 0);
  if (active.length < 3) return null;
  const size = 240;
  const cx = size / 2;
  const cy = size / 2;
  const radius = 78;
  const angleOf = (index: number) => -Math.PI / 2 + (2 * Math.PI * index) / active.length;
  const pointAt = (index: number, ratio: number) => {
    const a = angleOf(index);
    return [cx + radius * ratio * Math.cos(a), cy + radius * ratio * Math.sin(a)] as const;
  };
  const dataPoints = active.map((item, idx) => {
    const ratio = item.score === null ? 0 : Math.max(0.06, Math.min(1, item.score / 100));
    return pointAt(idx, ratio);
  });

  return (
    <div className="cockpit-radar-card">
      <div className="cockpit-radar-header">
        <span className="cockpit-pulse-dot" aria-hidden="true" />
        <span>多维能力雷达</span>
      </div>
      <svg
        viewBox="-38 -12 316 264"
        className="cockpit-radar-svg"
        role="img"
        aria-label="多维能力雷达图"
      >
        <defs>
          <radialGradient id="radarGlowFill" cx="50%" cy="50%" r="55%">
            <stop offset="0%" stopColor="rgba(56, 189, 248, 0.45)" />
            <stop offset="100%" stopColor="rgba(37, 99, 235, 0.14)" />
          </radialGradient>
        </defs>
        {[0.25, 0.5, 0.75, 1].map((ring) => (
          <polygon
            key={ring}
            points={active.map((_, i) => pointAt(i, ring).join(",")).join(" ")}
            fill="none"
            stroke="rgba(56, 189, 248, 0.25)"
            strokeWidth={ring === 1 ? "1.2" : "0.9"}
          />
        ))}
        {active.map((item, idx) => {
          const [x, y] = pointAt(idx, 1);
          const [lx, ly] = pointAt(idx, 1.28);
          const shortName = item.name === "课程成绩与培养进展" ? "课程与进展" : item.name;
          return (
            <g key={item.name}>
              <line x1={cx} y1={cy} x2={x} y2={y} stroke="rgba(56, 189, 248, 0.28)" strokeWidth="1" />
              <text
                x={lx}
                y={ly - 4}
                fontSize="11"
                fontWeight="600"
                fill="#0f172a"
                textAnchor={lx > cx + 8 ? "start" : lx < cx - 8 ? "end" : "middle"}
              >
                {shortName}
              </text>
              <text
                x={lx}
                y={ly + 11}
                fontSize="10.5"
                fontWeight="700"
                fill="#0284c7"
                textAnchor={lx > cx + 8 ? "start" : lx < cx - 8 ? "end" : "middle"}
              >
                {item.score !== null ? `${item.score}分 · ${item.weight}%` : `待补 · ${item.weight}%`}
              </text>
            </g>
          );
        })}
        <polygon
          points={dataPoints.map(([x, y]) => `${x},${y}`).join(" ")}
          fill="url(#radarGlowFill)"
          stroke="#0284c7"
          strokeWidth="2.2"
          style={{ filter: "drop-shadow(0 0 6px rgba(56, 189, 248, 0.5))" }}
        />
        {dataPoints.map(([x, y], idx) => (
          <circle
            key={active[idx].name}
            cx={x}
            cy={y}
            r="4.2"
            fill="#38bdf8"
            stroke="#0f172a"
            strokeWidth="1.5"
          />
        ))}
      </svg>
    </div>
  );
}

export function StagePortrait({ studentId, csrf }: { studentId: number; csrf: string }) {
  const [portrait, setPortrait] = useState<Portrait | null>();
  const [revision, setRevision] = useState(0);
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
  }, [studentId, revision]);

  const researchItemScore = portrait?.research_score
    ?? portrait?.items.find((item) => item.name === "科研成果")?.score
    ?? null;

  return <section aria-label="阶段评分与个人画像" className="cockpit-stage-enter">
    <h3>阶段评分与个人画像</h3>
    {error ? <p role="alert">{error}</p> : portrait ? <>
      <div className="score-hero-banner">
        <div className="score-hero-identity">
          <ScoreGauge total={portrait.total} />
          <div>
            <div className="score-hero-main">
              <span key={portrait.total} className="score-hero-value">{portrait.total ?? "暂缓出分"}</span>
              <span className={getTierBadge(portrait.total).className}>{getTierBadge(portrait.total).label}</span>
            </div>
            <p className="score-hero-meta">综合评分 <strong>{portrait.total ?? "暂缓出分"}</strong> · 规则版本 {portrait.rule_version}</p>
            <p className="score-hero-meta">模拟评价 · {portrait.stage} · {portrait.cycle} · 截至 {portrait.cutoff}</p>
          </div>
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
        <div className="cockpit-dimensions-grid">
          <DimensionRadar items={portrait.items} />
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

      <ThesisReviewPortrait portrait={portrait} csrf={csrf} onReviewed={() => setRevision((value) => value + 1)} />
      <CandidateWarningPortrait portrait={portrait} />
      <StageExpertReview key={portrait.review_context} portrait={portrait} studentId={studentId} csrf={csrf} />
    </> : <p>{portrait === null ? "该档案暂无阶段试算材料" : "正在读取阶段评价…"}</p>}
  </section>;
}
