import { EvidenceDetails } from "./EvidenceDetails";
import { CollegeSelect } from "./CollegeSelect";
import { useEffect, useRef, useState } from "react";
import { tongjiMajors } from "./tongjiMajors";

type Section =
  | { status: "ok"; [key: string]: unknown }
  | { status: "missing"; reason: string }
  | { status: "unauthorized"; reason: string };
type OutputItem = {
  record_id: number;
  business_key: string;
  title: string | null;
  version: number;
  year: string | null;
};
type StudentReport = {
  level: "student";
  generated_at: number;
  student: {
    id: number;
    research_id: string;
    student_number: string | null;
    name: string | null;
    college: string;
    major: string;
    level: string;
    entry_year: number;
    identity_masked: boolean;
  };
  sections: {
    courses: Section & {
      total?: number;
      passed?: number;
      failed?: number;
      unknown?: number;
      pass_ratio?: number | null;
      evidence?: unknown[];
    };
    milestones: { topic: Section; midterm: Section };
    research_papers?: Section & { count?: number; items?: OutputItem[] };
    patents?: Section & { count?: number; items?: OutputItem[] };
    awards?: Section & { count?: number; items?: OutputItem[] };
    conferences?: Section & { count?: number; items?: OutputItem[] };
    evaluation: Section & {
      snapshot_id?: number;
      total?: number | null;
      rule_version?: number;
      as_of?: number;
    };
  };
  basis: string;
};
type GroupReport = {
  level: "mentor_group";
  generated_at: number;
  mentor_id: number | null;
  group_id: number | null;
  as_of: string;
  student_count: number;
  relation_ids: number[];
  categories: Record<
    string,
    {
      student_count: number;
      distinct_outputs: number;
      items: { id: number; title: string; year: string | null }[];
    }
  >;
  assessment_basis?: string;
  assessments?: Record<string, Section & { count?: number; passed?: number; failed?: number;
    unknown?: number; mean?: number | null; scores?: { template: string; item: string; count: number; mean: number }[] }>;
  graduation: { status: string; reason: string };
  delay: { status: string; reason: string };
  basis: string;
};
type CollegeReport = {
  overview?: { cohorts: { year: number; students: number }[];
    peers: { college: string; major: string; students: number }[];
    checks: { title: string; count: number }[]; overdue: Record<string, number> };
  completeness?: {
    entry_year: number; student_count: number;
    items: Record<string, Section & { missing_count?: number; missing_rate?: number | null; research_ids?: string[] }>;
  };
  level: "college";
  generated_at: number;
  scope: { college: string; major: string };
  sections: Record<
    string,
    Section & {
      count?: number;
      distinct_outputs?: number;
      personal_participations?: number;
      active_relations?: number;
      pass_ratio?: number | null;
      terms?: { term: string; records: number; passed: number; failed: number; unknown: number }[];
    }
  >;
  basis: string;
};

type FeaturedStudent = {
  id: number;
  name: string;
  tier: "top" | "normal" | "warning" | "pending";
  total: number | null;
  warning: boolean;
};

type StageBrief = {
  total: number | null;
  stage: string;
  warning_triggered?: boolean;
};

const TIER_ORDER: FeaturedStudent["tier"][] = ["top", "normal", "warning", "pending"];

const OUTPUT_CATEGORY_META: {
  key: "research_papers" | "patents" | "awards" | "conferences";
  label: string;
  color: string;
}[] = [
  { key: "research_papers", label: "科研论文", color: "#0E5C46" },
  { key: "patents", label: "专利", color: "#4A8B76" },
  { key: "awards", label: "获奖项目", color: "#C15F3C" },
  { key: "conferences", label: "会议", color: "#8A857A" },
];

type MilestoneRecord = {
  batch?: string | null;
  result?: string | null;
  status?: string | null;
  recorded_on?: string | null;
  passed?: boolean | null;
};

function formatMilestoneBadge(section: Section): { label: string; tone: "ok" | "warn" | "muted"; detail: string; batches: MilestoneRecord[] } {
  if (section.status === "missing") {
    return { label: "尚无记录", tone: "muted", detail: section.reason || "暂无登记批次", batches: [] };
  }
  if (section.status === "unauthorized") {
    return { label: "未授权", tone: "muted", detail: section.reason || "当前授权不足", batches: [] };
  }
  const raw = section as Record<string, unknown>;
  const batches = Array.isArray(raw.batches)
    ? (raw.batches as MilestoneRecord[])
    : Array.isArray(raw.evidence)
      ? (raw.evidence as MilestoneRecord[])
      : [];
  if (batches.length > 1) {
    return { label: `已登记 ${batches.length} 批`, tone: "ok", detail: "展开可逐批核对结果", batches };
  }
  const first = batches[0];
  const resultText = first?.result ?? (first?.passed === true ? "通过" : first?.passed === false ? "不通过" : (raw.result as string | undefined));
  const batchText = first?.batch ?? (raw.batch as string | undefined) ?? first?.recorded_on ?? "";
  if (resultText && /不通过|未通过|fail/i.test(String(resultText))) {
    return { label: String(resultText), tone: "warn", detail: batchText ? `批次 ${batchText}` : "请核对复审安排", batches };
  }
  if (resultText) {
    return { label: String(resultText), tone: "ok", detail: batchText ? `批次 ${batchText}` : "已登记业务结果", batches };
  }
  return { label: "结果未知", tone: "muted", detail: batchText ? `批次 ${batchText}` : "已登记但结果未明确", batches };
}

