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
type TierStudent = { id: number; name: string; total: number | null; tier: string; candidate: boolean; warning: boolean };
const TIERS = [
  { tier: "拔尖学生", label: "拔尖学生", hint: "≥90 分", className: "tier-kpi tier-kpi--top" },
  { tier: "普通学生", label: "普通学生", hint: "60–89 分", className: "tier-kpi tier-kpi--normal" },
  { tier: "预警学生", label: "预警学生", hint: "<60 分", className: "tier-kpi tier-kpi--warning" },
  { tier: "待补材料", label: "待补材料", hint: "暂缓出分", className: "tier-kpi tier-kpi--pending" },
] as const;
type Profile = { cycle: string | null; scope: Scope; stages: Stage[] };

function ratio({ numerator, denominator }: Ratio) {
  const percent = denominator ? `${(100 * numerator / denominator).toFixed(1)}%` : "—";
  return `${percent} (${numerator}/${denominator})`;
}

export function InstituteProfile({ onSelectStudent }: { onSelectStudent?: (id: number) => void } = {}) {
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
        if (!request.signal.aborted) setProfile(next);
      } catch (reason) {
        if (!request.signal.aborted) setError(reason instanceof Error ? reason.message : "无法加载研究院总体画像。");
      }
    }
    void load();
    return () => request.abort();
  }, [scope]);

  return <section className="card" aria-label="研究院总体画像">
    <div className="institute-header-bar">
      <div>
        <h3>研究院总体画像 · 本期拔尖/普通/预警/待补</h3>
        <p className="evaluation-subtitle">模拟口径{profile?.cycle && ` · ${profile.cycle}`}</p>
      </div>
      <label>统计范围 <select value={scope} onChange={(event) => {
        setScope(event.target.value === "due" ? "due" : "evaluated");
        setProfile(undefined);
        setError("");
      }}>
        <option value="evaluated">仅看已评</option>
        <option value="due">全部应评</option>
      </select></label>
    </div>
    {error && <p role="alert">{error}</p>}
    {profile && profile.stages.length > 0 && (() => {
      const everyone = profile.stages.flatMap(stage => stage.tier_students ?? []);
      if (everyone.length === 0) return null;
      return <div className="tier-kpi-grid" aria-label="本期四类典型分布">
        {TIERS.map(item => {
          const members = everyone.filter(student => student.tier === item.tier);
          return <div key={item.tier} className={item.className}>
            <div className="tier-kpi-head">
              <span className="tier-kpi-label">{item.label}</span>
              <span className="tier-kpi-hint">{item.hint}</span>
            </div>
            <div className="tier-kpi-count">{members.length}<small> / {everyone.length} 人</small></div>
            <div className="tier-kpi-members">
              {members.length === 0 ? <span className="muted small">本期暂无</span> : members.map(student => (
                <button key={student.id} type="button" className="tier-chip" disabled={!onSelectStudent}
                  title={[student.candidate ? "模型建议列为拔尖候选" : "", student.warning ? "已触发培养进度预警" : ""].filter(Boolean).join("；") || "点击查看个人画像"}
                  onClick={() => onSelectStudent?.(student.id)}>
                  {`${student.name} · ${student.total ?? "待补"}${student.warning ? " ⚠" : ""}`}
                </button>
              ))}
            </div>
          </div>;
        })}
      </div>;
    })()}
    <p className="evaluation-subtitle">点击姓名查看个人画像。⚠ 表示已触发培养进度预警（可与分档并存）。下表已评率和待评率以应评人数为分母；统计范围适用于候选、预警和重合。</p>
    {!error && !profile && <p role="status">正在加载总体画像…</p>}
    {profile && profile.stages.length === 0 && <p>当前没有可查看的应评学生。</p>}
    {profile && profile.stages.length > 0 && <div style={{ overflowX: "auto" }}>
      <table>
        <thead><tr>
          <th scope="col">培养阶段</th><th scope="col">应评</th><th scope="col">已评</th><th scope="col">待评</th>
          <th scope="col">待补材料</th><th scope="col">拔尖候选</th><th scope="col">培养进度预警</th>
          <th scope="col">重合名单</th><th scope="col">分档分布</th>
        </tr></thead>
        <tbody>{profile.stages.map(stage => <tr key={stage.stage}>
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
    </div>}
  </section>;
}
