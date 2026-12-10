import { responseError } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { useEffect, useState, type FormEvent } from "react";
import { ImportFeedback, type ImportRowError } from "./ImportFeedback";

type CheckBucket = {
  count: number;
  samples: { id?: number; student_number?: string; name?: string; count?: number }[];
};

type CompletenessData = {
  counts: {
    students: number;
    mentors: number;
    groups: number;
    relations: number;
    courses: number;
    milestones: number;
    outputs: number;
  };
  completeness_score: number;
  checks: {
    duplicate_student_numbers: CheckBucket;
    students_without_mentor: CheckBucket;
    students_without_courses: CheckBucket;
    students_without_milestones: CheckBucket;
  };
};

type UploadResult = {
  total: number;
  inserted: number;
  skipped_duplicate: number;
  invalid: number;
  errors: ImportRowError[];
  duplicates: string[];
  account_sync: { conflicts: string[] };
};

const STEPS = [
  { id: 1, title: "Step 1 · 研究生基础数据", sub: "学号主键防重导入" },
  { id: 2, title: "Step 2 · 导师基础数据", sub: "工号主键防重导入" },
  { id: 3, title: "Step 3 · 课程与培养节点", sub: "课程成绩 / 选题 / 中期" },
  { id: 4, title: "Step 4 · 科研成果", sub: "论文 / 专利 / 获奖 / 会议" },
  { id: 5, title: "Step 5 · 完整性总检", sub: "跨表核查与缺口定位" },
] as const;

