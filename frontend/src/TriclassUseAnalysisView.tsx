import { useEffect, useRef, useState } from "react";
import { responseError } from "./api";
import { badgeTone, LABELS, type LlmResult, type PredictionRow, type TrainResult } from "./triclassTypes";

const PAGE_SIZE = 20;
const TONES = ["is-amber", "is-slate", "is-pine"];

function ClassStack({ values }: { values: number[] }) {
  return <span className="triclass-stack" aria-hidden="true">
    {values.map((value, index) => <span key={LABELS[index]} className={TONES[index]} style={{ flexGrow: value }} />)}
  </span>;
}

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
  const [page, setPage] = useState(1);
  const [showAll, setShowAll] = useState(false);
  const explanationRef = useRef<HTMLElement>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  const attributionTrigger = useRef<HTMLButtonElement>(null);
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
  const disputes = scoped.filter(differs);
  const visibleRows = onlyDiff ? disputes : scoped;
  const pageCount = Math.max(1, Math.ceil(visibleRows.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const offset = (currentPage - 1) * PAGE_SIZE;
  const pageRows = showAll ? visibleRows : visibleRows.slice(offset, offset + PAGE_SIZE);
  const selected = visibleRows.find(row => row.student_id === focused);
  const selectedId = selected?.student_id;
  useEffect(() => {
    if (selectedId != null) explanationRef.current?.focus();
  }, [selectedId]);

  function goToPage(next: number) {
    setPage(next);
    if (tableRef.current) tableRef.current.scrollTop = 0;
  }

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
    <div className="tq-controls triclass-filters">
      <label className="tq-field">专业<select value={major} onChange={e => { setMajor(e.target.value); goToPage(1); }}>
        <option value="">全部专业</option>{majors.map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label className="tq-field">课题组<select value={group} onChange={e => { setGroup(e.target.value); goToPage(1); }}>
        <option value="">全部课题组</option>{groups.map(value => <option key={value}>{value}</option>)}
      </select></label>
      <label className="tq-field">姓名、学号或研究编号<input value={lookup} onChange={e => { setLookup(e.target.value); goToPage(1); }} /></label>
      <label className="triclass-dispute-toggle">
        <input type="checkbox" aria-label="仅看分歧样本" checked={onlyDiff} onChange={e => { setOnlyDiff(e.target.checked); goToPage(1); }} />
        仅看分歧样本 <span className="sr-badge sr-badge--warn" aria-live="polite">{disputes.length} 人</span>
      </label>
    </div>
    <div className="cockpit-kpi-strip triclass-kpis triclass-analysis-kpis">
      <div className="cockpit-kpi-tile">推理覆盖 <strong>{scoped.length} 人</strong></div>
      {[LABELS[2], LABELS[0]].map(label => {
        const count = scoped.filter(row => row.model_label === label).length;
        return <div className={"cockpit-kpi-tile " + TONES[LABELS.indexOf(label)]} key={label}>{label} <strong>{count} 人</strong>
          <span>{scoped.length ? Math.round(100 * count / scoped.length) + "%" : "—"}</span></div>;
      })}
      <div className="cockpit-kpi-tile">三方一致率 <strong>{withRag.length ? Math.round(100 * withRag.filter(row => !differs(row)).length / withRag.length) + "%" : "—"}</strong>
        <span>分歧 {disputes.length} 人</span></div>
    </div>
    {!!scoped.length && <section className="sr-card">
      <div className="sr-card-head">
        <h4>预测分布</h4>
        <div className="triclass-labels">
          {LABELS.map((label, index) => <span className={"triclass-legend-dot " + TONES[index]} key={label}>{label}</span>)}
          <select aria-label="预测分布分组方式" value={distribution} onChange={e => setDistribution(e.target.value === "major" ? "major" : "group_name")}>
            <option value="group_name">按课题组</option><option value="major">按专业</option>
          </select>
        </div>
      </div>
      <div className="triclass-distribution">
        {[...distributionRows].map(([name, counts]) => <div className="triclass-distribution-row" key={name}>
          <span>{name}</span><ClassStack values={counts} />
          <span className="triclass-distribution-counts">
            {counts.map((count, index) => <span className={TONES[index]} key={LABELS[index]} title={LABELS[index] + " " + count + " 人"}>{["预", "普", "拔"][index]} {count}</span>)}
          </span>
        </div>)}
      </div>
    </section>}
    {selected && <section className="sr-card triclass-explanation" aria-label="单生预测与特征归因" id="triclass-explanation" ref={explanationRef} tabIndex={-1}>
      <div className="sr-card-head">
        <div>
          <h4>{selected.name || selected.research_id}</h4>
          <div className="triclass-labels"><span>{selected.student_number}</span><span className={badgeTone(selected.model_label)}>{selected.model_label}</span></div>
        </div>
        <div className="triclass-labels">
          {onOpenPortrait && <button type="button" onClick={() => onOpenPortrait(selected.student_id)}>打开学生画像评价页面</button>}
          <button type="button" className="secondary" onClick={() => { setFocused(null); attributionTrigger.current?.focus(); }}>关闭归因</button>
        </div>
      </div>
      <div className="sr-two-col triclass-explanation-grid">
        <div>
          <h5>模型预测概率</h5>
          {LABELS.map((label, index) => <div className={"triclass-probability " + TONES[index]} key={label}>
            <span>{label}</span><meter aria-label={label + "概率"} value={selected.probs[label] ?? 0} max={1} />
            <strong>{Math.round((selected.probs[label] ?? 0) * 100)}%</strong>
          </div>)}
        </div>
        <div>
          <h5>{result.algorithm === "decision_tree" ? "决策树命中路径" : result.algorithm === "mlp" ? "MLP 五维敏感度" : "Softmax 五维贡献"}</h5>
          {!!selected.decision_path?.length && <ol className="triclass-tree-path">
            {selected.decision_path.map((step, index) => <li key={index}>{step.text}</li>)}
          </ol>}
          {selected.tree_inputs && <ul className="triclass-tree-inputs">
            {selected.tree_inputs.map(item => <li key={item.label}>
              {item.label} {item.value.toFixed(1)} 分 <span className={item.used ? "sr-badge sr-badge--ok" : "sr-badge sr-badge--muted"}>{item.used ? "参与分裂" : "未参与"}</span>
            </li>)}
          </ul>}
          {!selected.tree_inputs && !!selected.feature_attributions?.length && <div className="triclass-attributions">
            <div className="triclass-attribution-axis" aria-hidden="true"><span>负向</span><span>0</span><span>正向</span></div>
            {selected.feature_attributions.map(item => <div className="cw-imp-row" key={item.feature}>
              <span className="cw-imp-label">{item.label}</span>
              <span className="cw-imp-track">
                <span className={"cw-imp-fill " + (item.contribution < 0 ? "is-amber" : "is-pine")}
                  style={{ width: item.share * 50 + "%" }} />
              </span>
              <span>{item.direction} {item.contribution.toFixed(3)}</span>
            </div>)}
          </div>}
        </div>
      </div>
      {llmFor(selected) && <p>大模型 RAG · {llmFor(selected)?.llm_label}（{llmFor(selected)?.confidence}）
        {llmFor(selected)?.rag_refs.map(ref => <button key={ref.ref} type="button" className="ev-ref-chip" onClick={() => setActiveRag(ref)}>{ref.title}</button>)}
      </p>}
    </section>}
    {!visibleRows.length && <p className="hint">当前筛选范围内没有预测记录。</p>}
    <details className="sr-card triclass-prompt">
      <summary>大模型 + RAG 三分类附加提示语（可自定义）</summary>
      <textarea
        rows={2}
        maxLength={1200}
        value={customPrompt}
        onChange={(e) => setCustomPrompt(e.target.value)}
        style={{ width: "100%", marginTop: 6 }}
      />
    </details>

    <div className="sr-card-head triclass-comparison-head">
      <h4>规则 / 自训练小模型 / 大模型 RAG 三方并排比对</h4>
      <div className="triclass-labels">
        <a className="diagnosis-export-btn" href={`/api/triclass/export.xlsx?${exportQuery}`} target="_blank" rel="noreferrer">
          导出三方比对表（Excel）
        </a>
      </div>
      <div className="triclass-pagination">
        <span aria-live="polite">{visibleRows.length ? (showAll ? "共 " + visibleRows.length + " 人" : `${offset + 1}–${offset + pageRows.length} / ${visibleRows.length} 人`) : "共 0 人"}</span>
        {!showAll && pageCount > 1 && <>
          <button type="button" className="secondary" disabled={currentPage === 1} onClick={() => goToPage(currentPage - 1)}>上一页</button>
          <span>{currentPage} / {pageCount} 页</span>
          <button type="button" className="secondary" disabled={currentPage === pageCount} onClick={() => goToPage(currentPage + 1)}>下一页</button>
        </>}
        <select aria-label="每页显示人数" value={showAll ? "all" : "20"} onChange={e => { setShowAll(e.target.value === "all"); goToPage(1); }}>
          <option value="20">每页 20 条</option><option value="all">全部显示</option>
        </select>
      </div>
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
    <div className="table-wrap triclass-comparison" ref={tableRef} tabIndex={0} role="region" aria-label="三方比对结果">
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
          {pageRows.map((row) => {
            const llm = llmFor(row);
            const hasDiff = differs(row);
            return (
              <tr key={row.student_id} className={hasDiff ? "is-disagreement" : undefined}>
                <td>
                  {onOpenPortrait ? <button type="button" className="sr-clear-filter triclass-student-link" onClick={() => onOpenPortrait(row.student_id)}>{row.name || row.research_id}</button> : <strong>{row.name || row.research_id}</strong>}
                  <div className="sr-muted-note">{row.student_number}</div>
                </td>
                <td>{row.major} · {row.stage}<div className="sr-muted-note">{row.group_name}</div></td>
                <td>
                  <span className={badgeTone(row.rule_label)}>{row.rule_label}</span>
                  {row.total != null && <div className="sr-muted-note">{row.total} 分</div>}
                </td>
                <td>
                  <span className={badgeTone(row.model_label)}>{row.model_label}</span>
                  <ClassStack values={LABELS.map(label => row.probs[label] ?? 0)} />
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
                <td><div className="triclass-row-actions">
                  {result.persisted && <button type="button" className="secondary" aria-expanded={focused === row.student_id}
                    onClick={event => { attributionTrigger.current = event.currentTarget; setFocused(row.student_id); }}>查看归因</button>}
                  <button
                    type="button"
                    className="secondary"
                    disabled={llmBusyId !== null}
                    onClick={() => void runLlmClassify(row.student_id)}
                  >
                    {llmBusyId === row.student_id && <span className="btn-spinner" aria-hidden="true" />}
                    {llmBusyId === row.student_id ? "RAG 识别中…" : llm ? "重新识别" : "大模型 RAG 识别"}
                  </button>
                </div></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  </>;
}
