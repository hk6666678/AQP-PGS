import { responseError } from "./api";
import { useEffect, useRef, useState } from "react";
import { CandidatePanel } from "./CandidatePanel";
import { ComparisonPanel } from "./ComparisonPanel";
import { ComprehensiveThesisEvalCard, MentorGroupBlindAbilityCard } from "./ThesisInsightsCards";

type PaperOption = {
  id: number;
  // Title and student identity are only returned to accounts holding the papers identity grant.
  title?: string;
  version: number;
  major?: string;
  level?: string;
  status: string;
  student_id?: number;
  student_name?: string | null;
  student_number?: string | null;
};

type ReviewItem = {
  key: string;
  name: string;
  weight: number;
  score: number | null;
  comment: string;
  status: string;
  evidence?: { page?: number; section?: string; quote?: string } | null;
};

type ThesisReviewRecord = {
  id: number;
  created_at?: number;
  status: string;
  model?: string;
  overall_score: number | null;
  summary: string;
  review_role?: string;
  review_role_label?: string;
  degree_level?: string;
  verdict?: string;
  innovations?: string[];
  must_fix?: string[];
  suggestions?: string[];
  items: ReviewItem[];
};

// Only the standard blind review counts toward the portrait thesis score; the backend
// (thesis_review.py) enforces the same rule when reading paper_thesis_reviews.
const ROLE_OPTIONS = [
  {
    key: "standard",
    group: "scored" as RoleGroup,
    label: "标准盲审专家",
    desc: "按五维量表客观打分并给出模拟答辩结论；评阅成功的分数计入该生画像的「学位论文」分",
    action: "开始双盲评阅（计入论文分）",
    busy: "正在双盲评阅论文…",
  },
  {
    key: "strict",
    group: "reference" as RoleGroup,
    label: "严格外审专家",
    desc: "挑刺模式：重点质询创新增量、方法漏洞与实验充分性，深挖必须修改的硬伤；仅供参考，不计入论文分",
    action: "生成严格外审意见（仅供参考）",
    busy: "正在生成严格外审意见…",
  },
  {
    key: "mentor",
    group: "reference" as RoleGroup,
    label: "导师预审指导",
    desc: "梳理修改优先级、具体改法与复核验收标准，适合师生谈话；仅供参考，不计入论文分",
    action: "生成导师预审建议（仅供参考）",
    busy: "正在生成导师预审建议…",
  },
];
type RoleGroup = "scored" | "reference";
const ROLE_GROUPS: { key: RoleGroup; label: string; scored: boolean }[] = [
  { key: "scored", label: "双盲评阅（计入论文分）", scored: true },
  { key: "reference", label: "参考意见（不计分）", scored: false },
];

// A record counts as scored unless it was explicitly produced by a reference-only role.
function isReferenceReview(review: ThesisReviewRecord): boolean {
  return review.review_role === "strict" || review.review_role === "mentor";
}

function paperOptionLabel(p: PaperOption): string {
  const parts: string[] = [];
  if (p.student_name || p.student_number) {
    const name = p.student_name?.trim() || "未登记姓名";
    parts.push(p.student_number ? `${name}（${p.student_number}）` : name);
  }
  parts.push(p.title?.trim() || `论文 #${p.id}（标题未授权）`);
  parts.push(`版本 ${p.version}`);
  if (p.major) parts.push(p.level ? `${p.major}（${p.level}）` : p.major);
  else if (p.level) parts.push(p.level);
  return parts.join(" · ");
}

function verdictTone(verdict?: string): "ok" | "warn" | "muted" {
  if (verdict === "同意答辩") return "ok";
  if (verdict === "大修重审") return "warn";
  return "muted";
}

