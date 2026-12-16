import { apiErrorMessage, responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { useEffect, useRef, useState, type FormEvent } from "react";

type EvidenceRefItem = {
  ref: string;
  kind: string;
  title: string;
  score?: number | null;
  detail: string;
};

type ExplanationEntry = {
  text: string;
  cached?: boolean;
  generatedAt?: string;
  model?: string;
  evidenceIndex?: Record<string, EvidenceRefItem>;
};

const explanationCache = new Map<string, ExplanationEntry>();
let explanationCacheSession = "";

function syncExplanationCacheSession(sessionKey: string) {
  if (explanationCacheSession !== sessionKey) {
    explanationCache.clear();
    explanationCacheSession = sessionKey;
  }
}

type DiagnosisSectionKey = "tier" | "dimensions" | "strengths" | "risks" | "actions";

type DiagnosisSpec = {
  key: DiagnosisSectionKey;
  index: string;
  title: string;
  aliases?: readonly string[];
};

const DIAGNOSIS_SPECS: readonly DiagnosisSpec[] = [
  {
    key: "tier",
    index: "01",
    title: "综合定档与同届定位",
    aliases: ["综合定档"],
  },
  {
    key: "dimensions",
    index: "02",
    title: "四维得分拆解与贡献",
  },
  {
    key: "strengths",
    index: "03",
    title: "核心优势与代表成果",
    aliases: ["核心优势"],
  },
  {
    key: "risks",
    index: "04",
    title: "短板风险与分歧核查",
    aliases: ["短板与预警"],
  },
  {
    key: "actions",
    index: "05",
    title: "分阶段导师指导清单",
    aliases: ["导师跟进建议"],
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
  /(^|[\n。！？；;）)\s])([ \t]*(?:[-•·]\s*)?(?:[1-5]\s*[.、．]\s*|[（(][1-5][)）]\s*)?(综合定档与同届定位|四维得分拆解与贡献|核心优势与代表成果|短板风险与分歧核查|分阶段导师指导清单|综合定档|核心优势|短板与预警|导师跟进建议)[ \t]*[：:][ \t]*)/g;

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
    const names = [spec.title, ...(spec.aliases ?? [])];
    const parts = names.map(name => collected.get(name)).filter(Boolean) as string[];
    if (parts.length > 0) sections.push({ spec, body: parts.join("\n") });
  }

  if (sections.length < 2) return null;

  const rawPreamble = cleaned.slice(0, hits[0].headingStart).trim();
  const preamble = /^【?[^。\n]{0,24}(?:诊断|解读|报告)[^。\n]{0,12}】?[：:]?$/.test(rawPreamble)
    ? ""
    : rawPreamble;

  return { preamble, sections };
}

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

const MODEL_CREDENTIAL_HINT =
  "如需启用云端大模型，请运行 .\\Start-Aqp.ps1 -SaveBailianKey 配置百炼 API Key。";

function needsModelKeyHint(message?: string): boolean {
  return Boolean(message && /未启用|凭证未配置|凭证尚未配置|未配置/.test(message));
}

function recommendation(value: boolean | null) {
  return value === null ? "待核" : value ? "建议列为候选" : "不建议列为候选";
}