function StudentReportDashboard({
  report,
}: {
  report: StudentReport;
}) {
  const [selectedYear, setSelectedYear] = useState<string | null>(null);
  const courses = report.sections.courses;
  const totalCourses = courses.status === "ok" ? (courses.total ?? 0) : 0;
  const passedCourses = courses.status === "ok" ? (courses.passed ?? 0) : 0;
  const failedCourses = courses.status === "ok" ? (courses.failed ?? 0) : 0;
  const unknownCourses = courses.status === "ok" ? (courses.unknown ?? 0) : 0;
  const courseDenom = Math.max(totalCourses, passedCourses + failedCourses + unknownCourses, 1);

  type FlattenedOutput = {
    key: string;
    categoryKey: "research_papers" | "patents" | "awards" | "conferences";
    categoryLabel: string;
    color: string;
    title: string;
    year: string;
  };

  const allOutputs: FlattenedOutput[] = [];
  const missingCategories: string[] = [];
  const unauthorizedCategories: string[] = [];

  for (const meta of OUTPUT_CATEGORY_META) {
    const sec = report.sections[meta.key];
    if (!sec || sec.status === "unauthorized") {
      unauthorizedCategories.push(meta.label);
      continue;
    }
    if (sec.status === "missing") {
      missingCategories.push(meta.label);
      continue;
    }
    const items = sec.items ?? [];
    if (!items.length) {
      missingCategories.push(meta.label);
      continue;
    }
    for (const item of items) {
      allOutputs.push({
        key: `${meta.key}-${item.record_id}-${item.business_key}`,
        categoryKey: meta.key,
        categoryLabel: meta.label,
        color: meta.color,
        title: item.title?.trim() || "题名未登记",
        year: item.year?.trim() || "年份未登记",
      });
    }
  }

  const yearBuckets = new Map<string, Record<string, number>>();
  for (const item of allOutputs) {
    const row = yearBuckets.get(item.year) ?? {
      research_papers: 0,
      patents: 0,
      awards: 0,
      conferences: 0,
    };
    row[item.categoryKey] += 1;
    yearBuckets.set(item.year, row);
  }

  const sortedYears = Array.from(yearBuckets.keys()).sort((a, b) => {
    if (a === "年份未登记") return 1;
    if (b === "年份未登记") return -1;
    return a.localeCompare(b);
  });

  const yearTotals = sortedYears.map((y) => {
    const row = yearBuckets.get(y)!;
    return row.research_papers + row.patents + row.awards + row.conferences;
  });
  const maxYearTotal = Math.max(...yearTotals, 1);

  const visibleOutputs = [...allOutputs]
    .filter((item) => !selectedYear || item.year === selectedYear)
    .sort((a, b) => {
      if (a.year === b.year) return a.categoryLabel.localeCompare(b.categoryLabel);
      if (a.year === "年份未登记") return 1;
      if (b.year === "年份未登记") return -1;
      return b.year.localeCompare(a.year);
    });

  const courseRows =
    courses.status === "ok" && Array.isArray(courses.evidence)
      ? (courses.evidence as Record<string, unknown>[])
      : [];

  return (
    <div className="sr-dashboard">
      <div className="sr-identity-bar">
        <strong>
          {report.student.identity_masked
            ? `研究编号 ${report.student.research_id}（身份未授权，姓名学号不显示）`
            : `${report.student.name ?? ""} ${report.student.student_number ?? ""}`.trim()}
        </strong>
        <span className="sr-identity-meta">
          {report.student.college} · {report.student.major} · {report.student.level} {report.student.entry_year}级
        </span>
      </div>

      <div className="sr-two-col">
        <section className="sr-card" aria-label="课程修读">
          <div className="sr-card-head">
            <h4>课程修读</h4>
            {courses.status === "ok" && (
              <span className="sr-pill">{totalCourses} 条修读记录</span>
            )}
          </div>
          <StatusNote section={courses} />
          {courses.status === "ok" && (
            <>
              <div className="sr-progress-track" role="img" aria-label={`通过 ${passedCourses}，不通过 ${failedCourses}，未知 ${unknownCourses}`}>
                {passedCourses > 0 && (
                  <span className="sr-seg sr-seg--pass" style={{ width: `${(passedCourses / courseDenom) * 100}%` }} />
                )}
                {failedCourses > 0 && (
                  <span className="sr-seg sr-seg--fail" style={{ width: `${(failedCourses / courseDenom) * 100}%` }} />
                )}
                {unknownCourses > 0 && (
                  <span className="sr-seg sr-seg--unknown" style={{ width: `${(unknownCourses / courseDenom) * 100}%` }} />
                )}
              </div>
              <div className="sr-course-legend">
                <span><i className="sr-dot sr-dot--pass" />通过 <strong>{passedCourses}</strong></span>
                <span><i className="sr-dot sr-dot--fail" />不通过 <strong>{failedCourses}</strong></span>
                <span><i className="sr-dot sr-dot--unknown" />未知 <strong>{unknownCourses}</strong></span>
              </div>
              {courses.pass_ratio == null && (
                <p className="sr-muted-note">存在未知结果，通过率暂不计算。</p>
              )}
              {courseRows.length > 0 && (
                <details className="sr-details">
                  <summary>课程依据（{courseRows.length} 条）</summary>
                  <div className="table-wrap">
                    <table className="sr-mini-table">
                      <thead>
                        <tr><th>学期</th><th>课程</th><th>修读次数</th><th>状态</th></tr>
                      </thead>
                      <tbody>
                        {courseRows.map((row, idx) => (
                          <tr key={idx}>
                            <td>{String(row.term ?? row.semester ?? "—")}</td>
                            <td>{String(row.course_name ?? row.course_code ?? row.title ?? "—")}</td>
                            <td className="sr-num">{String(row.attempt ?? row.attempts ?? 1)}</td>
                            <td>
                              {row.passed === true ? "通过" : row.passed === false ? "不通过" : String(row.status ?? row.result ?? "未知")}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              )}
            </>
          )}
        </section>

        <section className="sr-card" aria-label="培养节点">
          <div className="sr-card-head">
            <h4>培养节点</h4>
            <span className="sr-pill">选题 · 中期考核</span>
          </div>
          <div className="sr-milestone-list">
            {(["topic", "midterm"] as const).map((key) => {
              const sec = report.sections.milestones[key];
              const info = formatMilestoneBadge(sec);
              const title = key === "topic" ? "选题" : "中期考核";
              return (
                <div key={key} className="sr-milestone-row">
                  <div className="sr-milestone-main">
                    <strong>{title}</strong>
                    <span className={`sr-badge sr-badge--${info.tone}`}>{info.label}</span>
                  </div>
                  <p className="sr-milestone-sub">{info.detail}</p>
                  {info.batches.length > 1 && (
                    <details className="sr-details">
                      <summary>展开逐批核对（{info.batches.length} 批）</summary>
                      <ul className="sr-batch-list">
                        {info.batches.map((b, i) => (
                          <li key={i}>
                            <span>{b.batch ?? b.recorded_on ?? `第 ${i + 1} 批`}</span>
                            <span>{b.result ?? (b.passed === true ? "通过" : b.passed === false ? "不通过" : "结果未知")}</span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      </div>

      <section className="sr-card sr-outputs-card" aria-label="成果参与与明细">
        <div className="sr-card-head">
          <div>
            <h4>成果参与（按年度）</h4>
            <p className="sr-muted-note">同一尺度跨年对比；点击年份行可联动筛选下方成果明细</p>
          </div>
          <div className="sr-legend-row">
            {OUTPUT_CATEGORY_META.map((m) => (
              <span key={m.key} className="sr-legend-item">
                <i className="sr-dot" style={{ background: m.color }} />
                {m.label}
              </span>
            ))}
          </div>
        </div>

        {sortedYears.length === 0 ? (
          <p className="sr-empty-line">当前档案暂无可见成果参与记录。</p>
        ) : (
          <div className="sr-stacked-chart" role="list" aria-label="成果年度横向堆叠图">
            {sortedYears.map((year, idx) => {
              const row = yearBuckets.get(year)!;
              const total = yearTotals[idx];
              const isSelected = selectedYear === year;
              return (
                <button
                  key={year}
                  type="button"
                  role="listitem"
                  className={`sr-year-row${isSelected ? " is-selected" : ""}`}
                  onClick={() => setSelectedYear(isSelected ? null : year)}
                  aria-pressed={isSelected}
                >
                  <span className="sr-year-label">{year}</span>
                  <span className="sr-bar-track">
                    {OUTPUT_CATEGORY_META.map((m) => {
                      const val = row[m.key];
                      if (!val) return null;
                      return (
                        <span
                          key={m.key}
                          className="sr-bar-seg"
                          style={{
                            width: `${(val / maxYearTotal) * 100}%`,
                            background: m.color,
                          }}
                          title={`${year} · ${m.label}：${val} 项`}
                        />
                      );
                    })}
                  </span>
                  <span className="sr-year-total">{total} 项</span>
                </button>
              );
            })}
          </div>
        )}

        {(missingCategories.length > 0 || unauthorizedCategories.length > 0) && (
          <p className="sr-muted-note sr-coverage-note">
            {missingCategories.length > 0 && `尚无记录：${missingCategories.join("、")}`}
            {missingCategories.length > 0 && unauthorizedCategories.length > 0 && " · "}
            {unauthorizedCategories.length > 0 && `未授权未纳入：${unauthorizedCategories.join("、")}`}
          </p>
        )}

        {allOutputs.length > 0 && (
          <div className="sr-output-list-wrap">
            <div className="sr-list-head">
              <h5>
                成果明细（{selectedYear ? `${selectedYear} 年 · ` : ""}显示 {visibleOutputs.length} / 共 {allOutputs.length} 项）
              </h5>
              {selectedYear && (
                <button type="button" className="sr-clear-filter" onClick={() => setSelectedYear(null)}>
                  查看全部年份
                </button>
              )}
            </div>
            <ul className="sr-output-list">
              {visibleOutputs.map((item) => (
                <li key={item.key} className="sr-output-item">
                  <span className="sr-cat-tag" style={{ borderColor: item.color, color: item.color }}>
                    {item.categoryLabel}
                  </span>
                  <span className="sr-output-title">{item.title}</span>
                  <span className="sr-output-year">{item.year}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
    </div>
  );
}

const categoryNames: Record<string, string> = {
  research_papers: "科研论文",
  patents: "专利",
  awards: "获奖项目",
  conferences: "会议",
};
const tongjiMajorNames = new Set(tongjiMajors);
type ExportFormat = "xlsx" | "pdf" | "docx";
type DirectoryRow = {
  id: number;
  mentor_number?: string;
  group_number?: string;
  name?: string;
  college: string;
  major: string;
};

function StatusNote({ section }: { section: Section }) {
  if (section.status === "missing") return <p>缺失：{section.reason}，不填零。</p>;
  if (section.status === "unauthorized")
    return <p>{section.reason}。</p>;
  return null;
}

function Bars({ data, unit }: { data: { label: string; value: number }[]; unit: string }) {
  if (!data.length) return <p>暂无图表数据。</p>;
  const max = Math.max(...data.map((d) => d.value), 1);
  return (
    <svg
      viewBox={`0 0 ${data.length * 64 + 16} 130`}
      width="100%"
      height="130"
      role="img"
      aria-label={`${unit}柱状图`}
      className="report-bars"
    >
      {data.map((d, i) => {
        const h = (d.value / max) * 84;
        return (
          <g key={d.label}>
            <rect
              x={i * 64 + 16}
              y={96 - h}
              width="44"
              height={h}
              fill="var(--chart-blue)"
              opacity="0.85"
            >
              <title>{`${d.label}：${d.value}${unit}`}</title>
            </rect>
            <text x={i * 64 + 38} y={92 - h} fontSize="12" textAnchor="middle">
              {d.value}
            </text>
            <text
              x={i * 64 + 38}
              y={112}
              fontSize="11"
              textAnchor="middle"
            >
              {d.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function ReportsPanel({ csrf }: { csrf: string }) {
  const [activeTab, setActiveTab] = useState<"student" | "group" | "college">("student");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [featured, setFeatured] = useState<FeaturedStudent[]>([]);
  const [activeStudentId, setActiveStudentId] = useState<number | null>(null);
  const [stageBrief, setStageBrief] = useState<StageBrief | null>(null);
  const [studentReport, setStudentReport] = useState<StudentReport>();
  const [groupReport, setGroupReport] = useState<GroupReport>();
  const [collegeReport, setCollegeReport] = useState<CollegeReport>();
  const [students, setStudents] = useState<{ id: number; research_id: string; name?: string; student_number?: string }[]>([]);
  const studentRequest = useRef(0);
  const reportRequest = useRef(0);
  const [studentMajor, setStudentMajor] = useState("");
  const [majorFilters, setMajorFilters] = useState<{ majors: string[]; levels: string[] }>({ majors: [], levels: [] });
  const [mentors, setMentors] = useState<DirectoryRow[]>([]);
  const [groups, setGroups] = useState<DirectoryRow[]>([]);
  const [groupDate, setGroupDate] = useState(new Date().toISOString().slice(0, 10));
  const [college, setCollege] = useState("");
  const [major, setMajor] = useState("");
  const [exportFormat, setExportFormat] = useState<ExportFormat>("xlsx");

  async function get(url: string): Promise<Response> {
    const response = await fetch(url);
    if (!response.ok) {
      const value = await response.json().catch(() => ({}));
      throw Error(
        typeof value.detail === "string" ? value.detail : "请求失败，请检查授权与输入",
      );
    }
    return response;
  }
  async function perform(action: () => Promise<void>) {
    setError("");
    setNotice("");
    try {
      await action();
    } catch (e) {
      setError(String(e));
    }
  }
  // Excel keeps every field and its evidence; PDF and Word are laid out for reading.
  async function download(url: string, basename: string) {
    const target =
      exportFormat === "xlsx" ? url : `${url}${url.includes("?") ? "&" : "?"}format=${exportFormat}`;
    const filename = `${basename}.${exportFormat}`;
    const response = await fetch(target);
    if (!response.ok) {
      const value = await response.json().catch(() => ({}));
      throw Error(
        typeof value.detail === "string" ? value.detail : "导出失败，请检查导出授权",
      );
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(objectUrl);
    setNotice(`${filename} 已导出`);
  }

  async function fetchStudents(major: string) {
    const requestId = ++studentRequest.current;
    setStudents([]);
    const response = await get(
      `/api/students?limit=200&offset=0&major=${encodeURIComponent(major)}`,
    );
    const data = await response.json();
    if (requestId === studentRequest.current) setStudents(data.items);
  }
  const otherMajors = majorFilters.majors.filter(
    (name) => !tongjiMajorNames.has(name),
  );
  async function loadStudentById(id: number) {
    const requestId = ++reportRequest.current;
    setActiveStudentId(id);
    setStageBrief(null);
    const [reportRes, stageRes] = await Promise.all([
      get(`/api/reports/students/${id}`),
      fetch(`/api/students/${id}/stage-evaluation`).catch((e) => {
        setError(`阶段评价补充数据加载失败，可稍后重试：${String(e)}`);
        return null;
      }),
    ]);
    const report: StudentReport = await reportRes.json();
    if (requestId !== reportRequest.current) return;
    setStudentReport(report);
    if (!college && report.student.college) setCollege(report.student.college);
    if (!major && report.student.major) setMajor(report.student.major);
    if (stageRes && stageRes.ok) {
      const stageData = await stageRes.json();
      if (requestId !== reportRequest.current) return;
      if (stageData) setStageBrief({ total: stageData.total, stage: stageData.stage, warning_triggered: stageData.warning_triggered });
    }
  }

  function switchTab(next: "student" | "group" | "college") {
    setActiveTab(next);
    if (next === "group" && !groupReport) {
      void perform(async () => {
        const res = await get(`/api/reports/mentor-groups?as_of=${encodeURIComponent(groupDate)}`);
        setGroupReport(await res.json());
      });
    } else if (next === "college" && !collegeReport && college && major) {
      void perform(async () => {
        const params = new URLSearchParams({ college, major });
        const res = await get(`/api/reports/colleges?${params}`);
        setCollegeReport(await res.json());
      });
    }
  }

  useEffect(() => {
    void perform(() => fetchStudents(""));
    void (async () => {
      try {
        const profileRes = await fetch("/api/evaluation/institute-profile?scope=evaluated");
        if (profileRes.ok) {
          const profile = await profileRes.json();
          const stages = (profile.stages ?? []) as {
            tier_students?: { id: number; name: string; total: number | null; tier?: string; warning?: boolean }[];
          }[];
          const toTier = (label?: string, total?: number | null): FeaturedStudent["tier"] => {
            if (total === null || total === undefined) return "pending";
            if (label === "拔尖学生") return "top";
            if (label === "预警学生") return "warning";
            return "normal";
          };
          const flat = stages.flatMap((st) =>
            (st.tier_students ?? []).map((item) => ({
              id: item.id,
              name: item.name,
              tier: toTier(item.tier, item.total),
              total: item.total,
              warning: Boolean(item.warning),
            })),
          );
          flat.sort((a, b) => TIER_ORDER.indexOf(a.tier) - TIER_ORDER.indexOf(b.tier) || (b.total ?? -1) - (a.total ?? -1));
          const deduped = flat.filter((item, idx) => flat.findIndex((x) => x.id === item.id) === idx);
          setFeatured(deduped.slice(0, 12));
          if (deduped.length > 0) {
            void perform(() => loadStudentById(deduped[0].id));
          }
        }
      } catch {
        setError("重点学生报告列表加载失败，可稍后重试。");
      }
      try {
        const filters = await (
          await get("/api/students?include_filters=true&limit=1")
        ).json();
        setMajorFilters(filters.filters);
      } catch {
        setError("学生筛选器加载失败，可稍后重试。");
      }
      try {
        // 目录接口返回裸数组（无权行已由服务端过滤）
        const mentorRows = await (
          await get("/api/mentor-groups/directory/mentors")
        ).json();
        setMentors(mentorRows);
      } catch {
        setError("导师目录加载失败，可稍后重试。");
      }
      try {
        const groupRows = await (
          await get("/api/mentor-groups/directory/groups")
        ).json();
        setGroups(groupRows);
      } catch {
        setError("课题组目录加载失败，可稍后重试。");
      }
    })();
  }, []);
  const outputSections = studentReport
    ? (["research_papers", "patents", "awards", "conferences"] as const).map(
        (key) => ({ key, section: studentReport.sections[key] }),
      )
    : [];

  const totalOutputsCount = outputSections.reduce(
    (sum, item) => sum + (item.section?.status === "ok" && typeof item.section.count === "number" ? item.section.count : 0),
    0,
  );

  return (
    <section className="reports-panel" aria-label="三级报告">
      <div className="cockpit-tabbar">
        <div className="cockpit-tabs" role="tablist" aria-label="报告层级切换">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "student"}
            className={`cockpit-tab${activeTab === "student" ? " is-active" : ""}`}
            onClick={() => switchTab("student")}
          >
            学生发展报告
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "group"}
            className={`cockpit-tab${activeTab === "group" ? " is-active" : ""}`}
            onClick={() => switchTab("group")}
          >
            导师课题组报告
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "college"}
            className={`cockpit-tab${activeTab === "college" ? " is-active" : ""}`}
            onClick={() => switchTab("college")}
          >
            学院学科报告
          </button>
        </div>
        <label className="cockpit-export-select">
          <span>导出格式</span>
          <select aria-label="导出格式" value={exportFormat} onChange={(event) => setExportFormat(event.target.value as ExportFormat)}>
            <option value="xlsx">Excel（全部字段与证据）</option>
            <option value="pdf">PDF（阅读版）</option>
            <option value="docx">Word（阅读版）</option>
          </select>
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      {notice && <p className="notice compact-notice" role="status">{notice}</p>}

      {activeTab === "student" && <article className="card cockpit-stage-enter">
        <div className="cockpit-card-head">
          <div>
            <h3>学生发展报告</h3>
            <p className="evaluation-subtitle">点选下方重点学生即时生成个人发展与成果报告，或展开全量筛选切换其他授权学生。</p>
          </div>
          {studentReport && (
            <button className="secondary"
              type="button"
              onClick={() =>
                void perform(() =>
                  download(
                    `/api/reports/students/${studentReport.student.id}/export`,
                    `report-student-${studentReport.student.id}`,
                  ),
                )
              }
            >
              导出学生报告
            </button>
          )}
        </div>
        {featured.length > 0 && (
          <div className="quick-sample-bar" aria-label="重点学生报告快捷切换">
            <span className="quick-sample-label">重点学生：</span>
            {featured.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`quick-sample-pill quick-sample-pill--${item.tier}${activeStudentId === item.id ? " is-active" : ""}`}
                onClick={() => void perform(() => loadStudentById(item.id))}
              >
                {item.name} · {item.total ?? "待补"}{item.warning ? " ⚠" : ""}
              </button>
            ))}
          </div>
        )}
        <details className="task-details"><summary>按专业或全部学生切换</summary>
          <label>
            学生列表专业筛选
            <select
              aria-label="学生列表专业筛选"
              value={studentMajor}
              onChange={(e) => {
                setStudentMajor(e.target.value);
                void perform(() => fetchStudents(e.target.value));
              }}
            >
              <option value="">全部专业（超过200人时请选择具体专业）</option>
              <optgroup label="同济大学硕士招生专业">
                {tongjiMajors.map((option) => (
                  <option key={option}>{option}</option>
                ))}
              </optgroup>
              {otherMajors.length > 0 && (
                <optgroup label="其他已导入专业">
                  {otherMajors.map((option) => (
                    <option key={option}>{option}</option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              const picked = Number(f.get("student_id"));
              if (!picked) return;
              setStudentReport(undefined);
              void perform(() => loadStudentById(picked));
            }}
          >
            <label>
              学生研究编号
              <select aria-label="学生研究编号" name="student_id" required defaultValue="">
                <option value="">请选择已读取的授权学生</option>
                {students.map((s) => (
                  <option key={s.id} value={s.id}>
                    {[s.name, s.student_number].filter(Boolean).join(" · ") || s.research_id}
                  </option>
                ))}
              </select>
            </label>
            <div className="action-row">
              <button disabled={!students.length}>查看学生报告</button>
            </div>
          </form>
        </details>
        {studentReport && (
          <div className="report-body">
            <div className="cockpit-kpi-strip">
              <div className="cockpit-kpi-tile">
                <span className="cockpit-kpi-label">阶段综合评分</span>
                <strong className="cockpit-kpi-val">{stageBrief?.total ?? "待补"}</strong>
                <span className="cockpit-kpi-sub">{stageBrief?.stage ?? "综合评价口径"}</span>
              </div>
              <div className="cockpit-kpi-tile">
                <span className="cockpit-kpi-label">课程通过率</span>
                <strong className="cockpit-kpi-val">
                  {studentReport.sections.courses.status === "ok" && studentReport.sections.courses.pass_ratio != null
                    ? `${Math.round(studentReport.sections.courses.pass_ratio * 100)}%`
                    : "待核"}
                </strong>
                <span className="cockpit-kpi-sub">
                  {studentReport.sections.courses.status === "ok"
                    ? `共 ${studentReport.sections.courses.total} 门 · 通过 ${studentReport.sections.courses.passed}`
                    : "按当前授权统计"}
                </span>
              </div>
              <div className="cockpit-kpi-tile">
                <span className="cockpit-kpi-label">科研成果累计</span>
                <strong className="cockpit-kpi-val">{totalOutputsCount} 项</strong>
                <span className="cockpit-kpi-sub">论文 / 专利 / 获奖 / 会议</span>
              </div>
              <div className="cockpit-kpi-tile">
                <span className="cockpit-kpi-label">培养节点状态</span>
                <strong className="cockpit-kpi-val">
                  {stageBrief == null ? "暂无预警结论" : stageBrief.warning_triggered ? "已触发预警 ⚠" : "推进正常"}
                </strong>
                <span className="cockpit-kpi-sub">
                  选题 {studentReport.sections.milestones.topic.status === "ok" ? "已登记" : "待补"} · 中期 {studentReport.sections.milestones.midterm.status === "ok" ? "已登记" : "待补"}
                </span>
              </div>
            </div>
            <StudentReportDashboard key={studentReport.student.id} report={studentReport} />
            <h4>人才评价快照</h4>
            <StatusNote section={studentReport.sections.evaluation} />
            {studentReport.sections.evaluation.status === "ok" && (
              <p>
                最新快照 #{studentReport.sections.evaluation.snapshot_id} ·{" "}
                {studentReport.sections.evaluation.total == null
                  ? "数据不完整，未形成总分"
                  : `${(studentReport.sections.evaluation.total ?? 0).toFixed(2)} / 100`}{" "}
                · 规则 v{studentReport.sections.evaluation.rule_version} ·
                明细见人才指标模拟评价
              </p>
            )}
          </div>
        )}
      </article>}

      {activeTab === "group" && <article className="card cockpit-stage-enter">
        <h3>导师课题组报告</h3>
        <p>
          按指定日期统计当前有效导师课题组关系下的学生与成果事实；毕业与延期缺少确认口径时标注缺失，不作优劣排名。
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            setGroupReport(undefined);
            const query = new URLSearchParams({ as_of: String(f.get("as_of")) });
            const mentor = String(f.get("mentor_id") ?? "");
            const group = String(f.get("group_id") ?? "");
            if (mentor) query.set("mentor_id", mentor);
            if (group) query.set("group_id", group);
            void perform(async () => {
              const response = await get(`/api/reports/mentor-groups?${query}`);
              setGroupReport(await response.json());
            });
          }}
        >
          <label>
            导师（可空，进入本页自动读取目录）
            <select
              name="mentor_id"
              aria-label="导师（可空，进入本页自动读取目录）"
            >
              <option value="">全部授权导师</option>
              {mentors.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name && m.mentor_number
                    ? `${m.name}（${m.mentor_number}）`
                    : m.name || `导师 #${m.id}（${m.college}/${m.major}）`}
                </option>
              ))}
            </select>
          </label>
          <label>
            课题组（可空）
            <select name="group_id" aria-label="课题组（可空）">
              <option value="">全部授权课题组</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name && g.group_number
                    ? `${g.name}（${g.group_number}）`
                    : g.name || `课题组 #${g.id}（${g.college}/${g.major}）`}
                </option>
              ))}
            </select>
          </label>
          <label>
            统计日期
            <input
              name="as_of"
              type="date"
              required
              value={groupDate}
              onChange={(e) => setGroupDate(e.target.value)}
            />
          </label>
          <div className="action-row">
          <button>查看课题组报告</button>
          {groupReport && (
            <button className="secondary"
              type="button"
              onClick={() =>
                void perform(() => {
                  const query = new URLSearchParams({ as_of: groupReport.as_of });
                  if (groupReport.mentor_id) query.set("mentor_id", String(groupReport.mentor_id));
                  if (groupReport.group_id) query.set("group_id", String(groupReport.group_id));
                  return download(
                    `/api/reports/mentor-groups/export?${query}`,
                    `report-group-${groupReport.mentor_id ?? groupReport.group_id ?? "all"}`,
                  );
                })
              }
            >
              导出课题组报告（需独立导出授权）
            </button>
          )}
          </div>
        </form>
        {groupReport && (
          <div className="report-body">
            <p>
              统计日期 {groupReport.as_of} · 当前授权范围内学生
              {groupReport.student_count}人 · 关系{groupReport.relation_ids.length}条
            </p>
            <div className="report-charts">
              {Object.entries(groupReport.categories).map(([key, value]) => (
                <div key={key} className="report-subsection">
                  <strong>{categoryNames[key] ?? key}</strong>
                  <p>
                    成果去重{value.distinct_outputs}项，参与学生{value.student_count}人
                  </p>
                  <Bars
                    data={Object.entries(
                      value.items.reduce<Record<string, number>>((acc, item) => {
                        const bucket = item.year ?? "年份缺失";
                        acc[bucket] = (acc[bucket] ?? 0) + 1;
                        return acc;
                      }, {}),
                    ).map(([label, count]) => ({ label, value: count }))}
                    unit="项"
                  />
                  <details>
                    <summary>成果依据</summary>
                    <EvidenceDetails data={value.items} />
                  </details>
                </div>
              ))}
            </div>
            {groupReport.assessments && <section>
              <h4>培养与论文考核</h4>
              <p>{groupReport.assessment_basis}</p>
              {Object.entries(groupReport.assessments).map(([key, item]) => <div key={key}>
                <h5>{({ topic: "选题", midterm: "中期", blind_reviews: "盲审", defenses: "答辩" } as Record<string, string>)[key]}</h5>
                <StatusNote section={item} />
                {item.status === "ok" && <p>{item.count} 条{item.passed !== undefined &&
                  ` · 通过 ${item.passed} · 未通过 ${item.failed} · 未知 ${item.unknown} · 百分制均分 ${item.mean ?? "缺失"}`}</p>}
                {item.scores?.map(score => <p key={JSON.stringify([score.template, score.item])}>
                  {score.template} / {score.item} · {score.count} 条 · 均分 {score.mean}
                </p>)}
              </div>)}
            </section>}
            <p>毕业：{groupReport.graduation.reason}。</p>
            <p>延期：{groupReport.delay.reason}。</p>
          </div>
        )}
      </article>}

      {activeTab === "college" && <article className="card cockpit-stage-enter">
        <h3>学院学科报告</h3>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            setCollegeReport(undefined);
            void perform(async () => {
              const params = new URLSearchParams({ college: String(f.get("college")), major: String(f.get("major")) });
              const entryYear = String(f.get("entry_year") ?? "");
              if (entryYear) params.set("entry_year", entryYear);
              const response = await get(`/api/reports/colleges?${params}`);
              setCollegeReport(await response.json());
            });
          }}
        >
          <CollegeSelect label="学院" name="college" required value={college} onChange={setCollege} />
          <label>
            专业
            <input
              name="major"
              list="report-major-options"
              required
              value={major}
              onChange={(e) => setMajor(e.target.value)}
            />
            <datalist id="report-major-options">
              {majorFilters.majors.map((m) => <option key={m} value={m} />)}
            </datalist>
          </label>
          <label>缺失率核查届别（可选）
            <input name="entry_year" type="number" min="1900" max="2100" placeholder="入学年份" />
          </label>
          <div className="action-row">
          <button>查看学院报告</button>
          {collegeReport && (
            <button className="secondary"
              type="button"
              onClick={() =>
                void perform(() =>
                  download(
                    `/api/reports/colleges/export?college=${encodeURIComponent(collegeReport.scope.college)}&major=${encodeURIComponent(collegeReport.scope.major)}`,
                    "report-college",
                  ),
                )
              }
            >
              导出学院报告（需独立导出授权）
            </button>
          )}
          </div>
        </form>
        {collegeReport && (
          <div className="report-body">
            {collegeReport.overview && <section>
              <h4>分届趋势与同专业对标</h4>
              <p>在册学生 · {collegeReport.overview.cohorts.map(row => `${row.year} 届 ${row.students} 人`).join(" · ") || "暂无记录"}</p>
              <p>其他获授权学院的同专业在册学生 · {collegeReport.overview.peers.map(row => `${row.college} ${row.students} 人`).join(" · ") || "暂无可比记录"}</p>
              {!!collegeReport.sections.courses.terms?.length && <table>
                <thead><tr><th>学期</th><th>课程考核</th><th>通过</th><th>未通过</th><th>未知</th></tr></thead>
                <tbody>{collegeReport.sections.courses.terms.map(row => <tr key={row.term}>
                  <td>{row.term}</td><td>{row.records}</td><td>{row.passed}</td><td>{row.failed}</td><td>{row.unknown}</td>
                </tr>)}</tbody>
              </table>}
              <h4>数据差异与培养超期</h4>
              <ul>{collegeReport.overview.checks.map(row => <li key={row.title}>{row.title} · {row.count}</li>)}
                {Object.entries(collegeReport.overview.overdue).map(([category, count]) => <li key={category}>{category === "topic" ? "选题" : "中期"}超期 · {count} 人</li>)}</ul>
              {collegeReport.overview.checks.length === 0 && !Object.keys(collegeReport.overview.overdue).length && <p>当前已核查范围内暂无待处理问题。</p>}
            </section>}
            {collegeReport.completeness && (
              <section>
                <h4>{collegeReport.completeness.entry_year} 届数据缺失率</h4>
                <p>授权学生 {collegeReport.completeness.student_count} 人。每类核查是否至少有一条有效登记。</p>
                <table>
                  <thead><tr><th>数据类别</th><th>缺失人数</th><th>缺失率</th></tr></thead>
                  <tbody>{Object.entries(collegeReport.completeness.items).map(([key, item]) => (
                    <tr key={key}>
                      <th scope="row">{categoryNames[key] ?? ({ courses: "课程", topic: "选题", midterm: "中期", papers: "学位论文", blind_reviews: "盲审", defenses: "答辩" } as Record<string, string>)[key]}</th>
                      {item.status === "unauthorized" ? <td colSpan={2}>当前授权不足</td> : <>
                        <td>{item.research_ids?.length ? <details><summary>{item.missing_count} 人</summary>
                          <ul>{item.research_ids.map((id) => <li key={id}>{id}</li>)}</ul>
                        </details> : item.missing_count}</td>
                        <td>{item.missing_rate == null ? "—" : `${(100 * item.missing_rate).toFixed(1)}%`}</td>
                      </>}
                    </tr>
                  ))}</tbody>
                </table>
              </section>
            )}
            <p>
              {collegeReport.scope.college} / {collegeReport.scope.major}
            </p>
            {Object.entries(collegeReport.sections).map(([key, section]) => (
              <div key={key} className="report-subsection">
                <strong>
                  {
                    {
                      students: "在册学生",
                      courses: "课程",
                      mentor_groups: "导师关系",
                      ...categoryNames,
                    }[key] ?? key
                  }
                </strong>
                <StatusNote section={section} />
                {section.status === "ok" && (
                  <p>
                    {key === "students" && `当前授权可见${section.count}人`}
                    {key === "courses" &&
                      `记录${(section as { records?: number }).records ?? ""}条，通过${section.passed ?? ""}次${
                        section.pass_ratio == null
                          ? "；存在未知，不计算通过比例"
                          : `；通过比例 ${(section.pass_ratio ?? 0).toFixed(2)}`
                      }`}
                    {key === "mentor_groups" &&
                      `当前有效关系${section.active_relations}条`}
                    {categoryNames[key] &&
                      `成果去重${section.distinct_outputs}项，个人参与${section.personal_participations}人次`}
                  </p>
                )}
              </div>
            ))}
            {collegeReport.sections.students.status === "ok" && (
              <Bars
                data={(["research_papers", "patents", "awards", "conferences"] as const)
                  .map((key) => ({
                    label: categoryNames[key],
                    value:
                      collegeReport.sections[key].status === "ok"
                        ? (collegeReport.sections[key].distinct_outputs ?? 0)
                        : 0,
                  }))
                  .filter((d) => d.value > 0)}
                unit="项"
              />
            )}
          </div>
        )}
      </article>}
    </section>
  );
}
