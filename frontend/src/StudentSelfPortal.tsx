import { useEffect, useState } from "react";

type PortalCourse = {
  course_code: string;
  course_name: string;
  term: string;
  attempt: number;
  status: string;
};
type PortalMilestone = {
  batch: string;
  planned?: string | null;
  actual?: string | null;
  result: string;
  overdue: boolean | null;
  timing_note: string | null;
};
type PortalOutput = { title?: string; year?: string | null; role?: string; status?: string };
type PortalBlindReview = {
  category: string;
  batch: string;
  scores: unknown;
  comment: string;
};
type PortalThesisReview = {
  status: string;
  overall_score: number | null;
  summary: string;
  result: { items?: { name?: string; comment?: string; score?: number; suggestion?: string }[] } | null;
};
type PortalPaper = {
  version: number;
  title: string;
  status: string;
  blind_reviews: PortalBlindReview[];
  defenses: PortalBlindReview[];
  thesis_review: PortalThesisReview | null;
};
type Portal = {
  student: Record<string, string | number>;
  mentor_group: { mentor_name: string; mentor_number: string; group_name: string; start_date: string }[];
  courses: { count: number; passed: number; failed: number; unknown: number; items: PortalCourse[] };
  milestones: Record<string, PortalMilestone[]>;
  milestone_alerts: string[];
  research_outputs: Record<string, PortalOutput[]>;
  thesis: { papers: PortalPaper[] };
  suggestions: string[];
  notice: string;
};

const OUTPUT_LABELS: Record<string, string> = {
  research_papers: "学术论文",
  patents: "专利",
  awards: "获奖",
  conferences: "学术会议",
};
const MILESTONE_LABELS: Record<string, string> = { topic: "选题", midterm: "中期" };
const PROFILE_LABELS: Record<string, string> = {
  name: "姓名",
  student_number: "学号",
  college: "学院",
  major: "专业",
  level: "培养层次",
  entry_year: "入学年份",
  学籍状态: "学籍状态",
  学制: "学制",
  学位类型: "学位类型",
  入学日期: "入学日期",
  研究方向: "研究方向",
};

export function StudentSelfPortal() {
  const [portal, setPortal] = useState<Portal | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/student/me/portal", { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("本人成长视图加载失败，请稍后重试。");
        return response.json();
      })
      .then((data: Portal) => setPortal(data))
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === "AbortError") return;
        setError(e instanceof Error ? e.message : "本人成长视图加载失败，请稍后重试。");
      });
    return () => controller.abort();
  }, []);

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!portal) return <p className="muted">正在加载本人培养档案…</p>;

  return (
    <section className="evaluation-panel" aria-label="我的培养档案">
      <p className="evaluation-subtitle">{portal.notice}</p>

      <article className="card">
        <h3>学籍与培养信息</h3>
        <div className="table-wrap">
          <table>
            <tbody>
              {Object.entries(PROFILE_LABELS)
                .filter(([key]) => portal.student[key] !== undefined)
                .map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row">{label}</th>
                    <td>{String(portal.student[key])}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        {portal.mentor_group.length > 0 && (
          <>
            <p className="evaluation-subtitle">导师与课题组</p>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>导师</th>
                    <th>工号</th>
                    <th>课题组</th>
                    <th>进入课题组</th>
                  </tr>
                </thead>
                <tbody>
                  {portal.mentor_group.map((row) => (
                    <tr key={`${row.mentor_number}-${row.group_name}`}>
                      <td>{row.mentor_name}</td>
                      <td>{row.mentor_number}</td>
                      <td>{row.group_name}</td>
                      <td>{row.start_date}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </article>

      <article className="card">
        <h3>课程修读进度</h3>
        <p className="evaluation-subtitle">
          共 {portal.courses.count} 门 · 通过 {portal.courses.passed} 门 · 未通过 {portal.courses.failed} 门 · 成绩待补 {portal.courses.unknown} 门
        </p>
        {portal.courses.items.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>课程</th>
                  <th>学期</th>
                  <th>修读次序</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {portal.courses.items.map((item) => (
                  <tr key={`${item.course_code}-${item.term}-${item.attempt}`}>
                    <td>{item.course_name}</td>
                    <td>{item.term}</td>
                    <td>第 {item.attempt} 次</td>
                    <td>{item.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </article>

      <article className="card">
        <h3>培养节点与进度提醒</h3>
        {portal.milestone_alerts.length > 0 && (
          <ul>
            {portal.milestone_alerts.map((alert) => (
              <li key={alert}>{alert}</li>
            ))}
          </ul>
        )}
        {Object.entries(portal.milestones).map(([category, items]) =>
          items.length > 0 ? (
            <div key={category}>
              <p className="evaluation-subtitle">{MILESTONE_LABELS[category] ?? category}节点</p>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>考核批次</th>
                      <th>计划日期</th>
                      <th>实际日期</th>
                      <th>结果</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => (
                      <tr key={item.batch}>
                        <td>{item.batch}</td>
                        <td>{item.planned ?? "待补"}</td>
                        <td>{item.actual ?? "未完成"}</td>
                        <td>{item.result}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null,
        )}
      </article>

      <article className="card">
        <h3>科研成果</h3>
        {Object.entries(portal.research_outputs).map(([category, items]) => (
          <div key={category}>
            <p className="evaluation-subtitle">{OUTPUT_LABELS[category] ?? category}（{items.length}）</p>
            {items.length > 0 && (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>年份</th>
                      <th>身份</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item, index) => (
                      <tr key={`${item.title}-${index}`}>
                        <td>{item.title ?? "待补"}</td>
                        <td>{item.year ?? "待补"}</td>
                        <td>{item.role ?? "参与"}</td>
                        <td>{item.status ?? "已核定"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ))}
      </article>

      <article className="card">
        <h3>学位论文与修改建议</h3>
        {portal.thesis.papers.length === 0 && <p className="muted">尚未上传学位论文。</p>}
        {portal.thesis.papers.map((paper) => (
          <div key={paper.version}>
            <p className="evaluation-subtitle">第 {paper.version} 版 · {paper.title}（{paper.status}）</p>
            {[...paper.blind_reviews, ...paper.defenses].map((review, index) => (
              <div key={`${review.batch}-${index}`}>
                <p>
                  <strong>{review.category === "defenses" ? "答辩意见" : "盲审意见"}（{review.batch}）：</strong>
                  {review.comment}
                </p>
              </div>
            ))}
            {paper.thesis_review && (
              <>
                <p>
                  <strong>评阅小结：</strong>
                  {paper.thesis_review.summary}
                </p>
                {(paper.thesis_review.result?.items ?? []).map((criterion, index) => (
                  <p key={`${criterion.name}-${index}`} className="muted">
                    {criterion.name ? `${criterion.name}：` : ""}
                    {criterion.score != null && `${criterion.score} 分 · `}{criterion.comment ?? criterion.suggestion}
                  </p>
                ))}
              </>
            )}
          </div>
        ))}
      </article>

      <article className="card">
        <h3>个人成长改进建议</h3>
        <ul>
          {portal.suggestions.map((suggestion) => (
            <li key={suggestion}>{suggestion}</li>
          ))}
        </ul>
      </article>
    </section>
  );
}
