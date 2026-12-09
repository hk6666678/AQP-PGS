import { responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { useEffect, useState, type FormEvent } from "react";

type KnowledgeDoc = {
  id: number;
  title: string;
  category: string;
  source: string;
  file_name: string;
  chunk_count: number;
  created_at: number;
};

type SearchHit = {
  chunk_id: number;
  doc_id: number;
  doc_title: string;
  category: string;
  source: string;
  chunk_index: number;
  score: number;
  content: string;
};

export function KnowledgeBasePanel({ csrf }: { csrf: string }) {
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [totalChunks, setTotalChunks] = useState(0);
  const [query, setQuery] = useState("博士论文盲审创新性与答辩结论标准");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function loadDocs() {
    const res = await fetch("/api/knowledge/documents");
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw Error(typeof data.detail === "string" ? data.detail : "知识文档列表加载失败，请刷新重试");
    }
    const data = await res.json();
    setDocs(data.items ?? []);
    setTotalChunks(data.total_chunks ?? 0);
  }

  async function runSearch(q = query) {
    if (!q.trim()) return;
    const res = await fetch(`/api/knowledge/search?q=${encodeURIComponent(q)}&top_k=5`);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw Error(typeof data.detail === "string" ? data.detail : "知识检索失败，请刷新重试");
    }
    const data = await res.json();
    setHits(data.items ?? []);
  }

  useEffect(() => {
    void loadDocs().catch((err) => setError(err instanceof Error ? err.message : "知识文档列表加载失败，请刷新重试"));
    void runSearch().catch((err) => setError(err instanceof Error ? err.message : "知识检索失败，请刷新重试"));
  }, []);

  async function uploadDoc(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const fd = new FormData(form);
      const res = await fetch("/api/knowledge/documents", {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: fd,
      });
      if (!res.ok) throw await responseError(res, "入库失败");
      const data = await res.json();
      setNotice(`已入库「${data.title}」，自动切分为 ${data.chunk_count} 个知识片段`);
      form.reset();
      await loadDocs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "入库失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeDoc(doc: KnowledgeDoc) {
    if (busy) return;
    const confirmed = window.confirm(
      `确认删除知识文档「${doc.title}」？其全部 ${doc.chunk_count} 个知识切片将一并删除，且不可恢复。`,
    );
    if (!confirmed) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await fetch(`/api/knowledge/documents/${doc.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrf },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw Error(typeof data.detail === "string" ? data.detail : "删除失败，请稍后重试");
      }
      setNotice(`已删除知识文档「${doc.title}」`);
      await loadDocs();
      await runSearch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card cockpit-stage-enter" aria-label="评价研究生知识库与RAG增强">
      <div className="sr-card-head">
        <div>
          <h3>评价研究生知识库（大模型 RAG 增强）</h3>
          <p className="sr-muted-note">
            维护培养方案、评审细则与盲审锚点；大模型生成 AI 专家详评时将自动检索相关条文注入上下文（以 K1/K2 徽章溯源）。
          </p>
        </div>
        <span className="sr-pill">
          {docs.length} 份文档 · {totalChunks} 个知识切片
        </span>
      </div>

      {notice && <div className="iw-result-box" role="status">{notice}</div>}
      {error && <p role="alert" className="error">{error}</p>}

      <div className="sr-two-col" style={{ marginBottom: 16 }}>
        <div className="sr-card">
          <h4>RAG 检索测试</h4>
          <ValidatedForm
            className="iw-upload-form"
            onSubmit={(e) => {
              e.preventDefault();
              void runSearch(query).catch((err) => setError(err instanceof Error ? err.message : "知识检索失败，请刷新重试"));
            }}
          >
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="输入评价问题测试知识库召回…"
              style={{ flex: 1 }}
            />
            <button type="submit">检索 Top-5</button>
          </ValidatedForm>
          {hits.length > 0 ? (
            <div className="iw-checks">
              {hits.map((h, idx) => (
                <div key={h.chunk_id} className="tq-dim-card">
                  <div className="tq-dim-head">
                    <strong>
                      <span className="ev-ref-badge">K{idx + 1}</span>
                      {h.doc_title}
                    </strong>
                    <span className="sr-pill">相关度 {h.score}</span>
                  </div>
                  <p className="tq-dim-comment">{h.content}</p>
                </div>
              ))}
            </div>
          ) : (
            <p className="sr-empty-line">暂无命中切片。</p>
          )}
        </div>

        <div className="sr-card">
          <h4>录入 / 上传知识文档</h4>
          <ValidatedForm maxFileBytes={2_000_000} onSubmit={uploadDoc} validate={form => {
            const fields = new FormData(form);
            const file = fields.get("file");
            if (!(file instanceof File && file.name) && !String(fields.get("content") ?? "").trim()) {
              return "请粘贴知识文档正文或选择上传文件";
            }
          }}>
            <label>文档标题<input name="title" required maxLength={200} placeholder="例如：2026年博士拔尖人才评审细则" /></label>
            <div className="sr-two-col">
              <label>
                分类
                <select name="category" defaultValue="评审标准">
                  <option value="评审标准">评审标准</option>
                  <option value="培养方案">培养方案</option>
                  <option value="奖学金细则">奖学金细则</option>
                  <option value="典型案例">典型案例</option>
                </select>
              </label>
              <label>来源部门<input name="source" maxLength={100} defaultValue="研究生院 / 学院" /></label>
            </div>
            <label>上传文件（.txt / .md / .docx，可选）<input type="file" name="file" accept=".txt,.md,.docx" /></label>
            <label>或直接粘贴正文<textarea name="content" maxLength={200000} rows={4} placeholder="粘贴评审条文或培养规范，系统自动按段落切片…" /></label>
            <button type="submit" disabled={busy}>
              {busy && <span className="btn-spinner" aria-hidden="true" />}
              {busy ? "正在切片入库…" : "切片并入库"}
            </button>
          </ValidatedForm>
        </div>
      </div>

      <h4>已入库知识文档（{docs.length}）</h4>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>文档标题</th>
              <th>分类</th>
              <th>来源</th>
              <th className="num">切片数</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td><strong>{d.title}</strong></td>
                <td><span className="sr-pill">{d.category}</span></td>
                <td>{d.source}</td>
                <td className="sr-num num">{d.chunk_count}</td>
                <td>
                  <button type="button" className="sr-clear-filter" disabled={busy} onClick={() => void removeDoc(d)}>
                    删除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
