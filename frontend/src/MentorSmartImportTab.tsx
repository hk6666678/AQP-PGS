import { useState, type FormEvent } from "react";
import { responseError } from "./api";
import { ImportFeedback, type ImportResult } from "./ImportFeedback";
import { ValidatedForm } from "./ValidatedForm";
import {
  importTypes,
  type ImportKind,
  type MentorApi,
} from "./mentorGroupTypes";

const kinds = Object.keys(importTypes) as ImportKind[];
type Preview = {
  id: number;
  row_count: number;
  source_department: string;
  column_mapping?: Record<string, string>;
  detected_kind?: ImportKind;
};

export function MentorSmartImportTab({
  csrf,
  api,
  onImported,
}: {
  csrf: string;
  api: MentorApi;
  onImported: () => Promise<void>;
}) {
  const [kind, setKind] = useState<ImportKind | null>(null);
  const [source, setSource] = useState("研究生院培养办");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [result, setResult] = useState<ImportResult>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const label = kind ? importTypes[kind].label : "";
  const detected = preview?.detected_kind ?? kind;

  function clearPreview() {
    setResult(undefined);
    setPreview(null);
    setError("");
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : String(issue));
    } finally {
      setBusy(false);
    }
  }

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    clearPreview();
    await run(async () => {
      const response = await fetch(
        kind
          ? `/api/mentor-groups/import/${kind}`
          : "/api/mentor-groups/import-auto",
        {
          method: "POST",
          headers: { "X-CSRF-Token": csrf },
          body: data,
        },
      );
      if (!response.ok) {
        const issue = await responseError(response);
        if (kind && issue.message === "Excel无法读取或模板不匹配") {
          throw new Error(
            `无法按「${label}」读取此文件。请确认所选类型，或下载当前模板后重新填写上传。`,
          );
        }
        throw issue;
      }
      setPreview(await response.json());
    });
  }

  function confirm() {
    if (!preview) return;
    void run(async () => {
      const response = await api<{ items: unknown[] }>(
        `previews/${preview.id}/confirm`,
        "POST",
      );
      setResult({ imported: response.items.length, skipped: 0 });
      if (response.items.length) {
        setPreview(null);
        await onImported();
      }
    });
  }

  return (
    <section className="mentor-block mentor-import">
      <h3>智能导入</h3>
      <div className="mentor-import-modes" role="group" aria-label="导入类型">
        {[null, ...kinds].map((mode, index) => (
          <button
            key={mode ?? "auto"}
            type="button"
            className="secondary"
            disabled={busy}
            aria-pressed={kind === mode}
            onClick={() => {
              if (kind === mode) return;
              clearPreview();
              setKind(mode);
            }}
          >
            {mode
              ? `${["①", "②", "③"][index - 1]} ${importTypes[mode].label}导入`
              : "✨ 智能自动识别（推荐）"}
          </button>
        ))}
      </div>
      <div className="mentor-template-strip">
        <span>标准模板</span>
        {kinds.map((mode) => (
          <a
            key={mode}
            className={kind === mode ? "is-active" : undefined}
            href={`/api/mentor-groups/templates/${mode}`}
            download
          >
            下载{importTypes[mode].label}模板
          </a>
        ))}
      </div>
      <ValidatedForm
        key={kind ?? "auto"}
        className="mentor-upload-form"
        maxFileBytes={5 * 1024 * 1024}
        onSubmit={prepare}
        onChange={clearPreview}
      >
        <fieldset disabled={busy}>
          <label>
            来源部门
            <input
              name="source_department"
              required
              maxLength={100}
              value={source}
              onChange={(event) => setSource(event.target.value)}
            />
          </label>
          <label>
            {kind ? `${label} Excel` : "任意导师/课题组/学生关系 Excel"}
            <input type="file" name="file" accept=".xlsx" required />
          </label>
          <button disabled={busy}>
            {kind ? `预览${label}导入` : "自动识别并预览"}
          </button>
        </fieldset>
      </ValidatedForm>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {result && <ImportFeedback result={result} />}
      {preview && (
        <section className="mentor-form" aria-label="导入预览">
          <h4>{detected ? importTypes[detected].label : ""}导入预览</h4>
          <p>
            可写入 {preview.row_count} 行 · 来源部门 {preview.source_department}
          </p>
          {!!Object.keys(preview.column_mapping ?? {}).length && (
            <details>
              <summary>列名映射</summary>
              <ul>
                {Object.entries(preview.column_mapping ?? {}).map(
                  ([source, target]) => (
                    <li key={source}>
                      {source} → {target}
                    </li>
                  ),
                )}
              </ul>
            </details>
          )}
          {preview.row_count === 0 && <ImportFeedback />}
          <div className="actions">
            <button
              type="button"
              disabled={busy || preview.row_count === 0 || !!result}
              onClick={confirm}
            >
              确认导入
            </button>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={clearPreview}
            >
              取消导入
            </button>
          </div>
        </section>
      )}
    </section>
  );
}
