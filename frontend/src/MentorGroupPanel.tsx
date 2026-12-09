import { request, responseError, type Session } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { ImportFeedback, type ImportResult } from "./ImportFeedback";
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

const importTypes = {
  mentors: {
    label: "导师名录",
    description: "按导师编号新增导师，填写姓名、学院和专业。",
  },
  groups: {
    label: "课题组",
    description: "按课题组编号新增课题组，填写名称、学院和专业。",
  },
  relations: {
    label: "学生指导关系",
    description:
      "用学号、导师编号和课题组编号建立指导关系。请先登记学生、导师和课题组。",
  },
};

type ImportKind = keyof typeof importTypes;
type MaintainScope = { college: string; major: string };
type Directory = {
  id: number;
  name?: string;
  mentor_number?: string;
  group_number?: string;
  college: string;
  major: string;
  version: number;
};
type Relation = {
  id: number;
  student_id?: number;
  mentor_id: number;
  group_id: number;
  start_date: string;
  end_date: string | null;
  source_department: string;
  version: number;
};
type Facts = {
  as_of: string;
  student_count: number;
  relation_ids: number[];
  categories: Record<
    string,
    {
      student_count: number;
      distinct_outputs: number;
      participations_per_student?: number | null;
      items: {
        id: number;
        version: number;
        business_key: string;
        title: string;
        participant_count: number;
      }[];
    }
  >;
  graduation: {
    reason: string;
    due?: number;
    completed?: number;
    destinations?: Record<string, number>;
  };
  delay: { reason: string; late?: number; on_time?: number; unknown?: number };
  basis: string;
  highly_cited?: {
    threshold: number;
    students: number;
    covered: number;
    matched: number;
    share: number | null;
  };
  effectiveness?: {
    rate?: number | null;
    acceleration?: number | null;
    stability?: number | null;
    scored: number;
    students: number;
    cohorts: number;
    annual_counts: Record<string, number>;
    benchmark: Record<
      string,
      { mean: number | null; count: number; rank?: number }
    >;
    matched_benchmark?: {
      reason?: string;
      profile?: { direction: string; title: string; effective_on: string };
      peer_count?: number;
      current?: {
        outputs: number | null;
        graduation: number | null;
        delay: number | null;
        due: number;
        verified: number;
      };
      peers?: Record<string, { count: number; mean: number | null }>;
    };
  };
};
const labels: Record<string, string> = {
  research_papers: "科研论文",
  patents: "专利",
  awards: "获奖项目",
  conferences: "会议",
};
function GroupGraph({
  mentors,
  groups,
  relations,
  students,
}: {
  mentors: Directory[];
  groups: Directory[];
  relations: Relation[];
  students: { id: number; label: string }[];
}) {
  const studentLabel = (id?: number) =>
    id == null
      ? "未知学生"
      : (students.find((s) => s.id === id)?.label ?? `学生 ${id}`);
  const mentorLabel = (id: number) =>
    mentors.find((m) => m.id === id)?.name ?? `导师 ${id}`;
  const groupLabel = (id: number) =>
    groups.find((g) => g.id === id)?.name ?? `课题组 ${id}`;
  const collegeOf = (r: Relation) =>
    groups.find((g) => g.id === r.group_id)?.college ||
    mentors.find((m) => m.id === r.mentor_id)?.college ||
    "学院缺失";
  type MentorMap = Map<number, Set<number>>;
  type GroupMap = Map<number, MentorMap>;
  const tree = new Map<string, GroupMap>();
  for (const r of relations) {
    const college = collegeOf(r);
    const byGroup = tree.get(college) ?? new Map<number, MentorMap>();
    tree.set(college, byGroup);
    const byMentor = byGroup.get(r.group_id) ?? new Map<number, Set<number>>();
    byGroup.set(r.group_id, byMentor);
    const studentIds = byMentor.get(r.mentor_id) ?? new Set<number>();
    byMentor.set(r.mentor_id, studentIds);
    if (r.student_id != null) studentIds.add(r.student_id);
  }
  const leafWidth = 118,
    rowGap = 48,
    left = 16,
    yCollege = 26,
    yGroup = yCollege + rowGap,
    yMentor = yGroup + rowGap,
    yStudent = yMentor + rowGap;
  const nodes: { x: number; y: number; label: string; kind: string }[] = [];
  const links: { x1: number; y1: number; x2: number; y2: number }[] = [];
  let cursor = left;
  for (const [college, byGroup] of tree) {
    const groupCenters: number[] = [];
    for (const [groupId, byMentor] of byGroup) {
      const mentorCenters: number[] = [];
      for (const [mentorId, studentIds] of byMentor) {
        const ids = [...studentIds];
        const shown = ids.slice(0, 8);
        const centers: number[] = [];
        if (!ids.length) {
          const x = cursor + leafWidth / 2;
          nodes.push({ x, y: yStudent, label: "暂无学生", kind: "student" });
          centers.push(x);
          cursor += leafWidth;
        }
        for (const id of shown) {
          const x = cursor + leafWidth / 2;
          nodes.push({
            x,
            y: yStudent,
            label: studentLabel(id),
            kind: "student",
          });
          centers.push(x);
          cursor += leafWidth;
        }
        if (ids.length > shown.length) {
          const x = cursor + leafWidth / 2;
          nodes.push({
            x,
            y: yStudent,
            label: `…共${ids.length}人`,
            kind: "student",
          });
          centers.push(x);
          cursor += leafWidth;
        }
        const mx = (centers[0] + centers[centers.length - 1]) / 2;
        nodes.push({
          x: mx,
          y: yMentor,
          label: mentorLabel(mentorId),
          kind: "mentor",
        });
        mentorCenters.push(mx);
        for (const sx of centers)
          links.push({ x1: mx, y1: yMentor + 13, x2: sx, y2: yStudent - 13 });
      }
      const gx =
        (mentorCenters[0] + mentorCenters[mentorCenters.length - 1]) / 2;
      nodes.push({
        x: gx,
        y: yGroup,
        label: groupLabel(groupId),
        kind: "group",
      });
      groupCenters.push(gx);
      for (const mx of mentorCenters)
        links.push({ x1: gx, y1: yGroup + 13, x2: mx, y2: yMentor - 13 });
    }
    const cx = (groupCenters[0] + groupCenters[groupCenters.length - 1]) / 2;
    nodes.push({ x: cx, y: yCollege, label: college, kind: "college" });
    for (const gx of groupCenters)
      links.push({ x1: cx, y1: yCollege + 13, x2: gx, y2: yGroup - 13 });
  }
  const width = Math.max(cursor + left, 320),
    height = yStudent + 30;
  const colors: Record<string, string> = {
    college: "#20584d",
    group: "#2563eb",
    mentor: "#7c3aed",
    student: "#475569",
  };
  const short = (s: string) => (s.length > 10 ? `${s.slice(0, 9)}…` : s);
  return (
    <div
      className="graph-wrap"
      role="region"
      aria-label="指导关系图谱滚动区"
      tabIndex={0}
    >
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width={width}
        height={height}
        role="img"
        aria-label="课题组归属图谱"
        className="group-graph"
      >
        {links.map((l, i) => (
          <line
            key={i}
            x1={l.x1}
            y1={l.y1}
            x2={l.x2}
            y2={l.y2}
            stroke="#cdddce"
          />
        ))}
        {nodes.map((n, i) => (
          <g key={i}>
            <title>{n.label}</title>
            <rect
              x={n.x - 54}
              y={n.y - 13}
              width={108}
              height={26}
              rx={6}
              fill={n.kind === "student" ? "#f2f7f5" : "#ffffff"}
              stroke={colors[n.kind]}
            />
            <text
              x={n.x}
              y={n.y + 4}
              textAnchor="middle"
              fontSize={n.kind === "student" ? 11 : 12}
              fill={colors[n.kind]}
            >
              {short(n.label)}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}
export function MentorGroupPanel({ csrf }: { csrf: string }) {
  const [tab, setTab] = useState<(typeof tabs)[number]["id"]>("relationships");
  const [graphGroupFilter, setGraphGroupFilter] = useState("");
  const [importKind, setImportKind] = useState<ImportKind | null>(null);
  const [autoMatch, setAutoMatch] = useState<{
    matched: {
      student_id: number;
      student_number: string;
      student_name: string;
      mentor_number: string;
      mentor_name: string;
      group_number: string;
      group_name: string;
      start_date: string;
    }[];
    unmatched: {
      student_id: number;
      student_number: string;
      student_name: string;
      reason: string;
    }[];
  } | null>(null);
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
  const [students, setStudents] = useState<{ id: number; label: string }[]>([]);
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
  const [importResult, setImportResult] = useState<ImportResult>();
  const [preview, setPreview] = useState<{
    id: number;
    row_count: number;
    column_mapping?: Record<string, string>;
    source_department: string;
  } | null>(null);
  const relationPage = usePagedRows(relations);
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
    const [m, g, r, s, grants, session] = await Promise.all([
      api<Directory[]>("directory/mentors"),
      api<Directory[]>("directory/groups"),
      api<{ items: Relation[] }>("relations"),
      api<{ id: number; label: string }[]>("students"),
      request<(MaintainScope & { category: string; operation: string })[]>(
        "/api/access/grants",
      ),
      request<Session>("/api/me"),
    ]);
    setMentors(m);
    setGroups(g);
    setRelations(r.items);
    setStudents(s);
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
      await api(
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
  async function importExcelAuto(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setImportResult(undefined);
    setPreview(null);
    const f = new FormData(e.currentTarget);
    await act(async () => {
      const r = await fetch("/api/mentor-groups/import-auto", {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: f,
      });
      if (!r.ok) throw await responseError(r);
      const d = (await r.json()) as NonNullable<typeof preview> & {
        detected_kind: ImportKind;
      };
      setImportKind(d.detected_kind);
      await load();
      setPreview(d);
      setNotice(
        `已自动识别为【${importTypes[d.detected_kind].label}】，共预览 ${d.row_count} 行；请核对后点击下方「确认导入」。`,
      );
    });
  }
  async function previewAutoMatch() {
    await act(async () => {
      const d = await api<NonNullable<typeof autoMatch>>("auto-match/preview");
      setAutoMatch(d);
      if (d.matched.length === 0 && d.unmatched.length === 0) {
        setNotice("✓ 当前所有在册学生均已绑定有效导师关系，无需补充。");
      } else {
        setNotice(
          `扫描完成：发现 ${d.matched.length} 名未绑定学生可直接自动关联，${d.unmatched.length} 名需补充导师或课题组信息。`,
        );
      }
    });
  }
  async function applyAutoMatch() {
    await act(async () => {
      const res = await api<{
        created: number;
        skipped: { student_name: string; reason: string }[];
        unmatched: NonNullable<typeof autoMatch>["unmatched"];
      }>("auto-match/apply", "POST");
      setAutoMatch(null);
      setFacts(null);
      await load();
      setNotice(
        `✓ 智能自动关联完成！成功绑定 ${res.created} 名学生` +
          (res.skipped.length ? `，跳过 ${res.skipped.length} 条冲突` : "") +
          (res.unmatched.length ? `，仍有 ${res.unmatched.length} 名待手动处理` : "") +
          "。",
      );
    });
  }
  async function importExcel(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setImportResult(undefined);
    setPreview(null);
    const f = new FormData(e.currentTarget);
    if (!importKind) return;
    await act(async () => {
      const r = await fetch(`/api/mentor-groups/import/${importKind}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: f,
      });
      if (!r.ok) {
        const issue = await responseError(r);
        if (issue.message === "Excel无法读取或模板不匹配") {
          throw new Error(
            `无法按「${importTypes[importKind].label}」读取此文件。请确认所选类型，或下载当前模板后重新填写上传。`,
          );
        }
        throw issue;
      }
      const d = await r.json();
      await load();
      setPreview(d);
      setNotice(
        `预览 ${d.row_count} 行；来源：${d.source_department}；请核对后确认导入`,
      );
    });
  }
  const activeRelations = relations.filter(
    (r) =>
      snapshotDate &&
      r.start_date <= snapshotDate &&
      (!r.end_date || snapshotDate <= r.end_date),
  );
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
                setPreview(null);
                setImportResult(undefined);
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
      </dl>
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
      {notice && <p role="status">{notice}</p>}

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
          {snapshotDate && activeRelations.length > 0 && (
            <p className="muted">
              暂无有效指导关系的导师{" "}
              {mentors.filter((mentor) => !linkedMentors.has(mentor.id)).length}{" "}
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
                  onClick={() => void previewAutoMatch()}
                >
                  智能自动关联未绑定学生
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
          {autoMatch && (
            <div className="mentor-form" style={{ marginBottom: "14px" }}>
              <div className="mentor-head">
                <h4>
                  智能关联预览：可自动绑定 {autoMatch.matched.length} 人
                  {autoMatch.unmatched.length > 0
                    ? ` · 待补充 ${autoMatch.unmatched.length} 人`
                    : ""}
                </h4>
                <div style={{ display: "flex", gap: "8px" }}>
                  {autoMatch.matched.length > 0 && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void applyAutoMatch()}
                    >
                      一键确认关联（{autoMatch.matched.length} 人）
                    </button>
                  )}
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setAutoMatch(null)}
                  >
                    收起
                  </button>
                </div>
              </div>
              {autoMatch.matched.length > 0 && (
                <div className="mentor-table">
                  <table>
                    <thead>
                      <tr>
                        <th>学生</th>
                        <th>自动匹配导师</th>
                        <th>自动匹配课题组</th>
                        <th>生效日期</th>
                      </tr>
                    </thead>
                    <tbody>
                      {autoMatch.matched.map((item) => (
                        <tr key={item.student_id}>
                          <td>
                            {item.student_name}（{item.student_number}）
                          </td>
                          <td>
                            {item.mentor_name}（{item.mentor_number}）
                          </td>
                          <td>
                            {item.group_name}（{item.group_number}）
                          </td>
                          <td>{item.start_date}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {autoMatch.unmatched.length > 0 && (
                <p className="muted" style={{ marginTop: "8px" }}>
                  暂无法自动匹配：
                  {autoMatch.unmatched
                    .map((u) => `${u.student_name}(${u.student_number})：${u.reason}`)
                    .join("；")}
                </p>
              )}
            </div>
          )}
          <p className="muted">包含当前关系和历史记录。可按行查看变更历史。</p>
          {!relationPage.rows.length && (
            <p className="muted">当前授权范围内暂无指导关系。</p>
          )}
          <div className="mentor-table">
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
          <PaginationBar label="指导关系" {...relationPage.bar} />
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
                    <td>{row.version}</td>
                    <td>
                      {canMaintainEntry(row) && (
                        <button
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
      {canMaintain && (
        <div {...tabPanel("import")}>
          <div className="mentor-block">
            <h3>智能一键导入（推荐：不用选类型，自动识别 Excel）</h3>
            <p className="muted">
              直接上传手头的「导师名录」「课题组」或「学生指导关系」任意一种标准
              Excel，系统自动识别文件类型并预览，无需担心选错入口。
            </p>
            <ValidatedForm
              maxFileBytes={5 * 1024 * 1024}
              onSubmit={importExcelAuto}
              onChange={() => {
                setPreview(null);
                setImportResult(undefined);
                setError("");
                setNotice("");
              }}
            >
              <label>
                数据来源单位
                <input
                  name="source_department"
                  defaultValue="研究生院培养办"
                  placeholder="例如：研究生院培养办"
                  required
                  readOnly={busy}
                />
              </label>
              <label>
                任意导师/课题组/学生关系 Excel
                <input
                  type="file"
                  name="file"
                  accept=".xlsx"
                  required
                  disabled={busy}
                />
              </label>
              <button disabled={busy}>自动识别并预览</button>
            </ValidatedForm>
          </div>
          <div className="mentor-block">
            <h3>按类型下载模板或指定类型导入</h3>
            <div
              className="mentor-import-types"
              role="group"
              aria-label="导入类型"
            >
              {(Object.keys(importTypes) as ImportKind[]).map((item, index) => (
                <button
                  type="button"
                  key={item}
                  disabled={busy}
                  aria-pressed={importKind === item}
                  onClick={() => {
                    if (importKind === item) return;
                    setImportKind(item);
                    setPreview(null);
                    setImportResult(undefined);
                    setError("");
                    setNotice("");
                  }}
                >
                  <strong>
                    {["①", "②", "③"][index]} {importTypes[item].label}导入
                  </strong>
                  <span>{importTypes[item].description}</span>
                  <small className="muted">
                    {item === "mentors"
                      ? `当前库内已有 ${mentors.length} 位导师（已有导师可跳过）`
                      : item === "groups"
                        ? `当前库内已有 ${groups.length} 个课题组（已有课题组可跳过）`
                        : `当前已有 ${activeRelations.length} 条关系 · 给新生分配导师常用`}
                  </small>
                </button>
              ))}
            </div>
            {importKind && (
              <div className="mentor-form">
                <div className="mentor-head">
                  <h4>当前选择：{importTypes[importKind].label}导入</h4>
                  <a
                    className="diagnosis-export-btn"
                    href={`/api/mentor-groups/templates/${importKind}`}
                  >
                    下载{importTypes[importKind].label}模板
                  </a>
                </div>
                <p className="muted">
                  请使用上方模板。预览通过后才能确认写入，任一行有误会拦截整批。
                </p>
                <ValidatedForm
                  key={importKind}
                  maxFileBytes={5 * 1024 * 1024}
                  onSubmit={importExcel}
                  onChange={() => {
                    setPreview(null);
                    setImportResult(undefined);
                    setError("");
                    setNotice("");
                  }}
                >
                  <label>
                    来源部门
                    <input
                      name="source_department"
                      defaultValue="研究生院培养办"
                      placeholder="例如：研究生院培养办"
                      required
                      readOnly={busy}
                    />
                  </label>
                  <label>
                    {importTypes[importKind].label} Excel
                    <input
                      type="file"
                      name="file"
                      accept=".xlsx"
                      required
                      disabled={busy}
                    />
                  </label>
                  <button disabled={busy}>
                    预览{importTypes[importKind].label}导入
                  </button>
                </ValidatedForm>
              </div>
            )}
            {importResult && <ImportFeedback result={importResult} />}
            {importKind && preview && (
              <div className="mentor-form" aria-label="导入预览">
                <h4>{importTypes[importKind].label}导入预览</h4>
                {Object.entries(preview.column_mapping ?? {}).map(
                  ([source, target]) => (
                    <p key={source}>
                      列名映射 · {source} → {target}
                    </p>
                  ),
                )}
                <p>
                  可写入 {preview.row_count} 行；来源：
                  {preview.source_department}
                </p>
                {preview.row_count === 0 && <ImportFeedback />}
                <button
                  disabled={busy || preview.row_count === 0 || !!importResult}
                  onClick={() =>
                    void act(async () => {
                      const result = await api<{ items: unknown[] }>(
                        `previews/${preview.id}/confirm`,
                        "POST",
                      );
                      setImportResult({
                        imported: result.items.length,
                        skipped: 0,
                      });
                      if (result.items.length === 0) return;
                      setPreview(null);
                      setFacts(null);
                      await load();
                    })
                  }
                >
                  确认导入
                </button>
                <button onClick={() => setPreview(null)}>取消导入</button>
              </div>
            )}
          </div>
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
