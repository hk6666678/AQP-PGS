import { useEffect, useState } from "react";

type StudentOption = { id: number; research_id: string; name?: string; student_number?: string; data: { 专业?: string } };

type ProcessInsight = {
  student: { id: number; name: string; student_number: string; college: string; major: string; level: string; entry_year: number };
  stage: string;
  total: number | null;
  risk_level: string;
  warnings: string[];
  top_signals: string[];
  timeline: { date: string; type: string; title: string; status: string }[];
  attributions: {
    factor: string;
    student_score: number;
    cohort_mean: number;
    delta: number;
    weight: number;
    weighted_delta: number;
    direction: string;
  }[];
};

export function StudentProcessInsightsCard({ mode }: { mode: "process" | "attribution" }) {
  const [students, setStudents] = useState<StudentOption[]>([]);
  const [studentId, setStudentId] = useState<number>(0);
  const [data, setData] = useState<ProcessInsight | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/students?limit=200&offset=0");
        if (!res.ok) {
          setError("学生名单加载失败，请刷新页面重试。");
          return;
        }
        const json = await res.json();
        const list = (json.items ?? []) as StudentOption[];
        setStudents(list);
        if (list[0]) setStudentId(list[0].id);
      } catch {
        setError("学生名单加载失败，请检查网络后重试。");
      }
    })();
  }, []);

  useEffect(() => {
    if (!studentId) return;
    const controller = new AbortController();
    setData(null);
    setError("");
    void (async () => {
      try {
        const res = await fetch(`/api/process-insights/students/${studentId}`, { signal: controller.signal });
        if (!res.ok) throw Error();
        const insight = await res.json();
        if (!controller.signal.aborted) setData(insight);
      } catch {
        if (!controller.signal.aborted) setError("学生培养详情加载失败，请重新选择或刷新页面。");
      }
    })();
    return () => controller.abort();
  }, [studentId]);

  return (
    <section className="card" style={{ marginTop: 14 }} aria-label={mode === "process" ? "单生培养过程监测" : "个体培养过程质量归因"}>
      <div className="sr-card-head">
        <div>
          <h3>{mode === "process" ? "单生培养过程监测（异常预警 + 拔尖性识别明示）" : "个体培养过程质量归因分析（对比同届均值）"}</h3>
          <p className="sr-muted-note">
            {mode === "process"
              ? "选择任意研究生，查看入学→课程→节点→科研全周期轨迹，明示异常预警与拔尖信号。"
              : "选择任意研究生，拆解各培养影响因素相对同届均值的拉高与拖累贡献。"}
          </p>
        </div>
        <select
          aria-label="选择研究生"
          value={studentId || ""}
          onChange={(e) => setStudentId(Number(e.target.value))}
          style={{ minWidth: 240, margin: 0 }}
        >
          {students.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name && s.student_number ? `${s.name}（${s.student_number}）` : s.research_id}{s.data?.专业 && ` · ${s.data.专业}`}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <p role="alert" className="sr-muted-note" style={{ color: "#a33" }}>
          {error}
        </p>
      )}

      {data && mode === "process" && (
        <div>
          <div className="sr-two-col" style={{ marginBottom: 14 }}>
            <div className="tq-list-box tq-list-box--warn">
              <h5>异常预警明示 · <span className={data.warnings.length ? "sr-badge sr-badge--warn" : "sr-badge sr-badge--ok"}>{data.risk_level}</span></h5>
              {data.warnings.length > 0 ? (
                <ul>{data.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
              ) : (
                <p className="sr-muted-note">当前无课程挂科、节点逾期或低分预警。</p>
              )}
            </div>
            <div className="tq-list-box">
              <h5>拔尖性识别明示</h5>
              {data.top_signals.length > 0 ? (
                <ul>{data.top_signals.map((t, i) => <li key={i}>{t}</li>)}</ul>
              ) : (
                <p className="sr-muted-note">当前暂未触发拔尖信号，可结合科研产出与阶段进展持续培育。</p>
              )}
            </div>
          </div>

          <h4>全周期培养轨迹时间轴</h4>
          <div className="iw-checks">
            {data.timeline.map((ev, i) => (
              <div key={i} className="iw-check-row">
                <div>
                  <span className="sr-pill" style={{ marginRight: 8 }}>{ev.date || "—"}</span>
                  <strong>{ev.type}</strong> · {ev.title}
                </div>
                <span className={ev.status === "warning" ? "sr-badge sr-badge--warn" : ev.status === "top" || ev.status === "ok" ? "sr-badge sr-badge--ok" : "sr-badge sr-badge--muted"}>
                  {ev.status === "warning" ? "异常预警" : ev.status === "top" ? "拔尖亮点" : "正常"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {data && mode === "attribution" && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>培养质量影响因子</th>
                <th>该生得分</th>
                <th>同届均值</th>
                <th>分差</th>
                <th>权重</th>
                <th>加权归因贡献</th>
                <th>判定</th>
              </tr>
            </thead>
            <tbody>
              {data.attributions.map((a) => (
                <tr key={a.factor}>
                  <td><strong>{a.factor}</strong></td>
                  <td className="sr-num"><strong>{a.student_score}</strong></td>
                  <td className="sr-num">{a.cohort_mean}</td>
                  <td className="sr-num" style={{ color: a.delta >= 0 ? "#0E5C46" : "#C15F3C" }}>
                    {a.delta >= 0 ? `+${a.delta}` : a.delta}
                  </td>
                  <td className="sr-num">{a.weight}%</td>
                  <td className="sr-num">
                    <strong>{a.weighted_delta >= 0 ? `+${a.weighted_delta}` : a.weighted_delta}</strong>
                  </td>
                  <td>
                    <span className={a.delta >= 0 ? "sr-badge sr-badge--ok" : "sr-badge sr-badge--warn"}>
                      {a.direction}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
