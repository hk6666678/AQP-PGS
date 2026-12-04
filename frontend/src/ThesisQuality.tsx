import { useEffect, useState } from "react";
import { CandidatePanel } from "./CandidatePanel";
import { ComparisonPanel } from "./ComparisonPanel";

type PaperOption = {
  id: number;
  title: string;
  version: number;
  major: string;
  level?: string;
  status: string;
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

const ROLE_OPTIONS = [
  {
    key: "standard",
    label: "标准盲审专家（默认）",
    desc: "按五维量表客观打分并给出模拟答辩结论，供学生画像引用",
  },
  {
    key: "strict",
    label: "严格外审专家（挑刺模式）",
    desc: "重点质询创新增量、方法漏洞与实验充分性，深挖必须修改的硬伤",
  },
  {
    key: "mentor",
    label: "导师预审指导",
    desc: "梳理修改优先级、具体改法与复核验收标准，适合师生谈话",
  },
] as const;

function verdictTone(verdict?: string): "ok" | "warn" | "muted" {
  if (verdict === "同意答辩") return "ok";
  if (verdict === "大修重审") return "warn";
  return "muted";
}

function ThesisBlindReviewWorkbench({ csrf }: { csrf: string }) {
  const [papers, setPapers] = useState<PaperOption[]>([]);
  const [paperId, setPaperId] = useState<number>(0);
  const [role, setRole] = useState<string>("standard");
  const [history, setHistory] = useState<ThesisReviewRecord[]>([]);
  const [selectedReviewId, setSelectedReviewId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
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

  useEffect(() => {
    if (!paperId) return;
    setError("");
    void (async () => {
      try {
        const res = await fetch(`/api/papers/${paperId}/thesis-review`);
        if (!res.ok) {
          setHistory([]);
          setSelectedReviewId(null);
          return;
        }
        const data = await res.json();
        const items = (data.items ?? []) as ThesisReviewRecord[];
        setHistory(items);
        setSelectedReviewId(items[0]?.id ?? null);
      } catch {
        setHistory([]);
        setSelectedReviewId(null);
      }
    })();
  }, [paperId]);

  const currentPaper = papers.find((p) => p.id === paperId) ?? null;
  const activeReview =
    history.find((h) => h.id === selectedReviewId) ?? history[0] ?? null;

  async function runBlindReview() {
    if (!paperId || busy) return;
    setBusy(true);
    setError("");
    try {
      const res = await fetch(
        `/api/papers/${paperId}/thesis-review?role=${encodeURIComponent(role)}`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": csrf },
        },
      );
      const data = await res.json();
      if (!res.ok) {
        throw Error(typeof data.detail === "string" ? data.detail : "模型盲审失败");
      }
      const next = data as ThesisReviewRecord;
      setHistory((prev) => [next, ...prev.filter((r) => r.id !== next.id)]);
      setSelectedReviewId(next.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "模型盲审失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card tq-workbench" aria-label="大模型学位论文盲审工作台">
      <div className="sr-card-head">
        <div>
          <h3>大模型学位论文双盲评审工作台</h3>
          <p className="sr-muted-note">
            选定学位论文与评审专家角色，一键生成五维百分制盲审意见书（带 PDF 原文页码定位）
          </p>
        </div>
        {currentPaper && (
          <a
            className="diagnosis-export-btn"
            href={`/api/papers/${currentPaper.id}/file`}
            target="_blank"
            rel="noreferrer"
          >
            查看论文 PDF 原文
          </a>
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
                {p.title} · 版本 {p.version} · {p.major}
                {p.level ? `（${p.level}）` : ""}
              </option>
            ))}
          </select>
        </label>

        <label className="tq-field">
          <span>大模型评审角色</span>
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            {ROLE_OPTIONS.map((opt) => (
              <option key={opt.key} value={opt.key}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>

        <button
          type="button"
          className="tq-run-btn"
          disabled={!paperId || busy}
          onClick={() => void runBlindReview()}
        >
          {busy ? "正在以专家视角盲审论文…" : "开始模型盲审"}
        </button>
      </div>

      <p className="sr-muted-note">
        当前视角说明：{ROLE_OPTIONS.find((r) => r.key === role)?.desc}
      </p>

      {error && <p role="alert">{error}</p>}

      {history.length > 1 && (
        <div className="tq-history-bar">
          <span>历史盲审记录（{history.length} 次）：</span>
          {history.slice(0, 6).map((rec) => (
            <button
              key={rec.id}
              type="button"
              className={`tq-history-pill${activeReview?.id === rec.id ? " is-active" : ""}`}
              onClick={() => setSelectedReviewId(rec.id)}
            >
              {rec.review_role_label ?? "标准盲审"} ·{" "}
              {rec.overall_score != null ? `${rec.overall_score}分` : "待核"}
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
                      href={`/api/papers/${paperId}/file#page=${item.evidence.page}`}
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
          当前论文暂无模型盲审记录，请选择评审角色后点击「开始模型盲审」。
        </p>
      )}
    </section>
  );
}

export function ThesisQuality({ csrf }: { csrf: string }) {
  const [fresh, setFresh] = useState<{ id: number; key: number }>({
    id: 0,
    key: 0,
  });
  return (
    <div className="cockpit-stage-enter">
      <ThesisBlindReviewWorkbench csrf={csrf} />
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
