import { moduleLabels } from "./MultiSourceSummaryMatrix";
import { EvidenceDetails, evidenceLabel } from "./EvidenceDetails";

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const sourceNames: Record<string, string> = {
  "research-outputs": "论文", patents: "专利", awards: "获奖", conferences: "会议",
};

export function AgentEvidence({ data }: { data: unknown }) {
  if (!record(data)) return <EvidenceDetails data={data} />;
  if (record(data.overall_verdict) && record(data.modules)) {
    return <div className="signal-evidence">
      <p>{String(data.overall_verdict.summary_sentence ?? "")}</p>
      <ul>{Object.entries(data.modules).map(([key, module]) => record(module) &&
        <li key={key}><span className="sr-pill">{moduleLabels[key as keyof typeof moduleLabels] ?? evidenceLabel(key)}</span>{" "}{String(module.headline ?? "")}</li>)}</ul>
      <details><summary>多源指标明细</summary><EvidenceDetails data={data.modules} /></details>
    </div>;
  }
  if (Array.isArray(data.items) && data.items.some(row => record(row) && "group_id" in row)) {
    return <>
      <div className="table-wrap"><table aria-label="课题组排行依据">
        <thead><tr><th>课题组</th><th>授权学生</th><th>拔尖率</th><th>盲审反推指数</th></tr></thead>
        <tbody>{data.items.filter(record).map(row => <tr key={String(row.group_id)}>
          <th>{String(row.group_name)}</th><td>{String(row.student_count)}</td>
          <td>{String(row.top_rate)}%</td><td>{record(row.blind_ability) ? String(row.blind_ability.ability_index ?? "—") : "—"}</td>
        </tr>)}</tbody>
      </table></div>
      <details><summary>课题组指标明细</summary><EvidenceDetails data={data.items} /></details>
    </>;
  }
  if (record(data.model_meta) && record(data.model_meta.metrics)) {
    const model = data.model_meta;
    const metrics = data.model_meta.metrics;
    const calibration = record(model.calibration) ? model.calibration : {};
    return <div className="signal-evidence">
      <div className="signal-metrics">
        <div><span>测试集准确率</span><strong>{typeof metrics.accuracy === "number" ? (metrics.accuracy * 100).toFixed(1) + "%" : "—"}</strong></div>
        <div><span>Brier</span><strong>{String(calibration.brier_score ?? "—")}</strong></div>
        <div><span>ECE</span><strong>{String(calibration.ece ?? "—")}</strong></div>
      </div>
      <EvidenceDetails data={data.summary} />
      <details><summary>验证与推理明细</summary><EvidenceDetails data={{ model_meta: model, predictions: data.predictions }} /></details>
    </div>;
  }
  if (!("peer_outputs" in data)) return <EvidenceDetails data={data} />;
  const { peer_outputs: peer, course_trend: course, ...other } = data;
  return <div className="signal-evidence">
    <section><h4>同届成果对比</h4>
      {record(peer) && typeof peer.count === "number" && typeof peer.peer_median === "number" ? <>
        <div className="signal-metrics">
          <div><span>本人登记成果</span><strong>{peer.count}<small> 项</small></strong></div>
          <div><span>同届同专业中位数</span><strong>{peer.peer_median}<small> 项</small></strong></div>
        </div>
        <p>与中位数相比{peer.count === peer.peer_median ? "持平" : `${peer.count < peer.peer_median ? "少" : "多"} ${Math.abs(peer.count - peer.peer_median)} 项`}
          {typeof peer.peer_count === "number" && ` · 比较范围 ${peer.peer_count} 人`}</p>
        {Array.isArray(peer.sources) && peer.sources.length > 0 && <details><summary>成果来源（{peer.sources.length}）</summary>
          <ul>{peer.sources.map((source, index) => {
            const match = typeof source === "string" && /^\/api\/(research-outputs|patents|awards|conferences)\/(\d+)\/history$/.exec(source);
            return <li key={index}>{match ? <a href={source} target="_blank" rel="noreferrer">{sourceNames[match[1]]}记录 #{match[2]}</a> : <EvidenceDetails data={source} />}</li>;
          })}</ul></details>}
      </> : <EvidenceDetails data={peer} />}
    </section>
    {record(course) && Array.isArray(course.observations) ? <section>
      <h4>课程成绩趋势</h4><p><b>{String(course.signal ?? "")}</b>
        {typeof course.baseline_count === "number" && ` · 基于 ${course.baseline_count} 个历史学期`}
        {Array.isArray(course.limits) && ` · 控制区间 ${course.limits.join(" 至 ")} 分`}</p>
      <div className="signal-terms">{course.observations.map((row, index) => record(row) && typeof row.mean === "number"
        ? <div className="signal-term" key={index}><span>{String(row.term)}</span>
          <i aria-hidden="true"><i style={{width: `${Math.max(0, Math.min(100, row.mean))}%`}} /></i>
          <strong>{row.mean} 分</strong><small>{String(row.records)} 条</small></div>
        : <EvidenceDetails key={index} data={row} />)}</div>
    </section> : course != null && <EvidenceDetails data={course} />}
    {Object.entries(other).map(([key,value]) => <details key={key} open={key === "notice"}>
      <summary>{evidenceLabel(key)}{value == null ? " · 暂无记录" : ""}</summary><EvidenceDetails data={value} />
    </details>)}
  </div>;
}
