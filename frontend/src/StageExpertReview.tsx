import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from "react";

const explanationCache = new Map<string, string>();

type DiagnosisSectionKey = "tier" | "strengths" | "risks" | "actions";

type DiagnosisSpec = {
  key: DiagnosisSectionKey;
  index: string;
  title: string;
  accent: string;
  border: string;
  surface: string;
  badgeBg: string;
  badgeText: string;
};

const DIAGNOSIS_SPECS: readonly DiagnosisSpec[] = [
  {
    key: "tier",
    index: "01",
    title: "综合定档",
    accent: "#20579e",
    border: "#d4e3f5",
    surface: "#f5f9ff",
    badgeBg: "#e5effc",
    badgeText: "#174278",
  },
  {
    key: "strengths",
    index: "02",
    title: "核心优势",
    accent: "#0e6b52",
    border: "#c8e6dc",
    surface: "#f3faf7",
    badgeBg: "#dff4ec",
    badgeText: "#0a523e",
  },
  {
    key: "risks",
    index: "03",
    title: "短板与预警",
    accent: "#b85c14",
    border: "#f0d7bd",
    surface: "#fffaf3",
    badgeBg: "#fbead8",
    badgeText: "#8a420b",
  },
  {
    key: "actions",
    index: "04",
    title: "导师跟进建议",
    accent: "#49459a",
    border: "#d9d7f2",
    surface: "#f7f7fd",
    badgeBg: "#eae8fb",
    badgeText: "#36327a",
  },
] as const;

type ParsedDiagnosisSection = {
  spec: DiagnosisSpec;
  body: string;
};

type ParsedDiagnosis = {
  preamble: string;
  sections: ParsedDiagnosisSection[];
};

const SECTION_HEADING_RE =
  /(^|[\n。！？；;）)\s])([ \t]*(?:[-•·]\s*)?(?:[1-4]\s*[.、．]\s*|[（(][1-4][)）]\s*)?(综合定档|核心优势|短板与预警|导师跟进建议)[ \t]*[：:][ \t]*)/g;

function sanitizeExplanation(raw: string): string {
  return raw
    .replace(/\r\n?/g, "\n")
    .replace(/\*\*/g, "")
    .replace(/__/g, "")
    .replace(/^[ \t]*#{1,6}[ \t]*/gm, "")
    .trim();
}

function parseDiagnosis(raw: string): ParsedDiagnosis | null {
  const cleaned = sanitizeExplanation(raw);
  if (!cleaned) return null;

  const hits: Array<{
    title: string;
    prevEnd: number;
    headingStart: number;
    bodyStart: number;
  }> = [];

  for (const match of cleaned.matchAll(SECTION_HEADING_RE)) {
    const start = match.index ?? 0;
    const prefix = match[1] ?? "";
    const title = match[3];
    if (!title) continue;
    const keepPrefix = prefix !== "" && /[。！？；;）)]/.test(prefix);
    const boundary = start + (keepPrefix ? prefix.length : 0);
    hits.push({
      title,
      prevEnd: boundary,
      headingStart: boundary,
      bodyStart: start + match[0].length,
    });
  }

  if (hits.length < 2) return null;

  const collected = new Map<string, string>();
  for (let i = 0; i < hits.length; i += 1) {
    const current = hits[i];
    const next = hits[i + 1];
    const sliceEnd = next ? next.prevEnd : cleaned.length;
    const body = cleaned.slice(current.bodyStart, sliceEnd).trim();
    if (!body) continue;
    const existing = collected.get(current.title);
    collected.set(current.title, existing ? `${existing}\n${body}` : body);
  }

  const sections: ParsedDiagnosisSection[] = [];
  for (const spec of DIAGNOSIS_SPECS) {
    const body = collected.get(spec.title);
    if (body) sections.push({ spec, body });
  }

  if (sections.length < 2) return null;

  const rawPreamble = cleaned.slice(0, hits[0].headingStart).trim();
  const preamble = /^【?[^。\n]{0,24}(?:诊断|解读|报告)[^。\n]{0,12}】?[：:]?$/.test(rawPreamble)
    ? ""
    : rawPreamble;

  return { preamble, sections };
}

const diagnosisHeaderStyle: CSSProperties = {
  display: "flex",
  flexWrap: "wrap",
  alignItems: "center",
  justifyContent: "space-between",
  gap: "10px",
  margin: "14px 0 10px",
  paddingTop: "12px",
  borderTop: "1px solid rgba(20, 45, 71, 0.08)",
};

const diagnosisTitleGroupStyle: CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: "2px",
};

const diagnosisTitleStyle: CSSProperties = {
  fontSize: "14.5px",
  fontWeight: 700,
  color: "#172c50",
};

const diagnosisSubtitleStyle: CSSProperties = {
  fontSize: "12.5px",
  color: "#6e6e73",
};

const diagnosisGridStyle: CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
  gap: "12px",
  margin: "8px 0 16px",
};

const diagnosisLoadingStyle: CSSProperties = {
  margin: "8px 0 16px",
  padding: "16px 18px",
  borderRadius: "10px",
  background: "#f7f9fc",
  border: "1px dashed #c8d6e5",
  color: "#52657a",
  fontSize: "13.5px",
  lineHeight: 1.7,
};

