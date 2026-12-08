import { FeedbackPanel } from "./FeedbackPanel";
import React, { lazy, Suspense, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import { AgentPanel } from "./AgentPanel";
import { CollegeSelect } from "./CollegeSelect";

const EvaluationPanel = lazy(() => import("./EvaluationPanel").then((module) => ({ default: module.EvaluationPanel })));
const EvalParamsPanel = lazy(() => import("./EvalParamsPanel").then((module) => ({ default: module.EvalParamsPanel })));
const ReportsPanel = lazy(() => import("./ReportsPanel").then((module) => ({ default: module.ReportsPanel })));
const AssessmentPanel = lazy(() => import("./AssessmentPanel").then((module) => ({ default: module.AssessmentPanel })));
const MentorGroupPanel = lazy(() => import("./MentorGroupPanel").then((module) => ({ default: module.MentorGroupPanel })));
const OutputsTabs = lazy(() => import("./OutputsTabs").then((module) => ({ default: module.OutputsTabs })));
const ThesisQuality = lazy(() => import("./ThesisQuality").then((module) => ({ default: module.ThesisQuality })));
const BusinessRulesPanel = lazy(() => import("./BusinessRulesPanel").then((module) => ({ default: module.BusinessRulesPanel })));
const AnalysisPanel = lazy(() => import("./AnalysisPanel").then((module) => ({ default: module.AnalysisPanel })));
const CultivationFactors = lazy(() => import("./CultivationFactors").then((module) => ({ default: module.CultivationFactors })));
const RecordPanel = lazy(() => import("./RecordPanel").then((module) => ({ default: module.RecordPanel })));
const AccessPanel = lazy(() => import("./AccessPanel").then((module) => ({ default: module.AccessPanel })));
const AuditPanel = lazy(() => import("./AuditPanel").then((module) => ({ default: module.AuditPanel })));
const MilestonePanel = lazy(() => import("./MilestonePanel").then((module) => ({ default: module.MilestonePanel })));
const PaperPanel = lazy(() => import("./PaperPanel").then((module) => ({ default: module.PaperPanel })));
const CoursePanel = lazy(() => import("./CoursePanel").then((module) => ({ default: module.CoursePanel })));
const ResolutionPanel = lazy(() => import("./ResolutionPanel").then((module) => ({ default: module.ResolutionPanel })));
const DataQualityPanel = lazy(() => import("./DataQualityPanel").then((module) => ({ default: module.DataQualityPanel })));
const ImportWizardPanel = lazy(() => import("./ImportWizardPanel").then((module) => ({ default: module.ImportWizardPanel })));
const KnowledgeBasePanel = lazy(() => import("./KnowledgeBasePanel").then((module) => ({ default: module.KnowledgeBasePanel })));
const JournalKnowledgePanel = lazy(() => import("./JournalKnowledgePanel").then((module) => ({ default: module.JournalKnowledgePanel })));
const TriclassModelPanel = lazy(() => import("./TriclassModelPanel").then((module) => ({ default: module.TriclassModelPanel })));
const StudentProcessInsightsCard = lazy(() => import("./StudentProcessInsightsCard").then((module) => ({ default: module.StudentProcessInsightsCard })));
const StudentPanel = lazy(() => import("./StudentPanel").then((module) => ({ default: module.StudentPanel })));
const StudentSelfPortal = lazy(() => import("./StudentSelfPortal").then((module) => ({ default: module.StudentSelfPortal })));

type Role =
  | "student"
  | "mentor"
  | "platform_admin"
  | "college_data_admin"
  | "college_analyst"
  | "school_data_admin"
  | "school_analyst";
type User = {
  id: number;
  username: string;
  roles: Role[];
  active: boolean;
  school_view?: boolean;
  must_change_password?: boolean;
  version: number;
  business_permissions: string[];
  account_preset?: AccountPreset;
  account_scope?: "college" | "school";
  account_colleges?: string[];
  preset_college?: string;
};
type Session = { user: User; csrf_token: string };
const HOME_PAGE = "evaluation";
const HOME_LABEL = "拔尖人才评价";
const STUDENT_HOME = { page: "student_portal", label: "我的培养档案" };
const MENTOR_HOME = { page: "evaluation", label: "拔尖人才评价" };
const MENTOR_TITLES: Record<string, string> = {
  evaluation: "拔尖人才评价",
  reports: "课题组与学生报告",
  analysis: "单生过程监测与归因",
};
const roleNames: Record<Role, string> = {
  student: "学生",
  platform_admin: "平台管理员",
  school_data_admin: "校级数据管理员",
  school_analyst: "校级分析人员",
  mentor: "导师",
  college_data_admin: "学院数据管理员",
  college_analyst: "学院分析人员",
};
type AccountPreset = "ordinary" | "full";
function isMentorNav(roles: Role[]): boolean {
  return (
    roles.includes("mentor") &&
    !roles.some((role) => role !== "mentor" && role !== "student")
  );
}
function homeFor(roles: Role[]): { page: string; label: string } {
  if (roles.includes("student")) return STUDENT_HOME;
  if (isMentorNav(roles)) return MENTOR_HOME;
  return { page: HOME_PAGE, label: HOME_LABEL };
}
async function request<T>(
  url: string,
  method = "GET",
  body?: unknown,
  csrf?: string,
): Promise<T> {
  const response = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let message = "请求失败，请稍后重试";
    try {
      const error = await response.json();
      message =
        typeof error.detail === "string"
          ? error.detail
          : "请检查输入格式及密码长度";
    } catch {
      /* Non-JSON failures use the default message. */
    }
    if (response.status === 401)
      window.dispatchEvent(new Event("session-expired"));
    throw new Error(message);
  }
  return response.status === 204
    ? (undefined as T)
    : (response.json() as Promise<T>);
}
function ForcedPasswordChange({
  csrf,
  onDone,
}: {
  csrf: string;
  onDone: () => void;
}) {
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (newPassword !== confirm) {
      setError("两次输入的新密码不一致");
      return;
    }
    if (newPassword.length < 12 || newPassword.length > 128) {
      setError("新密码长度须为 12～128 个字符");
      return;
    }
    setBusy(true);
    try {
      await request(
        "/api/change-password",
        "POST",
        { old_password: oldPassword, new_password: newPassword },
        csrf,
      );
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <form onSubmit={submit}>
        <label>
          当前密码（初始密码）
          <input
            type="password"
            autoComplete="current-password"
            value={oldPassword}
            onChange={(e) => setOldPassword(e.target.value)}
            required
            maxLength={128}
          />
        </label>
        <label>
          新密码
          <input
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        <label>
          确认新密码
          <input
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        <button disabled={busy}>{busy ? "正在修改…" : "修改密码并进入平台"}</button>
      </form>
      <p className="muted small">新密码长度须为 12～128 个字符；修改后请妥善保管。</p>
    </>
  );
}
function App() {
  const [session, setSession] = useState<Session | null>(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [users, setUsers] = useState<User[]>([]),
    [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [preset, setPreset] = useState<AccountPreset>("ordinary");
  const [accountCollege, setAccountCollege] = useState("");
  const [accountScope, setAccountScope] = useState<"college" | "school">("college");
  const [editingAccount, setEditingAccount] = useState<User | null>(null);
  const accountFormRef = useRef<HTMLElement>(null);
  const [navOpen, setNavOpen] = useState(false);
  const [navLabel, setNavLabel] = useState(HOME_LABEL);
  const [page, setPage] = useState(HOME_PAGE);
  // Student whose portrait should open on the evaluation page; consumed once by EvaluationPanel.
  const [portraitTarget, setPortraitTarget] = useState<number | null>(null);
  const [expandedGroups, setExpandedGroups] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem("aqp-nav-expanded") ?? "[]"); } catch { return []; }
  });
  useEffect(() => { localStorage.setItem("aqp-nav-expanded", JSON.stringify(expandedGroups)); }, [expandedGroups]);
  const contentRef = useRef<HTMLElement>(null);
  useEffect(() => { contentRef.current?.scrollTo(0, 0); }, [page]);
  useEffect(() => {
    const expired = () => {
      setSession(null);
      setUsers([]);
      setPassword("");
      setUsername("");
      setPage(HOME_PAGE);
      setNavLabel(HOME_LABEL);
      setPortraitTarget(null);
      setEditingAccount(null);
    };
    window.addEventListener("session-expired", expired);
    request<Session>("/api/me")
      .then((restored) => {
        setSession(restored);
        const home = homeFor(restored.user.roles);
        setPage(home.page);
        setNavLabel(home.label);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
    return () => window.removeEventListener("session-expired", expired);
  }, []);
  useEffect(() => {
    if (page === "accounts" && session?.user.roles.includes("platform_admin")) void refresh();
  }, [page, session]);
  async function refresh() {
    try {
      setUsers(await request<User[]>("/api/users"));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function perform(action: () => Promise<void>) {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function login(event: React.FormEvent) {
    event.preventDefault();
    await perform(async () => {
      const signed = await request<Session>("/api/login", "POST", { username, password });
      setSession(signed);
      setPassword("");
      setUsername("");
      const home = homeFor(signed.user.roles);
      setPage(home.page);
      setNavLabel(home.label);
    });
  }
  async function create(event: React.FormEvent) {
    event.preventDefault();
    await perform(async () => {
      const account = editingAccount;
      await request(
        account ? `/api/users/${account.id}` : "/api/users",
        account ? "PATCH" : "POST",
        {
          ...(account
            ? { active: account.active, expected_version: account.version }
            : { username, password }),
          roles: [preset === "full" ? "platform_admin" : "college_analyst"],
          preset,
          scope: accountScope,
          college: accountScope === "college" ? accountCollege.trim() : "",
          request_id: crypto.randomUUID(),
        },
        session?.csrf_token,
      );
      setUsername("");
      setPassword("");
      setEditingAccount(null);
      setPreset("ordinary");
      setAccountScope("college");
      setAccountCollege("");
      setNotice(account ? "账号权限已更新" : "账号已创建，权限已自动配置");
      await refresh();
    });
  }
  async function update(user: User, nextRoles: Role[], active: boolean) {
    await perform(async () => {
      await request(
        `/api/users/${user.id}`,
        "PATCH",
        {
          roles: nextRoles,
          active,
          expected_version: user.version,
          request_id: crypto.randomUUID(),
        },
        session?.csrf_token,
      );
      setNotice("账号已更新，受影响账号需重新登录");
      await refresh();
    });
  }
  const alert = (
    <>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="notice">
          {notice}
        </div>
      )}
    </>
  );
  const intro = (
    <section className="intro">
      <div className="login-identity">
        <img src="/tongji-emblem.png" width="56" height="56" alt="同济大学校标" />
        <span>AQP-PGS</span>
      </div>
      <div className="login-story"><h1>
        研究生培养
        <br />
        质量研究平台
      </h1>
      <p>从研究院总体画像，下钻至学生培养记录与评价依据。</p></div>
      <div className="login-scene-footer">
        <a className="login-photo-credit" href="https://gsu.tongji.edu.cn/info/1060/1241.htm" target="_blank" rel="noreferrer">同济大学图书馆 · 校园影像</a>
      </div>
    </section>
  );
  if (loading) return <main className="loading">正在加载平台…</main>;
  if (!session)
    return (
      <main className="login-shell">
        {intro}
        <section className="login-access"><div className="login-form">
          <h2>登录工作平台</h2>
          <p className="muted">学生使用学号、导师使用工号登录；平台管理账号使用管理员账号登录。</p>
          {alert}

          <form onSubmit={login}>
            <label>
              学号 / 工号 / 管理员账号
              <input
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                minLength={3}
                maxLength={64}
              />
            </label>
            <label>
              密码
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                maxLength={128}
              />
            </label>
            <button disabled={busy}>{busy ? "正在登录…" : "登录平台"}</button>
          </form>
          <p className="muted small">
            账号遇到问题？请联系平台维护人员。
          </p>
        </div></section>
      </main>
    );
  if (session.user.must_change_password)
    return (
      <main className="login-shell">
        {intro}
        <section className="login-access"><div className="login-form">
          <h2>首次登录请修改初始密码</h2>
          <p className="muted">您的账号正在使用初始密码，请设置新密码后进入工作平台。</p>
          <ForcedPasswordChange
            csrf={session.csrf_token}
            onDone={() => {
              setSession({
                ...session,
                user: { ...session.user, must_change_password: false },
              });
              const home = homeFor(session.user.roles);
              setPage(home.page);
              setNavLabel(home.label);
            }}
          />
        </div></section>
      </main>
    );
  const admin = session.user.roles.includes("platform_admin");
  const studentNav = session.user.roles.includes("student");
  const mentorNav = isMentorNav(session.user.roles);
  const navGroups: { label: string; items: string[][] }[] = studentNav
    ? [{ label: "我的培养", items: [
        ["student_portal", "我的培养档案"],
        ...(admin || session.user.roles.includes("mentor") ? [["feedback", "处理培养事实反馈"]] : []),
      ] }]
    : mentorNav
      ? [
          {
            label: "培养评价与监测",
            items: [
              ["evaluation", MENTOR_HOME.label],
              ["feedback", "培养事实反馈"],
              ["thesis_quality", "学位论文质量"],
              ["reports", MENTOR_TITLES.reports],
              ["analysis", MENTOR_TITLES.analysis],
            ],
          },
        ]
      : [
          {
            label: "培养评价",
            items: [
              ["evaluation", "拔尖人才评价"],
              ...(!admin && session.user.roles.includes("mentor") ? [["feedback", "培养事实反馈"]] : []),
              ["reports", "三级报告"],
              ["thesis_quality", "学位论文质量"],
            ],
          },
          {
            label: "专题分析",
            items: [
              ["analysis", "培养过程分析"],
              ["factors", "培养影响因素"],
              ["triclass", "三分类模型与三方比对"],
              ["overview", "Agent 智能问答"],
            ],
          },
          {
            label: "数据与知识底座",
            items: [
              ["import_wizard", "多表向导式导入"],
              ...(admin ? [["eval_params", "评价参数设置"]] : []),
              ["knowledge_base", "评价知识库（RAG）"],
              ["journal_knowledge", "期刊知识库与引用量"],
            ],
          },
        ];
  return (
    <div className="workspace">
      <aside className="workspace-sidebar">
        <div className="brand">
          <img src="/tongji-emblem.png" width="36" height="36" alt="" />
          <div>AQP-PGS<small>研究生培养质量研究</small></div>
        </div>
        <button className="mobile-nav-toggle" aria-expanded={navOpen} aria-controls="workspace-navigation" onClick={() => setNavOpen(!navOpen)}>{navLabel} · {navOpen ? "收起导航" : "展开导航"}</button>
        <nav id="workspace-navigation" className={navOpen ? "is-open" : ""} aria-label="主导航">
          {navGroups.map((group) => (
            <div className="nav-group" key={group.label}>
              <div className="nav-group-label">{group.label}</div>
              {group.items.map(([key, label]) => (
                <button
                  key={key}
                  className={page === key ? "active" : ""}
                  aria-current={page === key ? "page" : undefined}
                  onClick={() => { setPage(key); setNavLabel(label); setNavOpen(false); }}
                >
                  {label}
                </button>
              ))}
            </div>
          ))}
          {!studentNav && !mentorNav && (
          <details className="nav-group nav-group--secondary" open={expandedGroups.includes("后台管理")}>
            <summary
              className="nav-group-toggle"
              onClick={(e) => {
                e.preventDefault();
                setExpandedGroups((current) =>
                  current.includes("后台管理") ? current.filter((l) => l !== "后台管理") : [...current, "后台管理"],
                );
              }}
            >
              后台台账与系统管理
            </summary>
            {([
              {
                label: "数据管理",
                items: [
                  ["students", "基础导入与学生档案"],
                  ["courses", "课程导入与待关联"],
                  ["milestones", "选题与中期导入"],
                  ["assessments", "盲审与答辩"],
                  ["outputs", "科研成果导入"],
                  ["thesis_upload", "学位论文上传"],
                  ["mentor_groups", "导师与课题组数据"],
                  ["maintenance", "数据纠错与维护"],
                ],
              },
              {
                label: "系统管理",
                items: [
                  ...(admin
                    ? [
                        ["accounts", "个人账号管理"],
                        ["feedback", "培养事实反馈"],
                        ["audit", "审计查询"],
                      ]
                    : []),
                  ["rules", "业务规则管理"],
                ],
              },
            ] as { label: string; items: string[][] }[]).map((group) => (
              <div className="nav-group" key={group.label}>
                <div className="nav-group-label">{group.label}</div>
                {group.items.map(([key, label]) => (
                  <button
                    key={key}
                    className={page === key ? "active" : ""}
                    aria-current={page === key ? "page" : undefined}
                    onClick={() => { setPage(key); setNavLabel(label); setNavOpen(false); }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            ))}
          </details>
          )}
        </nav>
      </aside>
      <main className="content" ref={contentRef}>
        <header className="workspace-header">
          <div>
            <h1>
              {(mentorNav ? MENTOR_TITLES[page] : undefined) ??
                {
                  maintenance: "数据纠错与维护",
                  import_wizard: "多表向导式导入",
                  triclass: "三分类模型与三方比对",
                  knowledge_base: "评价知识库（RAG）",
                  journal_knowledge: "期刊知识库与引用量",
                  overview: "Agent 智能问答",
                  feedback: "培养事实反馈",
                  accounts: "个人账号管理",
                  audit: "审计查询",
                  milestones: "选题与中期导入",
                  assessments: "盲审与答辩",
                  outputs: "科研成果导入",
                  thesis_upload: "学位论文上传",
                  mentor_groups: "导师与课题组数据",
                  thesis_quality: "学位论文质量",
                  rules: "业务规则管理",
                  eval_params: "评价参数设置",
                  evaluation: "拔尖人才评价",
                  reports: "三级报告",
                  analysis: "培养过程分析",
                  factors: "培养影响因素",
                  courses: "课程导入与待关联",
                  students: "基础导入与学生档案",
                  student_portal: "我的培养档案",
                }[page] ??
                navLabel}
            </h1>
          </div>
          <div className="user-menu">
            <span className="access-scope">{session.user.school_view ? "全校查看和分析" : "按授权范围访问"}</span>
            <span className="user-avatar" aria-hidden="true">{session.user.username.slice(0, 1).toUpperCase()}</span>
            <span title={session.user.school_view ? "全校查看和分析" : "按授权范围访问"}>{session.user.username}</span>
            <button
              className="secondary"
              disabled={busy}
              onClick={() =>
                void perform(async () => {
                  await request(
                    "/api/logout",
                    "POST",
                    undefined,
                    session.csrf_token,
                  );
                    setSession(null);
                    setUsers([]);
                    setPage(HOME_PAGE);
                    setNavLabel(HOME_LABEL);
                    setPortraitTarget(null);
                    setUsername("");
                    setPassword("");
                })
              }
            >
              退出登录
            </button>
          </div>
        </header>
        {alert}
        <Suspense fallback={<div role="status" className="page-skeleton"><p>正在加载页面…</p><i /><i /><i /></div>}>
          {page === "student_portal" ? (
            <><StudentSelfPortal /><FeedbackPanel student csrf={session.csrf_token} /></>
          ) : page === "feedback" ? (
            <FeedbackPanel student={false} csrf={session.csrf_token} />
          ) : page === "maintenance" ? (
            <>
              <DataQualityPanel />
              <ResolutionPanel csrf={session.csrf_token} />
              <RecordPanel csrf={session.csrf_token} />
            </>
          ) : page === "import_wizard" ? (
            <ImportWizardPanel
              csrf={session.csrf_token}
              onNavigate={(nextPage, nextLabel) => {
                setPage(nextPage);
                setNavLabel(nextLabel);
              }}
            />
          ) : page === "triclass" ? (
            <TriclassModelPanel csrf={session.csrf_token} />
          ) : page === "knowledge_base" ? (
            <KnowledgeBasePanel csrf={session.csrf_token} />
          ) : page === "journal_knowledge" ? (
            <JournalKnowledgePanel csrf={session.csrf_token} />
          ) : page === "audit" && admin ? (
            <AuditPanel fetcher={request} />
          ) : page === "eval_params" && admin ? (
            <EvalParamsPanel csrf={session.csrf_token} fetcher={request} />
          ) : page === "assessments" ? (
            <AssessmentPanel csrf={session.csrf_token} />
          ) : page === "milestones" ? (
            <MilestonePanel csrf={session.csrf_token} fetcher={request} />
          ) : page === "mentor_groups" ? (<MentorGroupPanel csrf={session.csrf_token} />) : page === "outputs" ? (<OutputsTabs csrf={session.csrf_token} />) : page === "thesis_upload" ? (
            <PaperPanel csrf={session.csrf_token} />
          ) : page === "thesis_quality" ? (
            <ThesisQuality
              csrf={session.csrf_token}
              onOpenPortrait={(studentId) => {
                setPortraitTarget(studentId);
                setPage("evaluation");
                setNavLabel(mentorNav ? MENTOR_HOME.label : HOME_LABEL);
                setNavOpen(false);
              }}
            />
          ) : page === "rules" ? (
            <BusinessRulesPanel csrf={session.csrf_token} />
          ) : page === "factors" ? (
            <CultivationFactors />
          ) : page === "overview" ? (
            <AgentPanel csrf={session.csrf_token} />
          ) : page === "evaluation" ? (
            <EvaluationPanel
              csrf={session.csrf_token}
              focusStudentId={portraitTarget}
              onPortraitFocused={() => setPortraitTarget(null)}
            />
          ) : page === "reports" ? (
            <ReportsPanel csrf={session.csrf_token} />
          ) : page === "analysis" ? (
            <>
              <StudentProcessInsightsCard mode="process" />
              <AnalysisPanel csrf={session.csrf_token} />
            </>
          ) : page === "courses" ? (
            <CoursePanel csrf={session.csrf_token} />
          ) : page === "students" ? (
            <StudentPanel csrf={session.csrf_token} fetcher={request} />
          ) : studentNav ? (
            <><StudentSelfPortal /><FeedbackPanel student csrf={session.csrf_token} /></>
          ) : !admin ? (
            <AgentPanel csrf={session.csrf_token} />
          ) : (
            <>
              <section className="card" ref={accountFormRef}>
                <h2>{editingAccount ? `更改权限 · ${editingAccount.username}` : "创建个人账号"}</h2>
                <form className="account-form" onSubmit={create}>
                  {!editingAccount && <>
                  <label>
                    新账号用户名
                    <input
                      value={username}
                      autoComplete="off"
                      pattern="[A-Za-z0-9_.-]{3,64}"
                      title="3～64位字母、数字、点、下划线或短横线"
                      onChange={(e) => setUsername(e.target.value)}
                      required
                    />
                  </label>
                  <label>
                    初始密码
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={password}
                      minLength={12}
                      maxLength={128}
                      onChange={(e) => setPassword(e.target.value)}
                      required
                    />
                  </label>
                  </>}
                  <label>
                    账号权限
                    <select value={preset} onChange={(e) => setPreset(e.target.value === "full" ? "full" : "ordinary")}>
                      <option value="ordinary">普通</option>
                      <option value="full">全权限</option>
                    </select>
                  </label>
                  <label>
                    操作范围
                    <select value={accountScope} onChange={(event) => setAccountScope(event.target.value === "school" ? "school" : "college")}>
                      <option value="college">指定学院</option>
                      <option value="school">全校</option>
                    </select>
                  </label>
                  {accountScope === "college" && <CollegeSelect
                    key={editingAccount?.id ?? "new"}
                    label="所属学院"
                    value={accountCollege}
                    onChange={setAccountCollege}
                    required
                  />}
                  <p className="muted">
                    新权限：{preset === "ordinary" ? "普通" : "全权限"} · {accountScope === "school" ? "全校" : accountCollege || "请选择学院"}。
                    {preset === "ordinary" ? "可查看和分析，学生姓名和学号会隐藏。" : "可管理账号，查看、导入、修改和导出数据，也可查看学生身份与下载原件。"}
                  </p>
                  {editingAccount && <p className="muted">
                    原权限：{editingAccount.account_preset === "full" ? "全权限" : editingAccount.account_preset === "ordinary" ? "普通" : "原有配置"}
                    {editingAccount.account_scope === "school"
                      ? " · 全校"
                      : ` · ${editingAccount.account_colleges?.join("、") || "未配置学院业务权限"}`}
                    {editingAccount.school_view && editingAccount.account_scope !== "school" && " · 全校查看"}
                    。保存将替换原有权限。
                  </p>}
                  <button disabled={busy || (accountScope === "college" && !accountCollege.trim())}>
                    {editingAccount ? "保存权限" : "创建账号"}
                  </button>
                  {editingAccount && <button className="secondary" type="button" onClick={() => setEditingAccount(null)}>取消</button>}
                </form>
              </section>
              <section className="card">
                <h2>
                  账号列表 <span className="muted">{users.length}</span>
                </h2>
                <div className="table-wrap">
                  <table className="accounts-table">
                    <thead>
                      <tr>
                        <th>用户名</th>
                        <th>账号权限</th>
                        <th>状态</th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {users.map((user) => (
                        <tr key={user.id}>
                          <td>
                            <strong>{user.username}</strong>
                            {user.id === session.user.id && (
                              <small>当前账号</small>
                            )}
                          </td>
                          <td>
                            {user.account_preset ? (
                              <>
                                <span>{user.account_preset === "full" ? "全权限" : "普通"}</span>
                                <small>{user.account_scope === "school" ? "全校" : user.preset_college}</small>
                              </>
                            ) : (
                              <>原有配置<small>{user.roles.map((role) => roleNames[role]).join("、")}</small></>
                            )}
                          </td>
                          <td>
                            <span
                              className={user.active ? "badge" : "badge disabled"}
                            >
                              {user.active ? "正常" : "已停用"}
                            </span>
                          </td>
                          <td>
                            <button
                              className="secondary"
                              disabled={busy}
                              onClick={() => {
                                setEditingAccount(user);
                                setPreset(user.roles.includes("platform_admin") ? "full" : "ordinary");
                                setAccountCollege(user.preset_college ?? "");
                                setAccountScope(user.account_scope === "school" ? "school" : "college");
                                accountFormRef.current?.scrollIntoView({ block: "start" });
                              }}
                            >
                              更改权限
                            </button>{" "}
                            <details>
                              <summary>重置密码</summary>
                              <form onSubmit={event => {
                                event.preventDefault();
                                const form = event.currentTarget;
                                const password = String(new FormData(form).get("password") ?? "");
                                void perform(async () => {
                                  await request(`/api/users/${user.id}/reset-password`, "POST", password ? { password } : {}, session.csrf_token);
                                  form.reset();
                                  if (user.id === session.user.id) setSession(null);
                                  setNotice("密码已重置，账号需重新登录并改密");
                                });
                              }}>
                                <label>指定密码（留空恢复学号或工号后 6 位）
                                  <input type="password" name="password" autoComplete="new-password" minLength={12} maxLength={128} />
                                </label>
                                <button disabled={busy}>确认重置</button>
                              </form>
                            </details>
                            <button className="secondary" disabled={busy}
                              onClick={() =>
                                void update(user, user.roles, !user.active)
                              }
                            >
                              {user.active ? "停用" : "启用"}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
              <details className="card">
                <summary>高级授权</summary>
                <AccessPanel
                  key={session.user.id}
                  admin={admin}
                  csrf={session.csrf_token}
                  users={users}
                  fetcher={request}
                />
              </details>
            </>
          )}
        </Suspense>
      </main>
    </div>
  );
}
class ErrorBoundary extends React.Component<React.PropsWithChildren, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div role="alert" className="page-skeleton">
          <p>页面运行出现异常，请刷新后重试。</p>
        </div>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById("root")!).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>,
);