export function StageExpertReview({ portrait, studentId, csrf }: {
  portrait: StageExpertReviewBlock;
  studentId: number;
  csrf: string;
}) {
  syncExplanationCacheSession(csrf);
  const cacheKey = `${csrf}:${studentId}:${portrait.review_context}`;
  const activeRequestRef = useRef<AbortController | null>(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const [history, setHistory] = useState(portrait.review_history);
  const [entry, setEntry] = useState<ExplanationEntry | null>(() => explanationCache.get(cacheKey) ?? null);
  const [activeRef, setActiveRef] = useState<EvidenceRefItem | null>(null);
  const [explanationError, setExplanationError] = useState("");
  const [explanationBusy, setExplanationBusy] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);
  const explanation = entry?.text ?? "";
  const comparison = portrait.review_comparison;
  const parsedDiagnosis = explanation ? parseDiagnosis(explanation) : null;

  useEffect(() => {
    syncExplanationCacheSession(csrf);
    activeRequestRef.current?.abort();
    activeRequestRef.current = null;
    setExplanationBusy(false);
    setExplanationError("");
    setActiveRef(null);
    setEntry(explanationCache.get(cacheKey) ?? null);
  }, [cacheKey, csrf]);

  useEffect(() => {
    setHistory(portrait.review_history);
  }, [portrait.review_history]);

  useEffect(() => {
    if (!activeRef) return;
    const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    drawerRef.current?.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
  }, [activeRef]);

  async function loadExplanation(force: boolean) {
    activeRequestRef.current?.abort();
    if (!force) {
      const cached = explanationCache.get(cacheKey);
      if (cached) {
        activeRequestRef.current = null;
        setEntry(cached);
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
    try {
      const url = `/api/students/${studentId}/stage-evaluation/explanation${force ? "?force=true" : ""}`;
      const response = await fetch(url, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf, "Content-Type": "application/json" },
        signal,
      });
      const data = await response.json();
      if (signal.aborted) return;
      if (!response.ok) throw Error(apiErrorMessage(response.status, data.detail, "模型解释生成失败"));
      const text = typeof data.review_explanation === "string" ? data.review_explanation : "";
      const nextEntry: ExplanationEntry = {
        text,
        cached: Boolean(data.cached),
        generatedAt: typeof data.generated_at === "string" || typeof data.generated_at === "number"
          ? String(data.generated_at)
          : undefined,
        model: typeof data.model === "string" ? data.model : undefined,
        evidenceIndex: data.evidence_index && typeof data.evidence_index === "object"
          ? (data.evidence_index as Record<string, EvidenceRefItem>)
          : undefined,
      };
      explanationCache.set(cacheKey, nextEntry);
      setEntry(nextEntry);
      setActiveRef(null);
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
    setEntry(explanationCache.get(cacheKey) ?? null);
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
      if (!response.ok) throw await responseError(response, "请检查复核判断和理由");
      const data = await response.json();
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
    <p>分档标准 · 综合分 ≥{comparison.rule_threshold} 分为拔尖学生，{comparison.rule_pass_threshold ?? 60} ≤ 综合分 &lt;{comparison.rule_threshold} 为普通学生，&lt;{comparison.rule_pass_threshold ?? 60} 分为预警学生。</p>
    {comparison.candidate_evidence && <p>
      分类依据 · 截止日前的培养进展 {comparison.candidate_evidence.progress_score} 分
      （{comparison.candidate_evidence.recorded_on}）。
      决策树 {recommendation(comparison.candidate_models.decision_tree)}，
      神经网络 {recommendation(comparison.candidate_models.neural_network)}。
    </p>}
    <div className="diagnosis-header">
      <div className="diagnosis-title-group">
        <span className="diagnosis-title">AI 评审专家详评报告（默认展开）</span>
        <span className="diagnosis-subtitle">基于同届基准、四维贡献拆解、真实成果与论文评审证据生成，供师生谈话与复核参考</span>
        {entry && (
          <span className="diagnosis-meta">
            <span className="diagnosis-meta-badge">{entry.cached ? "已命中缓存 · 秒出" : "实时生成"}</span>
            {entry.model && <span>模型 {entry.model}</span>}
            {entry.generatedAt && <span>{new Date(entry.generatedAt).toLocaleString()}</span>}
          </span>
        )}
      </div>
      <div className="diagnosis-actions">
        <button type="button" disabled={explanationBusy} onClick={() => void loadExplanation(true)}>
          {explanationBusy && <span className="btn-spinner" aria-hidden="true" />}
          {explanationBusy ? "正在以评审专家视角生成解读…" : explanation ? "重新生成解释" : "生成模型解释"}
        </button>
      </div>
    </div>
    {activeRef && (
      <div className="ev-ref-drawer" id="ev-ref-drawer" ref={drawerRef} role="region" aria-label="证据核验详情">
        <div className="ev-ref-drawer-head">
          <strong>
            <span className="ev-ref-badge">{activeRef.ref}</span>
            {activeRef.kind} · {activeRef.title}
          </strong>
          <button type="button" className="sr-clear-filter" onClick={() => setActiveRef(null)}>关闭</button>
        </div>
        {activeRef.score != null && <p className="ev-ref-score">核定分值：<strong>{activeRef.score}</strong></p>}
        <p className="ev-ref-detail">{activeRef.detail}</p>
      </div>
    )}
    {explanationBusy && !explanation && (
      <div className="diagnosis-loading" role="status" aria-live="polite">
        正在结合四维得分、科研成果与预警节点生成培养诊断报告…
      </div>
    )}
    {explanation && (parsedDiagnosis ? (
      <div>
        {parsedDiagnosis.preamble && <p className="diagnosis-preamble">{parsedDiagnosis.preamble}</p>}
        <div className="diagnosis-grid" role="list" aria-label="培养诊断维度卡片">
          {parsedDiagnosis.sections.map(({ spec, body }) => {
            const evMap = entry?.evidenceIndex ?? {};
            const parts = body.split(/(\b(?:M|R|T|K)\d+\b)/g);
            return (
              <article
                key={spec.key}
                role="listitem"
                aria-label={spec.title}
                className={`diagnosis-card diagnosis-card--${spec.key}`}
              >
                <strong><span>{spec.index}</span>{spec.title}</strong>
                <p>
                  {parts.map((part, idx) => {
                    const hit = evMap[part];
                    if (!hit) return <span key={idx}>{part}</span>;
                    const isKb = part.startsWith("K");
                    return (
                      <button
                        key={idx}
                        type="button"
                        className={isKb ? "ev-ref-chip ev-ref-chip--kb" : "ev-ref-chip"}
                        title={`点击核验 ${hit.kind}：${hit.title}`}
                        aria-expanded={activeRef?.ref === part}
                        aria-controls="ev-ref-drawer"
                        onClick={() => setActiveRef(hit)}
                      >
                        {isKb ? `《${hit.title}》` : part}
                      </button>
                    );
                  })}
                </p>
              </article>
            );
          })}
        </div>
      </div>
    ) : (
      <div className="expert-explanation-box">
        {sanitizeExplanation(explanation)}
      </div>
    ))}
    {explanationError && (
      <p role="alert" className="error" style={{ overflowWrap: "anywhere" }}>
        {explanationError}
        {needsModelKeyHint(explanationError) ? `（${MODEL_CREDENTIAL_HINT}）` : ""}
      </p>
    )}
    {portrait.review_can_write && <ValidatedForm onSubmit={event => void submitReview(event)}>
      <label>复核判断<select name="decision">
        <option>建议列为候选</option><option>不建议列为候选</option><option>待补充材料</option>
      </select></label>
      <label>复核理由<textarea name="reason" required maxLength={2000} /></label>
      <button disabled={reviewBusy}>
        {reviewBusy && <span className="btn-spinner" aria-hidden="true" />}
        保存专家复核
      </button>
    </ValidatedForm>}
    {reviewError && <p role="alert" className="error">{reviewError}</p>}
    {history.length > 0 && <ul className="review-history" aria-label="专家复核历史">{history.map(entry => <li className="review-history-item" key={entry.id}>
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
