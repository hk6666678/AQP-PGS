export type ImportResult = { imported: number; skipped: number };

export function ImportFeedback({ result }: { result?: ImportResult }) {
  if (!result) {
    return <p className="import-feedback import-feedback-warning" role="alert">本次文件无新增有效数据，已拦截导入。</p>;
  }
  const { imported, skipped } = result;
  const success = imported > 0 && skipped === 0;
  return (
    <p className={`import-feedback import-feedback-${success ? "success" : "warning"}`} role={imported ? "status" : "alert"}>
      {imported === 0
        ? "未导入任何新记录（全部为重复或异常记录）"
        : skipped > 0
          ? `导入完成：成功导入 ${imported} 条，跳过重复/异常 ${skipped} 条`
          : `✓ 导入成功，共 ${imported} 条`}
    </p>
  );
}
