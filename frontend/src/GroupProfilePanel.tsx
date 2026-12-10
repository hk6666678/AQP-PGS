import { useEffect, useState } from "react";
import { responseError } from "./api";

const dimensions = {
  mentor_score: "导师组实力",
  course_mean: "课程均分",
  progress_score: "培养进展",
  research_score: "科研成果",
  thesis_score: "学位论文",
};
type Means = Record<keyof typeof dimensions, number | null>;
type GroupStudent = { student_id: number; name: string; research_id: string; stage: string; tier: string; total: number | null; risk_level: string; warning_triggered: boolean; triclass_label: string | null };
type Group = {
  group_id: number;
  group_number: string;
  group_name: string;
  college: string;
  major: string;
  mentors: { id: number; name: string }[];
  student_count: number;
  evaluated_count: number;
  mean_total_score: number | null;
  top_rate: number;
  warning_rate: number;
  group_tier_label: string;
  dim_means: Means;
  tier_counts: { top: number; normal: number; warning: number; pending: number };
  blind_ability: { mean_blind_score: number | null; ability_index: number; reviewed_count: number; potential_tag: string; blind_restricted: boolean };
  research_summary: { avg_research_score: number | null; per_capita_top_journal: number; avg_citations: number; restricted_categories: string[] };
  process_risk: { risk_high_count: number; risk_medium_count: number; overdue_student_count: number };
  triclass_distribution: { model_available: boolean; counts: Record<string, number>; disagreement_count: number };
  students: GroupStudent[];
};
export type GroupProfile = {
  scope_notice: string;
  cycle: string | null;
  summary: { group_count: number; total_students: number; evaluated_students: number; highest_ability_group: string | null; attention_group_count: number };
  institute_benchmark: { dim_means: Means; top_rate: number };
  items: Group[];
};

const sorts = {
  total: { label: "按综合均分", value: (group: Group) => group.mean_total_score ?? -1 },
  top: { label: "按拔尖率", value: (group: Group) => group.top_rate },
  blind: { label: "按盲审能力指数", value: (group: Group) => group.blind_ability.ability_index },
  research: { label: "按人均科研分", value: (group: Group) => group.research_summary.avg_research_score ?? -1 },
};

function Radar({ group, benchmark }: { group: Means; benchmark: Means }) {
  const axes = Object.entries(dimensions) as [keyof Means, string][];
  function point(index: number, distance: number) {
    const angle = index * 2 * Math.PI / axes.length - Math.PI / 2;
    return [180 + Math.cos(angle) * distance, 135 + Math.sin(angle) * distance];
  }
  function series(values: Means, color: string, dashed: boolean) {
    return axes.map(([key], index) => {
      const value = values[key];
      const next = (index + 1) % axes.length;
      const nextValue = values[axes[next][0]];
      if (value == null) return null;
      const [x, y] = point(index, value * 0.86);
      const [nx, ny] = point(next, (nextValue ?? 0) * 0.86);
      return <g key={key}>
        {nextValue != null ? <line x1={x} y1={y} x2={nx} y2={ny} stroke={color} strokeWidth={2.5} strokeDasharray={dashed ? "5 4" : undefined} /> : null}
        <circle cx={x} cy={y} r={3} fill={color}><title>{dimensions[key]} {value}</title></circle>
      </g>;
    });
  }
  return <figure className="group-radar">
    <svg viewBox="0 0 360 258" role="img" aria-label="课题组五维能力对比雷达图">
      {[25, 50, 75, 100].map(level => <polygon key={level} points={axes.map((_, i) => point(i, level * 0.86).join(",")).join(" ")} fill="none" stroke="#cbd5e1" />)}
      {axes.map(([, label], index) => {
        const [x, y] = point(index, 113);
        const [ex, ey] = point(index, 86);
        return <g key={label}><line x1={180} y1={135} x2={ex} y2={ey} stroke="#cbd5e1" /><text x={x} y={y} textAnchor="middle" fontSize="13" fill="currentColor">{label}</text></g>;
      })}
      {axes.every(([key]) => group[key] != null) ? <polygon
        points={axes.map(([key], index) => point(index, (group[key] ?? 0) * 0.86).join(",")).join(" ")}
        fill="#036b65" fillOpacity={0.12}
      /> : null}
      {series(group, "#036b65", false)}
      {series(benchmark, "#576b8a", true)}
    </svg>
    <figcaption>实线为本组均值，虚线为研究院授权样本均值</figcaption>
  </figure>;
}

