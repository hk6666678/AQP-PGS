import { useEffect, useState } from "react";

type Portrait = {
  cycle: string;
  stage: string;
  cutoff: string;
  rule_version: string;
  total: number | null;
  items: { name: string; score: number | null; weight: number; status: string; basis: string }[];
};

export function StagePortrait({ studentId }: { studentId: number }) {
  const [portrait, setPortrait] = useState<Portrait | null>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api/students/${studentId}/stage-evaluation`, {
          signal: controller.signal,
        });
        if (!response.ok) throw Error(response.status === 403 ? "缺少阶段评价查看授权" : "阶段评价读取失败");
        const result: Portrait | null = await response.json();
        if (!controller.signal.aborted) setPortrait(result);
      } catch (err) {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "阶段评价读取失败");
      }
    }
    void load();
    return () => controller.abort();
  }, [studentId]);
  return <section aria-label="阶段评分与个人画像">
    <h3>阶段评分与个人画像</h3>
    {error ? <p role="alert">{error}</p> : portrait ? <>
      <p>模拟试算 · {portrait.stage} · {portrait.cycle} · 截至 {portrait.cutoff}</p>
      <p>阶段综合分 <strong>{portrait.total ?? "暂缓出分"}</strong> · 规则版本 {portrait.rule_version}</p>
      <table><thead><tr>{["分项", "得分", "权重", "状态", "依据"].map(label => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{portrait.items.map(item => <tr key={item.name}>
          <td>{item.name}</td><td>{item.score ?? "—"}</td><td>{item.weight}%</td>
          <td>{item.status}</td><td>{item.weight ? item.basis : "—"}</td>
        </tr>)}</tbody>
      </table>
    </> : <p>{portrait === null ? "该档案暂无阶段试算材料" : "正在读取阶段评价…"}</p>}
  </section>;
}
