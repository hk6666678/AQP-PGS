import React, { lazy, Suspense, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import { AgentPanel } from "./AgentPanel";
import { ForcedPasswordChange, LoginIntro, LoginScreen } from "./AuthScreens";
import { FeedbackPanel } from "./FeedbackPanel";
import { request, type Session } from "./api";
import {
  buildPrimaryNavGroups,
  buildSecondaryNavGroups,
  HOME_LABEL,
  HOME_PAGE,
  homeFor,
  initialRouteFor,
  isMentorNav,
  isStaffNav,
  MENTOR_HOME,
  resolveTitle,
} from "./navigation";

const AccountManagementPanel = lazy(() =>
  import("./AccountManagementPanel").then((m) => ({ default: m.AccountManagementPanel })),
);
const EvaluationPanel = lazy(() =>
  import("./EvaluationPanel").then((m) => ({ default: m.EvaluationPanel })),
);
const EvalParamsPanel = lazy(() =>
  import("./EvalParamsPanel").then((m) => ({ default: m.EvalParamsPanel })),
);
const ReportsPanel = lazy(() =>
  import("./ReportsPanel").then((m) => ({ default: m.ReportsPanel })),
);
const AssessmentPanel = lazy(() =>
  import("./AssessmentPanel").then((m) => ({ default: m.AssessmentPanel })),
);
const MentorGroupPanel = lazy(() =>
  import("./MentorGroupPanel").then((m) => ({ default: m.MentorGroupPanel })),
);
const OutputsTabs = lazy(() =>
  import("./OutputsTabs").then((m) => ({ default: m.OutputsTabs })),
);
const ThesisQuality = lazy(() =>
  import("./ThesisQuality").then((m) => ({ default: m.ThesisQuality })),
);
const BusinessRulesPanel = lazy(() =>
  import("./BusinessRulesPanel").then((m) => ({ default: m.BusinessRulesPanel })),
);
const AnalysisPanel = lazy(() =>
  import("./AnalysisPanel").then((m) => ({ default: m.AnalysisPanel })),
);
const CultivationFactors = lazy(() =>
  import("./CultivationFactors").then((m) => ({ default: m.CultivationFactors })),
);
const RecordPanel = lazy(() =>
  import("./RecordPanel").then((m) => ({ default: m.RecordPanel })),
);
const AuditPanel = lazy(() =>
  import("./AuditPanel").then((m) => ({ default: m.AuditPanel })),
);
const MilestonePanel = lazy(() =>
  import("./MilestonePanel").then((m) => ({ default: m.MilestonePanel })),
);
const PaperPanel = lazy(() =>
  import("./PaperPanel").then((m) => ({ default: m.PaperPanel })),
);
const CoursePanel = lazy(() =>
  import("./CoursePanel").then((m) => ({ default: m.CoursePanel })),
);
const ResolutionPanel = lazy(() =>
  import("./ResolutionPanel").then((m) => ({ default: m.ResolutionPanel })),
);
const DataQualityPanel = lazy(() =>
  import("./DataQualityPanel").then((m) => ({ default: m.DataQualityPanel })),
);
const ImportWizardPanel = lazy(() =>
  import("./ImportWizardPanel").then((m) => ({ default: m.ImportWizardPanel })),
);
const KnowledgeBasePanel = lazy(() =>
  import("./KnowledgeBasePanel").then((m) => ({ default: m.KnowledgeBasePanel })),
);
const JournalKnowledgePanel = lazy(() =>
  import("./JournalKnowledgePanel").then((m) => ({ default: m.JournalKnowledgePanel })),
);
const TriclassModelPanel = lazy(() =>
  import("./TriclassModelPanel").then((m) => ({ default: m.TriclassModelPanel })),
);
const StudentProcessInsightsCard = lazy(() =>
  import("./StudentProcessInsightsCard").then((m) => ({ default: m.StudentProcessInsightsCard })),
);
const StudentPanel = lazy(() =>
  import("./StudentPanel").then((m) => ({ default: m.StudentPanel })),
);
const StudentSelfPortal = lazy(() =>
  import("./StudentSelfPortal").then((m) => ({ default: m.StudentSelfPortal })),
);

function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [navOpen, setNavOpen] = useState(false);
  const [navLabel, setNavLabel] = useState(HOME_LABEL);
  const [page, setPage] = useState(HOME_PAGE);
  const [groupTarget, setGroupTarget] = useState<{ id: number | null } | null>(null);
  const [portraitTarget, setPortraitTarget] = useState<number | null>(null);
  const [expandedGroups, setExpandedGroups] = useState<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem("aqp-nav-expanded") ?? '["后台管理"]');
    } catch {
      return ["后台管理"];
    }
  });
  const contentRef = useRef<HTMLElement>(null);

  useEffect(() => {
    localStorage.setItem("aqp-nav-expanded", JSON.stringify(expandedGroups));
  }, [expandedGroups]);

  useEffect(() => {
    contentRef.current?.scrollTo(0, 0);
  }, [page]);

  useEffect(() => {
    const expired = () => {
      setSession(null);
      setPassword("");
      setUsername("");
      setPage(HOME_PAGE);
      setNavLabel(HOME_LABEL);
      setPortraitTarget(null);
    };
    window.addEventListener("session-expired", expired);
    request<Session>("/api/me")
      .then((restored) => {
        setSession(restored);
        const route = initialRouteFor(restored.user.roles);
        setPage(route.page);
        setNavLabel(route.label);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
    return () => window.removeEventListener("session-expired", expired);
  }, []);

  useEffect(() => {
    if (!session || session.user.must_change_password) return;
    const onHashChange = () => {
      const route = initialRouteFor(session.user.roles);
      setPage(route.page);
      setNavLabel(route.label);
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [session]);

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
      if (window.location.hash !== `#${home.page}`) {
        window.history.replaceState(null, "", `#${home.page}`);
      }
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

  if (loading) return <main className="loading">正在加载平台…</main>;
  if (!session) {
    return (
      <LoginScreen
        username={username}
        password={password}
        busy={busy}
        alert={alert}
        onUsernameChange={setUsername}
        onPasswordChange={setPassword}
        onSubmit={login}
      />
    );
  }
  if (session.user.must_change_password) {
    return (
      <main className="login-shell">
        <LoginIntro />
        <section className="login-access">
          <div className="login-form">
            <h2>首次登录请修改初始密码</h2>
            <p className="muted">您的账号正在使用初始密码，请设置新密码后进入工作平台。</p>
            <ForcedPasswordChange
              csrf={session.csrf_token}
              onDone={() => {
                setNotice("密码已修改。");
                setSession({
                  ...session,
                  user: { ...session.user, must_change_password: false },
                });
                const home = homeFor(session.user.roles);
                setPage(home.page);
                setNavLabel(home.label);
              }}
            />
          </div>
        </section>
      </main>
    );
  }

  const admin = session.user.roles.includes("platform_admin");
  const studentNav = session.user.roles.includes("student");
  const mentorNav = isMentorNav(session.user.roles);
  const staffNav = isStaffNav(session.user.roles);
  const navGroups = buildPrimaryNavGroups(session.user.roles);
  const secondaryGroups = buildSecondaryNavGroups(admin);

  function navigate(nextPage: string, nextLabel: string) {
    setPage(nextPage);
    setNavLabel(nextLabel);
    setNavOpen(false);
    if (window.location.hash !== `#${nextPage}`) {
      window.location.hash = nextPage;
    }
  }

  function openPortrait(studentId: number) {
    setGroupTarget(null);
    setPortraitTarget(studentId);
    navigate("evaluation", HOME_LABEL);
  }

  function openGroupProfile(groupId?: number) {
    setPortraitTarget(null);
    setGroupTarget({ id: groupId ?? null });
    navigate("evaluation", HOME_LABEL);
  }

  function openAgentPage(target: string) {
    if (session && [...navGroups, ...secondaryGroups].some(group => group.items.some(([key]) => key === target))) {
      navigate(target, resolveTitle(target, session.user.roles, target));
    }
  }

  return (
    <div className="workspace">
      <aside className="workspace-sidebar">
        <div className="brand">
          <img src="/tongji-emblem.png" width="36" height="36" alt="" />
          <div>
            AQP-PGS<small>研究生培养质量研究</small>
          </div>
        </div>
        <button
          className="mobile-nav-toggle"
          aria-expanded={navOpen}
          aria-controls="workspace-navigation"
          onClick={() => setNavOpen(!navOpen)}
        >
          {navLabel} · {navOpen ? "收起导航" : "展开导航"}
        </button>
        <nav id="workspace-navigation" className={navOpen ? "is-open" : ""} aria-label="主导航">
          {navGroups.map((group) => (
            <div className="nav-group" key={group.label}>
              <div className="nav-group-label">{group.label}</div>
              {group.items.map(([key, label]) => (
                <button
                  key={key}
                  className={page === key ? "active" : ""}
                  aria-current={page === key ? "page" : undefined}
                  onClick={() => navigate(key, label)}
                >
                  {label}
                </button>
              ))}
            </div>
          ))}
          {staffNav && (
            <details
              className="nav-group nav-group--secondary"
              open={expandedGroups.includes("后台管理")}
            >
              <summary
                className="nav-group-toggle"
                onClick={(e) => {
                  e.preventDefault();
                  setExpandedGroups((current) =>
                    current.includes("后台管理")
                      ? current.filter((l) => l !== "后台管理")
                      : [...current, "后台管理"],
                  );
                }}
              >
                后台台账与系统管理
              </summary>
              {secondaryGroups.map((group) => (
                <div className="nav-group" key={group.label}>
                  <div className="nav-group-label">{group.label}</div>
                  {group.items.map(([key, label]) => (
                    <button
                      key={key}
                      className={page === key ? "active" : ""}
                      aria-current={page === key ? "page" : undefined}
                      onClick={() => navigate(key, label)}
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
            <h1>{resolveTitle(page, session.user.roles, navLabel)}</h1>
          </div>
          <div className="user-menu">
            <span className="access-scope">
              {session.user.school_view ? "全校查看和分析" : "按授权范围访问"}
            </span>
            <span className="user-avatar" aria-hidden="true">
              {session.user.username.slice(0, 1).toUpperCase()}
            </span>
            <span title={session.user.school_view ? "全校查看和分析" : "按授权范围访问"}>
              {session.user.username}
            </span>
            <button
              className="secondary"
              disabled={busy}
              onClick={() =>
                void perform(async () => {
                  await request("/api/logout", "POST", undefined, session.csrf_token);
                  setSession(null);
                  setPage(HOME_PAGE);
                  setNavLabel(HOME_LABEL);
                  setPortraitTarget(null);
                  setUsername("");
                  setPassword("");
                  if (window.location.hash) {
                    window.history.replaceState(null, "", window.location.pathname + window.location.search);
                  }
                })
              }
            >
              退出登录
            </button>
          </div>
        </header>
        {alert}
        <Suspense
          fallback={
            <div role="status" className="page-skeleton">
              <p>正在加载页面…</p>
              <i />
              <i />
              <i />
            </div>
          }
        >
          {page === "student_portal" ? (
            <>
              <StudentSelfPortal />
              <FeedbackPanel student csrf={session.csrf_token} />
            </>
          ) : page === "feedback" ? (
            <FeedbackPanel student={false} csrf={session.csrf_token} />
          ) : page === "maintenance" ? (
            <>
              <DataQualityPanel />
              <ResolutionPanel csrf={session.csrf_token} />
              <RecordPanel csrf={session.csrf_token} />
            </>
          ) : page === "import_wizard" && admin ? (
            <ImportWizardPanel csrf={session.csrf_token} onNavigate={navigate} />
          ) : page === "triclass" ? (
            <TriclassModelPanel csrf={session.csrf_token} onOpenPortrait={openPortrait} />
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
          ) : page === "mentor_groups" ? (
            <MentorGroupPanel csrf={session.csrf_token} />
          ) : page === "outputs" ? (
            <OutputsTabs csrf={session.csrf_token} />
          ) : page === "thesis_upload" ? (
            <PaperPanel csrf={session.csrf_token} />
          ) : page === "thesis_quality" ? (
            <ThesisQuality
              csrf={session.csrf_token}
              onOpenPortrait={openPortrait}
            />
          ) : page === "rules" ? (
            <BusinessRulesPanel csrf={session.csrf_token} />
          ) : page === "factors" ? (
            <CultivationFactors />
          ) : page === "overview" ? (
            <AgentPanel csrf={session.csrf_token} onOpenPortrait={openPortrait} onOpenGroupProfile={openGroupProfile} onNavigatePage={openAgentPage} />
          ) : page === "evaluation" ? (
            <EvaluationPanel
              csrf={session.csrf_token}
              focusStudentId={portraitTarget}
              focusGroup={groupTarget}
              onGroupFocused={() => setGroupTarget(null)}
              onPortraitFocused={() => setPortraitTarget(null)}
              onOpenTriclass={navGroups.some(group => group.items.some(([key]) => key === "triclass"))
                ? () => navigate("triclass", resolveTitle("triclass", session.user.roles, "三分类模型与三方比对")) : undefined}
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
          ) : page === "accounts" && admin ? (
            <AccountManagementPanel
              session={session}
              admin={admin}
              onError={setError}
              onNotice={setNotice}
              onSelfReset={() => setSession(null)}
            />
          ) : studentNav ? (
            <>
              <StudentSelfPortal />
              <FeedbackPanel student csrf={session.csrf_token} />
            </>
          ) : (
            <AgentPanel csrf={session.csrf_token} onOpenPortrait={openPortrait} onOpenGroupProfile={openGroupProfile} onNavigatePage={openAgentPage} />
          )}
        </Suspense>
      </main>
    </div>
  );
}

class ErrorBoundary extends React.Component<
  React.PropsWithChildren,
  { error: Error | null }
> {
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
