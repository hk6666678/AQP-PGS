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
};
type Profile = { cycle: string | null; scope: Scope; stages: Stage[] };

function ratio({ numerator, denominator }: Ratio) {
  const percent = denominator ? `${(100 * numerator / denominator).toFixed(1)}%` : "—";
  return `${percent} (${numerator}/${denominator})`;
}

export function InstituteProfile() {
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
        <h3>研究院总体画像</h3>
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
    <p>已评率和待评率以应评人数为分母。统计范围适用于候选、预警、重合和分数分布。</p>
    {error && <p role="alert">{error}</p>}
    {!error && !profile && <p role="status">正在加载总体画像…</p>}
    {profile && profile.stages.length === 0 && <p>当前没有可查看的应评学生。</p>}
    {profile && profile.stages.length > 0 && <div style={{ overflowX: "auto" }}>
      <table>
        <thead><tr>
          <th scope="col">培养阶段</th><th scope="col">应评</th><th scope="col">已评</th><th scope="col">待评</th>
          <th scope="col">待补材料</th><th scope="col">拔尖候选</th><th scope="col">培养进度预警</th>
          <th scope="col">重合名单</th><th scope="col">分数分布</th>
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
          <td>{stage.score_distribution.length === 0 ? "暂无分数" : <ul>
            {stage.score_distribution.map(bucket => <li key={bucket.score}>{bucket.score} 分 · {ratio(bucket)}</li>)}
          </ul>}
          {stage.tier_distribution && stage.tier_distribution.length > 0 && (
            <ul>
              {stage.tier_distribution.map(tier => <li key={tier.tier}>{tier.tier} · {ratio(tier)}</li>)}
            </ul>
          )}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}
