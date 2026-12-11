import { responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { useEffect, useRef, useState } from "react";
import { StudentProcessInsightsCard } from "./StudentProcessInsightsCard";
import { CollegeSelect } from "./CollegeSelect";

type Result = {
  sample_size: number;
  excluded: number;
  notice?: string;
  factors?: { factor: string; coefficient: number; interval: [number, number] | null; p_value: number | null }[];
  rank_correlations?: { factor: string; rho: number | null }[];
  logistic?: { positive: number; negative: number; notice?: string; factors?: { factor: string; odds_ratio: number }[] };
  midterm_thesis?: {
    sample_size: number; excluded: number; pearson_r: number | null;
    points: { midterm: number; quality: number; paper_version_id: number }[];
  } | null;
};

function MidtermScatter({ points, pearson }: { points: { midterm: number; quality: number; paper_version_id: number }[]; pearson: number | null }) {
  if (!points.length) return null;
  const w = 380;
  const h = 210;
  const padL = 40;
  const padB = 28;
  const padT = 16;
  const padR = 16;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const sx = (v: number) => padL + (Math.max(0, Math.min(100, v)) / 100) * plotW;
  const sy = (v: number) => padT + plotH - (Math.max(0, Math.min(100, v)) / 100) * plotH;
  return (
    <div className="cockpit-radar-card">
      <div className="cockpit-radar-header">
        <span className="cockpit-pulse-dot" aria-hidden="true" />
        <span>中期成绩 × 盲审质量散点分布 {pearson !== null ? `（Pearson r = ${pearson.toFixed(3)}）` : ""}</span>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", maxWidth: 440, height: "auto", display: "block", margin: "0 auto" }} role="img" aria-label="中期成绩与论文盲审质量散点图">
        {[20, 40, 60, 80, 100].map((tick) => (
          <g key={tick}>
            <line x1={padL} y1={sy(tick)} x2={w - padR} y2={sy(tick)} stroke="rgba(56,189,248,0.18)" strokeDasharray="3 3" />
            <text x={padL - 6} y={sy(tick) + 3} fontSize="10" fill="#64748b" textAnchor="end">{tick}</text>
            <text x={sx(tick)} y={h - 8} fontSize="10" fill="#64748b" textAnchor="middle">{tick}</text>
          </g>
        ))}
        <line x1={padL} y1={padT} x2={padL} y2={h - padB} stroke="#94a3b8" strokeWidth="1" />
        <line x1={padL} y1={h - padB} x2={w - padR} y2={h - padB} stroke="#94a3b8" strokeWidth="1" />
        {points.map((pt) => (
          <circle
            key={pt.paper_version_id}
            cx={sx(pt.midterm)}
            cy={sy(pt.quality)}
            r="5"
            fill="#0ea5e9"
            stroke="#0f172a"
            strokeWidth="1.4"
          >
            <title>论文 #{pt.paper_version_id}：中期 {pt.midterm} / 盲审 {pt.quality.toFixed(2)}</title>
          </circle>
        ))}
      </svg>
    </div>
  );
}

export function CultivationFactors() {
  const edited = useRef(false);
  const analysisReqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const [college, setCollege] = useState("");
  const [major, setMajor] = useState("");
  const [entryYear, setEntryYear] = useState("2023");
  const [majorOptions, setMajorOptions] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result>();
  const [discrimination, setDiscrimination] = useState<{ basis: string; excluded: number;
    items: { signal: string; excellent: number; ordinary: number; auc: number | null }[] }>();
  const [discriminationError, setDiscriminationError] = useState(false);

  async function runAnalysis(targetCollege: string, targetMajor: string, targetYear: string) {
    if (!targetCollege.trim() || !targetMajor.trim() || !targetYear.trim()) return;
    const reqId = ++analysisReqRef.current;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const query = new URLSearchParams({
      college: targetCollege.trim(), major: targetMajor.trim(), entry_year: targetYear.trim(),
    });
    setBusy(true);
    setError("");
    setResult(undefined);
    setDiscrimination(undefined);
    setDiscriminationError(false);
    try {
      const response = await fetch(`/api/cultivation/factors?${query}`, { signal: controller.signal });
      if (controller.signal.aborted || reqId !== analysisReqRef.current) return;
      if (!response.ok) throw await responseError(response, "请检查所选范围");
      const body = await response.json();
      if (controller.signal.aborted || reqId !== analysisReqRef.current) return;
      setResult(body);
      try {
        const metrics = await fetch(`/api/cultivation/signal-discrimination?${query}`, { signal: controller.signal });
        if (controller.signal.aborted || reqId !== analysisReqRef.current) return;
        if (!metrics.ok) throw Error();
        const disc = await metrics.json();
        if (controller.signal.aborted || reqId !== analysisReqRef.current) return;
        setDiscrimination(disc);
      } catch {
        if (!controller.signal.aborted && reqId === analysisReqRef.current) setDiscriminationError(true);
      }
    } catch (err) {
      if (!controller.signal.aborted && reqId === analysisReqRef.current) {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (reqId === analysisReqRef.current) {
        if (abortRef.current === controller) abortRef.current = null;
        setBusy(false);
      }
    }
  }

  useEffect(() => {
    let active = true;
    const initController = new AbortController();
    void (async () => {
      try {
        const res = await fetch("/api/students?include_filters=true&limit=1", { signal: initController.signal });
        if (!active || !res.ok) return;
        const data = await res.json();
        if (!active) return;
        const majors: string[] = data.filters?.majors ?? [];
        setMajorOptions(majors);
        const first = data.items?.[0]?.data;
        if (!edited.current && first?.所属学院 && first?.专业 && first?.入学年份) {
          const c = String(first.所属学院);
          const m = String(first.专业);
          const y = String(first.入学年份);
          setCollege(c);
          setMajor(m);
          setEntryYear(y);
          void runAnalysis(c, m, y);
        }
      } catch {
        /* 初始自动分析失败不阻塞手动查询 */
      }
    })();
    return () => {
      active = false;
      initController.abort();
      analysisReqRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, []);

  return (
    <section className="card cockpit-stage-enter">
      <h3>培养影响因素与关联分析</h3>
      <p className="evaluation-subtitle">默认自动加载首批授权届别，查看同届学生的选题、中期成绩与综合评价及论文盲审质量之间的定量关联。</p>
      <ValidatedForm onChange={() => { edited.current = true; }} onSubmit={(event) => {
        event.preventDefault();
        void runAnalysis(college, major, entryYear);
      }}>
        <CollegeSelect label="学院" value={college} onChange={setCollege} required />
        <label>
          专业
          <input name="major" list="factors-major-list" value={major} onChange={(e) => setMajor(e.target.value)} required />
          <datalist id="factors-major-list">
            {majorOptions.map((m) => <option key={m} value={m} />)}
          </datalist>
        </label>
        <label>
          入学年份
          <input name="entry_year" type="number" min="1900" max="2100" value={entryYear} onChange={(e) => setEntryYear(e.target.value)} required />
        </label>
        <button disabled={busy || !college.trim()}>{busy ? "正在计算…" : "分析影响因素"}</button>
      </ValidatedForm>
      {error && <p role="alert">{error}</p>}
      {result && (
        <>
          <div className="cockpit-kpi-strip">
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">有效分析样本</span>
              <strong className="cockpit-kpi-val">{result.sample_size} 人</strong>
              <span className="cockpit-kpi-sub">排除缺项 {result.excluded} 人</span>
            </div>
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">85分达标人数</span>
              <strong className="cockpit-kpi-val">{result.logistic ? `${result.logistic.positive} 人` : "—"}</strong>
              <span className="cockpit-kpi-sub">{result.logistic ? `未达标 ${result.logistic.negative} 人` : "暂无达标对照"}</span>
            </div>
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">中期×盲审 Pearson r</span>
              <strong className="cockpit-kpi-val">{result.midterm_thesis?.pearson_r != null ? result.midterm_thesis.pearson_r.toFixed(3) : "样本不足"}</strong>
              <span className="cockpit-kpi-sub">论文对照样本 {result.midterm_thesis?.sample_size ?? 0} 篇</span>
            </div>
          </div>

          <h3>影响因素分析结果</h3>
          <p className="sample-count">完整样本 <strong>{result.sample_size}</strong> 人 · 排除 <strong>{result.excluded}</strong> 人</p>
          {result.notice && <p>{result.notice}</p>}
          {result.factors && <div className="table-wrap"><table>
            <thead><tr><th>因素</th><th>回归系数</th><th>95% 置信区间</th><th>p 值</th></tr></thead>
            <tbody>{result.factors.map((row) => (
              <tr key={row.factor}><th scope="row">{row.factor}</th>
                <td><strong>{row.coefficient.toFixed(3)}</strong></td>
                <td>{row.interval?.map((value) => value.toFixed(3)).join(" 至 ") ?? "不可估计"}</td>
                <td>{row.p_value?.toPrecision(3) ?? "不可估计"}</td>
              </tr>
            ))}</tbody>
          </table></div>}
          {result.rank_correlations && (
            <p>Spearman 秩相关 · {result.rank_correlations.map(({ factor, rho }) => `${factor} ${rho?.toFixed(3) ?? "不可估计"}`).join(" · ")}</p>
          )}
          {result.logistic && (
            <>
              <h4>85 分模拟达标关联</h4>
              <p>达标 {result.logistic.positive} 人 · 未达标 {result.logistic.negative} 人</p>
              {result.logistic.notice && <p>{result.logistic.notice}</p>}
              {result.logistic.factors && <p>每增加 10 分的优势比 · {result.logistic.factors.map(({ factor, odds_ratio }) => `${factor} ${odds_ratio.toFixed(3)}`).join(" · ")}。采用带 L2 惩罚的 Logistic 回归，仅供探索。</p>}
            </>
          )}
          {result.midterm_thesis && (
            <div className="portrait-section-card">
              <h4>中期成绩与学位论文盲审质量</h4>
              <p>完整样本 {result.midterm_thesis.sample_size} 人 · 排除 {result.midterm_thesis.excluded} 人 · Pearson r {result.midterm_thesis.pearson_r?.toFixed(3) ?? "不可估计"}</p>
              <MidtermScatter points={result.midterm_thesis.points} pearson={result.midterm_thesis.pearson_r} />
              {result.midterm_thesis.points.length > 0 && <details className="task-details">
                <summary>查看散点原始数据明细</summary>
                <table>
                  <thead><tr><th>论文版本</th><th>中期成绩</th><th>盲审质量均分</th></tr></thead>
                  <tbody>{result.midterm_thesis.points.map((point) => (
                    <tr key={point.paper_version_id}><td>#{point.paper_version_id}</td><td>{point.midterm}</td><td>{point.quality.toFixed(2)}</td></tr>
                  ))}</tbody>
                </table>
              </details>}
            </div>
          )}
          <details className="task-details"><summary>识别信号区分度</summary>
            {discriminationError && <p role="alert">区分度暂时无法读取。</p>}
            {discrimination && <>
              <p>{discrimination.basis} · 排除不可见或未标注 {discrimination.excluded} 人</p>
              <table><thead><tr><th>信号</th><th>优秀组</th><th>普通组</th><th>AUC</th></tr></thead>
                <tbody>{discrimination.items.map(row => <tr key={row.signal}>
                  <td>{({ course_pass_ratio: "课程通过率", topic_score: "选题成绩", midterm_score: "中期成绩",
                    outputs_per_student: "成果数", oral_reports: "国际口头报告数" } as Record<string, string>)[row.signal]}</td>
                  <td>{row.excellent}</td><td>{row.ordinary}</td><td>{row.auc ?? "样本不足"}</td>
                </tr>)}</tbody>
              </table>
            </>}
          </details>
          <details className="task-details">
            <summary>计算口径</summary>
            <p>以最近录入的有效百分制选题、中期成绩为自变量，以最新有效且同一规则版本的模拟总分为因变量。系数表示另一因素固定时，成绩每增加一分对应的模拟总分差异。缺分、过时或无权读取的快照不进入计算。区间与 p 值基于线性回归的常规假设，仅用于探索变量关联。</p>
          </details>
        </>
      )}
      <StudentProcessInsightsCard mode="attribution" />
    </section>
  );
}
