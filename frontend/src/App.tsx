import { AlertCircle, BookOpen, LoaderCircle, RefreshCw } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState, type ComponentProps } from "react";
import { AdminShell } from "./components/AdminShell";
import type { AdminPage } from "./components/AdminShell";
import { LoginPage } from "./components/LoginPage";
import { MobileLoginPage } from "./components/MobileLoginPage";
import { AppShell } from "./components/AppShell";
import { SessionProvider, useSession } from "./session/SessionProvider";
import { WorkspacePanel } from "./workspaces/WorkspaceActivity";
import { authEpoch } from "./lib/authEpoch";
import { preloadableModule, preloadWhenIdle, workspaceTransition } from "./lib/workspaceTransition";
import { ChatWorkspace } from "./workspaces/ChatWorkspace";
import { ProfileWorkspace } from "./workspaces/ProfileWorkspace";
import { MascotLayer } from "./mascot/MascotLayer";
import { WallpaperProvider } from "./appearance/WallpaperProvider";
import { AppearanceProvider } from "./appearance/AppearanceProvider";
import { AppUpdateNotice, useAppUpdate } from "./update/AppUpdate";
import type { Workspace } from "./types";

const academicModule = preloadableModule(() => import("./workspaces/AcademicWorkspace"));
const campusModule = preloadableModule(() => import("./workspaces/CampusWorkspace"));
const LazyAcademicWorkspace = lazy(() => academicModule.load().then((module) => ({ default: module.AcademicWorkspace })));
const LazyCampusWorkspace = lazy(() => campusModule.load().then((module) => ({ default: module.CampusWorkspace })));
const AdminToolsWorkspace = lazy(() => import("./workspaces/AdminToolsWorkspace").then((module) => ({ default: module.AdminToolsWorkspace })));
const ReviewWorkspace = lazy(() => import("./workspaces/ReviewWorkspace").then((module) => ({ default: module.ReviewWorkspace })));

// Pick the renderer once per mount: preloaded navigation never flashes Suspense,
// while direct URLs keep their existing lazy boundary without later remounting.
function AcademicWorkspace(props: ComponentProps<typeof LazyAcademicWorkspace>) {
  const [View] = useState(() => academicModule.peek()?.AcademicWorkspace ?? LazyAcademicWorkspace);
  return <View {...props} />;
}
function CampusWorkspace(props: ComponentProps<typeof LazyCampusWorkspace>) {
  const [View] = useState(() => campusModule.peek()?.CampusWorkspace ?? LazyCampusWorkspace);
  return <View {...props} />;
}

function workspaceFromPath(): Workspace {
  const value = window.location.pathname.replace(/^\/+|\/+$/g, "");
  return value === "academic" || value === "campus" || value === "activities" || value === "profile" ? value : "chat";
}

function adminPageFromPath(): AdminPage | null {
  const value = window.location.pathname.replace(/^\/+|\/+$/g, "");
  if (value === "review") {
    window.history.replaceState({}, "", "/admin/knowledge");
    return "knowledge";
  }
  // 2026-09-17 修 P2-5：裸 /admin 默认进「知识审核」（管理主战场）。
  // 原来默认落「工具审核」，而那是常空页，第一次进后台的人会以为后台没东西。
  if (value === "admin") {
    window.history.replaceState({}, "", "/admin/knowledge");
    return "knowledge";
  }
  if (value === "admin/tools") return "tools";
  if (value === "admin/knowledge") return "knowledge";
  return null;
}

const workspacePaths: Record<Workspace, string> = {
  chat: "/",
  academic: "/academic",
  campus: "/campus",
  activities: "/activities",
  profile: "/profile",
};

const adminPaths: Record<AdminPage, string> = {
  tools: "/admin",
  knowledge: "/admin/knowledge",
};

