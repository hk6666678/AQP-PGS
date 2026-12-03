import { CollegeSelect } from "./CollegeSelect";
import { useEffect, useState } from "react";
type Batch = {
  id: string;
  valid_count: number;
    column_mapping?: Record<string, string>;
  errors: { row: number; message: string }[];
};
type Template = {
  version: string;
  state: string;
  simulation: boolean;
  items: Record<string, number>;
  confirmed_by?: string;
  basis?: string;
};
type Item = {
  id: number;
  category: string;
  paper_version_id: number;
  batch: string;
  anonymous_code: string;
  template_version: string;
  scores: Record<string, number>;
  comment?: string;
};
export function AssessmentPanel({ csrf }: { csrf: string }) {
  const [items, setItems] = useState<Item[]>([]),
    [batch, setBatch] = useState<Batch>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false),
    [notice, setNotice] = useState(""),
    [templates, setTemplates] = useState<Template[]>([]);
  const [distribution, setDistribution] = useState<{
    basis: string;
    items: { category: string; template_version: string; item: string; count: number;
      mean: number; median: number; minimum: number; maximum: number; std: number;
      buckets: { low: number; high: number; includes_high: boolean; count: number }[] }[];
  }>();
  const [distributionError, setDistributionError] = useState("");
  const [keywordResult, setKeywordResult] = useState<{
    counts: Record<string, number>; scanned: number; skipped: number;
    categories?: Record<string, { review_id: number; quote: string }[]>;
    quotes?: { word: string; review_id?: number; record_id?: number; paper_version_id: number | null; quote: string }[];
    quotes_truncated?: boolean;
  }>();
  const [keywordBusy, setKeywordBusy] = useState(false);
  const [search, setSearch] = useState("");
  const [pageIndex, setPageIndex] = useState(1);
  const pageSize = 10;
  const comparisons = new Map<string, { paper: number; template: string; item: string; blind: number[]; defense: number[] }>();
  for (const row of items) {
    for (const [item, score] of Object.entries(row.scores)) {
      const key = JSON.stringify([row.paper_version_id, row.template_version, item]);
      const pair = comparisons.get(key) ?? { paper: row.paper_version_id, template: row.template_version, item, blind: [], defense: [] };
      (row.category === "blind_reviews" ? pair.blind : pair.defense).push(score);
      comparisons.set(key, pair);
    }
  }
  const pairs = [...comparisons.values()].filter(({ blind, defense }) => blind.length && defense.length);
  const mean = (scores: number[]) => scores.reduce((sum, score) => sum + score, 0) / scores.length;
  async function call(url: string, init?: RequestInit) {
    const r = await fetch(url, init);
    const v = await r.json();
    if (!r.ok)
      throw Error(typeof v.detail === "string" ? v.detail : "字段校验失败");
    return v;
  }
  async function load() {
    const v = await call("/api/external-assessments");
    setItems(v.items);
    setLoaded(true);
    setTemplates((await call("/api/external-assessments/templates")).items);
  }
  useEffect(() => {
    void load().catch((e) => setError(String(e)));
  }, []);
  return (
    <section className="assessment-panel">
      <p className="assessment-note">
        评分模板默认使用模拟配置。
      </p>
      {error && (
        <p className="assessment-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="assessment-success" role="status">
          {notice}
        </p>
      )}
      <details className="card assessment-import task-details">
        <summary>导入考核记录</summary>
        <a
          className="secondary assessment-download"
          href="/api/external-assessments/template"
        >
          下载标准Excel模板 · simulation-v1
        </a>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            setBusy(true);
            setError("");
            setNotice("");
            setBatch(undefined);
            try {
              setBatch(
                await call("/api/external-assessments/import/preview", {
                  method: "POST",
                  headers: { "X-CSRF-Token": csrf },
                  body: data,
                }),
              );
            } catch (err) {
              setError(String(err));
            } finally {
              setBusy(false);
            }
          }}
        >
          <label>
            标准Excel文件
            <input
              name="file"
              type="file"
              accept=".xlsx"
              required
              onChange={() => setBatch(undefined)}
            />
          </label>
          <button disabled={busy}>上传并预览</button>
        </form>
      </details>
      <div className="card assessment-records">
        <div className="cockpit-card-head">
          <h3>考核记录</h3>
          <div className="action-row">
            <input
              type="search"
              placeholder="搜索论文版本 / 匿名编号 / 评语…"
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPageIndex(1); }}
              aria-label="筛选考核记录"
              style={{ minWidth: 220, margin: 0 }}
            />
            <button onClick={() => void load().catch((e) => setError(String(e)))}>
              刷新记录
            </button>
          </div>
        </div>
        {!loaded ? (
          <p>正在读取…</p>
        ) : items.length === 0 ? (
          <p>当前范围暂无可见记录。</p>
        ) : (() => {
          const q = search.trim().toLowerCase();
          const filtered = q
            ? items.filter((i) =>
                `${i.paper_version_id} ${i.anonymous_code} ${i.batch} ${i.comment ?? ""}`.toLowerCase().includes(q),
              )
            : items;
          const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
          const safePage = Math.min(pageIndex, totalPages);
          const paged = filtered.slice((safePage - 1) * pageSize, safePage * pageSize);
          return <>
            <div className="table-wrap"><table>
              <thead>
                <tr>
                  <th>类别</th>
                  <th>论文版本</th>
                  <th>批次</th>
                  <th>匿名编号</th>
                  <th>模板版本</th>
                  <th>分项成绩</th>
                  <th>意见</th>
                </tr>
              </thead>
              <tbody>
                {paged.map((i) => (
                  <tr key={i.id}>
                    <td>{i.category === "blind_reviews" ? "盲审" : "答辩"}</td>
                    <td>{i.paper_version_id}</td>
                    <td>{i.batch}</td>
                    <td>{i.anonymous_code}</td>
                    <td>{i.template_version}</td>
                    <td>
                      {Object.entries(i.scores)
                        .map(
                          ([key, value]) =>
                            `${key === "quality" ? "质量" : key}：${value}`,
                        )
                        .join("；")}
                    </td>
                    <td>{i.comment ?? "需原文读取授权"}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            {filtered.length > pageSize && (
              <div className="action-row" style={{ marginTop: 12, alignItems: "center", justifyContent: "space-between" }}>
                <span className="muted">共 {filtered.length} 条记录 · 第 {safePage} / {totalPages} 页（每页 {pageSize} 条）</span>
                <div className="action-row">
                  <button type="button" className="secondary" disabled={safePage <= 1} onClick={() => setPageIndex(safePage - 1)}>上一页</button>
                  <button type="button" className="secondary" disabled={safePage >= totalPages} onClick={() => setPageIndex(safePage + 1)}>下一页</button>
                </div>
              </div>
            )}
          </>;
        })()}
      </div>
      <details className="card">
        <summary>盲审与答辩分项评分分布</summary>
        <button onClick={async () => {
          setDistribution(undefined);
          setDistributionError("");
          try {
            setDistribution(await call("/api/external-assessments/distribution"));
          } catch (error) {
            setDistributionError(String(error));
          }
        }}>查看评分分布</button>
        {distributionError && <p role="alert">{distributionError}</p>}
        {distribution && <>
          <p>{distribution.basis}</p>
          {!distribution.items.length && <p>当前范围内没有可统计的评分。</p>}
          {distribution.items.map((item) => (
            <section key={JSON.stringify([item.category, item.template_version, item.item])}>
              <h4>{item.category === "blind_reviews" ? "盲审" : "答辩"} · {item.template_version} · {item.item}</h4>
              <p>{item.count} 条 · 均值 {item.mean.toFixed(2)} · 中位数 {item.median} · 最低 {item.minimum} · 最高 {item.maximum} · 标准差 {item.std.toFixed(2)}</p>
              {item.buckets.length > 0 && <ul>{item.buckets.map((bucket) => (
                <li key={bucket.low}>[{bucket.low}, {bucket.high}{bucket.includes_high ? "]" : ")"} · {bucket.count} 条</li>
              ))}</ul>}
            </section>
          ))}
        </>}
      </details>
      <details className="card">
        <summary>培养与论文评语关键词统计</summary>
        <form onSubmit={async (e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          const terms = String(data.get("terms")).replaceAll("，", ",");
          const showQuotes = data.get("quotes") === "on";
          setKeywordResult(undefined);
          setError("");
          setKeywordBusy(true);
          try {
            setKeywordResult(await call(`/api/external-assessments/keywords?${new URLSearchParams({
              terms, source: String(data.get("source")), classify: "true", ...(showQuotes ? { quotes: "true" } : {}),
            })}`));
          } catch (err) {
            setError(String(err));
          } finally {
            setKeywordBusy(false);
          }
        }}>
          <label>评语来源<select name="source">
            <option value="blind_reviews">盲审</option><option value="defenses">答辩</option>
            <option value="topic">选题</option><option value="midterm">中期</option>
          </select></label>
          <label>关键词（逗号分隔）<input name="terms" required maxLength={1600}
            defaultValue="创新性,创新点,研究方法,数据不足,论证不足,写作规范,参考文献" /></label>
          <label><input type="checkbox" name="quotes" defaultChecked />同时列出命中这些关键词的评语原句</label>
          <button disabled={keywordBusy}>统计关键词</button>
        </form>
        {keywordResult && <>
          <p>已统计 {keywordResult.scanned} 条，因评语权限不足跳过 {keywordResult.skipped} 条。按字面匹配出现次数。</p>
          <ul>{Object.entries(keywordResult.counts).map(([word, count]) => <li key={word}>{word} · {count} 次</li>)}</ul>
          {keywordResult.quotes && (
            <section aria-label="关键词命中的评语原句">
              <h4>关键词命中的评语原句</h4>
              <p>每条评语对每个关键词只列出第一处命中的句子。原句摘自所选环节的评语。</p>
              {keywordResult.quotes.length ? (
                <div className="table-wrap"><table>
                  <thead><tr><th>关键词</th><th>评语</th><th>论文版本</th><th>原句</th></tr></thead>
                  <tbody>{keywordResult.quotes.map((item) => (
                    <tr key={`${item.word}-${item.review_id ?? item.record_id}`}>
                      <td>{item.word}</td>
                      <td>{item.review_id == null ? "记录" : "评语"} #{item.review_id ?? item.record_id}</td>
                      <td>{item.paper_version_id ?? "—"}</td>
                      <td className="evidence-value">{item.quote}</td>
                    </tr>
                  ))}</tbody>
                </table></div>
              ) : <p>没有命中这些关键词的评语原句。</p>}
              {keywordResult.quotes_truncated && <p>命中原句较多，仅列出前 {keywordResult.quotes.length} 条；可缩小关键词范围或指定论文版本后再查。</p>}
            </section>
          )}
          {keywordResult.categories && (
            <details>
              <summary>评语分类与原句</summary>
              <p>按关键字匹配原句，每类最多显示 20 条。涉及创新的句子也可能是负面评价。</p>
              {Object.entries(keywordResult.categories).map(([topic, excerpts]) => (
                <div key={topic}><h4>{topic}</h4>
                  {excerpts.length ? <ul>{excerpts.map((item, index) => (
                    <li key={`${item.review_id}-${index}`}>评语 #{item.review_id} · {item.quote}</li>
                  ))}</ul> : <p>暂无匹配原句。</p>}
                </div>
              ))}
            </details>
          )}
        </>}
      </details>
      <details className="card">
        <summary>盲审与答辩评分一致性</summary>
        <p>按同一论文版本、同一评分模板和评分项对比均值。差值为答辩减盲审。</p>
        {pairs.length ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th>论文版本</th><th>模板与评分项</th><th>盲审均值</th><th>答辩均值</th><th>差值</th></tr></thead>
              <tbody>{pairs.map(({ paper, template, item, blind, defense }) => (
                <tr key={JSON.stringify([paper, template, item])}>
                  <td>{paper}</td><td>{template} · {item}</td>
                  <td>{mean(blind).toFixed(2)}（{blind.length} 条）</td>
                  <td>{mean(defense).toFixed(2)}（{defense.length} 条）</td>
                  <td>{(mean(defense) - mean(blind)).toFixed(2)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <p>{loaded ? "暂无同模板的可比较评分。" : "正在读取评分。"}</p>}
      </details>

      {batch && (
        <section className="card assessment-preview">
          <h3>预览批次</h3>
          {Object.entries(batch.column_mapping ?? {}).map(([source, target]) => (
            <p key={source}>列名映射 · {source} → {target}</p>
          ))}
          <p className="assessment-note" title={batch.id}>
            批次 {batch.id.slice(0, 8)}
          </p>
          <p>
            可导入 {batch.valid_count} 行 · 错误 {batch.errors.length} 行
          </p>
          {batch.errors.length > 0 && (
            <>
              <p className="assessment-error" role="alert">
                <strong>{batch.errors.length} 行错误，无法确认</strong>
                <br />
                请按行号修改Excel，再重新上传。
              </p>
              <table>
                <thead>
                  <tr>
                    <th>Excel行号</th>
                    <th>错误原因</th>
                  </tr>
                </thead>
                <tbody>
                  {batch.errors.map((e) => (
                    <tr key={e.row}>
                      <td>{e.row}</td>
                      <td>{e.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <a href={`/api/external-assessments/import/${batch.id}/errors`}>
                查看错误报告
              </a>
            </>
          )}
          <button
            disabled={
              busy || batch.errors.length > 0 || batch.valid_count === 0
            }
            onClick={async () => {
              setBusy(true);
              setError("");
              try {
                await call(
                  `/api/external-assessments/import/${batch.id}/confirm`,
                  { method: "POST", headers: { "X-CSRF-Token": csrf } },
                );
                setBatch(undefined);
                setNotice("批次已确认");
                await load();
              } catch (err) {
                setError(String(err));
              } finally {
                setBusy(false);
              }
            }}
          >
            确认导入本批次
          </button>
        </section>
      )}
      <details className="assessment-templates">
        <summary>评分模板版本管理</summary>
        <p>
          维护权限创建不可覆盖的新草稿；独立启用权限与业务确认后方可用于导入。旧记录继续引用原版本。
        </p>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            setError("");
            try {
              await call("/api/external-assessments/templates", {
                method: "POST",
                headers: {
                  "Content-Type": "application/json",
                  "X-CSRF-Token": csrf,
                },
                body: JSON.stringify({
                  version: f.get("version"),
                  category: f.get("category"),
                  college: f.get("college"),
                  major: f.get("major"),
                  items: JSON.parse(String(f.get("items"))),
                  simulation: f.get("simulation") === "on",
                }),
              });
              setNotice("模板草稿已保存");
              await load();
            } catch (err) {
              setError(String(err));
            }
          }}
        >
          <label>
            版本号
            <input name="version" required />
          </label>
          <label>
            类别
            <select name="category">
              <option value="blind_reviews">盲审</option>
              <option value="defenses">答辩</option>
            </select>
          </label>
          <CollegeSelect label="学院" name="college" required />
          <label>
            专业
            <input name="major" required />
          </label>
          <label>
            分项上限JSON
            <input name="items" defaultValue={'{"quality":100}'} required />
          </label>
          <label>
            <input name="simulation" type="checkbox" defaultChecked />
            模拟配置
          </label>
          <button>保存新版本草稿</button>
        </form>
        <table>
          <thead>
            <tr>
              <th>版本</th>
              <th>状态</th>
              <th>配置</th>
              <th>业务确认</th>
            </tr>
          </thead>
          <tbody>
            {templates.map((t) => (
              <tr key={t.version}>
                <td>{t.version}</td>
                <td>
                  {t.simulation ? "模拟" : "正式"} ·{" "}
                  {t.state === "active" ? "已启用" : "草稿"}
                </td>
                <td>
                  {Object.entries(t.items)
                    .map(
                      ([key, value]) =>
                        `${key === "quality" ? "质量" : key}：上限 ${value}`,
                    )
                    .join("；")}
                </td>
                <td>
                  {t.state === "draft" ? (
                    <form
                      onSubmit={async (e) => {
                        e.preventDefault();
                        const f = new FormData(e.currentTarget);
                        try {
                          await call(
                            `/api/external-assessments/templates/${encodeURIComponent(t.version)}/activate`,
                            {
                              method: "POST",
                              headers: {
                                "Content-Type": "application/json",
                                "X-CSRF-Token": csrf,
                              },
                              body: JSON.stringify({
                                confirmed_by: f.get("confirmed_by"),
                                basis: f.get("basis"),
                              }),
                            },
                          );
                          setNotice("模板已启用");
                          await load();
                        } catch (err) {
                          setError(String(err));
                        }
                      }}
                    >
                      <label>
                        业务确认人
                        <input name="confirmed_by" required />
                      </label>
                      <label>
                        确认依据
                        <input name="basis" required />
                      </label>
                      <button>确认启用此版本</button>
                    </form>
                  ) : (
                    `${t.confirmed_by ?? "系统模拟配置"} · ${t.basis ?? "演示使用"}`
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}