const diagnosisPreambleStyle: CSSProperties = {
  margin: "4px 0 10px",
  fontSize: "13.5px",
  lineHeight: 1.7,
  color: "#3d5470",
};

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
  const cacheKey = `${studentId}:${portrait.review_context}`;
  const activeRequestRef = useRef<AbortController | null>(null);
  const [history, setHistory] = useState(portrait.review_history);
  const [explanation, setExplanation] = useState(() => explanationCache.get(cacheKey) ?? "");
  const [explanationError, setExplanationError] = useState("");
  const [explanationBusy, setExplanationBusy] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);
  const comparison = portrait.review_comparison;
  const parsedDiagnosis = explanation ? parseDiagnosis(explanation) : null;

  useEffect(() => {
    setHistory(portrait.review_history);
  }, [portrait.review_history]);

  async function loadExplanation(force: boolean) {
    activeRequestRef.current?.abort();
    if (!force) {
      const cached = explanationCache.get(cacheKey);
      if (cached) {
        activeRequestRef.current = null;
        setExplanation(cached);
        setExplanationError("");
        setExplanationBusy(false);
        return;
      }
    }
    const controller = new AbortController();
    activeRequestRef.current = controller;
    const { signal } = controller;
    setExplanationBusy(true);
    setExplanationError("");
    if (force) setExplanation("");
    try {
      const response = await fetch(`/api/students/${studentId}/stage-evaluation/explanation`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
        signal,
      });
      const data = await response.json();
      if (signal.aborted) return;
      if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "模型解释生成失败");
      const text = typeof data.review_explanation === "string" ? data.review_explanation : "";
      explanationCache.set(cacheKey, text);
      setExplanation(text);
    } catch (err) {
      if (signal.aborted || (err instanceof Error && err.name === "AbortError")) return;
      setExplanationError(err instanceof Error ? err.message : "操作失败");
    } finally {
      if (activeRequestRef.current === controller) {
        activeRequestRef.current = null;
      }
      if (!signal.aborted) setExplanationBusy(false);
    }
  }

  useEffect(() => {
    setExplanation(explanationCache.get(cacheKey) ?? "");
    void loadExplanation(false);
    return () => {
      activeRequestRef.current?.abort();
      activeRequestRef.current = null;
    };
  }, [cacheKey, csrf, studentId]);

  async function submitReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    setReviewBusy(true);
    setReviewError("");
    try {
      const response = await fetch(`/api/students/${studentId}/stage-evaluation/reviews`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
        body: JSON.stringify({
          decision: fields.get("decision"), reason: fields.get("reason"), context: portrait.review_context,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "请检查复核判断和理由");
      setHistory(data.review_history);
      form.reset();
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setReviewBusy(false);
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
    <div style={diagnosisHeaderStyle}>
      <div style={diagnosisTitleGroupStyle}>
        <span style={diagnosisTitleStyle}>AI 培养诊断与决策辅助报告</span>
        <span style={diagnosisSubtitleStyle}>围绕定档、优势、短板预警与跟进建议提炼，供师生谈话与复核参考</span>
      </div>
      <button type="button" disabled={explanationBusy} onClick={() => void loadExplanation(true)}>
        {explanationBusy ? "正在以评审专家视角生成解读…" : explanation ? "重新生成解释" : "生成模型解释"}
      </button>
    </div>
    {explanationBusy && !explanation && (
      <div style={diagnosisLoadingStyle} role="status" aria-live="polite">
        正在结合四维得分、科研成果与预警节点生成培养诊断报告…
      </div>
    )}
    {explanation && (parsedDiagnosis ? (
      <div>
        {parsedDiagnosis.preamble && <p style={diagnosisPreambleStyle}>{parsedDiagnosis.preamble}</p>}
        <div style={diagnosisGridStyle} role="list" aria-label="培养诊断维度卡片">
          {parsedDiagnosis.sections.map(({ spec, body }) => (
            <article
              key={spec.key}
              role="listitem"
              aria-label={spec.title}
              style={{
                background: spec.surface,
                border: `1px solid ${spec.border}`,
                borderLeft: `4px solid ${spec.accent}`,
                borderRadius: "10px",
                padding: "13px 15px 14px",
                display: "flex",
                flexDirection: "column",
                gap: "7px",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    padding: "2px 7px",
                    borderRadius: "999px",
                    fontSize: "11px",
                    fontWeight: 700,
                    letterSpacing: "0.04em",
                    background: spec.badgeBg,
                    color: spec.badgeText,
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {spec.index}
                </span>
                <strong style={{ fontSize: "14px", fontWeight: 700, color: spec.badgeText }}>
                  {spec.title}
                </strong>
              </div>
              <p
                style={{
                  margin: 0,
                  fontSize: "13.8px",
                  lineHeight: 1.75,
                  color: "#1d2939",
                  whiteSpace: "pre-line",
                }}
              >
                {body}
              </p>
            </article>
          ))}
        </div>
      </div>
    ) : (
      <div className="expert-explanation-box">
        {sanitizeExplanation(explanation)}
      </div>
    ))}
    {explanationError && <p role="alert">{explanationError}</p>}
    {portrait.review_can_write && <form onSubmit={event => void submitReview(event)}>
      <label>复核判断<select name="decision">
        <option>建议列为候选</option><option>不建议列为候选</option><option>待补充材料</option>
      </select></label>
      <label>复核理由<textarea name="reason" required maxLength={2000} /></label>
      <button disabled={reviewBusy}>保存专家复核</button>
    </form>}
    {reviewError && <p role="alert">{reviewError}</p>}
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
