import { apiErrorMessage, responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { ImportFeedback, type ImportResult, type ImportRowError } from "./ImportFeedback";
import { PaginationBar, usePagedRows } from "./PaginationBar";
import { useEffect, useState, type FormEvent } from "react";

type JournalItem = {
  id: number;
  name: string;
  issn: string;
  discipline: string;
  cas_quartile: string;
  ccf_rank: string;
  impact_factor: number | null;
  importance_points: number;
  catalogue: string;
};

type PaperCitationItem = {
  id: number;
  business_key: string;
  title: string;
  journal: string;
  year: string;
  doi: string;
  citation_count: number | null;
  citation_source: string | null;
  citation_date: string | null;
};

function tierFromPoints(pts: number): { code: string; tone: string } {
  if (pts >= 95) return { code: "A+ 顶刊", tone: "sr-badge sr-badge--ok" };
  if (pts >= 80) return { code: "A 一档", tone: "sr-badge sr-badge--ok" };
  if (pts >= 60) return { code: "B 二档", tone: "sr-badge sr-badge--muted" };
  return { code: "C 三档", tone: "sr-badge sr-badge--muted" };
}

export function JournalKnowledgePanel({ csrf }: { csrf: string }) {
  const [tab, setTab] = useState<"journals" | "citations">("journals");
  const [journals, setJournals] = useState<JournalItem[]>([]);
  const [papers, setPapers] = useState<PaperCitationItem[]>([]);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState<ImportResult>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const paperPage = usePagedRows(papers);
  const journalPage = usePagedRows(journals);
  async function loadJournals(q = query) {
    const res = await fetch(`/api/journal-knowledge?q=${encodeURIComponent(q)}`);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw Error(typeof data.detail === "string" ? data.detail : "期刊列表加载失败，请刷新重试");
    }
    const data = await res.json();
    journalPage.bar.onPage(1);
    setJournals(data.items ?? []);
  }

  async function loadPapers() {
    const res = await fetch("/api/journal-knowledge/citations/papers");
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw Error(typeof data.detail === "string" ? data.detail : "论文引用列表加载失败，请刷新重试");
    }
    const data = await res.json();
    setPapers(data.items ?? []);
  }

  useEffect(() => {
    void loadJournals("").catch((err) => setError(err instanceof Error ? err.message : "期刊列表加载失败，请刷新重试"));
    void loadPapers().catch((err) => setError(err instanceof Error ? err.message : "论文引用列表加载失败，请刷新重试"));
  }, []);

  async function saveJournal(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const fd = new FormData(form);
    setError("");
    setNotice("");
    const name = String(fd.get("name") ?? "").trim();
    if (!name) {
      setError("请输入期刊名称");
      return;
    }
    if (saving) return;
    setSaving(true);
    const impRaw = String(fd.get("impact_factor") ?? "").trim();
    try {
      const res = await fetch("/api/journal-knowledge", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({
          name,
          issn: String(fd.get("issn") ?? "").trim(),
          discipline: String(fd.get("discipline") ?? "").trim() || "管理科学与工程 / 交叉学科",
          cas_quartile: String(fd.get("cas_quartile") ?? "").trim(),
          ccf_rank: String(fd.get("ccf_rank") ?? "").trim(),
          impact_factor: impRaw ? Number(impRaw) : null,
          importance_points: Number(fd.get("importance_points") ?? 50),
          catalogue: String(fd.get("catalogue") ?? "").trim(),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(apiErrorMessage(res.status, data.detail, "保存失败，请稍后重试"));
        return;
      }
      setNotice(`已${data.updated ? "更新" : "新增"}期刊「${data.name}」`);
      form.reset();
      await loadJournals();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  }

  async function importJournals(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setImporting(true);
    setImportResult(undefined);
    setError("");
    setNotice("");
    try {
      const res = await fetch("/api/journal-knowledge/import", {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: new FormData(form),
      });
      if (!res.ok) throw await responseError(res, "期刊导入失败");
      const data = await res.json();
      const { upserted, duplicates, errors } = data as { upserted: number; duplicates: number; errors: ImportRowError[] };
      setImportResult({ imported: upserted, skipped: duplicates + errors.length, duplicates, invalid: errors.length, errors });
      if (upserted) {
        form.reset();
        await loadJournals();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "期刊导入失败");
    } finally {
      setImporting(false);
    }
  }

  async function removeJournal(journal: JournalItem) {
    if (saving) return;
    const confirmed = window.confirm(
      `确认删除期刊条目「${journal.name}」？删除后不可恢复。`,
    );
    if (!confirmed) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const res = await fetch(`/api/journal-knowledge/${journal.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrf },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw Error(typeof data.detail === "string" ? data.detail : "删除失败，请稍后重试");
      }
      setNotice(`已删除期刊条目「${journal.name}」`);
      await loadJournals();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请稍后重试");
    } finally {
      setSaving(false);
    }
  }

  async function fetchCitation(paper: PaperCitationItem) {
    if (busyId !== null) return;
    setBusyId(paper.id);
    setError("");
    setNotice("");
    try {
      const res = await fetch(`/api/journal-knowledge/citations/fetch/${paper.id}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
      });
      if (!res.ok) throw await responseError(res, "检索失败");
      const data = await res.json();
      setNotice(`「${paper.title}」检索成功：引用量 ${data.cited_by_count} 次（来源：${data.source}）`);
      await loadPapers();
    } catch (err) {
      setError(err instanceof Error ? err.message : "检索失败");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="card cockpit-stage-enter" aria-label="期刊重要性知识库与论文引用量检索">
      <div className="sr-card-head">
        <div>
          <h3>期刊重要性知识库与论文引用量检索</h3>
          <p className="sr-muted-note">
            维护中科院分区 / CCF / 影响因子与重要度分值，并支持通过 OpenAlex / Crossref 一键检索已发表论文引用量。
          </p>
        </div>
        <div className="cockpit-tabs">
          <button
            type="button"
            className={`cockpit-tab${tab === "journals" ? " is-active" : ""}`}
            onClick={() => setTab("journals")}
          >
            期刊重要性知识库（{journals.length}）
          </button>
          <button
            type="button"
            className={`cockpit-tab${tab === "citations" ? " is-active" : ""}`}
            onClick={() => setTab("citations")}
          >
            发表论文引用量检索（{papers.length}）
          </button>
        </div>
      </div>

      {notice && <div className="iw-result-box" role="status">{notice}</div>}
      {error && <p role="alert" className="error">{error}</p>}

      {tab === "journals" && (
        <div>
          <div className="iw-result-box" style={{ marginBottom: 12 }}>
            <strong>权威分级打分策略（响应“破五唯” · 学科目录分档 + 代表作封顶制）：</strong>
            A+ 顶刊（CNS，100 分）· A 一档（中科院一区 Top / CCF-A / UTD24 / FMS-T1，80–90 分）· B 二档（中科院二区 / CCF-B / CSSCI，60–75 分）· C 三档（核心期刊，40–55 分）；可按学院目录随时调整。
          </div>
          <ValidatedForm
            className="iw-upload-form"
            onSubmit={(e) => {
              e.preventDefault();
              void loadJournals(query).catch((err) => setError(err instanceof Error ? err.message : "期刊列表加载失败，请刷新重试"));
            }}
          >
            <input
              type="search"
              placeholder="搜索期刊名 / ISSN / 目录级别…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button type="submit">检索期刊</button>
          </ValidatedForm>

          <details className="sr-details" style={{ marginBottom: 14 }}>
            <summary>新增或更新期刊条目</summary>
            <ValidatedForm onSubmit={(e) => void saveJournal(e)} style={{ marginTop: 10 }}>
              <div className="sr-two-col">
                <label>期刊名称<input name="name" required maxLength={200} placeholder="例如：Nature / 管理世界" /></label>
                <label>ISSN<input name="issn" required maxLength={9} pattern="[0-9]{4}-?[0-9]{3}[0-9Xx]" title="ISSN 须为 8 位，末位可以是 X，例如 0028-0836" placeholder="例如：0028-0836" /></label>
                <label>中科院分区<input name="cas_quartile" maxLength={40} placeholder="例如：一区 Top" /></label>
                <label>CCF 分级<input name="ccf_rank" maxLength={40} placeholder="例如：CCF-A" /></label>
                <label>影响因子<input name="impact_factor" type="number" min="0" max="500" step="0.1" placeholder="例如：12.5" /></label>
                <label>重要度分值<input name="importance_points" type="number" min="0" max="200" step="0.5" defaultValue="80" required /></label>
              </div>
              <label>目录标签<input name="catalogue" maxLength={160} placeholder="例如：国际顶刊 / 中文核心A类" /></label>
              <button type="submit" disabled={saving}>{saving ? "处理中…" : "保存期刊"}</button>
            </ValidatedForm>
          </details>

          <details className="sr-details" style={{ marginBottom: 14 }}>
            <summary>批量导入期刊</summary>
            <p>支持 Excel 和 CSV，表头需包含期刊名称。已有同名期刊将跳过。</p>
            <ValidatedForm maxFileBytes={10 * 1024 * 1024} className="iw-upload-form" onSubmit={importJournals}>
              <label>期刊文件<input type="file" name="file" accept=".xlsx,.csv" required /></label>
              <button type="submit" disabled={importing}>上传期刊</button>
            </ValidatedForm>
            {importResult && <ImportFeedback result={importResult} />}
          </details>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>期刊名称</th>
                  <th className="num">ISSN</th>
                  <th>目录级别</th>
                  <th>中科院 / 权威分级</th>
                  <th className="num">参考 IF</th>
                  <th className="num">档位与分值</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {journalPage.rows.map((j) => {
                  const tier = tierFromPoints(j.importance_points);
                  return (
                    <tr key={j.id}>
                      <td><strong>{j.name}</strong></td>
                      <td className="sr-num num">{j.issn || "—"}</td>
                      <td>{j.catalogue || "—"}</td>
                      <td>{[j.cas_quartile, j.ccf_rank].filter(Boolean).join(" / ") || "—"}</td>
                      <td className="sr-num num">{j.impact_factor != null ? j.impact_factor.toFixed(1) : "—"}</td>
                      <td className="sr-num num">
                        <span className={tier.tone} style={{ marginRight: 6 }}>{tier.code}</span>
                        <strong>{j.importance_points}</strong>
                      </td>
                      <td>
                        <button type="button" className="sr-clear-filter" disabled={saving || importing} onClick={() => void removeJournal(j)}>
                          删除
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <PaginationBar label="期刊目录" {...journalPage.bar} />
        </div>
      )}

      {tab === "citations" && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>论文题名</th>
                <th>期刊 / 年度</th>
                <th className="num">当前引用量</th>
                <th>检索来源 / 日期</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {paperPage.rows.map((p) => (
                <tr key={p.id}>
                  <td><strong>{p.title}</strong></td>
                  <td>{[p.journal, p.year].filter(Boolean).join(" · ") || "—"}</td>
                  <td className="sr-num num">
                    <strong>{p.citation_count != null ? `${p.citation_count} 次` : "未检索"}</strong>
                  </td>
                  <td>
                    {p.citation_source ? `${p.citation_source} (${p.citation_date ?? ""})` : "—"}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="sr-clear-filter"
                      disabled={busyId !== null}
                      onClick={() => void fetchCitation(p)}
                    >
                      {busyId === p.id && <span className="btn-spinner" aria-hidden="true" />}
                      {busyId === p.id ? "检索中…" : "一键检索引用量"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <PaginationBar label="论文引用" {...paperPage.bar} />
        </div>
      )}
    </section>
  );
}