function ThesisBlindReviewWorkbench({
  csrf,
  onOpenPortrait,
}: {
  csrf: string;
  onOpenPortrait?: (studentId: number) => void;
}) {
  const [papers, setPapers] = useState<PaperOption[]>([]);
  const [paperId, setPaperId] = useState<number>(0);
  const [role, setRole] = useState<string>("standard");
  const [historyState, setHistoryState] = useState<{
    paperId: number;
    items: ThesisReviewRecord[];
  }>({ paperId: 0, items: [] });
  const [selectedReviewId, setSelectedReviewId] = useState<number | null>(null);
  const [busyPaperId, setBusyPaperId] = useState<number | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/papers?limit=200");
        if (!res.ok) return;
        const data = await res.json();
        const list = (data.items ?? []) as PaperOption[];
        setPapers(list);
        const firstReady = list.find((p) => p.status === "succeeded") ?? list[0];
        if (firstReady) setPaperId(firstReady.id);
      } catch {
        // ignore initial load error
      }
    })();
  }, []);

  const historySeqRef = useRef(0);
  const reviewSeqRef = useRef(0);
  const paperIdRef = useRef(paperId);
  paperIdRef.current = paperId;

  useEffect(() => {
    setBusyPaperId(null);
    if (!paperId) {
      setHistoryState({ paperId: 0, items: [] });
      setSelectedReviewId(null);
      return;
    }
    const targetPaperId = paperId;
    const historySeq = ++historySeqRef.current;
    const controller = new AbortController();
    setError("");
    setHistoryState({ paperId: 0, items: [] });
    setSelectedReviewId(null);
    void (async () => {
      try {
        const res = await fetch(`/api/papers/${targetPaperId}/thesis-review`, {
          signal: controller.signal,
        });
        if (controller.signal.aborted || historySeq !== historySeqRef.current || paperIdRef.current !== targetPaperId) return;
        if (!res.ok) {
          setHistoryState((prev) =>
            prev.paperId === targetPaperId ? prev : { paperId: targetPaperId, items: [] },
          );
          return;
        }
        const data = await res.json();
        if (controller.signal.aborted || historySeq !== historySeqRef.current || paperIdRef.current !== targetPaperId) return;
        const items = (data.items ?? []) as ThesisReviewRecord[];
        setHistoryState((prev) => {
          if (prev.paperId !== targetPaperId || prev.items.length === 0) {
            return { paperId: targetPaperId, items };
          }
          const seen = new Set(prev.items.map((r) => r.id));
          return {
            paperId: targetPaperId,
            items: [...prev.items, ...items.filter((r) => !seen.has(r.id))],
          };
        });
        setSelectedReviewId((prev) => prev ?? items[0]?.id ?? null);
      } catch {
        if (!controller.signal.aborted && historySeq === historySeqRef.current && paperIdRef.current === targetPaperId) {
          setHistoryState((prev) =>
            prev.paperId === targetPaperId ? prev : { paperId: targetPaperId, items: [] },
          );
        }
      }
    })();
    return () => {
      historySeqRef.current += 1;
      reviewSeqRef.current += 1;
      controller.abort();
    };
  }, [paperId]);

  const currentPaper = papers.find((p) => p.id === paperId) ?? null;
  const scopedHistory = historyState.paperId === paperId ? historyState.items : [];
  const busy = paperId !== 0 && busyPaperId === paperId;
  const activeReview =
    scopedHistory.find((h) => h.id === selectedReviewId) ?? scopedHistory[0] ?? null;
  const activeRole = ROLE_OPTIONS.find((r) => r.key === role) ?? ROLE_OPTIONS[0];
  const portraitStudentId = currentPaper?.student_id ?? 0;

  async function runBlindReview() {
    if (!paperId || busy) return;
    const targetPaperId = paperId;
    const reviewSeq = ++reviewSeqRef.current;
    setBusyPaperId(targetPaperId);
    setError("");
    try {
      const res = await fetch(
        `/api/papers/${targetPaperId}/thesis-review?role=${encodeURIComponent(role)}`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": csrf },
        },
      );
      if (reviewSeq !== reviewSeqRef.current || paperIdRef.current !== targetPaperId) return;
      if (!res.ok) throw await responseError(res, "模型盲审失败");
      const data = await res.json();
      if (reviewSeq !== reviewSeqRef.current || paperIdRef.current !== targetPaperId) return;
      const next = data as ThesisReviewRecord;
      setHistoryState((prev) => ({
        paperId: targetPaperId,
        items:
          prev.paperId === targetPaperId
            ? [next, ...prev.items.filter((r) => r.id !== next.id)]
            : [next],
      }));
      setSelectedReviewId(next.id);
    } catch (err) {
      if (reviewSeq === reviewSeqRef.current && paperIdRef.current === targetPaperId) {
        setError(err instanceof Error ? err.message : "模型盲审失败");
      }
    } finally {
      setBusyPaperId((prev) =>
        reviewSeq === reviewSeqRef.current && prev === targetPaperId ? null : prev,
      );
    }
  }

  return (
    <section className="card tq-workbench" aria-label="大模型学位论文盲审工作台">
      <div className="sr-card-head">
        <div>
          <h3>大模型学位论文双盲评审工作台</h3>
          <p className="sr-muted-note">
            选定学位论文与评审角色，生成五维百分制评阅意见书（带 PDF 原文页码定位）。标准盲审专家的结果计入论文分；严格外审与导师预审仅供参考。
          </p>
        </div>
        {currentPaper && (
          <a
            className="diagnosis-export-btn"
            href={`/api/papers/${currentPaper.id}/download?inline=true`}
            target="_blank"
            rel="noreferrer"
          >
            查看论文 PDF 原文
          </a>
        )}
      </div>

      <div className="tq-scope-note">
        <div className="tq-scope-text">
          <p>
            此处对论文正文做双盲评阅；如需结合学生课程、中期与科研成果综合评价，请前往学生个人画像。
            {papers.length > 0 && !portraitStudentId && "（当前账号缺少论文涉及学生的身份授权，学生姓名与学号已隐藏，无法跳转个人画像）"}
          </p>
          {/* Native selects clip long labels; repeat the owner and title in full here. */}
          {currentPaper && <p className="tq-scope-paper">当前论文：{paperOptionLabel(currentPaper)}</p>}
        </div>
        {portraitStudentId > 0 && onOpenPortrait && (
          <button
            type="button"
            className="secondary tq-portrait-link"
            onClick={() => onOpenPortrait(portraitStudentId)}
          >
            查看该生「学生个人画像」{currentPaper?.student_name ? `：${currentPaper.student_name}` : ""}
          </button>
        )}
      </div>

      <div className="tq-controls">
        <label className="tq-field tq-field--wide">
          <span>待评学位论文</span>
          <select
            value={paperId || ""}
            onChange={(e) => setPaperId(Number(e.target.value))}
          >
            {papers.map((p) => (
              <option key={p.id} value={p.id}>
                {paperOptionLabel(p)}
              </option>
            ))}
          </select>
        </label>

        <label className="tq-field">
          <span>大模型评审角色</span>
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            {ROLE_GROUPS.map((group) => (
              <optgroup key={group.key} label={group.label}>
                {ROLE_OPTIONS.filter((opt) => opt.group === group.key).map((opt) => (
                  <option key={opt.key} value={opt.key}>
                    {opt.label}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>

        <button
          type="button"
          className={`tq-run-btn${activeRole.group === "reference" ? " tq-run-btn--reference" : ""}`}
          disabled={!paperId || busy}
          onClick={() => void runBlindReview()}
        >
          {busy && <span className="btn-spinner" aria-hidden="true" />}
          {busy ? activeRole.busy : activeRole.action}
        </button>
      </div>

      <div className="tq-role-groups" role="group" aria-label="评阅口径分组">
        {ROLE_GROUPS.map((group) => (
          <div
            key={group.key}
            className={`tq-role-group${activeRole.group === group.key ? " is-active" : ""}`}
          >
            <span className={`sr-badge ${group.scored ? "sr-badge--ok" : "sr-badge--muted"}`}>
              {group.label}
            </span>
            <span>
              {ROLE_OPTIONS.filter((opt) => opt.group === group.key)
                .map((opt) => opt.label)
                .join(" / ")}
            </span>
          </div>
        ))}
      </div>

      <p className="sr-muted-note">
        当前视角（{activeRole.label}）：{activeRole.desc}
      </p>

      {error && <p role="alert" className="error">{error}</p>}

      {scopedHistory.length > 1 && (
        <div className="tq-history-bar">
          <span>历史盲审记录（{scopedHistory.length} 次）：</span>
          {scopedHistory.slice(0, 6).map((rec) => (
            <button
              key={rec.id}
              type="button"
              className={`tq-history-pill${activeReview?.id === rec.id ? " is-active" : ""}`}
              onClick={() => setSelectedReviewId(rec.id)}
            >
              {rec.review_role_label ?? "标准盲审"} ·{" "}
              {rec.overall_score != null ? `${rec.overall_score}分` : "待核"}
              {isReferenceReview(rec) ? " · 不计分" : ""}
            </button>
          ))}
        </div>
      )}

      {activeReview ? (
        <div className="tq-report">
          <div className="tq-report-hero">
            <div>
              <div className="tq-verdict-row">
                <strong className="tq-score-num">
                  {activeReview.overall_score != null
                    ? `${activeReview.overall_score}`
                    : "暂缓出分"}
                </strong>
                <span className={`sr-badge sr-badge--${verdictTone(activeReview.verdict)}`}>
                  {activeReview.verdict ?? (activeReview.overall_score != null && activeReview.overall_score >= 85 ? "同意答辩" : "修改后答辩")}
                </span>
                <span className="sr-pill">{activeReview.review_role_label ?? "标准盲审专家"}</span>
                {activeReview.degree_level && (
                  <span className="sr-pill">{activeReview.degree_level}口径</span>
                )}
                <span
                  className={`sr-badge ${
                    !isReferenceReview(activeReview) &&
                    activeReview.status === "succeeded" &&
                    activeReview.overall_score != null
                      ? "sr-badge--ok"
                      : "sr-badge--muted"
                  }`}
                >
                  {isReferenceReview(activeReview)
                    ? "参考意见 · 不计入论文分"
                    : activeReview.status === "succeeded" && activeReview.overall_score != null
                      ? "双盲评阅 · 计入论文分"
                      : "双盲评阅 · 暂未计分"}
                </span>
              </div>
              <p className="tq-summary">{activeReview.summary}</p>
            </div>
          </div>

          <div className="tq-dims">
            {activeReview.items.map((item) => (
              <div key={item.key} className="tq-dim-card">
                <div className="tq-dim-head">
                  <strong>
                    {item.name}（{item.weight}%）
                  </strong>
                  <span className="sr-pill">
                    {item.score != null ? `${item.score} 分` : item.status}
                  </span>
                </div>
                <p className="tq-dim-comment">{item.comment}</p>
                {item.evidence?.page && (
                  <p className="tq-dim-quote">
                    <a
                      href={`/api/papers/${paperId}/download?inline=true#page=${item.evidence.page}`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      原文第 {item.evidence.page} 页
                    </a>
                    {item.evidence.quote ? `：“${item.evidence.quote}”` : ""}
                  </p>
                )}
              </div>
            ))}
          </div>

          {((activeReview.innovations?.length ?? 0) > 0 ||
            (activeReview.must_fix?.length ?? 0) > 0 ||
            (activeReview.suggestions?.length ?? 0) > 0) && (
            <div className="tq-lists-grid">
              {activeReview.innovations && activeReview.innovations.length > 0 && (
                <div className="tq-list-box">
                  <h5>核心创新点</h5>
                  <ul>
                    {activeReview.innovations.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
              {activeReview.must_fix && activeReview.must_fix.length > 0 && (
                <div className="tq-list-box tq-list-box--warn">
                  <h5>必须修改的硬伤清单</h5>
                  <ul>
                    {activeReview.must_fix.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
              {activeReview.suggestions && activeReview.suggestions.length > 0 && (
                <div className="tq-list-box">
                  <h5>建议修改项</h5>
                  <ul>
                    {activeReview.suggestions.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <p className="sr-empty-line">
          {paperId
            ? `当前论文暂无模型评阅记录，请选择评审角色后点击「${activeRole.action}」。`
            : "当前授权范围内没有可评阅的学位论文，或账号缺少学位论文查看权限。"}
        </p>
      )}
      <ComprehensiveThesisEvalCard paperId={paperId} csrf={csrf} />
      <MentorGroupBlindAbilityCard />
    </section>
  );
}

export function ThesisQuality({
  csrf,
  onOpenPortrait,
}: {
  csrf: string;
  onOpenPortrait?: (studentId: number) => void;
}) {
  const [fresh, setFresh] = useState<{ id: number; key: number }>({
    id: 0,
    key: 0,
  });
  return (
    <div className="cockpit-stage-enter">
      <ThesisBlindReviewWorkbench csrf={csrf} onOpenPortrait={onOpenPortrait} />
      <details className="card tq-advanced">
        <summary>进阶工具：同类论文结构比较与优秀论文候选人工标注</summary>
        <div style={{ marginTop: 14 }}>
          <ComparisonPanel
            csrf={csrf}
            onCreated={(id) => {
              setFresh((prev) => ({ id, key: prev.key + 1 }));
            }}
          />
          <section className="card" aria-label="优秀论文候选推荐">
            <h3>优秀论文候选推荐</h3>
            <CandidatePanel csrf={csrf} freshComparison={fresh} />
          </section>
        </div>
      </details>
    </div>
  );
}
