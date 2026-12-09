export type ImportRowError = { row: number; message: string };
export type ImportResult = {
  imported: number;
  skipped: number;
  duplicates?: number;
  invalid?: number;
  pending?: number;
  errors?: ImportRowError[];
};

export function ImportFeedback({ result }: { result?: ImportResult }) {
  if (!result) {
    return <p className="import-feedback import-feedback-warning" role="alert">本次文件无新增有效数据，已拦截导入。</p>;
  }
  const { imported, skipped, duplicates, invalid, pending, errors } = result;
  const success = imported > 0 && skipped === 0 && !pending;
  const reasons = [
    duplicates ? `重复 ${duplicates} 条` : "",
    invalid ? `字段缺失或错误 ${invalid} 条` : "",
  ].filter(Boolean).join("、");
  return (
    <div>
      <p className={`import-feedback import-feedback-${success ? "success" : "warning"}`} role={imported > 0 ? "status" : "alert"}>
        {imported ? `成功导入 ${imported} 条` : "未导入任何新记录"}
        {skipped > 0 ? `，跳过 ${skipped} 条（${reasons || "重复或异常"}）` : ""}
        {pending ? `，其中待关联 ${pending} 条` : ""}
      </p>
      {errors?.length ? <ul>{errors.map(({ row, message }, index) => <li key={`${row}-${index}`}>第 {row} 行：{message}</li>)}</ul> : null}
    </div>
  );
}

export async function matchesUploadedFile(file: File, hashes: (string | undefined)[]) {
  if (!crypto.subtle || !hashes.some(Boolean)) return false;
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
  const digest = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  return hashes.includes(digest);
}

export function importBatchResult(batch: {
  total: number;
  counts: Record<string, number>;
  rows: { row_number: number; state: string; error: string }[];
}, imported: number): ImportResult {
  return {
    imported,
    skipped: batch.total - imported,
    pending: batch.counts.pending,
    duplicates: batch.counts.duplicate,
    invalid: batch.counts.invalid,
    errors: batch.rows.filter(row => row.error && row.state !== "pending")
      .map(row => ({ row: row.row_number, message: row.error })),
  };
}
