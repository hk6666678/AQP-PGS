import { responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { EvidenceDetails } from "./EvidenceDetails";
import {useState} from 'react';
export function ReviewPanel({csrf,candidateId}:{csrf:string;candidateId:number}){
 const [history,setHistory]=useState<{version:number;stale:boolean;items:unknown[]}>(),[error,setError]=useState('');
 const [busy,setBusy]=useState(false),[notice,setNotice]=useState("");
 const [requestId,setRequestId]=useState(()=>crypto.randomUUID());
 async function load(){setHistory(undefined);const r=await fetch(`/api/candidate-results/${candidateId}/reviews`);if (!r.ok) throw await responseError(r); const v = await r.json();setHistory(v);setError('');}
 return <section><h3>人工复核与历史</h3><p>建议仅用于人工复核，不是正式优秀论文评审。意见可能含身份信息，读取需要身份与证据范围权限。修订追加新版本。</p>{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}<button disabled={busy} onClick={()=>void load().catch(e=>setError(e instanceof Error ? e.message : String(e)))}>读取复核历史</button>{history&&<><p>复核版本 {history.version} · {history.stale?'旧分析历史，不能作为当前确认':'当前候选版本'}</p><EvidenceDetails data={history.items} label="复核历史" /><ValidatedForm validate={form => {
   const fields = new FormData(form);
   const person = String(fields.get("confirmed_by") ?? "");
   const basis = String(fields.get("basis") ?? "");
   if (fields.get("mode") === "proxy" && (!person.trim() || !basis.trim())) return "代录须填写专家确认人和书面确认来源";
   if (fields.get("mode") === "self" && (person || basis)) return "本人复核请清空代录专家确认人和书面确认来源";
 }} onChange={()=>setRequestId(crypto.randomUUID())} onSubmit={async e=>{e.preventDefault();const f=new FormData(e.currentTarget);if(busy)return;setBusy(true);setNotice('');setError('');try{const r=await fetch(`/api/candidate-results/${candidateId}/reviews`,{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({decision:f.get('decision'),comment:f.get('comment'),mode:f.get('mode'),confirmed_by:f.get('confirmed_by'),basis:f.get('basis'),expected_version:history.version,request_id:requestId})});if (!r.ok) throw await responseError(r, '请检查必填字段；本人复核不填写代录来源'); setRequestId(crypto.randomUUID());setNotice("复核意见已保存为新版本。");await load();}catch(err){setError(err instanceof Error ? err.message : String(err));}finally{setBusy(false);}}}><label>复核结论<select aria-label="复核结论" name="decision"><option>建议推荐</option><option>不建议推荐</option><option>待补充材料</option></select></label><label>复核意见<textarea name="comment" required maxLength={10000}/></label><label>复核方式<select name="mode"><option value="self">本人复核</option><option value="proxy">代录专家确认</option></select></label><label>代录专家确认人<input name="confirmed_by" maxLength={200}/></label><label>代录书面确认来源<input name="basis" maxLength={2000}/></label><button disabled={busy || history.stale}>提交复核新版本</button></ValidatedForm></>}</section>;
}

