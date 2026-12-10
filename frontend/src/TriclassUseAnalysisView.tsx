import { useEffect, useRef, useState } from "react";
import { responseError } from "./api";
import { badgeTone, LABELS, type LlmResult, type PredictionRow, type TrainResult } from "./triclassTypes";

export function TriclassUseAnalysisView({ csrf, result, rows, previewLlm, onLlmResult, onOpenPortrait }: {
  csrf: string;
  result: TrainResult;
  rows: PredictionRow[];
  previewLlm: Record<number, LlmResult>;
  onLlmResult: (result: LlmResult) => void;
  onOpenPortrait?: (id: number) => void;
}) {
  const [customPrompt, setCustomPrompt] = useState("严格结合知识库标准，对科研突出但总分接近边界的学生给出重点复核建议。");
  const [activeRag, setActiveRag] = useState<LlmResult["rag_refs"][number] | null>(null);
  const [llmBusyId, setLlmBusyId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [major, setMajor] = useState("");
  const [group, setGroup] = useState("");
  const [lookup, setLookup] = useState("");
  const [onlyDiff, setOnlyDiff] = useState(false);
  const [distribution, setDistribution] = useState<"major" | "group_name">("group_name");
  const [focused, setFocused] = useState<number | null>(null);
  const ragDrawerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!activeRag) return;
    const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    ragDrawerRef.current?.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
  }, [activeRag]);

  async function runLlmClassify(studentId: number) {
    if (llmBusyId !== null) return;
    if (customPrompt.length > 1200) { setError("附加提示语最多 1200 个字符"); return; }
    setLlmBusyId(studentId);
    setError("");
    try {
      const res = await fetch(`/api/triclass/llm-classify/${studentId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ custom_prompt: customPrompt }),
      });
      if (!res.ok) throw await responseError(res, "大模型识别失败");
      onLlmResult(await res.json() as LlmResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "大模型识别失败");
    } finally {
      setLlmBusyId(null);
    }
  }


  const llmFor = (row: PredictionRow) => result.persisted ? row.llm_result : previewLlm[row.student_id];
  const differs = (row: PredictionRow) => {
    const rag = llmFor(row);
    return row.rule_label !== row.model_label || (rag != null && rag.llm_label !== row.rule_label);
  };
  const majors = [...new Set(rows.map(row => row.major))].filter(Boolean);
  const groups = [...new Set(rows.map(row => row.group_name ?? ""))].filter(Boolean);
  const query = lookup.trim().toLowerCase();
  const scoped = rows.filter(row => (!major || row.major === major) && (!group || row.group_name === group)
    && (!query || [row.name, row.student_number, row.research_id].some(value => value?.toLowerCase().includes(query))));
  const visibleRows = onlyDiff ? scoped.filter(differs) : scoped;
  const selected = visibleRows.find(row => row.student_id === focused);
  const withRag = scoped.filter(llmFor);
  const distributionRows = new Map<string, number[]>();
  for (const row of scoped) {
    const key = row[distribution] || "未关联";
    const counts = distributionRows.get(key) ?? [0, 0, 0];
    counts[LABELS.indexOf(row.model_label)] += 1;
    distributionRows.set(key, counts);
  }
  const exportQuery = result.model_id ? "model_id=" + result.model_id
    : "algorithm=" + result.algorithm + "&train_ratio=0.7&seed=42";
  return <>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="tq-controls">
      <label className="tq-field">专业<select value={major} onChange={e => setMajor(e.target.value)}>
        <option value="">全部专业</option>{majors.map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label className="tq-field">课题组<select value={group} onChange={e => setGroup(e.target.value)}>
        <option value="">全部课题组</option>{groups.map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label className="tq-field">姓名、学号或研究编号<input value={lookup} onChange={e => setLookup(e.target.value)} /></label>
      <label><input type="checkbox" checked={onlyDiff} onChange={e => setOnlyDiff(e.target.checked)} /> 仅看分歧样本</label>
    </div>
    <div className="cockpit-kpi-strip">
      <div className="cockpit-kpi-tile">推理覆盖 <strong>{scoped.length} 人</strong></div>
      {[LABELS[2], LABELS[0]].map(label => {
        const count = scoped.filter(row => row.model_label === label).length;
        return <div className="cockpit-kpi-tile" key={label}>{label} <strong>{count} 人</strong>
          <span>{scoped.length ? Math.round(100 * count / scoped.length) + "%" : "—"}</span></div>;
      })}
      <div className="cockpit-kpi-tile">三方一致率 <strong>{withRag.length ? Math.round(100 * withRag.filter(row => !differs(row)).length / withRag.length) + "%" : "—"}</strong>
        <span>分歧 {scoped.filter(differs).length} 人</span></div>
    </div>
    {!!scoped.length && <section className="sr-card">
      <label>预测分布 <select value={distribution} onChange={e => setDistribution(e.target.value === "major" ? "major" : "group_name")}>
        <option value="group_name">按课题组</option><option value="major">按专业</option>
      </select></label>
      {[...distributionRows].map(([name, counts]) => <div className="cw-imp-row" key={name}>
        <span className="cw-imp-label">{name}</span>
        <span className="cw-imp-track" style={{display:"flex"}}>
          {counts.map((count, index) => <span key={LABELS[index]} title={LABELS[index] + " " + count + " 人"} style={{background: ["#b45309", "#64748b", "#0f766e"][index], width: 100 * count / counts.reduce((a,b) => a+b) + "%"}} />)}
        </span>
        <span>预警 {counts[0]} / 一般 {counts[1]} / 拔尖 {counts[2]}</span>
      </div>)}
    </section>}
    {selected && <section className="sr-card" aria-label="单生预测与特征归因">
      <div className="sr-card-head">
        <h4>{selected.name || selected.research_id} · 单生预测与特征归因</h4>
        <button type="button" className="secondary" onClick={() => setFocused(null)}>关闭归因</button>
      </div>
      {LABELS.map(label => <div key={label}>{label} <meter value={selected.probs[label] ?? 0} max={1} /> {Math.round((selected.probs[label] ?? 0) * 100)}%</div>)}
      <h5>{result.algorithm === "decision_tree" ? "决策树命中路径" : result.algorithm === "mlp" ? "MLP 五维敏感度" : "Softmax 五维贡献"}</h5>
      {selected.tree_inputs && <ul className="triclass-tree-inputs">
        {selected.tree_inputs.map(item => <li key={item.label}>
          {item.label} {item.value.toFixed(1)} 分 · {item.used ? "参与路径分裂" : "未参与路径分裂"}
        </li>)}
      </ul>}
      {selected.decision_path?.map((step, index) => <p key={index}>{step.text}</p>)}
      {!selected.tree_inputs && selected.feature_attributions?.map(item => <div className="cw-imp-row" key={item.feature}>
        <span className="cw-imp-label">{item.label}</span>
        <span className="cw-imp-track" style={{position:"relative"}}>
          <span className="cw-imp-fill" style={{position:"absolute", [item.contribution < 0 ? "right" : "left"]:"50%", width:item.share * 50 + "%", background:item.contribution < 0 ? "#b45309" : "#0f766e"}} />
        </span>
        <span>{item.direction} {item.contribution.toFixed(3)}</span>
      </div>)}
      {llmFor(selected) && <p>大模型 RAG · {llmFor(selected)?.llm_label}（{llmFor(selected)?.confidence}）
        {llmFor(selected)?.rag_refs.map(ref => <button key={ref.ref} type="button" className="ev-ref-chip" onClick={() => setActiveRag(ref)}>{ref.title}</button>)}
      </p>}
      {onOpenPortrait && <button type="button" onClick={() => onOpenPortrait(selected.student_id)}>打开学生画像评价页面</button>}
    </section>}
    {!visibleRows.length && <p className="hint">当前筛选范围内没有预测记录。</p>}
    <details className="sr-card" style={{ marginBottom: 14 }}>
      <summary>大模型 + RAG 三分类附加提示语（可自定义）</summary>
      <textarea
        rows={2}
        maxLength={1200}
        value={customPrompt}
        onChange={(e) => setCustomPrompt(e.target.value)}
        style={{ width: "100%", marginTop: 6 }}
      />
    </details>

    <div className="sr-card-head">
      <h4>规则 / 自训练小模型 / 大模型 RAG 三方并排比对</h4>
      <a
        className="diagnosis-export-btn"
        href={`/api/triclass/export.xlsx?${exportQuery}`}
        target="_blank"
        rel="noreferrer"
      >
        导出三方比对表（Excel）
      </a>
    </div>
    {activeRag && (
      <div className="ev-ref-drawer" ref={ragDrawerRef} style={{ marginBottom: 10 }}>
        <div className="ev-ref-drawer-head">
          <strong><span className="ev-ref-badge">{activeRag.ref}</span>{activeRag.title}</strong>
          <button type="button" className="sr-clear-filter" onClick={() => setActiveRag(null)}>关闭</button>
        </div>
        <p className="ev-ref-detail">{activeRag.content}</p>
      </div>
    )}
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>学生</th>
            <th>专业 / 阶段</th>
            <th>规则分档</th>
            <th>自训练小模型（概率）</th>
            <th>大模型 + RAG 识别</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {visibleRows.map((row) => {
            const llm = llmFor(row);
            const hasDiff = differs(row);
            return (
              <tr key={row.student_id} className={hasDiff ? "is-disagreement" : undefined}>
                <td>
                  {onOpenPortrait ? <button type="button" className="sr-clear-filter" onClick={() => onOpenPortrait(row.student_id)}>{row.name || row.research_id}</button> : <strong>{row.name || row.research_id}</strong>}
                  <div className="sr-muted-note">{row.student_number}</div>
                </td>
                <td>{row.major} · {row.stage}<div className="sr-muted-note">{row.group_name}</div></td>
                <td>
                  <span className={badgeTone(row.rule_label)}>{row.rule_label}</span>
                  {row.total != null && <div className="sr-muted-note">{row.total} 分</div>}
                </td>
                <td>
                  <span className={badgeTone(row.model_label)}>{row.model_label}</span>
                  <div className="sr-muted-note">
                    预 {Math.round((row.probs["预警学生"] ?? 0) * 100)}% / 普 {Math.round((row.probs["一般学生"] ?? 0) * 100)}% / 拔 {Math.round((row.probs["拔尖学生"] ?? 0) * 100)}%
                  </div>
                </td>
                <td>
                  {llm ? (
                    <div>
                      <span className={badgeTone(llm.llm_label)}>{llm.llm_label}</span>{" "}
                      <span className="sr-pill">置信度 {llm.confidence}</span>
                      <div className="sr-muted-note" style={{ maxWidth: 280 }}>
                        {llm.reason.split(/(\bK\d+\b)/g).map((part, idx) => {
                          const hit = llm.rag_refs?.find((r) => r.ref === part);
                          if (!hit) return <span key={idx}>{part}</span>;
                          return (
                            <button
                              key={idx}
                              type="button"
                              className="ev-ref-chip ev-ref-chip--kb"
                              aria-expanded={activeRag?.ref === part}
                              onClick={() => setActiveRag(hit)}
                            >
                              《{hit.title}》
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ) : (
                    <span className="sr-muted-note">点击右侧触发 RAG 识别</span>
                  )}
                </td>
                <td>
                  {result.persisted && <button type="button" className="sr-clear-filter" aria-expanded={focused === row.student_id} onClick={() => setFocused(row.student_id)}>查看归因</button>}
                  <button
                    type="button"
                    className="sr-clear-filter"
                    disabled={llmBusyId !== null}
                    onClick={() => void runLlmClassify(row.student_id)}
                  >
                    {llmBusyId === row.student_id && <span className="btn-spinner" aria-hidden="true" />}
                    {llmBusyId === row.student_id ? "RAG 识别中…" : llm ? "重新识别" : "大模型 RAG 识别"}
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  </>;
}
