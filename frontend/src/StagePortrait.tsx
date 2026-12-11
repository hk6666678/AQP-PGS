import { MultiSourceSummaryMatrix, type JournalMatch, type MultiSource } from "./MultiSourceSummaryMatrix";
import { CandidateWarningBlock, CandidateWarningPortrait } from "./CandidateWarningPortrait";
import { useEffect, useState } from "react";
import { StageExpertReview, type StageExpertReviewBlock } from "./StageExpertReview";
import { ThesisPortraitBlock, ThesisReviewPortrait } from "./ThesisReviewPortrait";

type MentorGroupInfo = {
  group_name: string | null;
  group_number: string | null;
  college: string | null;
  major: string | null;
  score: number | null;
  basis: string | null;
  mentors: {
    name: string;
    title: string | null;
    direction: string | null;
    start_date: string | null;
    end_date: string | null;
  }[];
};

type Portrait = ThesisPortraitBlock & CandidateWarningBlock & StageExpertReviewBlock & {
  mentor_group?: MentorGroupInfo | null;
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
  params_version?: number;
  top_threshold?: number;
  warning_threshold?: number;
  total: number | null;
  score_tier?: string | null;
  items: { name: string; score: number | null; weight: number; status: string; basis: string }[];
};

function getTierBadge(total: number | null, top: number, warning: number) {
  if (total === null) return { label: "待补材料 · 暂缓分档", className: "tier-badge tier-badge--pending", accent: "#A07E3B" };
  if (total >= top) return { label: `拔尖学生（≥${top}分）`, className: "tier-badge tier-badge--top", accent: "#2E7D5B" };
  if (total >= warning) return { label: `普通学生（${warning}≤分数<${top}）`, className: "tier-badge tier-badge--normal", accent: "#52749B" };
  return { label: `预警学生（<${warning}分）`, className: "tier-badge tier-badge--warning", accent: "#B0503C" };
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

function ScoreGauge({ total, accent }: { total: number | null; accent: string }) {
  const animated = useAnimatedNumber(total);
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
        <circle cx="56" cy="56" r={radius} fill="none" stroke="#EAE6DC" strokeWidth="7.5" />
        <circle
          cx="56"
          cy="56"
          r={radius}
          fill="none"
          stroke={accent}
          strokeWidth="7.5"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dashOffset}
          transform="rotate(-90 56 56)"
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
            <stop offset="0%" stopColor="rgba(14, 92, 70, 0.24)" />
            <stop offset="100%" stopColor="rgba(14, 92, 70, 0.08)" />
          </radialGradient>
        </defs>
        {[0.25, 0.5, 0.75, 1].map((ring) => (
          <polygon
            key={ring}
            points={active.map((_, i) => pointAt(i, ring).join(",")).join(" ")}
            fill="none"
            stroke="#D6D1C4"
            strokeWidth={ring === 1 ? "1.1" : "0.8"}
          />
        ))}
        {active.map((item, idx) => {
          const [x, y] = pointAt(idx, 1);
          const [lx, ly] = pointAt(idx, 1.28);
          const shortName = item.name === "课程成绩与培养进展" ? "课程与进展" : item.name;
          return (
            <g key={item.name}>
              <line x1={cx} y1={cy} x2={x} y2={y} stroke="#DCD7CA" strokeWidth="1" />
              <text
                x={lx}
                y={ly - 4}
                fontSize="11"
                fontWeight="600"
                fill="#141413"
                textAnchor={lx > cx + 8 ? "start" : lx < cx - 8 ? "end" : "middle"}
              >
                {shortName}
              </text>
              <text
                x={lx}
                y={ly + 11}
                fontSize="10.5"
                fontWeight="600"
                fill="#0E5C46"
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
          stroke="#0E5C46"
          strokeWidth="2"
        />
        {dataPoints.map(([x, y], idx) => (
          <circle
            key={active[idx].name}
            cx={x}
            cy={y}
            r="3.8"
            fill="#C15F3C"
            stroke="#FFFFFF"
            strokeWidth="1.5"
          />
        ))}
      </svg>
    </div>
  );
}

type TimelineEvent = {
  date: string;
  type: string;
  title: string;
  status: "top" | "ok" | "warning" | "normal" | string;
};

function LongitudinalTimeline({ studentId }: { studentId: number }) {
  const [events, setEvents] = useState<TimelineEvent[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setEvents(null);
    setFailed(false);
    fetch(`/api/process-insights/students/${studentId}?include_attribution=false`, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error();
        const data = await res.json();
        if (!Array.isArray(data.timeline)) throw new Error();
        if (!controller.signal.aborted) setEvents(data.timeline);
      })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [studentId]);

  if (failed) return <p role="alert">成长时间线加载失败，请刷新后重试。</p>;
  if (!events) return <p role="status">正在加载成长时间线…</p>;
  if (!events.length) return <p>暂无成长时间线记录。</p>;
  return (
    <details className="stage-research-section" open>
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>
        全周期纵向成长时间线（{events.length} 个培养节点与产出事件）
      </summary>
      <ol
        aria-label="全周期纵向成长时间线"
        style={{
          listStyle: "none",
          margin: "12px 0 0",
          padding: "0 0 0 18px",
          borderLeft: "2px solid var(--border, #d8d2c7)",
        }}
      >
        {events.map((ev, idx) => {
          const dotColor =
            ev.status === "warning"
              ? "#c2503e"
              : ev.status === "top"
                ? "#0f766e"
                : ev.status === "ok"
                  ? "#2f6f4e"
                  : "#7a7469";
          return (
            <li
              key={`${ev.date}-${ev.type}-${idx}`}
              style={{ position: "relative", padding: "0 0 10px 14px" }}
            >
              <span
                aria-hidden="true"
                style={{
                  position: "absolute",
                  left: -24,
                  top: 5,
                  width: 10,
                  height: 10,
                  borderRadius: "50%",
                  background: dotColor,
                  border: "2px solid var(--surface, #fff)",
                }}
              />
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "baseline" }}>
                <span className="muted small" style={{ minWidth: 84, fontVariantNumeric: "tabular-nums" }}>
                  {ev.date || "时间待补"}
                </span>
                <span className="badge" style={{ fontSize: 11 }}>
                  {ev.type}
                </span>
                <span>{ev.title}</span>
              </div>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

export function StagePortrait({ studentId, csrf, onOpenGroup, onOpenTriclass }: {
  studentId: number;
  csrf: string;
  onOpenGroup?: (id: number) => void;
  onOpenTriclass?: () => void;
}) {
  const [multiSourceState, setMultiSourceState] = useState<{ studentId: number; data: MultiSource | undefined }>();
  const [portraitState, setPortraitState] = useState<{ studentId: number; data: Portrait | null }>();
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setPortraitState(undefined);
    setMultiSourceState(undefined);
    async function load() {
      try {
        const response = await fetch(`/api/students/${studentId}/stage-evaluation`, {
          signal: controller.signal,
        });
        if (!response.ok) throw Error(response.status === 403 ? "缺少阶段评价查看授权" : "阶段评价读取失败");
        const result: Portrait | null = await response.json();
        if (!controller.signal.aborted) setPortraitState({ studentId, data: result });
      } catch (err) {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "阶段评价读取失败");
      }
    }
    void fetch(`/api/evaluation/students/${studentId}/multi-source`, { signal: controller.signal })
      .then(response => response.ok ? response.json() as Promise<MultiSource> : undefined)
      .then(data => { if (!controller.signal.aborted) setMultiSourceState({ studentId, data }); })
      .catch(() => { if (!controller.signal.aborted) setMultiSourceState({ studentId, data: undefined }); });
    void load();
    return () => controller.abort();
  }, [studentId, revision]);

  const portrait = portraitState?.studentId === studentId ? portraitState.data : undefined;
  const multiSource = multiSourceState?.studentId === studentId ? multiSourceState.data : undefined;

  const journalMatches = (multiSource?.modules.research.metrics.journal_matches ?? []) as JournalMatch[];
  const journalsByKey = new Map(journalMatches.map(match => [match.key, match]));
  const groupId = multiSource?.modules.mentor_group.metrics.group_id;
  const researchItemScore = portrait?.research_score
    ?? portrait?.items.find((item) => item.name === "科研成果")?.score
    ?? null;
  const top = portrait?.top_threshold ?? 90;
  const warning = portrait?.warning_threshold ?? 60;
  const tier = getTierBadge(portrait?.total ?? null, top, warning);

  return <section aria-label="阶段评分与个人画像" className="cockpit-stage-enter">
    <h3>阶段评分与个人画像</h3>
    {error ? <p role="alert">{error}</p> : portrait ? <>
      <div className="score-hero-banner">
        <div className="score-hero-identity">
          <ScoreGauge total={portrait.total} accent={tier.accent} />
          <div>
            <div className="score-hero-main">
              <span key={portrait.total} className="score-hero-value">{portrait.total ?? "暂缓出分"}</span>
              <span className={tier.className}>{tier.label}</span>
            </div>
            <p className="score-hero-meta">
              综合评分 · {portrait.stage} · {portrait.cycle} · 截至 {portrait.cutoff} · 规则版本 {portrait.rule_version} · 评价参数 V{portrait.params_version ?? 0}
            </p>
          </div>
        </div>
        <div className="score-hero-metrics">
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
        <a className="diagnosis-export-btn" href={`/api/students/${studentId}/stage-evaluation/dossier`} target="_blank" rel="noreferrer">
          导出评审意见书（Word）
        </a>
      </div>

      {multiSource ? <MultiSourceSummaryMatrix data={multiSource} onOpenGroup={onOpenGroup} onOpenTriclass={onOpenTriclass} /> : null}

      {portrait.mentor_group && (
        <section id="portrait-mentor" className="portrait-mentor-card" aria-label="所属导师组">
          <div className="portrait-mentor-head">
            <h4>所属导师组</h4>
            {typeof groupId === "number" && onOpenGroup ? <button type="button" onClick={() => onOpenGroup(groupId)}>查看该课题组画像 →</button> : null}
            {portrait.mentor_group.score != null && (
              <span className="sr-pill">导师组实力 {portrait.mentor_group.score} 分</span>
            )}
          </div>
          <div className="portrait-mentor-group-meta">
            <strong>{portrait.mentor_group.group_name ?? "未命名课题组"}</strong>
            {portrait.mentor_group.group_number && <span className="sr-pill">{portrait.mentor_group.group_number}</span>}
            {(portrait.mentor_group.college || portrait.mentor_group.major) && (
              <span className="portrait-mentor-sub">
                {[portrait.mentor_group.college, portrait.mentor_group.major].filter(Boolean).join(" · ")}
              </span>
            )}
          </div>
          {portrait.mentor_group.mentors.length > 0 && (
            <div className="portrait-mentor-list">
              {portrait.mentor_group.mentors.map((mentor) => (
                <div key={mentor.name} className="portrait-mentor-item">
                  <div className="portrait-mentor-name">
                    <strong>{mentor.name}</strong>
                    {mentor.title && <span className="sr-pill">{mentor.title}</span>}
                  </div>
                  {mentor.direction && <span className="portrait-mentor-sub">研究方向：{mentor.direction}</span>}
                  {mentor.start_date && (
                    <span className="portrait-mentor-sub">
                      指导周期：{mentor.start_date} 至 {mentor.end_date ?? "今"}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <div id="portrait-dimensions" className="portrait-section-card">
        <h4>多维权重与分项得分</h4>
        <div className="cockpit-dimensions-grid">
          <DimensionRadar items={portrait.items} />
          <div className="evaluation-table"><div className="table-wrap"><table>
            <thead><tr>
              <th>评价维度</th><th className="num">得分</th><th className="num">权重</th><th>状态</th><th>依据</th>
            </tr></thead>
            <tbody>{portrait.items.map(item => <tr key={item.name}>
              <td><strong>{item.name}</strong></td>
              <td className="num">
                {item.score !== null ? (
                  <div className="score-bar-cell">
                    <span>{item.score}</span>
                    <div className="score-bar-track" aria-hidden="true">
                      <div
                        className={`score-bar-fill${item.score >= top ? " is-top" : item.score < warning ? " is-warn" : ""}`}
                        style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }}
                      />
                    </div>
                  </div>
                ) : "—"}
              </td>
              <td className="num">{item.weight}%</td>
              <td><span className="status-tag">{item.status}</span></td>
              <td>{item.weight ? item.basis : "—"}</td>
            </tr>)}</tbody>
          </table></div></div>
        </div>
      </div>

      <div id="portrait-research" className="portrait-section-card">
        <h4>科研成果明细 · 小论文与发明专利</h4>
        {portrait.research_version !== null ? <>
          <p>已核定成果明细小计 {portrait.research_confirmed_points ?? 0} 分 · 科研维度计分 {researchItemScore ?? "待核"} 分（满分 {portrait.research_cap ?? 100} 分，已直接计入上方综合分）</p>
          {portrait.research_restricted.length > 0 ? <p>{portrait.research_restricted.join("、")}评分查看权限不足</p> : null}
          {portrait.research_scores.length > 0 ? <div className="evaluation-table"><div className="table-wrap"><table><thead><tr>
            <th>成果</th><th>署名</th><th>状态</th><th className="num">基础分</th><th className="num">个人实得分</th><th>计分依据</th><th>期刊级别 / IF</th><th className="num">最新引用</th>
          </tr></thead><tbody>{portrait.research_scores.map(row => {
            const journal = row.kind === "论文" ? journalsByKey.get(row.key) : undefined;
            return <tr key={row.kind + row.key}>
            <td>{row.title}<br/>{row.kind} · {row.key}</td><td>{row.role}</td><td>{row.status}</td>
            <td className="num">{row.base ?? "待核"}</td><td className="num">{row.personal ?? "待核"}</td>
            <td>{row.basis}{row.matches.length > 0 ? <div>目录命中 · {row.matches.join("、")}</div> : null}</td>
            <td>{[journal?.cas_quartile, journal?.ccf_rank, journal?.impact_factor != null ? `IF ${journal.impact_factor}` : ""].filter(Boolean).join(" / ") || "—"}</td>
            <td className="num">{journal?.citation_count ?? "—"}</td>
          </tr>;
          })}</tbody></table></div></div> : <p>截至 {portrait.cutoff} 暂无可见计分成果明细</p>}
        </> : <p>当前阶段规则尚未配置科研成果模拟计分参数</p>}
      </div>

      <div id="portrait-timeline"><LongitudinalTimeline key={studentId} studentId={studentId} /></div>
      <div id="portrait-thesis">
        <ThesisReviewPortrait portrait={portrait} csrf={csrf} onReviewed={() => setRevision((value) => value + 1)} />
      </div>
      <div id="portrait-warning"><CandidateWarningPortrait portrait={portrait} /></div>
      <StageExpertReview key={portrait.review_context} portrait={portrait} studentId={studentId} csrf={csrf} />
    </> : <p>{portrait === null ? "该档案暂无阶段试算材料" : "正在读取阶段评价…"}</p>}
  </section>;
}
