import { useEffect, useRef, useState } from "react";
import { InstituteProfile, type TierStudent } from "./InstituteProfile";
import { GroupProfilePanel } from "./GroupProfilePanel";
import { moduleLabels } from "./MultiSourceSummaryMatrix";
import { StagePortrait } from "./StagePortrait";
import { tongjiMajors } from "./tongjiMajors";

const tongjiMajorNames = new Set(tongjiMajors);

type Student = { id: number; research_id: string; name?: string | null };

export function EvaluationPanel({ csrf, focusStudentId, onPortraitFocused, focusGroup, onGroupFocused, onOpenTriclass }: {
  csrf: string;
  /** Student sent over from another page (e.g. the thesis workbench); shown once, then cleared by the caller. */
  focusStudentId?: number | null;
  onPortraitFocused?: () => void;
  focusGroup?: { id: number | null } | null;
  onGroupFocused?: () => void;
  onOpenTriclass?: () => void;
}) {
  const [view, setView] = useState<"student" | "group">("student");
  const [groupId, setGroupId] = useState<number | null>(null);
  const [groupFilter, setGroupFilter] = useState("");
  const [search, setSearch] = useState("");
  const [profileStudents, setProfileStudents] = useState<TierStudent[]>([]);
  const [selectedName, setSelectedName] = useState("");
  const [students, setStudents] = useState<Student[]>([]);
  const [studentTotal, setStudentTotal] = useState<number>();
  const [studentMajor, setStudentMajor] = useState("");
  const [majorFilters, setMajorFilters] = useState<{ majors: string[]; levels: string[] }>({
    majors: [],
    levels: [],
  });
  const [portraitStudent, setPortraitStudent] = useState("");
  const [error, setError] = useState("");
  const studentRequest = useRef(0);

  async function call(path: string) {
    const response = await fetch(path);
    const value = await response.json();
    if (!response.ok) {
      throw Error(typeof value.detail === "string" ? value.detail : "请求失败");
    }
    return value;
  }

  async function fetchStudents(major: string, q = "", offset = 0, append = false) {
    const requestId = ++studentRequest.current;
    if (!append) {
      setStudents([]);
      setStudentTotal(undefined);
    }
    try {
      const params = new URLSearchParams({
        limit: "200",
        offset: String(offset),
        major,
      });
      if (q.trim()) params.set("q", q.trim());
      const data = await call(`/api/students?${params}`);
      if (requestId === studentRequest.current) {
        setStudents((prev) => (append ? [...prev, ...data.items] : data.items));
        setStudentTotal(data.total);
      }
    } catch (e) {
      if (requestId === studentRequest.current) {
        setError(e instanceof Error ? e.message : "加载学生列表失败");
      }
    }
  }

  useEffect(() => {
    void call("/api/students?include_filters=true&limit=1")
      .then((value: { filters: { majors: string[]; levels: string[] } }) =>
        setMajorFilters(value.filters),
      )
      .catch(() => {});
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void fetchStudents(studentMajor, search, 0, false);
    }, search.trim() ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [studentMajor, search]);

  const otherMajors = majorFilters.majors.filter(
    (name) => !tongjiMajorNames.has(name),
  );

  function selectStudent(id: number, name = "") {
    setView("student");
    setPortraitStudent(String(id));
    setSelectedName(name);
    window.requestAnimationFrame(() => {
      document.getElementById("student-portrait-card")?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
        block: "start",
      });
    });
  }

  function openGroup(id: number | null) {
    setGroupId(id);
    setView("group");
    window.requestAnimationFrame(() => {
      document.getElementById("evaluation-views")?.scrollIntoView({ block: "nearest" });
    });
  }

  useEffect(() => {
    if (!focusStudentId) return;
    selectStudent(focusStudentId);
    onPortraitFocused?.();
  }, [focusStudentId, onPortraitFocused]);

  useEffect(() => {
    if (!focusGroup) return;
    openGroup(focusGroup.id);
    onGroupFocused?.();
  }, [focusGroup, onGroupFocused]);

  const profilesById = new Map(profileStudents.map(student => [student.id, student]));
  const groups = new Map(profileStudents.flatMap(student => (student.groups ?? []).map(group => [group.group_id, group.name] as const)));
  const visibleStudents = students.filter(student => {
    const matchGroup = !groupFilter || profilesById.get(student.id)?.groups?.some(group => String(group.group_id) === groupFilter);
    return matchGroup && `${student.name ?? ""} ${student.research_id}`.toLowerCase().includes(search.trim().toLowerCase());
  });
  const representatives = [
    { label: "拔尖代表", student: profileStudents.find(student => student.tier === "拔尖学生") },
    { label: "预警重点", student: profileStudents.find(student => student.warning || student.tier === "预警学生") },
    { label: "待补材料", student: profileStudents.find(student => student.tier === "待补材料") },
  ];

  return (
    <section className="evaluation-panel">
      <p className="evaluation-demo-banner">
        模拟演示 · 按当前生效的阶段权重和分档阈值计算。
      </p>
      {error && <p role="alert">{error}</p>}

      <div id="evaluation-views" className="evaluation-views" role="group" aria-label="拔尖人才评价视图">
        <button type="button" aria-pressed={view === "student"} onClick={() => setView("student")}>学生画像评价（核心）与总体概览</button>
        <button type="button" aria-pressed={view === "group"} onClick={() => openGroup(null)}>课题组画像评价</button>
      </div>

      {view === "group" ? <GroupProfilePanel groupId={groupId} onSelectStudent={selectStudent} /> : <>
        <article className="card" id="student-portrait-card">
          <h3>学生个人画像</h3>
          <p className="evaluation-subtitle">缺必需材料暂缓出分。点击学生自动生成 AI 专家解读。</p>
          <div className="evaluation-toolbar-row">
            <label>
              学生研究编号
              <select aria-label="学生研究编号" name="student_id" value={portraitStudent}
                onChange={e => setPortraitStudent(e.target.value)}>
                <option value="">请选择已读取的授权学生</option>
                {portraitStudent && !visibleStudents.some(student => String(student.id) === portraitStudent) ? (
                  <option value={portraitStudent}>{selectedName || profilesById.get(Number(portraitStudent))?.name || "当前学生"}</option>
                ) : null}
                {visibleStudents.map((student) => (
                  <option key={student.id} value={student.id}>
                    {student.name ? `${student.name} · ${student.research_id}` : student.research_id}
                  </option>
                ))}
              </select>
            </label>
            <label>搜索姓名或研究编号<input type="search" value={search} onChange={event => setSearch(event.target.value)} /></label>
            {studentTotal !== undefined && students.length < studentTotal && (
              <button
                type="button"
                className="secondary"
                onClick={() => void fetchStudents(studentMajor, search, students.length, true)}
              >
                加载更多（已加载 {students.length} / {studentTotal} 人）
              </button>
            )}
            {groups.size ? <label>学生列表课题组筛选
              <select value={groupFilter} onChange={event => setGroupFilter(event.target.value)}>
                <option value="">全部课题组</option>
                {[...groups].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </label> : null}
            <details className="task-details"><summary>按专业缩小学生列表</summary>
              <label>
                学生列表专业筛选
                <select
                  aria-label="学生列表专业筛选"
                  value={studentMajor}
                  onChange={(e) => {
                    setStudentMajor(e.target.value);
                    setPortraitStudent("");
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
            </details>
          </div>
          {studentTotal !== undefined && studentTotal > students.length && (
            <p className="evaluation-subtitle">目前显示前 {students.length} 人，可按专业缩小范围。</p>
          )}
          {portraitStudent
            ? <StagePortrait key={portraitStudent} studentId={Number(portraitStudent)} csrf={csrf} onOpenGroup={openGroup} onOpenTriclass={onOpenTriclass} />
            : <div className="portrait-guide">
              <h4>选择学生，查看七类评价证据</h4>
              <ul>{Object.values(moduleLabels).map(label => <li key={label}>{label}</li>)}</ul>
              <div className="portrait-summary-strip">{representatives.map(({ label, student }) => student ? (
                <button type="button" className="tier-chip" key={label} onClick={() => selectStudent(student.id, student.name)}>
                  {label} · {student.name}
                </button>
              ) : null)}</div>
            </div>}
        </article>
        <a className="evaluation-overview-link" href="#institute-profile-section" onClick={event => {
          event.preventDefault();
          document.getElementById("institute-profile-section")?.scrollIntoView({ block: "start" });
        }}>查看研究院总体画像 ↓</a>
        <div id="institute-profile-section"><InstituteProfile onSelectStudent={selectStudent} onStudentsLoaded={setProfileStudents} /></div>
      </>}
    </section>
  );
}
