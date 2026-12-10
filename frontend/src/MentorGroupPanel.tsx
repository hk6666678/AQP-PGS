import { request, responseError, type Session } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { MentorBatchAssignModal } from "./MentorBatchAssignModal";
import { MentorSmartImportTab } from "./MentorSmartImportTab";
import { GroupGraph } from "./MentorGroupGraph";
import {
  isCurrent,
  type AssignmentTarget,
  type Directory,
  type Facts,
  type MaintainScope,
  type MatchItem,
  type MatchPreview,
  type Relation,
  type StudentOption,
} from "./mentorGroupTypes";
import { PaginationBar, usePagedRows } from "./PaginationBar";
import { CollegeSelect } from "./CollegeSelect";
import { MentorResearch } from "./MentorResearch";
import { useEffect, useState } from "react";
const tabs = [
  { id: "relationships", label: "师生关系与图谱" },
  { id: "directory", label: "导师与课题组名录" },
  { id: "import", label: "批量导入" },
  { id: "analysis", label: "指导效能与成长分析" },
] as const;

const labels: Record<string, string> = {
  research_papers: "科研论文",
  patents: "专利",
  awards: "获奖项目",
  conferences: "会议",
};
export function MentorGroupPanel({ csrf }: { csrf: string }) {
  const [tab, setTab] = useState<(typeof tabs)[number]["id"]>("relationships");
  const [graphGroupFilter, setGraphGroupFilter] = useState("");
  const [matchPreview, setMatchPreview] = useState<MatchPreview | null>(null);
  const [matchRows, setMatchRows] = useState<
    (MatchItem & { selected: boolean })[] | null
  >(null);
  const [assignment, setAssignment] = useState<AssignmentTarget | null>(null);
  const [savedTarget, setSavedTarget] = useState<AssignmentTarget | null>(null);
  const [importRevision, setImportRevision] = useState(0);
  const [relationFilters, setRelationFilters] = useState({
    group: "",
    mentor: "",
    status: "",
    query: "",
  });
  const [maintainScopes, setMaintainScopes] = useState<MaintainScope[]>([]);
  const [schoolFull, setSchoolFull] = useState(false);
  const [snapshotDate, setSnapshotDate] = useState("");
  const canMaintain = schoolFull || maintainScopes.length > 0;
  const canMaintainEntry = (entry: Directory) =>
    schoolFull ||
    maintainScopes.some(
      (scope) =>
        scope.college === entry.college &&
        (!scope.major || scope.major === entry.major),
    );

  const [mentors, setMentors] = useState<Directory[]>([]),
    [groups, setGroups] = useState<Directory[]>([]),
    [relations, setRelations] = useState<Relation[]>([]);
  const [students, setStudents] = useState<StudentOption[]>([]);
  const [kind, setKind] = useState("mentors"),
    [edit, setEdit] = useState<Directory | null>(null),
    [relationEdit, setRelationEdit] = useState<Relation | null>(null),
    [history, setHistory] = useState<
      { version: number; data: Relation; reason: string; created_at: string }[]
    >([]);
  const [factsSubject, setFactsSubject] = useState("");
  const [factsQuery, setFactsQuery] = useState("");
  const [facts, setFacts] = useState<Facts | null>(null),
    [drill, setDrill] = useState(""),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const studentLabels = new Map(
    students.map((student) => [student.id, student.label]),
  );
  const relationPage = usePagedRows(
    relations.filter(
      (relation) =>
        (!relationFilters.group ||
          String(relation.group_id) === relationFilters.group) &&
        (!relationFilters.mentor ||
          String(relation.mentor_id) === relationFilters.mentor) &&
        (relationFilters.status !== "current" ||
          isCurrent(relation, snapshotDate)) &&
        (relationFilters.status !== "ended" ||
          (!!relation.end_date && relation.end_date < snapshotDate)) &&
        (!relationFilters.query.trim() ||
          (studentLabels.get(relation.student_id ?? 0) ?? "")
            .toLowerCase()
            .includes(relationFilters.query.trim().toLowerCase())),
    ),
    20,
  );
  function filterRelations(key: keyof typeof relationFilters, value: string) {
    setRelationFilters((previous) => ({ ...previous, [key]: value }));
    relationPage.bar.onPage(1);
  }
  const directory = usePagedRows(kind === "mentors" ? mentors : groups);
  async function api<T>(
    url: string,
    method = "GET",
    body?: unknown,
  ): Promise<T> {
    const r = await fetch(`/api/mentor-groups/${url}`, {
      method,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!r.ok) throw await responseError(r, "请检查输入日期与必要字段");
    const d = await r.json();
    return d;
  }
  async function load() {
    const [m, g, r, s, grants, session, matches] = await Promise.all([
      api<Directory[]>("directory/mentors"),
      api<Directory[]>("directory/groups"),
      api<{ items: Relation[] }>("relations"),
      api<StudentOption[]>("students"),
      request<(MaintainScope & { category: string; operation: string })[]>(
        "/api/access/grants",
      ),
      request<Session>("/api/me"),
      api<MatchPreview>("auto-match/preview"),
    ]);
    setMentors(m);
    setGroups(g);
    setRelations(r.items);
    setStudents(s);
    setMatchPreview(matches);
    setMatchRows(null);
    setSnapshotDate(new Date().toLocaleDateString("sv-SE"));
    const scopes = grants.filter(
      (grant) =>
        grant.category === "mentor_groups" && grant.operation === "maintain",
    );
    const full =
      session.user.account_preset === "full" &&
      session.user.roles.includes("platform_admin");
    setMaintainScopes(scopes);
    setSchoolFull(full);
    if (!full && !scopes.length)
      setTab((current) => (current === "import" ? "relationships" : current));
  }
  async function act(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    setSavedTarget(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setFacts(null);
      setHistory([]);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void act(load);
  }, []);
  async function saveDirectory(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    await act(async () => {
      const saved = await api<{ id: number }>(
        `directory/${kind}${edit ? `/${edit.id}` : ""}`,
        edit ? "PUT" : "POST",
        {
          number: f.get("number"),
          name: f.get("name"),
          college: f.get("college"),
          major: f.get("major"),
          ...(edit
            ? { expected_version: edit.version, reason: f.get("reason") }
            : {}),
        },
      );
      setEdit(null);
      await load();
      setNotice("名录已保存");
      if (!edit)
        setSavedTarget(
          kind === "mentors" ? { mentorId: saved.id } : { groupId: saved.id },
        );
    });
  }
  async function saveRelation(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    await act(async () => {
      await api(
        `relations${relationEdit ? `/${relationEdit.id}` : ""}`,
        relationEdit ? "PUT" : "POST",
        {
          student_id: Number(f.get("student_id")),
          mentor_id: Number(f.get("mentor_id")),
          group_id: Number(f.get("group_id")),
          start_date: f.get("start_date"),
          end_date: f.get("end_date") || null,
          source_department: f.get("source_department"),
          reason: f.get("reason"),
          ...(relationEdit ? { expected_version: relationEdit.version } : {}),
        },
      );
      setRelationEdit(null);
      setHistory([]);
      setFacts(null);
      await load();
      setNotice("关系已保存并保留版本历史");
    });
  }
  async function reloadRelations() {
    setHistory([]);
    setFacts(null);
    await load();
  }
  async function applyAutoMatch() {
    const items = matchRows
      ?.filter((item) => item.selected)
      .map(({ student_id, mentor_id, group_id, start_date }) => ({
        student_id,
        mentor_id,
        group_id,
        start_date,
      }));
    if (!items?.length) return;
    await act(async () => {
      const result = await api<{
        created: number;
        skipped: { reason: string }[];
      }>("auto-match/apply", "POST", { items });
      await reloadRelations();
      setNotice(
        `智能关联完成，成功绑定 ${result.created} 名学生${result.skipped.length ? `，跳过 ${result.skipped.length} 人（${[...new Set(result.skipped.map(({ reason }) => reason))].join("、")}）` : ""}`,
      );
    });
  }
  const eligibleMentors = mentors.filter(canMaintainEntry);
  const eligibleGroups = groups.filter(canMaintainEntry);
  const unassignedCount = matchPreview?.unassigned_total ?? 0;
  const selectedMatchCount =
    matchRows?.filter(({ selected }) => selected).length ?? 0;
  const activeRelations = snapshotDate
    ? relations.filter((r) => isCurrent(r, snapshotDate))
    : [];
  const linkedMentors = new Set(
    activeRelations.map((relation) => relation.mentor_id),
  );
  const linkedGroups = new Set(
    activeRelations.map((relation) => relation.group_id),
  );
  const visibleTabs = tabs.filter(
    (item) => item.id !== "import" || canMaintain,
  );
  const overview = [
    { label: "导师人数", value: mentors.length },
    { label: "课题组数", value: groups.length },
    { label: "有效指导关系", value: activeRelations.length },
    { label: "概览统计日期", value: snapshotDate },
  ];
  const tabPanel = (id: typeof tab) => ({
    id: `mentor-panel-${id}`,
    role: "tabpanel",
    "aria-labelledby": `mentor-tab-${id}`,
    hidden: tab !== id,
  });
  return (
    <section className="mentor-panel" aria-label="导师与课题组">
      <header className="mentor-head">
        <div>
          <h2>数据概览</h2>
          <p className="muted">概览统计当前账号可查看的数据。</p>
        </div>
        <div className="actions">
          <a
            className="diagnosis-export-btn"
            href={`/api/mentor-groups/export.xlsx${facts ? `?${factsQuery}` : ""}`}
            download
          >
            导出 Excel
          </a>
          <button
            className="secondary"
            disabled={busy}
            onClick={() =>
              void act(async () => {
                setFacts(null);
                setHistory([]);
                setEdit(null);
                setRelationEdit(null);
                setImportRevision((value) => value + 1);
                await load();
              })
            }
          >
            刷新
          </button>
        </div>
      </header>
      <dl className="mentor-overview" aria-label="指导关系概览">
        {overview.map(({ label, value }) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{snapshotDate ? value : "—"}</dd>
          </div>
        ))}
        <div
          className={
            unassignedCount ? "mentor-kpi-pending" : "mentor-kpi-complete"
          }
        >
          <dt>待分配导师学生</dt>
          <dd>{matchPreview ? unassignedCount || "0（已全部关联）" : "—"}</dd>
        </div>
      </dl>
      {canMaintain && unassignedCount > 0 && matchPreview && (
        <div className="mentor-assignment-banner">
          <div className="mentor-head">
            <strong>
              当前有 {unassignedCount} 名在读学生尚未绑定导师（其中{" "}
              {matchPreview.matched.length} 名可按档案自动匹配）
            </strong>
            <div className="actions">
              <button
                type="button"
                aria-expanded={matchRows !== null}
                disabled={busy}
                onClick={() =>
                  setMatchRows(
                    matchRows
                      ? null
                      : matchPreview.matched.map((item) => ({
                          ...item,
                          selected: true,
                        })),
                  )
                }
              >
                {matchRows ? "收起匹配预览" : "⚡ 预览并一键智能匹配"}
              </button>
              <button
                type="button"
                className="secondary"
                onClick={() => setAssignment({})}
              >
                勾选批量分配学生
              </button>
            </div>
          </div>
          {matchRows && (
            <div className="mentor-match">
              {matchRows.length > 0 && (
                <>
                  <div className="mentor-table mentor-scroll-table">
                    <table>
                      <thead>
                        <tr>
                          <th>选择学生</th>
                          <th>导师</th>
                          <th>课题组</th>
                          <th>生效日期</th>
                        </tr>
                      </thead>
                      <tbody>
                        {matchRows.map((item) => {
                          function update(changes: Partial<typeof item>) {
                            setMatchRows(
                              (rows) =>
                                rows?.map((row) =>
                                  row.student_id === item.student_id
                                    ? { ...row, ...changes }
                                    : row,
                                ) ?? null,
                            );
                          }
                          return (
                            <tr key={item.student_id}>
                              <td>
                                <label className="mentor-check">
                                  <input
                                    type="checkbox"
                                    checked={item.selected}
                                    onChange={(event) =>
                                      update({ selected: event.target.checked })
                                    }
                                  />
                                  {item.student_name} · {item.student_number}
                                </label>
                              </td>
                              <td>
                                <select
                                  aria-label={`匹配导师 ${item.student_name}`}
                                  value={item.mentor_id}
                                  onChange={(event) =>
                                    update({
                                      mentor_id: Number(event.target.value),
                                    })
                                  }
                                >
                                  {eligibleMentors.map((entry) => (
                                    <option key={entry.id} value={entry.id}>
                                      {entry.name ?? entry.id}
                                    </option>
                                  ))}
                                </select>
                              </td>
                              <td>
                                <select
                                  aria-label={`匹配课题组 ${item.student_name}`}
                                  value={item.group_id}
                                  onChange={(event) =>
                                    update({
                                      group_id: Number(event.target.value),
                                    })
                                  }
                                >
                                  {eligibleGroups.map((entry) => (
                                    <option key={entry.id} value={entry.id}>
                                      {entry.name ?? entry.id}
                                    </option>
                                  ))}
                                </select>
                              </td>
                              <td>{item.start_date}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  <button
                    type="button"
                    disabled={busy || selectedMatchCount === 0}
                    onClick={() => void applyAutoMatch()}
                  >
                    一键确认关联（{selectedMatchCount} 人）
                  </button>
                </>
              )}
              {!!matchPreview.unmatched.length && (
                <div className="mentor-head">
                  <details>
                    <summary>
                      {matchPreview.unmatched.length} 名学生需手动分配
                    </summary>
                    <ul>
                      {matchPreview.unmatched.map((item) => (
                        <li key={item.student_id}>
                          {item.student_name || item.student_number} ·{" "}
                          {item.reason}
                        </li>
                      ))}
                    </ul>
                  </details>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setAssignment({})}
                  >
                    点此手动批量分配
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
      <div
        className="cockpit-tabs mentor-tabs"
        role="tablist"
        aria-label="导师与课题组管理"
      >
        {visibleTabs.map(({ id, label }, index) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`mentor-tab-${id}`}
            aria-selected={tab === id}
            aria-controls={`mentor-panel-${id}`}
            tabIndex={tab === id ? 0 : -1}
            className={`cockpit-tab${tab === id ? " is-active" : ""}`}
            onClick={() => setTab(id)}
            onKeyDown={(event) => {
              const offset =
                event.key === "ArrowLeft"
                  ? -1
                  : event.key === "ArrowRight"
                    ? 1
                    : 0;
              if (!offset && event.key !== "Home" && event.key !== "End")
                return;
              event.preventDefault();
              const next =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? visibleTabs.length - 1
                    : (index + offset + visibleTabs.length) %
                      visibleTabs.length;
              const nextId = visibleTabs[next].id;
              setTab(nextId);
              document.getElementById(`mentor-tab-${nextId}`)?.focus();
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <div className="mentor-save-notice">
          <p role="status">{notice}</p>
          {savedTarget && (
            <button
              type="button"
              className="secondary"
              onClick={() => setAssignment(savedTarget)}
            >
              立即为 TA 分配学生
            </button>
          )}
        </div>
      )}
      {assignment && canMaintain && (
        <MentorBatchAssignModal
          target={assignment}
          mentors={eligibleMentors}
          groups={eligibleGroups}
          students={students}
          relations={activeRelations}
          today={snapshotDate}
          api={api}
          onClose={() => setAssignment(null)}
          onSaved={reloadRelations}
        />
      )}

      <div {...tabPanel("relationships")}>
        <div className="mentor-block">
          <div className="mentor-head">
            <div>
              <h3>课题组指导关系图谱</h3>
              <p className="muted">
                学院 → 课题组 → 导师 → 学生。每位导师最多在图中显示 8
                名学生，完整记录见下表。
              </p>
            </div>
            {groups.length > 1 && (
              <label style={{ minWidth: "200px" }}>
                筛选课题组
                <select
                  aria-label="筛选图谱课题组"
                  value={graphGroupFilter}
                  onChange={(e) => setGraphGroupFilter(e.target.value)}
                >
                  <option value="">全部课题组（{groups.length}）</option>
                  {groups.map((g) => (
                    <option key={g.id} value={String(g.id)}>
                      {g.name ?? `课题组 ${g.id}`}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {snapshotDate ? (
            activeRelations.length ? (
              <GroupGraph
                mentors={mentors}
                groups={groups}
                relations={
                  graphGroupFilter
                    ? activeRelations.filter(
                        (r) => String(r.group_id) === graphGroupFilter,
                      )
                    : activeRelations
                }
                students={students}
              />
            ) : (
              <p className="mentor-empty">
                当前没有生效的指导关系。
                {canMaintain && "可手动绑定或批量导入。"}
              </p>
            )
          ) : (
            <p className="muted" role="status">
              {busy ? "正在加载指导关系…" : "请刷新以加载指导关系。"}
            </p>
          )}
          {snapshotDate &&
            activeRelations.length > 0 &&
            (mentors.length > linkedMentors.size ||
              groups.length > linkedGroups.size) && (
              <p className="muted">
                暂无有效指导关系的导师{" "}
                {
                  mentors.filter((mentor) => !linkedMentors.has(mentor.id))
                    .length
                }{" "}
                位， 课题组{" "}
                {groups.filter((group) => !linkedGroups.has(group.id)).length}{" "}
                个。
              </p>
            )}
        </div>
        <div className="mentor-block">
          <div className="mentor-head">
            <h3>师生指导关系明细</h3>
            {canMaintain && (
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setAssignment({})}
                >
                  批量分配学生
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() => {
                    setRelationEdit(null);
                    document.getElementById("mentor-relation-form")?.focus();
                  }}
                >
                  手动绑定师生关系
                </button>
              </div>
            )}
          </div>
          <div className="mentor-filters">
            <label>
              按课题组筛选
              <select
                value={relationFilters.group}
                onChange={(e) => filterRelations("group", e.target.value)}
              >
                <option value="">全部课题组</option>
                {groups.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.name ?? entry.id}
                  </option>
                ))}
              </select>
            </label>
            <label>
              按导师筛选
              <select
                value={relationFilters.mentor}
                onChange={(e) => filterRelations("mentor", e.target.value)}
              >
                <option value="">全部导师</option>
                {mentors.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.name ?? entry.id}
                  </option>
                ))}
              </select>
            </label>
            <label>
              按状态筛选
              <select
                value={relationFilters.status}
                onChange={(e) => filterRelations("status", e.target.value)}
              >
                <option value="">全部</option>
                <option value="current">当前有效</option>
                <option value="ended">已结束</option>
              </select>
            </label>
            <label>
              按学号/姓名搜索
              <input
                type="search"
                value={relationFilters.query}
                onChange={(e) => filterRelations("query", e.target.value)}
                placeholder="输入学号或姓名"
              />
            </label>
          </div>
          {!relationPage.rows.length && (
            <p className="muted">暂无符合筛选条件的指导关系。</p>
          )}
          <div className="mentor-table mentor-scroll-table">
            <table>
              <thead>
                <tr>
                  <th>关系</th>
                  <th>学生档案</th>
                  <th>导师 / 课题组</th>
                  <th>有效日期</th>
                  <th>来源</th>
                  <th>版本与操作</th>
                </tr>
              </thead>
              <tbody>
                {relationPage.rows.map((r) => (
                  <tr key={r.id}>
                    <td>{r.id}</td>
                    <td>
                      {students.find((s) => s.id === r.student_id)?.label ??
                        "身份权限限制"}
                    </td>
                    <td>
                      {mentors.find((m) => m.id === r.mentor_id)?.name ??
                        `导师 ${r.mentor_id}`}{" "}
                      /{" "}
                      {groups.find((g) => g.id === r.group_id)?.name ??
                        `课题组 ${r.group_id}`}
                    </td>
                    <td>
                      {r.start_date} 至 {r.end_date ?? "持续有效"}
                    </td>
                    <td>{r.source_department}</td>
                    <td>
                      v{r.version}{" "}
                      {canMaintain && (
                        <button
                          onClick={() => {
                            setRelationEdit(r);
                            document
                              .getElementById("mentor-relation-form")
                              ?.focus();
                          }}
                        >
                          变更关系 {r.id}
                        </button>
                      )}
                      <button
                        onClick={() =>
                          void act(async () =>
                            setHistory(
                              (
                                await api<{ items: typeof history }>(
                                  `relations/${r.id}/history`,
                                )
                              ).items,
                            ),
                          )
                        }
                      >
                        关系历史 {r.id}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PaginationBar label="指导关系" {...relationPage.bar} allowAll />
          {canMaintain && (
            <div
              className="mentor-form"
              id="mentor-relation-form"
              tabIndex={-1}
              aria-label="手动绑定或变更师生关系"
            >
              <ValidatedForm
                key={
                  relationEdit
                    ? `relation-${relationEdit.id}-${relationEdit.version}`
                    : "new-relation"
                }
                onSubmit={saveRelation}
                validate={(form) => {
                  const fields = new FormData(form);
                  const start = String(fields.get("start_date") ?? "");
                  const end = String(fields.get("end_date") ?? "");
                  if (start && end && end < start)
                    return "结束日期不能早于开始日期";
                }}
              >
                <h4>
                  {relationEdit ? "变更师生指导关系" : "手动绑定师生关系"}
                </h4>
                <label>
                  学生
                  <select
                    name="student_id"
                    required
                    defaultValue={relationEdit?.student_id}
                  >
                    <option value="">请选择授权学生</option>
                    {students.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  导师
                  <select
                    name="mentor_id"
                    required
                    defaultValue={relationEdit?.mentor_id ?? ""}
                  >
                    <option value="">请选择</option>
                    {mentors.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name ?? `导师 ${m.id}`}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  课题组
                  <select
                    name="group_id"
                    required
                    defaultValue={relationEdit?.group_id ?? ""}
                  >
                    <option value="">请选择</option>
                    {groups.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name ?? `课题组 ${g.id}`}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  开始日期
                  <input
                    name="start_date"
                    type="date"
                    required
                    defaultValue={relationEdit?.start_date}
                  />
                </label>
                <label>
                  结束日期（可选）
                  <input
                    name="end_date"
                    type="date"
                    defaultValue={relationEdit?.end_date ?? ""}
                  />
                </label>
                <label>
                  来源部门
                  <input
                    name="source_department"
                    required
                    defaultValue={relationEdit?.source_department}
                  />
                </label>
                <label>
                  登记或变更依据
                  <input name="reason" required />
                </label>
                <button disabled={busy}>保存指导关系</button>
                {relationEdit && (
                  <button type="button" onClick={() => setRelationEdit(null)}>
                    取消关系更正
                  </button>
                )}
              </ValidatedForm>
            </div>
          )}
          {history.length > 0 && (
            <div>
              <h4>关系版本历史</h4>
              <table>
                <thead>
                  <tr>
                    <th>版本</th>
                    <th>日期范围</th>
                    <th>变更依据</th>
                    <th>记录时间</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((h) => (
                    <tr key={h.version}>
                      <td>{h.version}</td>
                      <td>
                        {h.data.start_date} 至 {h.data.end_date ?? "持续有效"}
                      </td>
                      <td>{h.reason}</td>
                      <td>{h.created_at}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
      <div {...tabPanel("directory")}>
        <div className="mentor-block">
          <div className="cockpit-tabs" role="group" aria-label="选择名录">
            {(["mentors", "groups"] as const).map((item) => (
              <button
                key={item}
                type="button"
                className={`cockpit-tab${kind === item ? " is-active" : ""}`}
                aria-pressed={kind === item}
                onClick={() => {
                  if (kind === item) return;
                  directory.bar.onPage(1);
                  setKind(item);
                  setEdit(null);
                }}
              >
                {item === "mentors" ? "导师名录" : "课题组名录"}
              </button>
            ))}
          </div>
          <h3>{kind === "mentors" ? "导师名录" : "课题组名录"}</h3>
          {!directory.rows.length && (
            <p className="muted">
              当前授权范围内暂无{kind === "mentors" ? "导师" : "课题组"}。
            </p>
          )}
          <div className="mentor-table">
            <table>
              <thead>
                <tr>
                  <th>编号</th>
                  <th>名称</th>
                  <th>学院 / 专业</th>
                  <th>{kind === "mentors" ? "所属课题组" : "成员导师数"}</th>
                  <th>
                    {kind === "mentors" ? "当前指导学生数" : "在读学生数"}
                  </th>
                  <th>版本</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {directory.rows.map((row) => (
                  <tr key={row.id}>
                    <td>
                      {row.mentor_number ?? row.group_number ?? "身份权限限制"}
                    </td>
                    <td>{row.name ?? "身份权限限制"}</td>
                    <td>
                      {row.college} / {row.major}
                    </td>
                    <td>
                      {kind === "mentors"
                        ? row.group_names?.join("、") || "—"
                        : row.active_mentor_count}
                    </td>
                    <td>{row.active_student_count}</td>
                    <td>{row.version}</td>
                    <td>
                      {canMaintainEntry(row) && (
                        <div className="mentor-row-actions">
                          <button
                            type="button"
                            className="secondary"
                            onClick={() =>
                              setAssignment(
                                kind === "mentors"
                                  ? { mentorId: row.id }
                                  : { groupId: row.id },
                              )
                            }
                          >
                            分配学生
                          </button>
                          <button
                            className="secondary"
                            onClick={() => {
                              setEdit(row);
                              document
                                .getElementById("mentor-directory-form")
                                ?.focus();
                            }}
                          >
                            编辑
                            <span className="mentor-sr-only">
                              {row.name ?? row.id}
                            </span>
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PaginationBar label="目录" {...directory.bar} />
          {canMaintain && (
            <div
              className="mentor-form"
              id="mentor-directory-form"
              tabIndex={-1}
              aria-label="新增或编辑名录"
            >
              <ValidatedForm
                key={`${kind}-${edit?.id ?? "new"}`}
                onSubmit={saveDirectory}
              >
                <h4>
                  {edit ? "编辑" : "新增"}
                  {kind === "mentors" ? "导师" : "课题组"}
                </h4>
                <label>
                  编号
                  <input
                    name="number"
                    required
                    defaultValue={
                      edit?.mentor_number ?? edit?.group_number ?? ""
                    }
                  />
                </label>
                <label>
                  名称
                  <input name="name" required defaultValue={edit?.name} />
                </label>
                <CollegeSelect
                  label="所属学院"
                  name="college"
                  required
                  defaultValue={edit?.college}
                />
                <label>
                  专业
                  <input name="major" required defaultValue={edit?.major} />
                </label>
                {edit && (
                  <label>
                    更正依据
                    <input name="reason" required />
                  </label>
                )}
                <button disabled={busy}>保存名录</button>
                {edit && (
                  <button type="button" onClick={() => setEdit(null)}>
                    取消更正
                  </button>
                )}
              </ValidatedForm>
            </div>
          )}
        </div>
        {canMaintain && kind === "mentors" && (
          <div className="mentor-block">
            <h3>维护导师职称与研究方向</h3>
            <ValidatedForm
              onSubmit={(event) => {
                event.preventDefault();
                const form = event.currentTarget;
                const data = new FormData(form);
                void act(async () => {
                  await api(
                    `directory/mentors/${data.get("mentor")}/profile`,
                    "POST",
                    {
                      direction: data.get("direction"),
                      title: data.get("title"),
                      effective_on: data.get("effective_on"),
                    },
                  );
                  setFacts(null);
                  setNotice("导师职称与研究方向已保存。");
                });
              }}
            >
              <label>
                导师
                <select name="mentor" required>
                  <option value="">请选择导师</option>
                  {mentors.filter(canMaintainEntry).map((mentor) => (
                    <option key={mentor.id} value={mentor.id}>
                      {mentor.name ?? `导师 ${mentor.id}`}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                研究方向
                <input name="direction" required maxLength={100} />
              </label>
              <label>
                职称
                <input name="title" required maxLength={100} />
              </label>
              <label>
                生效日期
                <input name="effective_on" type="date" required />
              </label>
              <button disabled={busy}>保存导师资料</button>
            </ValidatedForm>
          </div>
        )}
      </div>
      {canMaintain && tab === "import" && (
        <div {...tabPanel("import")}>
          <MentorSmartImportTab
            key={importRevision}
            csrf={csrf}
            api={api}
            onImported={reloadRelations}
          />
        </div>
      )}
      <div {...tabPanel("analysis")}>
        <div className="mentor-block">
          <h3>指导统计</h3>
          <ValidatedForm
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              void act(async () => {
                const subject = String(f.get("subject"));
                const q = new URLSearchParams({
                  as_of: String(f.get("as_of")),
                });
                const threshold = String(f.get("citation_threshold") ?? "");
                if (threshold) q.set("citation_threshold", threshold);
                const [kind, id] = String(f.get("subject")).split(":");
                if (id) q.set(kind, id);
                setFacts(await api<Facts>(`facts?${q}`));
                setFactsQuery(q.toString());
                setFactsSubject(
                  !id
                    ? "全部授权关系"
                    : (kind === "mentor_id" ? mentors : groups).find(
                        (item) => String(item.id) === id,
                      )?.name || subject,
                );
                setDrill("");
              });
            }}
          >
            <label>
              导师或课题组
              <select aria-label="导师或课题组" name="subject">
                <option value="">全部授权关系</option>
                <optgroup label="导师">
                  {mentors.map((m) => (
                    <option key={m.id} value={`mentor_id:${m.id}`}>
                      {m.name ?? `导师 ${m.id}`}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="课题组">
                  {groups.map((g) => (
                    <option key={g.id} value={`group_id:${g.id}`}>
                      {g.name ?? `课题组 ${g.id}`}
                    </option>
                  ))}
                </optgroup>
              </select>
            </label>
            <label>
              统计日期
              <input
                name="as_of"
                type="date"
                defaultValue={new Date().toLocaleDateString("sv-SE")}
                required
              />
            </label>
            <label>
              高被引阈值（可选）
              <input name="citation_threshold" type="number" min={0} step={1} />
            </label>
            <button disabled={busy}>查询指导统计</button>
          </ValidatedForm>
          {facts && (
            <div aria-label="指导统计结果">
              <h3>{factsSubject}的指导情况</h3>
              <p className="mentor-fact-summary">
                截至 {facts.as_of} · 去重学生数：{facts.student_count} ·
                有效指导关系：{facts.relation_ids.length}
              </p>
              <h4>导师与课题组效能</h4>
              {facts.highly_cited && (
                <p>
                  引用阈值 {facts.highly_cited.threshold} 次 · 有引用快照覆盖{" "}
                  {facts.highly_cited.covered}/{facts.highly_cited.students} 人
                  · 至少一项达阈值 {facts.highly_cited.matched} 人 · 占指导学生{" "}
                  {facts.highly_cited.share === null
                    ? "不可计算"
                    : `${facts.highly_cited.share}%`}
                  。阈值由查询者输入。
                </p>
              )}
              {facts.effectiveness?.annual_counts ? (
                <>
                  <p>
                    评分覆盖 {facts.effectiveness.scored}/
                    {facts.effectiveness.students} 人，涉及{" "}
                    {facts.effectiveness.cohorts} 届。按方案 85
                    分口径统计模拟评价，混用规则版本时暂停分数比较。
                  </p>
                  <details className="reading-note">
                    <summary>近三年成果与统计范围</summary>
                    <p>
                      前三个完整年度的授权可见成果数 ·{" "}
                      {Object.entries(facts.effectiveness.annual_counts)
                        .map(([year, count]) => `${year} 年 ${count} 项`)
                        .join(" · ")}
                      。仅计可确认发生于指导关系期间的成果。
                    </p>
                  </details>
                  <table>
                    <thead>
                      <tr>
                        <th>指标</th>
                        <th>当前值</th>
                        <th>同学院同类单位均值</th>
                        <th>可比单位排名</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(["rate", "acceleration", "stability"] as const).map(
                        (key) => {
                          const value = facts.effectiveness?.[key];
                          const peer = facts.effectiveness?.benchmark[key];
                          const unit = key === "rate" ? "%" : "";
                          return (
                            <tr key={key}>
                              <td>
                                {
                                  {
                                    rate: "模拟拔尖产出率",
                                    acceleration: "成果增量变化",
                                    stability: "培养稳定性（各届平均分方差）",
                                  }[key]
                                }
                              </td>
                              <td>
                                {value == null
                                  ? "条件不足"
                                  : value.toFixed(2) + unit}
                              </td>
                              <td>
                                {peer?.mean == null
                                  ? "暂无可比单位"
                                  : `${peer.mean.toFixed(2)}${unit}（${peer.count} 个）`}
                              </td>
                              <td>
                                {peer?.rank == null ||
                                value == null ||
                                peer.mean == null
                                  ? "—"
                                  : `第 ${peer.rank} / ${peer.count + 1} · ${value === peer.mean ? "等于" : value > peer.mean ? "高于" : "低于"}均值`}
                              </td>
                            </tr>
                          );
                        },
                      )}
                    </tbody>
                  </table>
                  <p>
                    仅在有可比数据时排名。同值并列，跨届均分方差越小排名越靠前。
                  </p>
                </>
              ) : (
                <p>
                  请选择一名导师或一个课题组，并确认所选日期有授权可见的有效指导关系。
                </p>
              )}
              <p>影响力转化缺少毕业后跟踪数据。</p>
              {facts.effectiveness?.matched_benchmark &&
                (() => {
                  const match = facts.effectiveness.matched_benchmark;
                  if (!match.profile || !match.current)
                    return <p>同方向同职称对标 · {match.reason}。</p>;
                  const format = (
                    value: number | null | undefined,
                    percent: boolean,
                  ) =>
                    value == null
                      ? "数据不足"
                      : `${value.toFixed(2)}${percent ? "%" : ""}`;
                  return (
                    <details className="task-details">
                      <summary>同方向同职称对标</summary>
                      <p>
                        {match.profile.direction} · {match.profile.title} ·
                        同学院可比导师 {match.peer_count} 人。
                      </p>
                      <p>
                        本导师预计毕业已到期 {match.current.due} 人，其中{" "}
                        {match.current.verified} 人有可核对毕业日期。
                      </p>
                      <table>
                        <thead>
                          <tr>
                            <th>指标</th>
                            <th>当前导师</th>
                            <th>同组导师均值</th>
                            <th>有数据的同组导师</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(["outputs", "graduation", "delay"] as const).map(
                            (metric) => (
                              <tr key={metric}>
                                <th scope="row">
                                  {
                                    {
                                      outputs: "人均登记成果",
                                      graduation: "已登记毕业比例",
                                      delay: "有实际毕业日期者的延期比例",
                                    }[metric]
                                  }
                                </th>
                                <td>
                                  {format(
                                    match.current?.[metric],
                                    metric !== "outputs",
                                  )}
                                </td>
                                <td>
                                  {format(
                                    match.peers?.[metric]?.mean,
                                    metric !== "outputs",
                                  )}
                                </td>
                                <td>{match.peers?.[metric]?.count ?? 0}</td>
                              </tr>
                            ),
                          )}
                        </tbody>
                      </table>
                    </details>
                  );
                })()}
              <table>
                <thead>
                  <tr>
                    <th>成果类别</th>
                    <th>参与学生人数</th>
                    <th>去重成果数</th>
                    <th>人均登记成果</th>
                    <th>证据</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(facts.categories).map(([k, v]) => (
                    <tr key={k}>
                      <td>{labels[k]}</td>
                      <td>{v.student_count}</td>
                      <td>{v.distinct_outputs}</td>
                      <td>
                        {v.participations_per_student?.toFixed(2) ??
                          "暂无可比口径"}
                      </td>
                      <td>
                        <button
                          className="mentor-detail-action"
                          aria-label={`${labels[k]}查看明细`}
                          onClick={() => setDrill(k)}
                        >
                          查看明细
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="mentor-missing">
                <p>
                  人均登记成果按参与人次除以有效指导学生数计算。共同成果按每位参与学生各计一次，成果权限覆盖不足时不计算。
                </p>
                {facts.graduation.due ? (
                  <>
                    <p>
                      已到预计毕业日期 {facts.graduation.due} 人 ·
                      截至查询日已毕业 {facts.graduation.completed} 人。
                    </p>
                    <p>
                      按期毕业 {facts.delay.on_time} 人 · 已知延期{" "}
                      {facts.delay.late} 人 · 实际毕业日期待核查{" "}
                      {facts.delay.unknown} 人。按登记日期统计。
                    </p>
                    {Object.entries(facts.graduation.destinations ?? {}).map(
                      ([destination, count]) => (
                        <p key={destination}>
                          毕业去向 · {destination} {count} 人
                        </p>
                      ),
                    )}
                  </>
                ) : (
                  <p>毕业与延期 · {facts.graduation.reason}。</p>
                )}
              </div>
              <p>{facts.basis}</p>
              {drill && (
                <div>
                  <h4>{labels[drill]}事实证据</h4>
                  <table>
                    <thead>
                      <tr>
                        <th>业务编号</th>
                        <th>成果</th>
                        <th>授权参与人数</th>
                        <th>版本</th>
                      </tr>
                    </thead>
                    <tbody>
                      {facts.categories[drill].items.map((i) => (
                        <tr key={i.id}>
                          <td>{i.business_key}</td>
                          <td>{i.title}</td>
                          <td>{i.participant_count}</td>
                          <td>{i.version}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
        <div className="mentor-block">
          <MentorResearch mentors={mentors} groups={groups} />
        </div>
      </div>
    </section>
  );
}
