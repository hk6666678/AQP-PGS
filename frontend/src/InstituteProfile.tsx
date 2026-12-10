import { useEffect, useState } from "react";

type Scope = "evaluated" | "due";
type Ratio = { numerator: number; denominator: number };
type Stage = {
  stage: string;
  due: number;
  evaluated: Ratio;
  pending: Ratio;
  missing_materials: number;
  candidate: Ratio;
  warning: Ratio;
  overlap: Ratio;
  overlap_students: { id: number; name: string }[];
  score_distribution: (Ratio & { score: number })[];
  tier_distribution?: (Ratio & { tier: string })[];
  tier_students?: TierStudent[];
};
export type TierStudent = { id: number; name: string; total: number | null; tier: string; candidate: boolean; warning: boolean; groups?: { group_id: number; name: string }[] };
const TIERS = [
  { tier: "拔尖学生", label: "拔尖学生", className: "tier-tone--top" },
  { tier: "普通学生", label: "普通学生", className: "tier-tone--normal" },
  { tier: "预警学生", label: "预警学生", className: "tier-tone--warning" },
  { tier: "待补材料", label: "待补材料", className: "tier-tone--pending" },
] as const;
type Profile = { cycle: string | null; scope: Scope; stages: Stage[]; top_threshold: number; warning_threshold: number };

function percent(count: number, total: number) {
  return total ? `${(100 * count / total).toFixed(1)}%` : "—";
}

function ratio({ numerator, denominator }: Ratio) {
  return `${percent(numerator, denominator)} (${numerator}/${denominator})`;
}

type SelectStudent = (id: number) => void;

