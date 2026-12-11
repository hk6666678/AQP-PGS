import { responseError } from "./api";
import { EvidenceDetails, evidenceValue } from "./EvidenceDetails";
import { useState } from "react";
type Revision = {
  version: number;
  data: Record<string, string>;
  state: string;
  error: string;
  evidence: string;
  actor_id: number;
  created_at: number;
  confirmed_at: number | null;
};
type Row = {
  id: number;
  row_number: number;
  state: string;
  error: string;
  original: Record<string, string>;
  data: Record<string, string>;
  revisions: Revision[];
};
type Batch = { id: number; category: string; rows: Row[] };
export function ResolutionPanel({ csrf }: { csrf: string }) {
  const [batchId, setBatchId] = useState(""),
    [batch, setBatch] = useState<Batch | null>(null),
    [selected, setSelected] = useState<Row | null>(null),
    [values, setValues] = useState<Record<string, string>>({}),
    [evidence, setEvidence] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [dirty, setDirty] = useState(false),
    [notice, setNotice] = useState("");
  async function call(url: string, body?: unknown) {
    if (busy) return;
    setError("");
    setNotice("");
    if (!body && (!/^\d+$/.test(batchId.trim()) || !Number.isSafeInteger(Number(batchId)) || Number(batchId) < 1)) {
      setError("请输入有效的批次编号（正整数）");
      return;
    }
    if (url.endsWith("/validate") && (!evidence.trim() || evidence.length > 2000)) {
      setError("请填写人工核实依据，最多 2000 个字符");
      return;
    }
    setBusy(true);
    try {
      const response = await fetch(url, {
        method: body ? "POST" : "GET",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!response.ok) throw await responseError(response);
      const result = await response.json();
      setBatch(result);
      if (body) {
        setNotice(url.endsWith("/confirm") ? "修复行已确认，请查看最新状态。" : "重新校验已完成，请核对本次校验结果。");
        setDirty(false);
      }
      if (selected) {
        const row = result.rows.find((r: Row) => r.id === selected.id);
        setSelected(row);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  function choose(row: Row) {
    const latestRev = row.revisions.at(-1);
    setSelected(row);
    setValues({ ...(latestRev?.data ?? row.data) });
    setEvidence(latestRev?.evidence ?? "");
    setDirty(false);
  }
  const latest = selected?.revisions.at(-1);
  return (
    <section>
      <h2>在线纠错与身份确认</h2>
      <p>
        选择导入批次，保留原始行，填写修正值和人工核实依据，校验后再次确认。正式记录更正另行处理。
      </p>
      <label>
        待处理批次编号
        <input value={batchId} onChange={(e) => setBatchId(e.target.value)} />
      </label>
      <button disabled={busy} onClick={() => void call(`/api/resolutions/${batchId.trim()}`)}>
        查看待处理记录
      </button>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {batch && (
        <>
          <p>类别：{batch.category}</p>
          <a href={`/api/resolutions/${batch.id}/errors.xlsx`}>
            下载授权范围错误报告
          </a>
          <ul>
            {batch.rows.map((row) => (
              <li key={row.id}>
                <button disabled={busy} onClick={() => choose(row)}>
                  第{row.row_number}行 · {evidenceValue(row.state)} {row.error}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {selected && (
        <>
          <h3>原始行（只读）</h3>
          <EvidenceDetails data={selected.original} />
          <h3>修正值</h3>
          {Object.entries(values).map(([key, value]) => key === "所属学院" ? (
            <CollegeSelect
              key={key}
              label={key}
              value={value}
              onChange={(college) => {
                setValues({ ...values, [key]: college });
                setDirty(true);
              }}
            />
          ) : (
            <label key={key}>
              {key}
              <input
                value={value}
                onChange={(e) => {
                  setValues({ ...values, [key]: e.target.value });
                  setDirty(true);
                }}
              />
            </label>
          ))}
          <label>
            人工核实依据
            <textarea
              maxLength={2000}
              value={evidence}
              onChange={(e) => {
                setEvidence(e.target.value);
                setDirty(true);
              }}
            />
          </label>
          <button disabled={busy}
            onClick={() =>
              void call(`/api/resolutions/rows/${selected.id}/validate`, {
                data: Object.fromEntries(
                  Object.entries(values).filter(
                    ([key, value]) => value !== selected.data[key],
                  ),
                ),
                evidence,
                version: latest?.version ?? 0,
              })
            }
          >
            保存并重新校验
          </button>
          {latest && (
            <>
              <p>
                校验版本{latest.version}：{evidenceValue(latest.state)} {latest.error}
              </p>
              <EvidenceDetails data={latest.data} />
              <p>
                处理人{latest.actor_id}，时间
                {new Date(latest.created_at * 1000).toLocaleString()}，依据：
                {latest.evidence}
              </p>
              {dirty && (
                <p role="alert">当前表单已修改，上次校验结果已过期，请先点击“保存并重新校验”后再确认入库。</p>
              )}
              <button
                disabled={
                  busy || dirty || !!latest.confirmed_at ||
                  !["ready", "pending"].includes(latest.state)
                }
                onClick={() =>
                  void call(`/api/resolutions/rows/${selected.id}/confirm`, {
                    version: latest.version,
                  })
                }
              >
                再次确认此修复行入库
              </button>
            </>
          )}
        </>
      )}
    </section>
  );
}
import { CollegeSelect } from "./CollegeSelect";
