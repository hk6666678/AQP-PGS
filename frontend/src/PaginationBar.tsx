import { useState } from "react";

type Props = {
  label: string;
  total: number;
  page: number;
  size: number;
  onPage: (page: number) => void;
  onSize: (size: number) => void;
};

export function usePagedRows<T>(rows: T[]) {
  const [requested, onPage] = useState(1);
  const [size, setSize] = useState(10);
  const total = rows.length;
  const page = Math.min(requested, Math.max(1, Math.ceil(total / size)));
  function onSize(value: number) {
    setSize(value);
    onPage(1);
  }
  return { rows: rows.slice((page - 1) * size, page * size), bar: { total, page, size, onPage, onSize } };
}

export function PaginationBar({ label, total, page, size, onPage, onSize }: Props) {
  const last = Math.max(1, Math.ceil(total / size));
  const pages = [...new Set([1, page - 1, page, page + 1, last])]
    .filter(n => n >= 1 && n <= last).sort((a, b) => a - b);
  return <div role="navigation" className="pagination-bar" aria-label={label + "分页"}>
    <span aria-live="polite">共 {total} 条 · 第 {page} / {last} 页</span>
    <button type="button" className="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>上一页</button>
    {pages.map((n, i) => <span key={n} className="pagination-step">
      {i > 0 && n - pages[i - 1] > 1 && <span aria-hidden="true">…</span>}
      <button type="button" className="secondary" aria-label={`第 ${n} 页`} aria-current={n === page ? "page" : undefined} onClick={() => onPage(n)}>{n}</button>
    </span>)}
    <button type="button" className="secondary" disabled={page >= last} onClick={() => onPage(page + 1)}>下一页</button>
    <label>每页条数<select value={size} onChange={e => onSize(Number(e.target.value))}>
      {[10, 20, 50].map(n => <option key={n} value={n}>{n} 条</option>)}
    </select></label>
  </div>;
}
