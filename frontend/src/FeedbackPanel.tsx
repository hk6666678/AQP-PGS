import { ValidatedForm } from "./ValidatedForm";
import { PaginationBar, usePagedRows } from "./PaginationBar";
import { responseError } from "./api";
import { useEffect, useState } from "react";

type Feedback = { id: number; message: string; reply: string | null; name?: string };

export function FeedbackPanel({ student, csrf }: { student: boolean; csrf: string }) {
  const [items, setItems] = useState<Feedback[] | null>(null);
  const feedback = usePagedRows(items ?? []);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [lengths, setLengths] = useState<Record<number, number>>({});
  const [busy, setBusy] = useState(false);
  const [revision, refresh] = useState(0);
  useEffect(() => {
    let active = true;
    setItems(null);
    setError("");
    fetch(student ? "/api/student/me/feedback" : "/api/feedback").then(async response => {
      if (!response.ok) throw Error("反馈加载失败");
      const data = await response.json();
      if (active) setItems(data);
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [student, revision]);

  function form(id?: number) {
    return <ValidatedForm onSubmit={async event => {
      event.preventDefault();
      const target = event.currentTarget;
      const value = String(new FormData(target).get("text")).trim();
      if (busy) return;
      setBusy(true);
      setNotice("");
      setError("");
      try {
        const response = await fetch(student ? "/api/student/me/feedback" : `/api/feedback/${id}`, {
          method: student ? "POST" : "PATCH",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify(student ? { message: value } : { reply: value }),
        });
        if (!response.ok) throw await responseError(response, "保存反馈失败，请刷新后重试");
        target.reset();
        setLengths(previous => ({ ...previous, [id ?? 0]: 0 }));
        setNotice(student ? "反馈已提交，等待处理。" : "回复已保存，此反馈已处理。");
        refresh(n => n + 1);
      } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
    }}>
      <label>{student ? "事实异议或补充说明" : "处理回复"}<textarea name="text" required maxLength={2000} aria-describedby={`feedback-length-${id ?? 0}`}
        onChange={event => setLengths({ ...lengths, [id ?? 0]: event.target.value.length })} /></label>
      <p className="muted" id={`feedback-length-${id ?? 0}`}>{lengths[id ?? 0] ?? 0} / 2000 字符</p>
      <button disabled={busy}>{student ? "提交反馈" : "回复并标记已处理"}</button>
    </ValidatedForm>;
  }
  return <section className="card"><h2>培养事实反馈</h2>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {student && form()}
    {items?.length === 0 && (
      <p className="sr-muted-note">
        {student ? "暂无反馈记录，可在上方提交事实异议或补充说明。" : "暂无待处理反馈。"}
      </p>
    )}
    {feedback.rows.map(item => <article key={item.id}><strong>{item.name} {item.reply ? "已处理" : "待处理"}</strong>
      <p>{item.message}</p>{item.reply && <p>回复：{item.reply}</p>}
      {!student && !item.reply && form(item.id)}
    </article>)}
    {items && <PaginationBar label="培养事实反馈" {...feedback.bar} />}
  </section>;
}
