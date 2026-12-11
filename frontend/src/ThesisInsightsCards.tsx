import { apiErrorMessage } from "./api";
import { useEffect, useRef, useState } from "react";

type GroupAbility = {
  rank: number;
  group_id: number;
  group_number: string;
  group_name: string;
  college: string;
  major: string;
  student_count: number;
  reviewed_count: number;
  mean_blind_score: number | null;
  excellent_rate: number | null;
  ability_index: number;
  potential_tag: string;
  students: { student_id: number; name: string; student_number: string; level: string; blind_score: number | null }[];
};

type ComprehensiveResult = {
  version_id: number;
  title: string;
  student_name: string | null;
  published_papers: { title: string; journal: string; year: string; citations: number | null }[];
  patents: string[];
  related_literature: { title: string; year: number | null; cited_by_count: number; source: string }[];
  rag_standards: { title: string; content: string }[];
  evaluation: {
    overall_score?: number;
    verdict?: string;
    summary?: string;
    dimensions?: { name: string; score: number; comment: string }[];
  };
};

export function MentorGroupBlindAbilityCard() {
  const [items, setItems] = useState<GroupAbility[]>([]);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/thesis-insights/mentor-groups");
        if (!res.ok) {
          setError("导师组能力数据加载失败，请稍后重试。");
          return;
        }
        const data = await res.json();
        setItems(data.items ?? []);
      } catch {
        setError("导师组能力数据加载失败，请检查网络后重试。");
      }
    })();
  }, []);

  if (!items.length) {
    return error ? (
      <section className="card" style={{ marginTop: 14 }}>
        <p role="alert" className="sr-muted-note" style={{ color: "#a33" }}>
          {error}
        </p>
      </section>
    ) : null;
  }

  return (
    <section className="card" style={{ marginTop: 14 }} aria-label="盲审反推导师组学术能力与学生发展潜力">
      <div className="sr-card-head">
        <div>
          <h3>盲审反推导师组学术能力与在读生发展潜力</h3>
          <p className="sr-muted-note">
            汇总各导师组历次盲审均分与优良率，合成导师组学术能力指数，用于评估该导师组在读学生的发展潜力。
          </p>
        </div>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>排名</th>
              <th>导师课题组</th>
              <th>在读 / 已盲审</th>
              <th>盲审均分</th>
              <th>优良率（≥85）</th>
              <th>学术能力指数</th>
              <th>发展潜力判定</th>
            </tr>
          </thead>
          <tbody>
            {items.map((g) => (
              <tr key={g.group_id}>
                <td className="sr-num"><strong>#{g.rank}</strong></td>
                <td>
                  <button type="button" aria-expanded={expanded === g.group_id}
                    onClick={() => setExpanded(expanded === g.group_id ? null : g.group_id)}>
                    {g.group_name}
                  </button>
                  <div className="sr-muted-note">{g.college} · {g.major}</div>
                </td>
                <td className="sr-num">{g.student_count} / {g.reviewed_count}</td>
                <td className="sr-num">{g.mean_blind_score != null ? g.mean_blind_score : "—"}</td>
                <td className="sr-num">{g.excellent_rate != null ? `${g.excellent_rate}%` : "—"}</td>
                <td className="sr-num"><strong>{g.ability_index}</strong></td>
                <td>
                  <span className={g.ability_index >= 86 ? "sr-badge sr-badge--ok" : g.ability_index >= 78 ? "sr-badge sr-badge--muted" : "sr-badge sr-badge--warn"}>
                    {g.potential_tag}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {expanded != null && (() => {
        const grp = items.find((x) => x.group_id === expanded);
        if (!grp) return null;
        return (
          <div className="ev-ref-drawer" style={{ marginTop: 10 }}>
            <strong>{grp.group_name} · 组内学生分布（{grp.students.length} 人）</strong>
            <div className="cw-feature-chips" style={{ marginTop: 8 }}>
              {grp.students.map((s) => (
                <span key={s.student_id} className="cw-feature-chip">
                  {s.name}（{s.level}）· 盲审 {s.blind_score ?? "待评"}
                </span>
              ))}
            </div>
          </div>
        );
      })()}
    </section>
  );
}

function normalizeComprehensiveResult(raw: unknown): ComprehensiveResult | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const evaluationRaw = obj.evaluation;
  if (!evaluationRaw || typeof evaluationRaw !== "object" || Array.isArray(evaluationRaw)) {
    return null;
  }
  const ev = evaluationRaw as Record<string, unknown>;
  let dimensions: NonNullable<ComprehensiveResult["evaluation"]["dimensions"]> = [];
  if (ev.dimensions !== undefined && ev.dimensions !== null) {
    if (!Array.isArray(ev.dimensions)) return null;
    dimensions = [];
    for (const item of ev.dimensions) {
      if (!item || typeof item !== "object" || Array.isArray(item)) return null;
      const d = item as Record<string, unknown>;
      const name = typeof d.name === "string" ? d.name.trim() : "";
      if (!name) return null;
      const score = typeof d.score === "number" && Number.isFinite(d.score) ? d.score : 0;
      const comment = typeof d.comment === "string" ? d.comment : "";
      dimensions.push({ name, score, comment });
    }
  }
  return {
    ...(obj as ComprehensiveResult),
    published_papers: Array.isArray(obj.published_papers) ? obj.published_papers : [],
    patents: Array.isArray(obj.patents) ? obj.patents : [],
    related_literature: Array.isArray(obj.related_literature) ? obj.related_literature : [],
    evaluation: {
      overall_score: typeof ev.overall_score === "number" && Number.isFinite(ev.overall_score) ? ev.overall_score : undefined,
      verdict: typeof ev.verdict === "string" ? ev.verdict : undefined,
      summary: typeof ev.summary === "string" ? ev.summary : "",
      dimensions,
    },
  };
}

export function ComprehensiveThesisEvalCard({
  paperId,
  csrf,
}: {
  paperId: number;
  csrf: string;
}) {
  const [data, setData] = useState<ComprehensiveResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    reqSeqRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setData(null);
    setError("");
    setBusy(false);
    return () => {
      reqSeqRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [paperId]);

  async function runComprehensive() {
    if (!paperId || busy) return;
    const reqPaperId = paperId;
    const reqSeq = ++reqSeqRef.current;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setError("");
    try {
      const res = await fetch(`/api/thesis-insights/comprehensive-review/${reqPaperId}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        signal: controller.signal,
      });
      const json = await res.json();
      if (controller.signal.aborted || reqSeq !== reqSeqRef.current) return;
      if (!res.ok) throw Error(apiErrorMessage(res.status, json.detail, "综合评价失败"));
      const normalized = normalizeComprehensiveResult(json);
      if (!normalized) throw Error("综合评价返回数据格式异常，请稍后重试");
      setData(normalized);
    } catch (err) {
      if (controller.signal.aborted || reqSeq !== reqSeqRef.current) return;
      setError(err instanceof Error ? err.message : "综合评价失败");
    } finally {
      if (reqSeq === reqSeqRef.current) {
        if (abortRef.current === controller) abortRef.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <section className="card" style={{ marginTop: 14 }} aria-label="多源综合学位论文质量评价">
      <div className="sr-card-head">
        <div>
          <h3>多源综合学位论文质量评价（小论文 + 专利 + 同主题文献 + 知识库 RAG）</h3>
          <p className="sr-muted-note">
            自动关联该生已发表论文与专利，检索 OpenAlex 同主题高引文献与知识库评阅标准，从科学问题、创新点、撰写质量、成果支撑度四维综合评价。
          </p>
        </div>
        <button type="button" disabled={!paperId || busy} onClick={() => void runComprehensive()}>
          {busy ? "正在检索文献并综合评价…" : "生成多源综合评价"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data && (
        <div className="tq-report">
          <div className="tq-report-hero">
            <div className="tq-verdict-row">
              <strong className="tq-score-num">{data.evaluation.overall_score ?? "—"}</strong>
              <span className="sr-badge sr-badge--ok">{data.evaluation.verdict ?? "综合评价"}</span>
              <span className="sr-pill">已发表论文 {data.published_papers.length} 篇</span>
              <span className="sr-pill">专利 {data.patents.length} 项</span>
              <span className="sr-pill">OpenAlex 对照文献 {data.related_literature.length} 篇</span>
            </div>
            <p className="tq-summary">{data.evaluation.summary}</p>
          </div>

          {data.evaluation.dimensions && data.evaluation.dimensions.length > 0 && (
            <div className="tq-dims">
              {data.evaluation.dimensions.map((d) => (
                <div key={d.name} className="tq-dim-card">
                  <div className="tq-dim-head">
                    <strong>{d.name}</strong>
                    <span className="sr-pill">{d.score} 分</span>
                  </div>
                  <p className="tq-dim-comment">{d.comment}</p>
                </div>
              ))}
            </div>
          )}

          {data.related_literature.length > 0 && (
            <div className="tq-list-box">
              <h5>OpenAlex 同主题高引对照文献</h5>
              <ul>
                {data.related_literature.map((lit, i) => (
                  <li key={i}>
                    {lit.title}（{lit.year ?? "—"}，被引 {lit.cited_by_count} 次）
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
