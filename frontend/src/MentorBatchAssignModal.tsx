import { useEffect, useRef, useState, type FormEvent } from "react";
import type {
  AssignmentTarget,
  Directory,
  MentorApi,
  Relation,
  StudentOption,
} from "./mentorGroupTypes";

type Result = {
  created: number;
  transferred: number;
  skipped: {
    student_id: number;
    student_name: string | null;
    reason: string;
  }[];
};

export function MentorBatchAssignModal({
  target,
  mentors,
  groups,
  students,
  relations,
  today,
  api,
  onClose,
  onSaved,
}: {
  target: AssignmentTarget;
  mentors: Directory[];
  groups: Directory[];
  students: StudentOption[];
  relations: Relation[];
  today: string;
  api: MentorApi;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  function preferredGroup(mentorId?: number) {
    const counts = new Map<number, number>();
    for (const relation of relations) {
      if (relation.mentor_id === mentorId)
        counts.set(relation.group_id, (counts.get(relation.group_id) ?? 0) + 1);
    }
    return groups.reduce(
      (best, group) =>
        (counts.get(group.id) ?? 0) > (counts.get(best) ?? 0) ? group.id : best,
      0,
    );
  }

  const dialog = useRef<HTMLDialogElement>(null);
  const [mentorId, setMentorId] = useState(target.mentorId ?? 0);
  const [groupId, setGroupId] = useState(
    () => target.groupId ?? preferredGroup(target.mentorId),
  );
  const [autoClose, setAutoClose] = useState(true);
  const [filter, setFilter] = useState<"pending" | "scope" | "all">("pending");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result>();
  const scope =
    mentors.find(({ id }) => id === mentorId) ??
    groups.find(({ id }) => id === groupId);
  const pending = students.filter((student) => !student.has_active_relation);
  const rows = (filter === "pending" ? pending : students).filter(
    (student) =>
      (filter !== "scope" ||
        (student.college === scope?.college &&
          student.major === scope?.major)) &&
      student.label.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const visibleIds = new Set(rows.map(({ id }) => id));
  const selectedStudents = students.filter((student) => selected.has(student.id));
  const hiddenSelected = selectedStudents.filter((student) => !visibleIds.has(student.id));
  const transferSelected = selectedStudents.filter((student) => student.has_active_relation);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected.size || selected.size > 200 || busy) return;
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setResult(undefined);
    try {
      const response = await api<Result>("relations/batch-assign", "POST", {
        student_ids: [...selected],
        mentor_id: mentorId,
        group_id: groupId,
        start_date: data.get("start_date"),
        source_department: data.get("source_department"),
        auto_close_existing: autoClose,
      });
      setResult(response);
      setSelected(
        new Set(response.skipped.map(({ student_id }) => student_id)),
      );
      await onSaved();
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : String(issue));
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={dialog}
      className="mentor-assign-drawer"
      aria-labelledby="mentor-assign-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onClose();
      }}
    >
      <form onSubmit={submit}>
        <header className="mentor-head">
          <div>
            <h2 id="mentor-assign-title">批量分配学生</h2>
            <p className="muted">设置导师、课题组与生效日期</p>
          </div>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={onClose}
          >
            关闭
          </button>
        </header>
        <fieldset className="mentor-assign-body" disabled={busy}>
          <div className="mentor-assign-target">
            <label>
              目标导师
              <select
                required
                value={mentorId || ""}
                onChange={(event) => {
                  const id = Number(event.target.value);
                  setMentorId(id);
                  if (!groupId) setGroupId(preferredGroup(id));
                }}
              >
                <option value="">请选择导师</option>
                {mentors.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.name ?? `导师 ${entry.id}`}
                  </option>
                ))}
              </select>
            </label>
            <label>
              目标课题组
              <select
                required
                value={groupId || ""}
                onChange={(event) => setGroupId(Number(event.target.value))}
              >
                <option value="">请选择课题组</option>
                {groups.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.name ?? `课题组 ${entry.id}`}
                  </option>
                ))}
              </select>
            </label>
            <label>
              生效日期
              <input
                name="start_date"
                type="date"
                required
                defaultValue={today}
              />
            </label>
            <label>
              来源单位
              <input
                name="source_department"
                required
                maxLength={100}
                defaultValue="研究生院培养办"
              />
            </label>
          </div>
          <label className="mentor-check mentor-transfer-toggle">
            <input
              type="checkbox"
              checked={autoClose}
              onChange={(event) => setAutoClose(event.target.checked)}
            />
            若所选学生已有原导师，自动结束原指导关系（结束日设为生效日前一天）并无缝转入
          </label>
          <div
            className="mentor-student-filters"
            role="group"
            aria-label="学生范围"
          >
            {(
              [
                ["pending", `待分配学生 (${pending.length})`],
                ["scope", "同学院同专业"],
                ["all", "全部在读学生"],
              ] as const
            ).map(([value, label]) => (
              <button
                type="button"
                className="secondary"
                key={value}
                aria-pressed={filter === value}
                disabled={value === "scope" && !scope}
                onClick={() => setFilter(value)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="mentor-student-search">
            <input
              type="search"
              aria-label="搜索待选学生"
              placeholder="搜索姓名或学号"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button
              type="button"
              className="secondary"
              disabled={!rows.length}
              onClick={() =>
                setSelected(
                  (previous) =>
                    new Set([...previous, ...rows.map(({ id }) => id)]),
                )
              }
            >
              全选当前列表
            </button>
            <button
              type="button"
              className="secondary"
              disabled={!selected.size}
              onClick={() => setSelected(new Set())}
            >
              清空选择
            </button>
          </div>
          {selectedStudents.length > 0 &&
            (hiddenSelected.length > 0 || (autoClose && transferSelected.length > 0)) && (
              <div className="mentor-selection-summary" role="status">
                <p>
                  已选 {selectedStudents.length} 人（当前列表可见{" "}
                  {selectedStudents.length - hiddenSelected.length} 人
                  {hiddenSelected.length > 0
                    ? `，筛选外隐藏 ${hiddenSelected.length} 人`
                    : ""}
                  ）
                  {autoClose && transferSelected.length > 0
                    ? `；其中 ${transferSelected.length} 人已有导师，提交后将自动转出：${transferSelected
                        .slice(0, 5)
                        .map((s) => s.label)
                        .join("、")}${transferSelected.length > 5 ? " 等" : ""}`
                    : ""}
                </p>
                {hiddenSelected.length > 0 && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      setSelected(
                        (previous) =>
                          new Set([...previous].filter((id) => visibleIds.has(id))),
                      )
                    }
                  >
                    仅保留当前列表已选（移除 {hiddenSelected.length} 名隐藏项）
                  </button>
                )}
              </div>
            )}
          {rows.length ? (
            <div className="mentor-table mentor-scroll-table mentor-student-list">
              <table>
                <thead>
                  <tr>
                    <th>学生 · 学号</th>
                    <th>学院 / 专业</th>
                    <th>当前导师</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((student) => (
                    <tr key={student.id}>
                      <td>
                        <label className="mentor-check">
                          <input
                            type="checkbox"
                            checked={selected.has(student.id)}
                            onChange={(event) => {
                              const checked = event.target.checked;
                              setSelected((previous) => {
                                const next = new Set(previous);
                                if (checked) next.add(student.id);
                                else next.delete(student.id);
                                return next;
                              });
                            }}
                          />
                          {student.label.split(" · ").reverse().join(" · ")}
                        </label>
                      </td>
                      <td>
                        {student.college} / {student.major}
                      </td>
                      <td>
                        <span
                          className={`mentor-badge ${student.has_active_relation ? "is-bound" : "is-pending"}`}
                        >
                          {student.has_active_relation
                            ? (student.active_mentor_name ?? "已绑定")
                            : "未绑定"}
                        </span>
                        {student.has_active_relation &&
                          autoClose &&
                          selected.has(student.id) && (
                            <small className="muted">提交后自动转出</small>
                          )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="mentor-empty">当前筛选下没有学生。</p>
          )}
        </fieldset>
        <footer className="mentor-assign-footer">
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {result && (
            <div className="mentor-assignment-result">
              <p role="status">
                新绑定 {result.created} 人 · 无缝转导师 {result.transferred} 人
                · 跳过 {result.skipped.length} 人
              </p>
              {result.skipped.length > 0 && (
                <ul>
                  {result.skipped.map((item) => (
                    <li key={item.student_id}>
                      {item.student_name ?? item.student_id} · {item.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {selected.size > 200 && (
            <p role="alert">一次最多可分配 200 人，请减少选择。</p>
          )}
          <button
            disabled={
              busy ||
              !selected.size ||
              selected.size > 200 ||
              !mentorId ||
              !groupId
            }
          >
            确认批量分配（已选 {selected.size} 人）
          </button>
        </footer>
      </form>
    </dialog>
  );
}