function navigateMobilePath(path: string) {
  window.history.replaceState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function App() {
  return <AppearanceProvider><WallpaperProvider><SessionProvider onNavigate={navigateMobilePath}><Application /><MascotLayer /></SessionProvider></WallpaperProvider></AppearanceProvider>;
}

function Application() {
  const { config, session, mobile, mobileState, offline, error, busy, theme, toggleTheme,
    loginOpen, openLogin, closeLogin, reload, demoLogin, logout, demoReset, demoResetVersion,
    startSchoolLogin, enterAnonymous, retryMobile, beforeChatSend } = useSession();
  const appUpdate = useAppUpdate(Boolean(config && session && mobileState?.phase === "ready" && !loginOpen));
  const [workspace, setWorkspace] = useState<Workspace>(workspaceFromPath);
  const [adminPage, setAdminPage] = useState<AdminPage | null>(adminPageFromPath);
  const ownerKey = `${authEpoch()}:${demoResetVersion}:${session?.session_version ?? 1}:${session?.principal.auth_mode}:${session?.principal.id ?? "anonymous"}:${session?.principal.authenticated}:${session?.capabilities.server_history}`;
  const canViewAcademic = !!(session?.capabilities.personal_academic || (session?.session_version === 2 && session.principal.authenticated));
  const navigationContext = useRef({ ownerKey, loginOpen, workspace, adminPage, canViewAcademic });
  navigationContext.current = { ownerKey, loginOpen, workspace, adminPage, canViewAcademic };
  useLayoutEffect(() => {
    workspaceTransition.cancel();
    return () => workspaceTransition.cancel();
  }, [ownerKey, loginOpen, mobileState?.phase]);
  useEffect(() => {
    if (!config || !session || loginOpen) return;
    return preloadWhenIdle(() => Promise.all([...(canViewAcademic ? [academicModule.load()] : []), campusModule.load()]));
  }, [Boolean(config), Boolean(session), loginOpen, canViewAcademic]);
  const [campusSelection, setCampusSelection] = useState<{ owner: string; tab: "services" | "tools" }>();
  const campusTab = campusSelection?.owner === ownerKey ? campusSelection.tab : "services";
  const setCampusTab = (tab: "services" | "tools") => setCampusSelection({ owner: ownerKey, tab });
  const [questionSeed, setQuestionSeed] = useState<{ owner: string; question: string }>();
  const seededQuestion = questionSeed?.owner === ownerKey ? questionSeed.question : undefined;
  // Discard old-owner payloads rather than retaining private drafts behind a visibility check.
  if (questionSeed && questionSeed.owner !== ownerKey) setQuestionSeed(undefined);
  if (campusSelection && campusSelection.owner !== ownerKey) setCampusSelection(undefined);

  const navigateWorkspace = useCallback((next: Workspace, replace = false, animate = true, selection?: () => void) => {
    const context = navigationContext.current;
    const epoch = authEpoch();
    const prepare = animate && next === "academic" && context.canViewAcademic && !academicModule.peek() ? academicModule.load
      : animate && (next === "campus" || next === "activities") && !campusModule.peek() ? campusModule.load : undefined;
    void workspaceTransition.run(() => {
      selection?.();
      setAdminPage(null);
      setWorkspace(next);
      const path = workspacePaths[next];
      if (window.location.pathname !== path) window.history[replace ? "replaceState" : "pushState"]({}, "", path);
    }, {
      prepare,
      animate: animate && !context.loginOpen && !context.adminPage && (context.workspace !== next || !!selection),
      current: () => navigationContext.current.ownerKey === context.ownerKey && authEpoch() === epoch && navigationContext.current.loginOpen === context.loginOpen,
    });
  }, []);
  const navigateAdmin = useCallback((next: AdminPage, replace = false) => {
    workspaceTransition.cancel();
    setAdminPage(next);
    const path = adminPaths[next];
    if (window.location.pathname !== path) window.history[replace ? "replaceState" : "pushState"]({}, "", path);
  }, []);

  useEffect(() => {
    const onPopState = () => {
      workspaceTransition.cancel();
      setWorkspace(workspaceFromPath()); setAdminPage(adminPageFromPath());
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  useEffect(() => {
    if (session && adminPage && !session.capabilities.knowledge_review) navigateWorkspace("chat", true, false);
  }, [adminPage, navigateWorkspace, session]);

  const handleOpenLogin = () => { workspaceTransition.cancel(); openLogin(); };
  const handleDemoLogin = async () => { workspaceTransition.cancel(); if (await demoLogin()) navigateWorkspace("academic", false, false); };
  const handleLogout = async () => { workspaceTransition.cancel(); if (await logout()) navigateWorkspace("chat", false, false); };
  const handleDemoReset = async () => { workspaceTransition.cancel(); if (await demoReset()) navigateWorkspace("chat", false, false); };
  const ask = (question: string) => navigateWorkspace("chat", false, true, () => setQuestionSeed({ owner: ownerKey, question }));

  if (mobile && mobileState && (mobileState.phase !== "ready" || loginOpen)) {
    return <MobileLoginPage state={mobileState} offline={offline} onLogin={startSchoolLogin} onAnonymous={enterAnonymous} onRetry={retryMobile} />;
  }
  if (!config || !session) {
    return <div className="boot-screen">{error ? <div className="boot-error" role="alert">
      <AlertCircle size={24} /><p>{error}</p><button type="button" className="command-button" onClick={() => void reload()}><RefreshCw size={17} />重试</button>
    </div> : <div className="boot-loader" role="status"><LoaderCircle size={28} className="spin" /><span>正在连接小蛙助手</span></div>}</div>;
  }
  if (loginOpen) return <LoginPage config={config} busy={busy} error={error} onDemoLogin={() => void handleDemoLogin()} onClose={closeLogin} />;
  if (adminPage && session.capabilities.knowledge_review) {
    return <AdminShell config={config} session={session} page={adminPage} onPageChange={navigateAdmin} onExit={() => navigateWorkspace("chat")} onLogout={handleLogout} busy={busy}>
      <Suspense fallback={<WorkspaceLoading label="正在载入管理后台" />}>{adminPage === "tools" ? <AdminToolsWorkspace session={session} /> : <ReviewWorkspace session={session} />}</Suspense>
    </AdminShell>;
  }

  const schoolNotice = session.session_version === 2 && !mobileState?.verifying && !offline && (mobileState?.schoolSyncUnavailable || !session.jw_session);
  const manualSchoolAction = mobileState?.schoolRecoveryStopped
    || (!mobileState?.schoolSyncUnavailable && session.connections?.jw.status === "reconnect_required");
  return <AppShell schoolConnectionLabel={mobileState?.verifying ? "正在恢复学校连接" : mobileState?.schoolSyncUnavailable ? "学校暂时无法同步" : offline ? "离线 · 使用本机数据" : undefined} config={config} session={session} workspace={workspace} onWorkspaceChange={(next) => navigateWorkspace(next, false, true, next === "campus" ? () => setCampusTab("services") : undefined)} theme={theme} onThemeToggle={toggleTheme} onDemoLogin={handleDemoLogin} onOpenLogin={handleOpenLogin} onLogout={handleLogout} onDemoReset={handleDemoReset} onOpenAdmin={() => navigateAdmin("knowledge")} busy={busy} mobile={mobile}>
    <div className="workspace-transition" key={ownerKey}>
      <div className="workspace-notices">
        {workspace !== "profile" && <AppUpdateNotice update={appUpdate} />}
        {offline && <div className="inline-alert" role="status">当前离线，可查看上次成功获取的个人数据；发送消息和刷新需要网络连接。</div>}
        {session.session_version === 2 && mobileState?.verifying && <div className="inline-alert" role="status">正在恢复学校连接，本机数据可继续查看。</div>}
        {schoolNotice && <div className="inline-alert" role="status">
          {mobileState?.error ?? (mobileState?.schoolSyncUnavailable ? "学校暂时无法同步，本机数据仍可查看。" : session.connections?.jw.status === "reconnect_required" ? "学校需要重新验证，本机数据仍可查看。" : "学校连接尚未确认，本机数据仍可查看。")}
          <button type="button" onClick={() => { if (manualSchoolAction) handleOpenLogin(); else void reload(); }}>{manualSchoolAction ? "学校验证" : "重试连接"}</button>
        </div>}
        {error && !mobileState?.schoolSyncUnavailable && !(schoolNotice && error === mobileState?.error) && <div className="inline-alert" role="alert">{error}</div>}
        {mobileState?.schoolLoginError && <div className="inline-alert" role="alert">{mobileState.schoolLoginError}</div>}
      </div>
      <WorkspacePanel className="persistent-chat" active={workspace === "chat"}>
        <ChatWorkspace beforeChatSend={beforeChatSend} active={workspace === "chat"} config={config} session={session} theme={theme} onThemeToggle={toggleTheme} seededQuestion={seededQuestion} onSeedConsumed={() => setQuestionSeed(undefined)} />
      </WorkspacePanel>
      <WorkspacePanel active={workspace === "academic"}>
        <Suspense fallback={<WorkspaceLoading label="正在载入工作区" />}>
          {canViewAcademic
            ? <AcademicWorkspace session={session} onAsk={ask} />
            : <section className="academic-login-gate"><span className="academic-login-gate__icon"><BookOpen size={30} /></span><p className="page-eyebrow">我的学业</p><h1>连接你的学业生活</h1><p>登录后查看自己的课表、成绩与培养方案，所有个人信息都来自你的教务账号。</p><button className="profile-primary" type="button" onClick={handleOpenLogin}>登录后查看学业</button><button className="profile-text-button" type="button" onClick={() => navigateWorkspace("chat")}>先问一个校园问题</button></section>}
        </Suspense>
      </WorkspacePanel>
      <WorkspacePanel active={workspace === "profile"}>
        <ProfileWorkspace appUpdate={appUpdate} onNavigate={navigateWorkspace} onLogout={handleLogout} onDemoReset={handleDemoReset} onOpenAdmin={() => navigateAdmin("knowledge")} />
      </WorkspacePanel>
      <WorkspacePanel active={workspace === "campus"}>
        <Suspense fallback={<WorkspaceLoading label="正在载入工作区" />}>
          <CampusWorkspace session={session} activeTab={campusTab}
            onTabChange={(tab) => {
              if (tab === "activities") navigateWorkspace("activities");
              else navigateWorkspace("campus", false, true, () => setCampusTab(tab));
            }} />
        </Suspense>
      </WorkspacePanel>
      <WorkspacePanel active={workspace === "activities"}>
        <Suspense fallback={<WorkspaceLoading label="正在载入工作区" />}>
          <CampusWorkspace session={session} activeTab="activities" onTabChange={(tab) => {
            if (tab !== "activities") navigateWorkspace("campus", false, true, () => setCampusTab(tab));
          }} />
        </Suspense>
      </WorkspacePanel>
    </div>
  </AppShell>;
}

function WorkspaceLoading({ label }: { label: string }) {
  return <div className="workspace-state" role="status"><LoaderCircle className="spin" size={20} /><span>{label}</span></div>;
}
