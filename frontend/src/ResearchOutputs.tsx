import { apiErrorMessage } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { ImportFeedback, type ImportResult } from "./ImportFeedback";
import { CitationPanel } from "./CitationPanel";
import { OutputCohorts } from "./OutputCohorts";
import { useEffect, useRef, useState } from "react";
type Participant = {student_number?: string; name?: string; order: number; role: string; association: string};
type Output = {id:number; version:number; business_key:string; title:string; details:Record<string,string>; participants:Participant[]};
type History = {version:number;source_department:string;payload:{title:string;void_reason?:string}};
type Batch = {id:string; column_mapping?: Record<string, string>; items:{business_key:string;status:string;payload:{title:string}}[]};
export function ResearchOutputs({ csrf, category, voided, setVoided, search, setSearch }: {
  csrf: string;
  category: string;
  voided: boolean;
  setVoided: (value: boolean) => void;
  search: string;
  setSearch: (value: string) => void;
}) {
  const endpoint=category==="research_outputs"?"research-outputs":category;
  const label:Record<string,string>={research_outputs:"已发表科研论文",patents:"专利",awards:"获奖项目",conferences:"会议"};
  const title=label[category];
  const [items,setItems]=useState<Output[]>([]), [batch,setBatch]=useState<Batch|null>(null), [error,setError]=useState(""), [busy,setBusy]=useState(false), [loaded,setLoaded]=useState(false), [accept,setAccept]=useState(false);
  const [selected,setSelected]=useState<Output|null>(null), [history,setHistory]=useState<History[]>([]), [reason,setReason]=useState("");
  const [pageIndex,setPageIndex]=useState(1);
  const [viewMode,setViewMode]=useState<"by_student" | "raw">("by_student");
  const pageSize = 10;
  const listRequest = useRef(0);
  const historyRequest = useRef(0);
  const [cohortVersion,setCohortVersion]=useState(0);
  const [stats,setStats]=useState<{years:{year:string;distinct_outputs:number;personal_participations:number}[];basis:string;missing_citations:number}|null>(null);
  const [counts,setCounts]=useState<{personal_participations:number;distinct_outputs:number;can_view?:boolean}>();
  async function call(url:string, options:RequestInit={}) {
    const response=await fetch(url,{credentials:"same-origin",...options});
    const result=await response.json();
    if(!response.ok) throw new Error(apiErrorMessage(response.status, result.detail, "输入格式无效"));
    return result;
  }
  function closeHistory() {
    historyRequest.current++;
    setSelected(null);
    setHistory([]);
  }
  async function reload() {
    const request = ++listRequest.current;
    historyRequest.current++;
    setItems([]);
    setCounts(undefined);
    setStats(null);
    setLoaded(false);
    try {
      const result = await call(`/api/${endpoint}?voided=${voided}`);
      if (request !== listRequest.current) return;
      setItems(result.items);
      setCounts(result);
      setCohortVersion(version => version + 1);
      setLoaded(true);
      if (!voided && result.can_view !== false) {
        const statistics = await call(`/api/${endpoint}/statistics`);
        if (request === listRequest.current) setStats(statistics);
      }
    } catch (e) {
      if (request === listRequest.current) setError(e instanceof Error ? e.message : String(e));
    }
  }
  useEffect(()=>{void reload();},[voided]);
  const [importResult, setImportResult] = useState<ImportResult>();
  const hasImportableItems = batch?.items.some(item => item.status !== "duplicate") ?? false;
  async function preview(event:React.FormEvent<HTMLFormElement>){event.preventDefault();setBusy(true);setError("");setBatch(null);setImportResult(undefined);setAccept(false);try{setBatch(await call(`/api/${endpoint}/preview`,{method:"POST",headers:{"X-CSRF-Token":csrf},body:new FormData(event.currentTarget)}));}catch(e){setError(e instanceof Error ? e.message : String(e));}finally{setBusy(false);}}
  async function confirm(){if(busy || !batch || !hasImportableItems || importResult)return;if(batch.items.some(item => item.status === "change") && !accept){setError("请先确认内容变更，系统将保留历史版本");return;}setBusy(true);setError("");try{const result: Partial<ImportResult> = await call(`/api/${endpoint}/previews/${batch.id}/confirm`,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":csrf},body:JSON.stringify({accept_changes:accept})});
    const imported = result.imported ?? 0;
    setImportResult({ imported, skipped: result.skipped ?? batch.items.length, duplicates: batch.items.filter(item => item.status === "duplicate").length });
    if (imported > 0) { setBatch(null); await reload(); }}catch(e){setError(e instanceof Error ? e.message : String(e));}finally{setBusy(false);}}
  async function showHistory(item: Output) {
    const request = ++historyRequest.current;
    setError("");
    setSelected(null);
    setHistory([]);
    setReason("");
    try {
      const result = await call(`/api/${endpoint}/${item.id}/history`);
      if (request !== historyRequest.current) return;
      setSelected(item);
      setHistory(result.items);
    } catch (e) {
      if (request !== historyRequest.current) return;
      setError(e instanceof Error ? e.message : String(e));
      await reload();
    }
  }
  async function voidOutput(event:React.FormEvent){event.preventDefault();if(!selected)return;setBusy(true);setError("");try{await call(`/api/${endpoint}/${selected.id}/void`,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":csrf},body:JSON.stringify({expected_version:selected.version,reason})});await showHistory({...selected,version:selected.version+1});await reload();}catch(e){setError(e instanceof Error ? e.message : String(e));}finally{setBusy(false);}}
  return <section className="card"><h2>{title}</h2><details className="task-details"><summary>导入{title}</summary><p>每位参与者填写一行，共同成果使用相同业务编号。</p><a href={`/api/${endpoint}/template`}>下载{title}模板 v1</a>
    <ValidatedForm maxFileBytes={8_000_000} onSubmit={preview}><label>来源部门<input name="source_department" maxLength={100} required /></label><label>标准 Excel 文件<input type="file" name="file" accept=".xlsx" required /></label><button disabled={busy}>预览导入</button></ValidatedForm>
        {importResult && <ImportFeedback result={importResult} />}
    {batch&&<section><h3>导入预览</h3>{Object.entries(batch.column_mapping ?? {}).map(([source, target]) => (
          <p key={source}>列名映射 · {source} → {target}</p>
        ))}<ul>{batch.items.map(item=><li key={item.business_key}>{item.payload.title} · {item.business_key} · {{new:"新增",change:"内容变更",duplicate:"重复跳过"}[item.status]}</li>)}</ul><label><input type="checkbox" checked={accept} onChange={e=>setAccept(e.target.checked)}/>明确确认内容变更，保留历史版本</label>{!hasImportableItems && <ImportFeedback />}<button disabled={busy || !hasImportableItems || !!importResult} onClick={()=>void confirm()}>确认导入</button></section>}
</details>
    {error&&<p role="alert">{error}</p>}{busy&&<p role="status">处理中…</p>}
    <h3>当前授权范围</h3><button type="button" className="secondary" onClick={() => { closeHistory(); setError(""); void reload(); }}>刷新当前授权范围</button><label style={{display:"flex",alignItems:"center",gap:"0.5rem"}}><input style={{width:"auto"}} type="checkbox" checked={voided} onChange={e=>{closeHistory();listRequest.current++;setVoided(e.target.checked);}}/>查看已作废成果</label>{counts?.can_view === false && <p>当前账号没有此类成果的查看权限。</p>}{counts && counts.can_view !== false && <><p>仅统计当前账号获准查看的成果。</p><dl className="summary-pair"><div><dt>成果数（去重）</dt><dd>{counts.distinct_outputs} 项</dd></div><div><dt>个人参与次数</dt><dd>{counts.personal_participations} 人次</dd></div></dl></>}
    {counts?.can_view === false ? null : !loaded?<p>正在加载…</p>:items.length===0?<p>当前授权范围内暂无{title}。</p>:(() => {
      const studentMap = new Map<string, { key: string; name: string; studentNumber: string; records: Output[] }>();
      let anonymousParticipations = 0;
      for (const item of items) {
        for (const p of item.participants) {
          if (!p.student_number && !p.name) {
            anonymousParticipations += 1;
            continue;
          }
          const sKey = p.student_number || p.name || "";
          const cur = studentMap.get(sKey) ?? { key: sKey, name: p.name || "身份未授权", studentNumber: p.student_number || "", records: [] };
          if (!cur.records.some((r) => r.id === item.id)) cur.records.push(item);
          studentMap.set(sKey, cur);
        }
      }
      const studentList = Array.from(studentMap.values()).sort((a, b) => b.records.length - a.records.length || a.name.localeCompare(b.name, "zh-CN"));
      const identifiableOutputsTotal = studentList.reduce((sum, s) => sum + s.records.length, 0);
      const avgPerIdentifiableStudent = studentList.length
        ? (identifiableOutputsTotal / studentList.length).toFixed(1)
        : "0";
      const topStudents = studentList.slice(0, 6);
      const maxCount = Math.max(1, ...topStudents.map((s) => s.records.length));

      const q = search.trim().toLowerCase();
      const filteredStudents = q
        ? studentList.filter((s) => `${s.name} ${s.studentNumber} ${s.records.map((r) => r.title).join(" ")}`.toLowerCase().includes(q))
        : studentList;
      const filteredRaw = q
        ? items.filter((item) =>
            `${item.business_key} ${item.title} ${item.participants.map((p) => `${p.name ?? ""} ${p.student_number ?? ""}`).join(" ")}`.toLowerCase().includes(q),
          )
        : items;
      const activeList = viewMode === "by_student" ? filteredStudents : filteredRaw;
      const totalPages = Math.max(1, Math.ceil(activeList.length / pageSize));
      const safePage = Math.min(pageIndex, totalPages);

      return <>
        <div className="cockpit-kpi-strip">
          <div className="cockpit-kpi-tile">
            <span className="cockpit-kpi-label">{title}总数（去重）</span>
            <strong className="cockpit-kpi-val">{counts?.distinct_outputs ?? items.length} 项</strong>
            <span className="cockpit-kpi-sub">
              个人参与 {counts?.personal_participations ?? items.length} 人次
              {anonymousParticipations > 0 ? `（含 ${anonymousParticipations} 人次已脱敏未按人归并）` : ""}
            </span>
          </div>
          <div className="cockpit-kpi-tile">
            <span className="cockpit-kpi-label">覆盖研究生</span>
            <strong className="cockpit-kpi-val">{studentList.length} 人</strong>
            <span className="cockpit-kpi-sub">
              {studentList.length > 0
                ? `人均 ${avgPerIdentifiableStudent} 项${anonymousParticipations > 0 ? "（含脱敏记录，当前权限下仅统计可识别学生）" : ""}`
                : anonymousParticipations > 0
                  ? "含脱敏记录，当前权限下无可识别学生"
                  : "人均 0 项"}
            </span>
          </div>
          <div className="cockpit-kpi-tile">
            <span className="cockpit-kpi-label">最高个人产出</span>
            <strong className="cockpit-kpi-val">{topStudents[0]?.records.length ?? 0} 项</strong>
            <span className="cockpit-kpi-sub">
              {topStudents[0]
                ? `${topStudents[0].name} ${topStudents[0].studentNumber}`
                : anonymousParticipations > 0
                  ? "含脱敏记录，当前权限下仅统计可识别学生"
                  : "—"}
            </span>
          </div>
        </div>

        {topStudents.length > 0 && (
          <div className="portrait-section-card" style={{ marginBottom: 14 }}>
            <h4>产出排名前 {topStudents.length} 名学生</h4>
            <div style={{ display: "grid", gap: 8 }}>
              {topStudents.map((s) => (
                <div key={s.key} className="score-bar-cell">
                  <span style={{ minWidth: 130, fontSize: "0.82rem" }}>{s.name} {s.studentNumber}</span>
                  <div className="score-bar-track">
                    <div className="score-bar-fill is-top" style={{ width: `${(s.records.length / maxCount) * 100}%` }} />
                  </div>
                  <span style={{ minWidth: 46, textAlign: "right", fontSize: "0.82rem" }}>{s.records.length} 项</span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="action-row" style={{ margin: "10px 0", justifyContent: "space-between", flexWrap: "wrap" }}>
          <div className="action-row">
            <button type="button" className={viewMode === "by_student" ? "" : "secondary"} onClick={() => { setViewMode("by_student"); setPageIndex(1); }}>按学生汇总</button>
            <button type="button" className={viewMode === "raw" ? "" : "secondary"} onClick={() => { setViewMode("raw"); setPageIndex(1); }}>逐条明细</button>
          </div>
          <input
            type="search"
            placeholder={`搜索${title}编号 / 标题 / 参与者姓名学号…`}
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPageIndex(1); }}
            aria-label={`筛选${title}`}
            style={{ minWidth: 240, margin: 0 }}
          />
        </div>

        {viewMode === "by_student" ? (
          <div className="table-wrap"><table>
            <thead><tr><th>学生</th><th>学号</th><th>{title}数</th><th>代表成果与详情</th></tr></thead>
            <tbody>
              {filteredStudents.slice((safePage - 1) * pageSize, safePage * pageSize).map((s) => (
                <tr key={s.key}>
                  <td><strong>{s.name}</strong></td>
                  <td>{s.studentNumber || "—"}</td>
                  <td><span className="status-tag">{s.records.length} 项</span></td>
                  <td>
                    <details className="task-details">
                      <summary>{s.records[0]?.title}{s.records.length > 1 ? ` 等 ${s.records.length} 项` : ""}</summary>
                      <ul>
                        {s.records.map((rec) => (
                          <li key={rec.id} style={{ marginBottom: 6 }}>
                            <strong>{rec.title}</strong>（{rec.business_key} · v{rec.version}）{" "}
                            <button type="button" className="secondary" onClick={() => void showHistory(rec)}>来源与历史</button>
                          </li>
                        ))}
                      </ul>
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        ) : (
          <div className="table-wrap"><table><thead><tr><th>业务编号</th><th>标题</th><th>版本</th><th>可见参与者</th><th>操作</th></tr></thead><tbody>{filteredRaw.slice((safePage - 1) * pageSize, safePage * pageSize).map(item=><tr key={item.id}><td>{item.business_key}</td><td>{item.title}{Object.entries(item.details||{}).map(([key,value])=><p key={key}>{key}：{value}</p>)}</td><td>{item.version}</td><td>{item.participants.map(p=><p key={p.order}>{p.order} · {p.name||"身份未授权"} {p.student_number||""} · {p.role} · {p.association==="pending"?"待关联":"已关联"}</p>)}</td><td><button onClick={()=>void showHistory(item)}>来源与历史</button></td></tr>)}</tbody></table></div>
        )}

        {activeList.length > pageSize && (
          <div className="action-row" style={{ marginTop: 12, alignItems: "center", justifyContent: "space-between" }}>
            <span className="muted">共 {activeList.length} 条 · 第 {safePage} / {totalPages} 页（每页 {pageSize} 条）</span>
            <div className="action-row">
              <button type="button" className="secondary" disabled={safePage <= 1} onClick={() => setPageIndex(safePage - 1)}>上一页</button>
              <button type="button" className="secondary" disabled={safePage >= totalPages} onClick={() => setPageIndex(safePage + 1)}>下一页</button>
            </div>
          </div>
        )}
      </>;
    })()}
    {selected&&<section aria-label="成果来源与历史"><div className="output-history-title"><h3>{selected.title} · 来源与历史</h3><button className="secondary" onClick={closeHistory}>关闭历史</button></div>{category==="research_outputs"&&<CitationPanel key={selected.id} id={selected.id} csrf={csrf} onChange={()=>void reload()}/>}<h3 className="output-version-title">成果版本与作废</h3><table><thead><tr><th>版本</th><th>来源部门</th><th>标题</th><th>作废依据</th></tr></thead><tbody>{history.map(entry=><tr key={entry.version}><td>{entry.version}</td><td>{entry.source_department}</td><td>{entry.payload.title}</td><td>{entry.payload.void_reason||"—"}</td></tr>)}</tbody></table>{history.some(entry=>entry.payload.void_reason)?<p role="status">该成果已作废，原始内容和历史继续保留。</p>:<ValidatedForm className="output-danger" onSubmit={voidOutput}><label>作废依据<input required value={reason} onChange={e=>setReason(e.target.value)}/></label><p>确认作废后，该成果退出当前统计，保留原始内容与操作历史。</p><button disabled={busy||!reason.trim()}>确认作废成果</button></ValidatedForm>}</section>}
    {counts?.can_view !== false&&stats&&!voided&&<details className="task-details"><summary>年度成果统计</summary><p>{stats.basis}</p><table><thead><tr><th>年份</th><th>成果去重数</th><th>个人参与人次</th></tr></thead><tbody>{stats.years.map(y=><tr key={y.year}><td>{y.year}</td><td>{y.distinct_outputs}</td><td>{y.personal_participations}</td></tr>)}</tbody></table>{category==="research_outputs"&&<p>缺引用快照成果：{stats.missing_citations}。各成果引用历史见来源与历史。</p>}</details>}
    {counts?.can_view !== false&&loaded&&!voided&&<details className="task-details"><summary>同届排名与培养阶段</summary><OutputCohorts key={cohortVersion} endpoint={endpoint}/></details>}
  </section>;
}
