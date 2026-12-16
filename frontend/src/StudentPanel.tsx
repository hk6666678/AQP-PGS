import { responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { ImportFeedback, importBatchResult, type ImportResult } from "./ImportFeedback";
import { PaginationBar, usePagedRows } from "./PaginationBar";
import { StagePortrait } from "./StagePortrait";
import { EvidenceDetails, evidenceValue } from "./EvidenceDetails";
import { useEffect, useRef, useState } from "react";
import { tongjiMajors } from "./tongjiMajors";
type Props = {
  csrf: string;
  fetcher: (
    url: string,
    method?: string,
    body?: unknown,
    csrf?: string,
  ) => Promise<unknown>;
};
type Row = {
  id: number;
  research_id: string;
  name?: string;
  data: Record<string, unknown>;
};
type Batch = {
  id: number;
  total: number;
  column_mapping?: Record<string, string>;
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
type Filters = { majors: string[]; levels: string[] };
type MilestoneItem = { category: string; data: Record<string, string> };
type ArchiveView = Row & {
  completeness?: { checked: number; missing: string[] };
  student_number?: string;
  milestones?: MilestoneItem[];
};
type AssessmentItem = {
  category: string;
  batch: string;
  scores: Record<string, number>;
  student_no?: string;
};
type Detail = {
  archive: ArchiveView;
  courses: { items: { data: Record<string, string> }[] };
  assessments?: { items: AssessmentItem[] };
  assessmentsNote?: string;
};
type TimelineEvent = {
  sort: string;
  year: string;
  title: string;
  meta: string;
};
const yearOf = (value: string | undefined) =>
  (String(value ?? "").match(/(19|20)\d{2}/) || [""])[0];
function timelineEvents(detail: Detail): TimelineEvent[] {
  const events: TimelineEvent[] = [];
  const data = (detail.archive.data ?? {}) as Record<string, string>;
  if (data["入学年份"])
    events.push({
      sort: `${data["入学年份"]}-0`,
      year: String(data["入学年份"]),
      title: "入学",
      meta: [
        data["培养层次"],
        data["学制"],
        data["入学方式"],
        data["学习形式"],
        data["学位类型"],
        data["学籍状态"],
        data["前置院校"] ? `前置院校：${data["前置院校"]}` : "",
      ]
        .filter(Boolean)
        .join(" · "),
    });
  if (data["学籍异动类型"])
    events.push({
      sort: `${yearOf(data["学籍异动时间"]) || data["入学年份"] || "9999"}-1`,
      year: yearOf(data["学籍异动时间"]) || "异动",
      title: `学籍异动：${data["学籍异动类型"]}`,
      meta: data["学籍异动时间"] || "异动时间缺失",
    });
  const terms: Record<string, number> = {};
  for (const course of detail.courses?.items ?? []) {
    const term = course.data?.["修读学期"] || "学期缺失";
    terms[term] = (terms[term] ?? 0) + 1;
  }
  for (const [term, count] of Object.entries(terms))
    events.push({
      sort: `${yearOf(term) || "9999"}-2-${term}`,
      year: yearOf(term) || "—",
      title: `修读课程 ${count} 门`,
      meta: term,
    });
  for (const milestone of detail.archive.milestones ?? []) {
    const m = milestone.data ?? {};
    events.push({
      sort: `${yearOf(m["实际日期"] || m["考核批次"]) || "9999"}-3-${m["考核批次"] ?? ""}`,
      year: yearOf(m["实际日期"] || m["考核批次"]) || "—",
      title: `${milestone.category === "topic" ? "选题" : "中期"} · ${
        m["考核批次"] || "批次缺失"
      }${m["选题标题"] ? ` · ${m["选题标题"]}` : ""}`,
      meta: [
        m["原始成绩"] ? `成绩 ${m["原始成绩"]}` : "",
        m["完成状态"],
        m["实际日期"],
      ]
        .filter(Boolean)
        .join(" · "),
    });
  }
  if (detail.archive.student_number && detail.assessments) {
    for (const item of detail.assessments.items ?? []) {
      if (item.student_no !== detail.archive.student_number) continue;
      events.push({
        sort: `${yearOf(item.batch) || "9999"}-4-${item.batch}`,
        year: yearOf(item.batch) || "—",
        title: `${
          item.category === "blind_reviews" ? "盲审" : "答辩"
        } · ${item.batch}`,
        meta: Object.entries(item.scores ?? {})
          .map(([key, value]) => `${key} ${value}`)
          .join(" · "),
      });
    }
  }
  return events.sort((a, b) => a.sort.localeCompare(b.sort));
}
const tongjiMajorNames = new Set(tongjiMajors);
export function StudentPanel({ csrf, fetcher }: Props) {
  const [error, setError] = useState(""),
    [importResult, setImportResult] = useState<ImportResult>(),
    [department, setDepartment] = useState(""),
    [file, setFile] = useState<File | null>(null),
    [batch, setBatch] = useState<Batch | null>(null),
    [students, setStudents] = useState<Row[]>([]),
    [detail, setDetail] = useState<Detail | null>(null),
    [busy, setBusy] = useState(false),
    [exporting, setExporting] = useState(false),
    [major, setMajor] = useState(""),
    [studentQuery, setStudentQuery] = useState(""),
    [year, setYear] = useState(""),
    [level, setLevel] = useState(""),
    [mobilityOnly, setMobilityOnly] = useState(false),
    [filters, setFilters] = useState<Filters>({ majors: [], levels: [] });
  const [studentTotal, setStudentTotal] = useState<number>();
  const detailHeading = useRef<HTMLHeadingElement>(null);
  const importDetails = useRef<HTMLDetailsElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const detailRequest = useRef(0);
  useEffect(() => { if (detail) detailHeading.current?.focus(); }, [detail]);
  const currentYear = new Date().getFullYear();
  const recentYears = Array.from({ length: 10 }, (_, index) => currentYear - index);
  const otherMajors = filters.majors.filter((name) => !tongjiMajorNames.has(name));
  const [list, setList] = useState({ page: 1, size: 10, query: "", revision: 0 });
  const preview = usePagedRows(batch?.rows ?? []);
  useEffect(() => {
    let current = true;
    const query = new URLSearchParams(list.query);
    if (mobilityOnly) query.set("mobility_only", "true");
    query.set("limit", String(list.size));
    query.set("offset", String((list.page - 1) * list.size));
    query.set("include_filters", "true");
    setStudents([]);
    setStudentTotal(undefined);
    setDetail(null);
    void fetcher("/api/students?" + query).then(data => {
      if (!current) return;
      const result = data as { filters: Filters; items: Row[]; total: number };
      const last = Math.max(1, Math.ceil(result.total / list.size));
      if (list.page > last) {
        setList({ ...list, page: last });
        return;
      }
      setFilters(result.filters);
      setStudents(result.items);
      setStudentTotal(result.total);
    }).catch(err => { if (current) setError((err as Error).message); });
    return () => { current = false; };
  }, [fetcher, list, mobilityOnly]);
  const canConfirm = batch !== null && !batch.confirmed && (batch.counts.ready ?? 0) > 0;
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
    await act(async () => {
      setImportResult(undefined);
      setBatch(null);
      preview.bar.onPage(1);
      const body = new FormData();
      body.append("file", file);
      body.append("source_department", department);
      const response = await fetch("/api/imports/basic/preview", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": csrf },
        body,
      });
      if (!response.ok) throw await responseError(response, "导入失败");
      const result = await response.json();
      setBatch(result);
    });
  }
  function studentFilters() {
    const query = new URLSearchParams();
    if (studentQuery.trim()) query.set("q", studentQuery.trim());
    if (major) query.set("major", major);
    if (year) query.set("entry_year", year);
    if (level) query.set("level", level);
    return query;
  }
  function load() {
    setError("");
    setList({ ...list, page: 1, query: studentFilters().toString() });
  }
  const exportFilters = studentFilters();
  if (mobilityOnly) exportFilters.set("mobility_only", "true");
  async function exportStudents() {
    if (exporting) return;
    setError("");
    setExporting(true);
    try {
      const query = exportFilters.toString();
      const url = query ? `/api/students/export.xlsx?${query}` : "/api/students/export.xlsx";
      const response = await fetch(url, { credentials: "same-origin" });
      if (!response.ok) {
        throw await responseError(response, "导出失败，请检查导出授权");
      }
      const disposition = response.headers.get("content-disposition") ?? "";
      const match = disposition.match(/filename\*?=(?:UTF-8'')?"?([^";\r\n]+)"?/i);
      let filename = "students.xlsx";
      if (match?.[1]) {
        try {
          filename = decodeURIComponent(match[1]);
        } catch {
          filename = match[1];
        }
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      try {
        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
      } finally {
        URL.revokeObjectURL(objectUrl);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "导出失败，请检查导出授权");
    } finally {
      setExporting(false);
    }
  }
  return (
    <>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {importResult && <ImportFeedback result={importResult} />}
      <details className="card" ref={importDetails}>
        <summary>导入学生档案</summary>
        <p>
          标准模板第1行记录类型与版本、第2行为字段名。导入预览不创建正式档案；学号必须以文本保存。
        </p>
        <a href="/api/templates/basic">下载基础信息模板 v1</a>
        <p>
          <a href="/api/templates/basic?sample=true">
            下载明确标注的合成样例（含错误行）
          </a>
        </p>
        <ValidatedForm maxFileBytes={8 * 1024 * 1024}
          onSubmit={(e) => {
            e.preventDefault();
            return upload();
          }}
        >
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
            基础信息 Excel
            <input
              ref={fileInput}
              required
              type="file"
              accept=".xlsx"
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
              onClick={() =>
                void act(async () => {
                  const confirmed = (await fetcher(
                    `/api/imports/${batch.id}/confirm`,
                    "POST",
                    undefined,
                    csrf,
                  )) as Batch;
                  const imported = confirmed.counts.imported ?? 0;
                  setImportResult(importBatchResult(confirmed, imported));
                  setBatch(imported > 0 ? null : confirmed);
                  if (imported === 0) return;
                  setFile(null);
                  if (fileInput.current) fileInput.current.value = "";
                  if (importDetails.current) importDetails.current.open = false;
                  setList(current => ({ ...current, revision: current.revision + 1 }));
                })
              }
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
                  {preview.rows.map((row) => (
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
            <PaginationBar label="导入预览" {...preview.bar} />
          </>
        )}
      </details>
      <section className="card">
        <h2>统一学生档案</h2>
        <button
          type="button"
          className="diagnosis-export-btn"
          disabled={exporting}
          onClick={() => void exportStudents()}
        >
          {exporting ? "正在导出…" : "导出 Excel"}
        </button>
        <ValidatedForm onSubmit={(event) => { event.preventDefault(); void load(); }}>
          <label>查找学生档案
            <input type="search" placeholder="输入姓名、学号或研究编号" value={studentQuery} onChange={(event) => setStudentQuery(event.target.value)} />
          </label>
          <button disabled={busy}>查找学生</button>
        </ValidatedForm>
        <details className="task-details">
        <summary>筛选学生</summary>
        <div className="account-form">
          <label>
            专业筛选
            <select aria-label="专业筛选" value={major} onChange={(e) => setMajor(e.target.value)}>
              <option value="">全部专业</option>
              <optgroup label="同济大学硕士招生专业">
                {tongjiMajors.map((option) => <option key={option}>{option}</option>)}
              </optgroup>
              {otherMajors.length > 0 && (
                <optgroup label="其他已导入专业">
                  {otherMajors.map((option) => <option key={option}>{option}</option>)}
                </optgroup>
              )}
            </select>
          </label>
          <label>
            入学年份筛选
            <select aria-label="入学年份筛选" value={year} onChange={(e) => setYear(e.target.value)}>
              <option value="">全部年份</option>
              {recentYears.map((option) => <option key={option}>{option}</option>)}
            </select>
          </label>
          <label>
            培养层次筛选
            <select aria-label="培养层次筛选" value={level} onChange={(e) => setLevel(e.target.value)}>
              <option value="">全部培养层次</option>
              {filters.levels.map((option) => <option key={option}>{option}</option>)}
            </select>
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <input
              style={{ width: "auto" }}
              type="checkbox"
              checked={mobilityOnly}
              onChange={(e) => { setMobilityOnly(e.target.checked); setList({ ...list, page: 1 }); }}
            />
            仅看有学籍异动记录的学生
          </label>
        </div>
        <button disabled={busy} onClick={() => void load()}>
          查询学生档案
        </button>
        </details>
        {studentTotal === 0 && <p>当前范围暂无学生档案。</p>}
        <table className="student-roster">
          <thead>
            <tr>
              <th>学生</th>
              <th>学院与专业</th>
              <th>入学与学籍</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {students.map((student) => (
              <tr key={student.id}>
                <td>{student.name && <strong>{student.name}</strong>}<span className="student-research-id">{student.research_id}</span></td>
                <td>{[student.data["所属学院"], student.data["专业"]].filter(Boolean).join(" · ") || "—"}</td>
                <td>{[student.data["入学年份"], student.data["培养层次"], student.data["学籍状态"]].filter(Boolean).join(" · ") || "—"}</td>
                <td>
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() =>
                      void act(async () => {
                        const reqId = ++detailRequest.current;
                        const archive = (await fetcher(
                          `/api/students/${student.id}`,
                        )) as ArchiveView;
                        const courses = (await fetcher(
                          `/api/students/${student.id}/courses`,
                        )) as Detail["courses"];
                        let assessments: Detail["assessments"];
                        let assessmentsNote: string | undefined;
                        try {
                          assessments = (await fetcher(
                            "/api/external-assessments",
                          )) as Detail["assessments"];
                        } catch {
                          assessmentsNote = "盲审与答辩数据当前授权不可用，时间线不包含该段。";
                        }
                        if (reqId !== detailRequest.current) return;
                        setDetail({
                          archive,
                          courses,
                          assessments,
                          assessmentsNote,
                        });
                      })
                    }
                  >
                    查看来源
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {studentTotal !== undefined && <PaginationBar label="学生档案" total={studentTotal} page={list.page} size={list.size}
          onPage={page => { detailRequest.current += 1; setDetail(null); setList({ ...list, page }); }}
          onSize={size => { detailRequest.current += 1; setDetail(null); setList({ ...list, size, page: 1 }); }} />}
        {detail !== null && (
          <>
            <h3 className="cultivation-student" ref={detailHeading} tabIndex={-1}>培养时间线 · {detail.archive.name || detail.archive.research_id}</h3>
            <StagePortrait key={detail.archive.id} studentId={detail.archive.id} csrf={csrf} />
            {detail.archive.completeness && (
              <p>
                基础档案缺项 {detail.archive.completeness.missing.length}/{detail.archive.completeness.checked}
                {detail.archive.completeness.missing.length > 0 && ` · ${detail.archive.completeness.missing.join("、")}`}
              </p>
            )}
            <details className="reading-note"><summary>时间线覆盖范围</summary><p className="muted">
              按年份汇总入学、学籍异动、修读学期、选题、中期、盲审与答辩；缺失字段如实留空。
              {detail.assessmentsNote ||
                (detail.archive.student_number
                  ? ""
                  : "身份未授权时无法把盲审答辩关联到本档案，该段不展示。")}
            </p></details>
            {timelineEvents(detail).length === 0 ? (
              <p>暂无可展示的时间线事件。</p>
            ) : (
              <ul className="timeline">
                {timelineEvents(detail).map((event, index) => (
                  <li key={`${event.sort}-${index}`}>
                    <span className="timeline-year">{event.year}</span>
                    <div>
                      <strong>{event.title}</strong>
                      {event.meta && <p className="muted">{event.meta}</p>}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <details>
              <summary>来源与原始依据</summary>
              <EvidenceDetails data={detail} />
            </details>
          </>
        )}
      </section>
    </>
  );
}
