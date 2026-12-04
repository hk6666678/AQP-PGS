import { useEffect, useRef, useState } from "react";
import { InstituteProfile } from "./InstituteProfile";
import { StagePortrait } from "./StagePortrait";
import { tongjiMajors } from "./tongjiMajors";

const tongjiMajorNames = new Set(tongjiMajors);

type Student = { id: number; research_id: string; name?: string | null };
type QuickSample = { id: string; label: string; kind: "top" | "normal" | "warning" | "pending" };
type ProfileStage = {
  stage: string;
  tier_students?: { id: number; name: string; total: number | null; tier: string; warning?: boolean }[];
};

export function EvaluationPanel({ csrf, focusStudentId, onPortraitFocused }: {
  csrf: string;
  /** Student sent over from another page (e.g. the thesis workbench); shown once, then cleared by the caller. */
  focusStudentId?: number | null;
  onPortraitFocused?: () => void;
}) {
  const [students, setStudents] = useState<Student[]>([]);
  const [studentTotal, setStudentTotal] = useState<number>();
  const [studentMajor, setStudentMajor] = useState("");
  const [majorFilters, setMajorFilters] = useState<{ majors: string[]; levels: string[] }>({
    majors: [],
    levels: [],
  });
  const [portraitStudent, setPortraitStudent] = useState("");
  const [quickSamples, setQuickSamples] = useState<QuickSample[]>([]);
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

  async function fetchStudents(major: string) {
    const requestId = ++studentRequest.current;
    setStudents([]);
    setStudentTotal(undefined);
    try {
      const data = await call(
        `/api/students?limit=200&offset=0&major=${encodeURIComponent(major)}`,
      );
      if (requestId === studentRequest.current) {
        setStudents(data.items);
        setStudentTotal(data.total);
      }
    } catch (e) {
      if (requestId === studentRequest.current) {
        setError(e instanceof Error ? e.message : "加载学生列表失败");
      }
    }
  }

  useEffect(() => {
    void fetchStudents("");
    void call("/api/students?include_filters=true&limit=1")
      .then((value: { filters: { majors: string[]; levels: string[] } }) =>
        setMajorFilters(value.filters),
      )
      .catch(() => {});
    void call("/api/evaluation/institute-profile?scope=evaluated")
      .then((profile: { stages?: ProfileStage[] }) => {
        const all = (profile.stages ?? []).flatMap((st) =>
          (st.tier_students ?? []).map((item) => ({ ...item, stage: st.stage })),
        );
        const picks: QuickSample[] = [];
        const addPick = (
          item: (typeof all)[number] | undefined,
          label: string,
          kind: QuickSample["kind"],
        ) => {
          if (item && !picks.some((p) => p.id === String(item.id))) {
            picks.push({ id: String(item.id), label, kind });
          }
        };
        const top = all.find((x) => x.tier === "拔尖学生");
        const normalWarn = all.find((x) => x.tier === "普通学生" && x.warning);
        const thesisNormal = all.find((x) => x.stage === "论文评阅期" && x.tier === "普通学生");
        const warn = all.find((x) => x.tier === "预警学生");
        const pending = all.find((x) => x.total === null);
        addPick(top, `${top?.name} · 拔尖（${top?.total}）`, "top");
        addPick(normalWarn, `${normalWarn?.name} · 普通+预警（${normalWarn?.total}）`, "normal");
        addPick(thesisNormal, `${thesisNormal?.name} · 论文评阅（${thesisNormal?.total}）`, "normal");
        addPick(warn, `${warn?.name} · 预警（${warn?.total}）`, "warning");
        addPick(pending, `${pending?.name} · 待补材料`, "pending");
        setQuickSamples(picks);
      })
      .catch(() => {});
  }, []);

  const otherMajors = majorFilters.majors.filter(
    (name) => !tongjiMajorNames.has(name),
  );

  function selectStudent(id: number) {
    setPortraitStudent(String(id));
    window.requestAnimationFrame(() =>
      document.getElementById("student-portrait-card")?.scrollIntoView({ behavior: "smooth", block: "start" }),
    );
  }

  useEffect(() => {
    if (!focusStudentId) return;
    selectStudent(focusStudentId);
    onPortraitFocused?.();
    // The profile block above the portrait is still loading right after a page switch and
    // shifts the card down once it renders, so bring the portrait back into view afterwards.
    // No cleanup on purpose: consuming the target changes the dependencies right away.
    window.setTimeout(() => {
      document.getElementById("student-portrait-card")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 450);
  }, [focusStudentId, onPortraitFocused]);

  const matchedSamples = quickSamples;

  return (
    <section className="evaluation-panel">
      <p className="evaluation-demo-banner">
        模拟演示 · 统一百分制多维权重（培养中期：导师组 15% + 课程与进展 35% + 科研成果 50%；论文评阅期：导师组 15% + 课程与进展 20% + 科研成果 35% + 学位论文 30%）。
      </p>
      {error && <p role="alert">{error}</p>}

      <InstituteProfile onSelectStudent={selectStudent} />

      <article className="card" id="student-portrait-card">
        <h3>学生个人画像</h3>
        <p className="evaluation-subtitle">综合分 ≥90 拔尖学生 · 60–89 普通学生 · &lt;60 预警学生 · 缺必需材料暂缓出分（点击学生自动生成 AI 专家解读）</p>
        {matchedSamples.length > 0 && (
          <div className="quick-sample-bar" aria-label="重点模拟样例一键查看">
            <span className="quick-sample-label">典型样例：</span>
            {matchedSamples.map((sample) => (
              <button
                key={sample.id}
                type="button"
                className={`quick-sample-pill quick-sample-pill--${sample.kind}${portraitStudent === sample.id ? " is-active" : ""}`}
                onClick={() => setPortraitStudent(sample.id)}
              >
                {sample.label}
              </button>
            ))}
          </div>
        )}
        <div className="evaluation-toolbar-row">
          <label>
            学生研究编号
            <select aria-label="学生研究编号" name="student_id" value={portraitStudent}
              onChange={e => setPortraitStudent(e.target.value)}>
              <option value="">请选择已读取的授权学生</option>
              {students.map((student) => (
                <option key={student.id} value={student.id}>
                  {student.name ? `${student.name} · ${student.research_id}` : student.research_id}
                </option>
              ))}
            </select>
          </label>
          <details className="task-details"><summary>按专业缩小学生列表</summary>
            <label>
              学生列表专业筛选
              <select
                aria-label="学生列表专业筛选"
                value={studentMajor}
                onChange={(e) => {
                  setStudentMajor(e.target.value);
                  setPortraitStudent("");
                  void fetchStudents(e.target.value);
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
          ? <StagePortrait key={portraitStudent} studentId={Number(portraitStudent)} csrf={csrf} />
          : <p className="muted">从上方四类分布中点击姓名，或选择典型样例，查看个人画像与 AI 专家解读。</p>}
      </article>
    </section>
  );
}
