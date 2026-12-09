import { EvidenceDetails, evidenceValue } from "./EvidenceDetails";
import { CollegeSelect } from "./CollegeSelect";
import { useState } from "react";
type Batch = {
  column_mapping?: Record<string, string>;
  id: number;
  total: number;
  counts: Record<string, number>;
  rows: {
    id: number;
    row_number: number;
    state: string;
    error: string;
    existing?: unknown;
    data: Record<string, unknown>;
  }[];
};
export function CoursePanel({ csrf }: { csrf: string }) {
  const [batch, setBatch] = useState<Batch | null>(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  async function call(url: string, body?: FormData, isConfirm = false) {
    setBusy(true);
    setError("");
    if (!isConfirm) setNotice("");
    try {
      const response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf },
        body,
      });
      const result = await response.json();
      if (!response.ok)
        throw new Error(
          typeof result.detail === "string" ? result.detail : "请求失败",
        );
      if (isConfirm) {
        const summary = Object.entries((result as Batch).counts ?? {})
          .map(([k, v]) => `${evidenceValue(k)} ${v} 条`)
          .join(" / ");
        setNotice(`✓ 课程导入成功！批次 ${(result as Batch).id}（${summary}）。`);
        setBatch(null);
      } else {
        setBatch(result);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card">
      <h2>课程导入与待关联记录</h2>
      <p>
        下载模板，上传 Excel，核对预览后确认。学号请保存为文本，缺失成绩可留空。
      </p>
      <a href="/api/templates/courses">下载课程模板 v1</a>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          style={{
            background: "#ecfdf5",
            border: "1px solid #10b981",
            color: "#065f46",
            padding: "10px 14px",
            borderRadius: "8px",
            fontWeight: 600,
            marginBottom: "12px",
          }}
        >
          {notice}
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setBatch(null);
          void call(
            "/api/imports/courses/preview",
            new FormData(e.currentTarget),
          );
        }}
      >
        <label>
          课程来源部门
          <input name="source_department" required maxLength={100} />
        </label>
        <CollegeSelect label="来源学院" name="college" />
        <label>
          来源专业
          <input name="major" />
        </label>
        <label>
          课程 Excel
          <input name="file" type="file" accept=".xlsx" required />
        </label>
        <button disabled={busy}>预览课程</button>
      </form>
      {batch && (
        <>
            {Object.entries(batch.column_mapping ?? {}).map(([source, target]) => (
              <p key={source}>列名映射 · {source} → {target}</p>
            ))}
          <h3>
            课程批次 {batch.id} · 共 {batch.total} 行
          </h3>
          <p>
            {Object.entries(batch.counts)
              .map(([k, v]) => `${evidenceValue(k)} ${v} 条`)
              .join(" / ")}
          </p>
          <button
            disabled={busy}
            onClick={() =>
              void call(`/api/imports/courses/${batch.id}/confirm`, undefined, true)
            }
          >
            确认课程有效及待关联行
          </button>
          <table>
            <thead>
              <tr>
                <th>原始行</th>
                <th>状态</th>
                <th>课程数据</th>
                <th>原因</th>
              </tr>
            </thead>
            <tbody>
              {batch.rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.row_number}</td>
                  <td>{evidenceValue(row.state)}</td>
                  <td>
                    <EvidenceDetails data={row.data} />
                    {row.existing !== undefined && (
                      <details><summary>当前版本</summary><EvidenceDetails data={row.existing} /></details>
                    )}
                  </td>
                  <td>{row.error}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button
            disabled={busy}
            onClick={async () => {
              const r = await fetch(`/api/imports/courses/${batch.id}`);
              if (r.ok) setBatch(await r.json());
              else setError("批次不存在或权限已变化");
            }}
          >
            刷新关联状态
          </button>
        </>
      )}
    </section>
  );
}