export function GroupProfilePanel({ groupId, onSelectStudent }: {
  groupId: number | null;
  onSelectStudent: (id: number, name: string) => void;
}) {
  const [scope, setScope] = useState("evaluated");
  const [sort, setSort] = useState<keyof typeof sorts>("total");
  const [profile, setProfile] = useState<GroupProfile>();
  const [selected, setSelected] = useState(groupId);
  const [tier, setTier] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api/evaluation/group-profile?scope=${scope}`, { signal: controller.signal });
        if (!response.ok) throw await responseError(response, "课题组画像读取失败");
        const data: GroupProfile = await response.json();
        if (!controller.signal.aborted) {
          setProfile(data);
        }
      } catch (err) {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "课题组画像读取失败");
      }
    }
    void load();
    return () => controller.abort();
  }, [scope]);

  const groups = [...(profile?.items ?? [])].sort((a, b) => sorts[sort].value(b) - sorts[sort].value(a));
  const group = groups.find(item => item.group_id === selected) ?? groups[0];
  const tierLabels = { top: "拔尖", normal: "普通", warning: "预警", pending: "待补" };
  return <section className="card" aria-label="课题组画像评价">
    <h3>课题组画像评价{profile?.cycle ? <small className="muted"> · {profile.cycle}</small> : null}</h3>
    <div className="evaluation-toolbar-row">
      <label>统计范围<select value={scope} onChange={e => { setScope(e.target.value); setProfile(undefined); setError(""); }}>
        <option value="evaluated">仅看已评</option><option value="due">全部应评</option>
      </select></label>
      <label>排序<select value={sort} onChange={e => setSort(e.target.value as keyof typeof sorts)}>
        {Object.entries(sorts).map(([key, item]) => <option key={key} value={key}>{item.label}</option>)}
      </select></label>
      <a className="diagnosis-export-btn" href={`/api/evaluation/group-profile/export.xlsx?scope=${scope}`} download>导出课题组 Excel</a>
    </div>
    {error ? <p role="alert">{error}</p> : profile ? <>
      <p className="muted">{profile.scope_notice}</p>
      <div className="portrait-summary-strip">
        <span>覆盖 <strong>{profile.summary.group_count}</strong> 个课题组</span>
        <span>已评 <strong>{profile.summary.evaluated_students}/{profile.summary.total_students}</strong> 人</span>
        <span>授权样本拔尖率 <strong>{profile.institute_benchmark.top_rate}%</strong></span>
        <span>最高能力指数 <strong>{profile.summary.highest_ability_group ?? "—"}</strong></span>
        <span>重点关注 <strong>{profile.summary.attention_group_count}</strong> 组</span>
      </div>
      {groups.length ? <div className="evaluation-table"><div className="table-wrap"><table aria-label="课题组排行">
        <thead><tr><th>排名</th><th>课题组</th><th>导师</th><th>在读 / 已评</th><th>均分</th><th>拔尖率</th><th>能力指数</th><th>人均科研分</th><th>人均顶刊</th><th>高 / 中风险</th></tr></thead>
        <tbody>{groups.map((item, index) => <tr key={item.group_id}>
          <td className="num">{index + 1}</td>
          <td><button type="button" aria-pressed={group?.group_id === item.group_id} onClick={() => { setSelected(item.group_id); setTier(""); }}>{item.group_name}</button><br />{item.college} · {item.major}</td>
          <td>{item.mentors.map(mentor => mentor.name).join("、")}</td><td>{item.student_count} / {item.evaluated_count}</td>
          <td>{item.mean_total_score ?? "—"}</td><td>{item.top_rate}%<progress aria-label="拔尖率" value={item.top_rate} max={100} /></td>
          <td>{item.blind_ability.ability_index}</td><td>{item.research_summary.avg_research_score ?? "—"}</td>
          <td>{item.research_summary.per_capita_top_journal}</td><td>{item.process_risk.risk_high_count} / {item.process_risk.risk_medium_count}</td>
        </tr>)}</tbody>
      </table></div></div> : <p>当前授权范围内暂无课题组评价数据。</p>}
      {group ? <section className="portrait-section-card" aria-label="课题组深度画像">
        <h4>{group.group_name} · {group.group_tier_label}</h4>
        <div className="group-detail-grid">
          <Radar group={group.dim_means} benchmark={profile.institute_benchmark.dim_means} />
          <div>
            <h5>分档分布</h5>
            <div className="portrait-stack" aria-hidden="true">{Object.entries(group.tier_counts).map(([key, count], index) =>
              <span key={key} className={`portrait-stack-${[2, 1, 0, 3][index]}`} style={{ flexGrow: count }} />,
            )}</div>
            <p>{Object.entries(tierLabels).map(([key, label]) => `${label} ${group.tier_counts[key as keyof Group["tier_counts"]]}`).join(" · ")}</p>
            <h5>盲审反推能力 · {group.blind_ability.potential_tag}</h5>
            <p>指数 {group.blind_ability.ability_index} · 盲审均分 {group.blind_ability.mean_blind_score ?? "—"} · 已评阅 {group.blind_ability.reviewed_count} 人</p>
            {group.blind_ability.blind_restricted ? <p className="muted">盲审授权受限</p> : null}
            <h5>科研、过程风险与三分类</h5>
            <p>人均顶刊 {group.research_summary.per_capita_top_journal} 篇 · 人均引用 {group.research_summary.avg_citations} 次</p>
            {group.research_summary.restricted_categories.length ? <p className="muted">科研统计按授权范围汇总</p> : null}
            <p>逾期 {group.process_risk.overdue_student_count} 人 · 高风险 {group.process_risk.risk_high_count} 人 · 中风险 {group.process_risk.risk_medium_count} 人</p>
            <p>{group.triclass_distribution.model_available
              ? `${Object.entries(group.triclass_distribution.counts).map(([label, count]) => `${label} ${count}`).join(" · ")} · 分歧 ${group.triclass_distribution.disagreement_count}`
              : "暂无生效三分类模型"}</p>
          </div>
        </div>
        <label>组内分档筛选<select value={tier} onChange={e => setTier(e.target.value)}>
          <option value="">全部学生</option><option value="overdue">已触发培养进度预警</option>{["拔尖学生", "普通学生", "预警学生", "待补材料"].map(label => <option key={label}>{label}</option>)}
        </select></label>
        <div className="evaluation-table"><div className="table-wrap"><table aria-label="组内学生拔尖评价清单">
          <thead><tr><th>学生</th><th>阶段</th><th>综合分</th><th>分档</th><th>过程风险</th><th>三分类</th></tr></thead>
          <tbody>{group.students.filter(student => !tier || (tier === "overdue" ? student.warning_triggered : student.tier === tier)).map(student => <tr key={student.student_id}>
            <td><button type="button" onClick={() => onSelectStudent(student.student_id, student.name || student.research_id)}>{student.name || student.research_id}</button></td>
            <td>{student.stage}</td><td>{student.total ?? "—"}</td><td>{student.tier}</td><td>{student.risk_level}</td><td>{student.triclass_label ?? "—"}</td>
          </tr>)}</tbody>
        </table></div></div>
      </section> : null}
    </> : <p role="status">正在读取课题组画像…</p>}
  </section>;
}
