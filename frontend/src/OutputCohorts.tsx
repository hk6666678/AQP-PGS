import { useEffect, useState } from "react";

type CohortRow = {
  research_id: string;
  college: string;
  major: string;
  entry_year: number;
  structure: { leading: number; other: number; missing_order: number; roles: Record<string, number> };
  timing: { enrollment_to_topic: number | null; topic_to_midterm: number | null;
    enrollment_to_submission: number | null; topic_to_output: number | null; first_output_date: string;
    topic_to_first_available_output: number | null };
  outputs: { id: number; title: string; date: string; topic: string; midterm: string; title_similarity?: number | null }[];
};

export function OutputCohorts({ endpoint }: { endpoint: string }) {
  const [rows, setRows] = useState<CohortRow[] | null>(null);
  const [cohort, setCohort] = useState("");
  const [error, setError] = useState(false);
  const groups = new Map<string, CohortRow[]>();
  for (const row of rows ?? []) {
    const label = `${row.entry_year} · ${row.college} · ${row.major}`;
    const group = groups.get(label) ?? [];
    group.push(row);
    groups.set(label, group);
  }
  const labels = [...groups.keys()].sort().reverse();
  const selected = groups.get(cohort || labels[0]) ?? [];
  selected.sort((a, b) => b.outputs.length - a.outputs.length || a.research_id.localeCompare(b.research_id));
  useEffect(() => {
    const controller = new AbortController();
    void fetch(`/api/${endpoint}/cohort`, { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then(({ items }) => setRows(items))
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [endpoint]);
  let rank = 0;
  return (
    <section>
      <h3>同届成果排名与培养阶段</h3>
      <p>按学院、专业和入学年份比较当前类别的有效成果。共同成果按每位参与者各计一次，同数并列，授权范围内无成果的学生计零。阶段比较采用首次有实际日期的选题或中期记录。</p>
      {error ? <p role="alert">分析加载失败。</p> : rows === null ? <p>正在读取</p>
        : labels.length === 0 ? <p>授权范围内暂无学生。</p> : (
          <>
            <label>入学届别
              <select value={cohort || labels[0]} onChange={(e) => setCohort(e.target.value)}>
                {labels.map((label) => <option key={label}>{label}</option>)}
              </select>
            </label>
            <table>
              <thead><tr><th>排名</th><th>研究编号</th><th>成果数</th><th>成果与培养阶段</th><th>参与结构</th><th>关键节点耗时</th></tr></thead>
              <tbody>
                {selected.map((row, i) => {
                  if (i === 0 || selected[i - 1].outputs.length !== row.outputs.length) rank = i + 1;
                  return (
                    <tr key={row.research_id}>
                      <td>{rank}</td><td>{row.research_id}</td><td>{row.outputs.length}</td>
                      <td>{row.outputs.map((output) => (
                        <div key={output.id}>{output.title} · {output.date || "日期缺失"} · 选题 {output.topic} · 中期 {output.midterm}
                          {typeof output.title_similarity === "number" && <span> · 选题标题字面相似度 {output.title_similarity}%</span>}
                        </div>
                      ))}</td>
                      <td>{row.outputs.length ? <>
                        <div>首位或通讯 {row.structure.leading} 项 · 其他 {row.structure.other} 项 · 次序缺失 {row.structure.missing_order} 项</div>
                        <div>按已知角色和次序计算占比 {row.structure.leading + row.structure.other
                          ? `${(100 * row.structure.leading / (row.structure.leading + row.structure.other)).toFixed(1)}%` : "不可计算"}</div>
                        <div>{Object.entries(row.structure.roles).map(([role, count]) => `${role} ${count} 项`).join(" · ")}</div>
                      </> : "暂无记录"}</td>
                      <td>
                        <div>入学至选题 {row.timing.enrollment_to_topic ?? "待核查"}{row.timing.enrollment_to_topic !== null && " 天"}</div>
                        <div>选题至中期 {row.timing.topic_to_midterm ?? "待核查"}{row.timing.topic_to_midterm !== null && " 天"}</div>
                        <div>入学至盲审提交 {row.timing.enrollment_to_submission ?? "待核查"}{row.timing.enrollment_to_submission !== null && " 天"}</div>
                        <div>选题至本类首项成果 {row.timing.topic_to_output ?? "待核查"}{row.timing.topic_to_output !== null && " 天"}</div>
                        <div>选题至四类可见成果中最早一项 {row.timing.topic_to_first_available_output ?? "待核查"}{row.timing.topic_to_first_available_output !== null && " 天"}</div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </>
        )}
    </section>
  );
}