export function ImportWizardPanel({
  csrf,
  onNavigate,
}: {
  csrf: string;
  onNavigate?: (page: string, label: string) => void;
}) {
  const [step, setStep] = useState<number>(1);
  const [report, setReport] = useState<CompletenessData | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [studentResult, setStudentResult] = useState<UploadResult | null>(null);
  const [mentorResult, setMentorResult] = useState<UploadResult | null>(null);

  async function loadCompleteness() {
    try {
      const res = await fetch("/api/import-wizard/completeness");
      if (res.ok) setReport(await res.json());
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    void loadCompleteness();
  }, []);

  async function handleUpload(
    e: FormEvent<HTMLFormElement>,
    endpoint: string,
    onDone: (res: UploadResult | null) => void,
  ) {
    e.preventDefault();
    const form = e.currentTarget;
    const fileInput = form.elements.namedItem("file") as HTMLInputElement | null;
    const file = fileInput?.files?.[0];
    if (!file) return;
    onDone(null);
    setBusy(true);
    setError("");
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "X-CSRF-Token": csrf },
        body: fd,
      });
      if (!res.ok) throw await responseError(res, "导入失败");
      const data = await res.json();
      onDone(data as UploadResult);
      await loadCompleteness();
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card cockpit-stage-enter" aria-label="多表向导式数据导入">
      <div className="sr-card-head">
        <div>
          <h3>多表向导式数据导入（防重 + 完整性总检）</h3>
          <p className="sr-muted-note">
            按 Step 1 → Step 5 顺序完成多源 Excel/CSV 导入；同一份表格重复上传自动按主键去重跳过，最后一步输出全库完整性总检报告。
          </p>
        </div>
        {report && (
          <span className="sr-pill">当前库完整度 {report.completeness_score}%</span>
        )}
      </div>

      <div className="iw-stepper" role="tablist" aria-label="导入步骤">
        {STEPS.map((s) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={step === s.id}
            className={`iw-step${step === s.id ? " is-active" : ""}`}
            onClick={() => { setStep(s.id); setError(""); }}
          >
            <strong>{s.title}</strong>
            <span>{s.sub}</span>
          </button>
        ))}
      </div>

      {error && <p role="alert" className="error">{error}</p>}

      {((step === 1 ? studentResult : step === 2 ? mentorResult : null)?.account_sync.conflicts.length ?? 0) > 0 && (
        <p role="status">账号同步存在冲突，请在审计查询中核对账号同步记录。</p>
      )}

      {step === 1 && (
        <div className="iw-pane">
          <h4>Step 1 · 研究生基础数据导入（按学号自动去重）</h4>
          <p className="sr-muted-note">
            支持 `.xlsx` / `.csv`，表头需包含：<code>学号</code>、<code>姓名</code>（可选：学院、专业、层次、入学年份）。重复学号将自动跳过。
          </p>
          <ValidatedForm maxFileBytes={10 * 1024 * 1024}
            className="iw-upload-form"
            onSubmit={(e) => handleUpload(e, "/api/import-wizard/students", setStudentResult)}
          >
            <input type="file" aria-label="选择导入表格" name="file" accept=".xlsx,.csv" required />
            <button type="submit" disabled={busy}>
              {busy ? "正在校验并导入…" : "上传并防重导入"}
            </button>
          </ValidatedForm>
          {studentResult && (
            <div className="iw-result-box">
              <ImportFeedback result={{ imported: studentResult.inserted, skipped: studentResult.skipped_duplicate + studentResult.invalid, duplicates: studentResult.skipped_duplicate, invalid: studentResult.invalid, errors: studentResult.errors }} />
              <strong>本次导入结果：</strong>
              共 {studentResult.total} 行 · 新增 <strong>{studentResult.inserted}</strong> 条 · 重复已跳过{" "}
              <strong>{studentResult.skipped_duplicate}</strong> 条 · 异常 {studentResult.invalid} 条
              {studentResult.duplicates.length > 0 && (
                <p className="sr-muted-note">已跳过重复学号样例：{studentResult.duplicates.join("、")}</p>
              )}
            </div>
          )}
          <div className="iw-footer-nav">
            <span className="sr-muted-note">当前库内研究生总数：{report?.counts.students ?? "—"} 人</span>
            <button type="button" onClick={() => setStep(2)}>下一步：导师基础数据 →</button>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="iw-pane">
          <h4>Step 2 · 导师基础数据导入（按导师工号自动去重）</h4>
          <p className="sr-muted-note">
            支持 `.xlsx` / `.csv`，表头需包含：<code>导师工号</code>、<code>姓名</code>（可选：学院、专业）。重复工号将自动跳过。
          </p>
          <ValidatedForm maxFileBytes={10 * 1024 * 1024}
            className="iw-upload-form"
            onSubmit={(e) => handleUpload(e, "/api/import-wizard/mentors", setMentorResult)}
          >
            <input type="file" aria-label="选择导入表格" name="file" accept=".xlsx,.csv" required />
            <button type="submit" disabled={busy}>
              {busy ? "正在校验并导入…" : "上传并防重导入"}
            </button>
          </ValidatedForm>
          {mentorResult && (
            <div className="iw-result-box">
              <ImportFeedback result={{ imported: mentorResult.inserted, skipped: mentorResult.skipped_duplicate + mentorResult.invalid, duplicates: mentorResult.skipped_duplicate, invalid: mentorResult.invalid, errors: mentorResult.errors }} />
              <strong>本次导入结果：</strong>
              共 {mentorResult.total} 行 · 新增 <strong>{mentorResult.inserted}</strong> 条 · 重复已跳过{" "}
              <strong>{mentorResult.skipped_duplicate}</strong> 条 · 异常 {mentorResult.invalid} 条
            </div>
          )}
          <div className="iw-footer-nav">
            <button type="button" onClick={() => setStep(1)}>← 上一步</button>
            <button type="button" onClick={() => setStep(3)}>下一步：课程与培养节点 →</button>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="iw-pane">
          <h4>Step 3 · 培养过程数据（课程成绩与选题/中期节点）</h4>
          <div className="sr-two-col">
            <div className="sr-card">
              <div className="sr-card-head">
                <h4>课程成绩记录</h4>
                <span className="sr-pill">已入库 {report?.counts.courses ?? 0} 条</span>
              </div>
              <p className="sr-muted-note">支持按学号+课程号+学期自动匹配学生并去重入库。</p>
              {onNavigate && (
                <button type="button" onClick={() => onNavigate("courses", "课程导入与待关联")}>
                  前往课程导入与待关联
                </button>
              )}
            </div>
            <div className="sr-card">
              <div className="sr-card-head">
                <h4>选题与中期考核节点</h4>
                <span className="sr-pill">已入库 {report?.counts.milestones ?? 0} 条</span>
              </div>
              <p className="sr-muted-note">导入开题与中期考核批次、评分及专家评语。</p>
              {onNavigate && (
                <button type="button" onClick={() => onNavigate("milestones", "选题与中期导入")}>
                  前往选题与中期导入
                </button>
              )}
            </div>
          </div>
          <div className="iw-footer-nav">
            <button type="button" onClick={() => setStep(2)}>← 上一步</button>
            <button type="button" onClick={() => setStep(4)}>下一步：科研成果 →</button>
          </div>
        </div>
      )}

      {step === 4 && (
        <div className="iw-pane">
          <h4>Step 4 · 科研成果与学位论文</h4>
          <div className="sr-two-col">
            <div className="sr-card">
              <div className="sr-card-head">
                <h4>科研成果（论文/专利/获奖/会议）</h4>
                <span className="sr-pill">已入库 {report?.counts.outputs ?? 0} 条</span>
              </div>
              <p className="sr-muted-note">按业务键与版本去重入库，自动关联作者与期刊目录。</p>
              {onNavigate && (
                <button type="button" onClick={() => onNavigate("outputs", "科研成果导入")}>
                  前往科研成果导入
                </button>
              )}
            </div>
            <div className="sr-card">
              <div className="sr-card-head">
                <h4>导师与课题组关系</h4>
                <span className="sr-pill">已入库 {report?.counts.relations ?? 0} 条</span>
              </div>
              <p className="sr-muted-note">建立研究生与导师/课题组的指导周期关联。</p>
              {onNavigate && (
                <button type="button" onClick={() => onNavigate("mentor_groups", "导师与课题组数据")}>
                  前往导师与课题组数据
                </button>
              )}
            </div>
          </div>
          <div className="iw-footer-nav">
            <button type="button" onClick={() => setStep(3)}>← 上一步</button>
            <button type="button" onClick={() => { setStep(5); void loadCompleteness(); }}>
              下一步：查看完整性总检报告 →
            </button>
          </div>
        </div>
      )}

      {step === 5 && report && (
        <div className="iw-pane">
          <div className="sr-card-head">
            <h4>Step 5 · 导入完整性总检报告</h4>
            <button type="button" className="sr-clear-filter" onClick={() => void loadCompleteness()}>
              刷新总检
            </button>
          </div>

          <div className="cockpit-kpi-strip">
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">研究生档案</span>
              <strong className="cockpit-kpi-val">{report.counts.students}</strong>
            </div>
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">导师 / 课题组</span>
              <strong className="cockpit-kpi-val">{report.counts.mentors} / {report.counts.groups}</strong>
            </div>
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">课程 / 节点记录</span>
              <strong className="cockpit-kpi-val">{report.counts.courses} / {report.counts.milestones}</strong>
            </div>
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">科研成果</span>
              <strong className="cockpit-kpi-val">{report.counts.outputs}</strong>
            </div>
          </div>

          <div className="iw-checks">
            {[
              { label: "重复学号检查", bucket: report.checks.duplicate_student_numbers, target: "students", targetLabel: "基础导入与学生档案" },
              { label: "无导师关联的学生", bucket: report.checks.students_without_mentor, target: "mentor_groups", targetLabel: "导师与课题组数据" },
              { label: "缺少课程记录的学生", bucket: report.checks.students_without_courses, target: "courses", targetLabel: "课程导入与待关联" },
              { label: "缺少培养节点的学生", bucket: report.checks.students_without_milestones, target: "milestones", targetLabel: "选题与中期导入" },
            ].map((item) => (
              <div key={item.label} className="iw-check-row">
                <div>
                  <strong>{item.label}</strong>
                  {item.bucket.count > 0 && (
                    <p className="sr-muted-note">
                      样例：{item.bucket.samples.slice(0, 5).map((s) => s.name ? `${s.name}(${s.student_number})` : s.student_number).join("、")}
                    </p>
                  )}
                </div>
                <div className="diagnosis-actions">
                  <span className={item.bucket.count === 0 ? "sr-badge sr-badge--ok" : "sr-badge sr-badge--warn"}>
                    {item.bucket.count === 0 ? "通过 · 0 缺口" : `${item.bucket.count} 条待补`}
                  </span>
                  {item.bucket.count > 0 && onNavigate && (
                    <button type="button" className="sr-clear-filter" onClick={() => onNavigate(item.target, item.targetLabel)}>
                      去补录
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          <div className="iw-footer-nav">
            <button type="button" onClick={() => setStep(4)}>← 上一步</button>
          </div>
        </div>
      )}
    </section>
  );
}
