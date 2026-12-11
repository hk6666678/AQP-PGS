import { responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { ImportFeedback, importBatchResult, type ImportResult } from "./ImportFeedback";
import { EvidenceDetails, evidenceValue } from "./EvidenceDetails";
import { CollegeSelect } from "./CollegeSelect";
import { AttachmentPanel } from "./AttachmentPanel";
import { useRef, useState } from "react";
type Props = {
  csrf: string;
  fetcher: (
    url: string,
    method?: string,
    body?: unknown,
    csrf?: string,
  ) => Promise<unknown>;
};
type Batch = {
  column_mapping?: Record<string, string>;
  id: number;
  total: number;
  counts: Record<string, number>;
  confirmed: boolean;
  rows: {
    id: number;
    row_number: number;
    state: string;
    error: string;
    data: Record<string, unknown>;
  }[];
};
export function MilestonePanel({ csrf, fetcher }: Props) {
  const [category, setCategory] = useState("topic");
  const [college, setCollege] = useState("");
  const [sourceMajor, setSourceMajor] = useState("");
  const [error, setError] = useState(""),
    [importResult, setImportResult] = useState<ImportResult>(),
    [department, setDepartment] = useState(""),
    [file, setFile] = useState<File | null>(null),
    [batch, setBatch] = useState<Batch | null>(null),
    [busy, setBusy] = useState(false);
  const reqSeqRef = useRef(0);
  const categoryRef = useRef(category);
  categoryRef.current = category;
  const canConfirm = batch !== null && !batch.confirmed && ((batch.counts.ready ?? 0) + (batch.counts.pending ?? 0)) > 0;
  async function act(action: () => Promise<void>) {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function upload() {
    if (!file) return;
    const targetCategory = categoryRef.current;
    const reqSeq = ++reqSeqRef.current;
    await act(async () => {
      setImportResult(undefined);
      setBatch(null);
      const body = new FormData();
      body.append("file", file);
      body.append("source_department", department);
      body.append("source_college", college);
      body.append("source_major", sourceMajor);
      const response = await fetch(`/api/milestones/${targetCategory}/preview`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf },
        body,
      });
      if (!response.ok) throw await responseError(response, "导入失败");
      const result = await response.json();
      if (reqSeq !== reqSeqRef.current || categoryRef.current !== targetCategory) return;
      setBatch(result);
    });
  }
  return (
    <>
      <section className="card">
        <h2>选题与中期导入</h2>
        <label>
          培养环节
          <select
            aria-label="培养环节"
            value={category}
            disabled={busy}
            onChange={(e) => {
              reqSeqRef.current += 1;
              setCategory(e.target.value);
              setImportResult(undefined);
              setBatch(null);
            }}
          >
            <option value="topic">选题</option>
            <option value="midterm">中期</option>
          </select>
        </label>
        <p>
          先选「选题」或「中期」，用对应模板上传。核对预览后再确认。
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {importResult && <ImportFeedback result={importResult} />}
        <a href={`/api/templates/milestones/${category}`}>下载环节模板 v1</a>
        <p>
          <a href={`/api/templates/milestones/${category}?sample=true`}>
            下载明确标注的合成样例（含错误行）
          </a>
        </p>
        <ValidatedForm maxFileBytes={8 * 1024 * 1024}
          onSubmit={(e) => {
            e.preventDefault();
            return upload();
          }}
        >
          <CollegeSelect label="来源学院" value={college} onChange={setCollege} />
          <label>
            来源专业
            <input
              value={sourceMajor}
              onChange={(e) => setSourceMajor(e.target.value)}
            />
          </label>
          <label>
            来源部门
            <input
              required
              maxLength={100}
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
            />
          </label>
          <label>
            选题与中期 Excel
            <input
              required
              type="file"
              accept=".xlsx"
              disabled={busy}
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
          <button disabled={busy}>上传并预览</button>
        </ValidatedForm>
        {batch && (
          <>
            {Object.entries(batch.column_mapping ?? {}).map(([source, target]) => (
              <p key={source}>列名映射 · {source} → {target}</p>
            ))}
            <h3>
              批次 {batch.id} · 共 {batch.total} 行
            </h3>
            <p>
              {Object.entries(batch.counts)
                .map(([state, count]) => `${evidenceValue(state)} ${count} 条`)
                .join(" / ")}
            </p>
            {!batch.confirmed && !canConfirm && <ImportFeedback />}
            <button
              disabled={busy || !canConfirm}
              onClick={() => {
                const targetCategory = categoryRef.current;
                const reqSeq = ++reqSeqRef.current;
                const batchId = batch.id;
                void act(async () => {
                  const confirmed = (await fetcher(
                    `/api/milestone-imports/${batchId}/confirm`,
                    "POST",
                    undefined,
                    csrf,
                  )) as Batch;
                  if (reqSeq !== reqSeqRef.current || categoryRef.current !== targetCategory) return;
                  const imported = (confirmed.counts.imported ?? 0) + (confirmed.counts.pending ?? 0);
                  setImportResult(importBatchResult(confirmed, imported));
                  setBatch(imported === 0 || confirmed.counts.pending ? confirmed : null);
                  if (imported === 0) return;
                  setFile(null);
                });
              }}
            >
              确认导入有效行
            </button>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>原始行</th>
                    <th>状态</th>
                    <th>数据</th>
                    <th>原因</th>
                  </tr>
                </thead>
                <tbody>
                  {batch.rows.map((row) => (
                    <tr key={row.id}>
                      <td>{row.row_number}</td>
                      <td>{evidenceValue(row.state)}</td>
                      <td><EvidenceDetails data={row.data} /></td>
                      <td>{row.error}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
      <AttachmentPanel csrf={csrf} />
    </>
  );
}