function StudentChip({ student, onSelect }: { student: TierStudent; onSelect?: SelectStudent }) {
  const notes = [student.candidate && "模型建议列为拔尖候选", student.warning && "已触发培养进度预警"].filter(Boolean);
  return <button type="button" className="tier-chip" disabled={!onSelect}
    title={notes.join("；") || "查看个人画像"} onClick={() => onSelect?.(student.id)}>
    {student.name}<span className="tier-score">{student.total ?? "待补"}</span>
    {student.warning && <span className="tier-alert" aria-label="培养进度预警">⚠</span>}
  </button>;
}
export function InstituteProfile({ onSelectStudent, onStudentsLoaded }: {
  onSelectStudent?: SelectStudent;
  onStudentsLoaded?: (students: TierStudent[]) => void;
} = {}) {
  const [scope, setScope] = useState<Scope>("evaluated");
  const [profile, setProfile] = useState<Profile>();
  const [error, setError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api/evaluation/institute-profile?scope=${scope}`, { signal: request.signal });
        if (!response.ok) {
          throw new Error(response.status === 403 ? "阶段评价查看授权不足。" : "无法加载研究院总体画像。");
        }
        const next: Profile = await response.json();
        if (!request.signal.aborted) {
          setProfile(next);
          onStudentsLoaded?.(next.stages.flatMap(stage => stage.tier_students ?? []));
        }
      } catch (reason) {
        if (!request.signal.aborted) setError(reason instanceof Error ? reason.message : "无法加载研究院总体画像。");
      }
    }
    void load();
    return () => request.abort();
  }, [scope, onStudentsLoaded]);

  const stages = profile?.stages ?? [];
  const students = stages.flatMap(stage => stage.tier_students ?? []);
  const top = profile?.top_threshold ?? 90;
  const warning = profile?.warning_threshold ?? 60;
  const hints = [`≥${top} 分`, `${warning} ≤ 分数 < ${top}`, `<${warning} 分`, "暂缓出分"];
  const tiers = TIERS.map((item, index) => ({
    ...item, hint: hints[index], members: students.filter(student => student.tier === item.tier),
  }));
  const due = stages.reduce((sum, stage) => sum + stage.due, 0);
  const evaluated = stages.reduce((sum, stage) => sum + stage.evaluated.numerator, 0);
  const warnings = stages.reduce((sum, stage) => sum + stage.warning.numerator, 0);
  const selected = scope === "evaluated" ? evaluated : due;
  const scopeLabel = scope === "evaluated" ? "已评" : "应评";

  return <section className="card institute-profile" aria-label="研究院总体画像">
    <div className="institute-banner">
      <div className="institute-heading">
        <div>
          <span className="institute-cycle">模拟口径{profile?.cycle && ` · ${profile.cycle}`}</span>
          <h3>研究院总体画像</h3>
        </div>
        <label>统计范围 <select value={scope} onChange={(event) => {
          setScope(event.target.value === "due" ? "due" : "evaluated");
          setProfile(undefined);
          setError("");
        }}>
          <option value="evaluated">仅看已评</option>
          <option value="due">全部应评</option>
        </select></label>
        <a className="diagnosis-export-btn" href={`/api/evaluation/institute-profile/export.xlsx?scope=${scope}`} download>导出 Excel</a>
      </div>
      {stages.length > 0 && <dl className="institute-metrics">
        <div><dt>覆盖人数</dt><dd>{due}<small>人</small></dd><dd>本期已评 {evaluated} 人</dd></div>
        <div><dt>拔尖占比</dt><dd>{students.length ? percent(tiers[0].members.length, due) : "—"}</dd><dd>占全部应评学生</dd></div>
        <div><dt>培养进度预警</dt><dd>{warnings}<small>人</small></dd><dd>占{scopeLabel} {selected} 人的 {percent(warnings, selected)}</dd></div>
        <div><dt>阶段覆盖</dt><dd>{stages.length}<small>个阶段</small></dd><dd>本期有应评学生的阶段</dd></div>
      </dl>}
    </div>
    <div className="institute-body">
      {error && <p role="alert">{error}</p>}
      {!error && !profile && <p role="status">正在加载总体画像…</p>}
      {profile && !stages.length && <p>当前没有可查看的应评学生。</p>}
      {students.length > 0 && <section aria-label="本期四类典型分布">
        <div className="institute-section-title"><h4>人才分档结构</h4><span>全部应评 · {due} 人</span></div>
        <div className="institute-band" aria-hidden="true">
          {tiers.map(item => <span key={item.tier} className={item.className} style={{ flexGrow: item.members.length }} />)}
        </div>
        <div className="institute-legend">{tiers.map(item => <span key={item.tier} className={item.className}>
          <i aria-hidden="true" />{item.label} <b>{percent(item.members.length, due)}</b>
        </span>)}</div>
        <div className="tier-kpi-grid">{tiers.map(item => <div key={item.tier} className={`tier-kpi ${item.className}`}>
          <div className="tier-kpi-head"><strong>{item.label}</strong><span>{item.hint}</span></div>
          <div className="tier-kpi-count">{item.members.length}<small>人</small><span>{percent(item.members.length, due)}</span></div>
          <div className="tier-track" aria-hidden="true"><i style={{ width: percent(item.members.length, due) }} /></div>
          <div className="tier-kpi-members">{item.members.length ? item.members.map(student =>
            <StudentChip key={student.id} student={student} onSelect={onSelectStudent} />
          ) : <span>本期暂无</span>}</div>
        </div>)}</div>
        <p className="institute-note">点击姓名查看个人画像。⚠ 表示培养进度预警，可与任一分档并存。</p>
      </section>}
      {stages.length > 0 && <section>
        <div className="institute-section-title"><h4>分阶段统计</h4><span>{stages.length} 个培养阶段</span></div>
        <p className="institute-note">已评率、待评率以应评人数为分母。拔尖候选、培养进度预警及重合比例按当前统计范围计算。</p>
        <div className="institute-table" role="region" aria-label="分阶段统计表" tabIndex={0}>
        <table>
          <thead><tr>
            <th scope="col">培养阶段</th><th scope="col">应评</th><th scope="col">已评</th><th scope="col">待评</th>
            <th scope="col">待补材料</th><th scope="col">拔尖候选</th><th scope="col">培养进度预警</th>
            <th scope="col">重合名单</th><th scope="col">分档分布</th>
          </tr></thead>
          <tbody>{stages.map(stage => <tr key={stage.stage}>
            <th scope="row">{stage.stage}</th>
            <td>{stage.due}</td>
            <td>{ratio(stage.evaluated)}</td>
            <td>{ratio(stage.pending)}</td>
            <td>{stage.missing_materials}</td>
            <td>{ratio(stage.candidate)}</td>
            <td>{ratio(stage.warning)}</td>
            <td>{ratio(stage.overlap)}
              {stage.overlap_students.length > 0 && <ul>
                {stage.overlap_students.map(student => <li key={student.id}>{student.name}</li>)}
              </ul>}
            </td>
            <td>{stage.tier_distribution && stage.tier_distribution.length > 0 ? (
              <ul>
                {stage.tier_distribution.map(tier => <li key={tier.tier}>{tier.tier} · {ratio(tier)}</li>)}
              </ul>
            ) : stage.score_distribution.length === 0 ? "暂无分数" : <ul>
              {stage.score_distribution.map(bucket => <li key={bucket.score}>{bucket.score} 分 · {ratio(bucket)}</li>)}
            </ul>}</td>
          </tr>)}</tbody>
        </table>
      </div>
        {stages.some(stage => stage.tier_students?.length) && <div className="stage-rosters">
          <h4>各阶段名单</h4>
          {stages.map(stage => <details key={stage.stage}>
            <summary>{stage.stage}<span>{stage.due} 人应评 · {stage.evaluated.numerator} 人已评</span></summary>
            <div className="tier-kpi-members">{stage.tier_students?.map(student =>
              <StudentChip key={student.id} student={student} onSelect={onSelectStudent} />
            )}</div>
          </details>)}
        </div>}
      </section>}
    </div>
  </section>;
}
