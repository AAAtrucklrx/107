import { advanceAuthEpoch } from "../lib/authEpoch";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { apiGet, apiUrl, apiMutation, bootstrap, mobileAuthRequest } from "../lib/api";
import { attachMobileLifecycle, isNativeMobile, isMobileOnline, mobileTokens, mobileApiBase, PersonalData, SchoolLogin, schoolCookies } from "../lib/mobile";
import { MobileLoginController, type LoginSnapshot } from "../../../mobile/src/login/controller";
import type { PublicConfig, SessionPayload, Theme } from "../types";
import { useAppearance } from "../appearance/AppearanceProvider";

import { PersonalCache, canonicalApiBase } from "../data/personalCache";
import { PersonalDataProvider } from "../data/PersonalDataProvider";

interface DesktopBridge { onJwSession?: (callback: (payload: { ok: boolean }) => void) => unknown }
const desktopSubscriptions = new WeakMap<DesktopBridge, { callbacks: Set<() => void>; dispose?: () => void }>();

/** Older Electron bridges cannot unsubscribe; keep one bridge listener and release React subscribers. */
function subscribeDesktopSession(callback: () => void): () => void {
  const bridge = (window as unknown as { xiaowoDesktop?: DesktopBridge }).xiaowoDesktop;
  if (!bridge?.onJwSession) return () => {};
  let subscription = desktopSubscriptions.get(bridge);
  if (!subscription) {
    subscription = { callbacks: new Set() };
    desktopSubscriptions.set(bridge, subscription);
    const current = subscription;
    const dispose = bridge.onJwSession((payload) => { if (payload.ok) current.callbacks.forEach((listener) => listener()); });
    if (typeof dispose === "function") subscription.dispose = dispose as () => void;
  }
  subscription.callbacks.add(callback);
  return () => {
    subscription.callbacks.delete(callback);
    if (!subscription.callbacks.size && subscription.dispose) {
      subscription.dispose();
      desktopSubscriptions.delete(bridge);
    }
  };
}

interface SessionContextValue {
  config: PublicConfig | null;
  session: SessionPayload | null;
  mobile: boolean;
  mobileState?: LoginSnapshot;
  offline: boolean;
  error: string | null;
  busy: boolean;
  theme: Theme;
  toggleTheme: () => void;
  loginOpen: boolean;
  openLogin: () => void;
  closeLogin: () => void;
  reload: () => Promise<void>;
  demoLogin: () => Promise<boolean>;
  logout: () => Promise<boolean>;
  demoReset: () => Promise<boolean>;
  demoResetVersion: number;
  startSchoolLogin: () => void;
  enterAnonymous: () => void;
  retryMobile: () => void;
  beforeChatSend?: (signal?: AbortSignal) => Promise<void>;
  disableAutomaticLogin: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export function useOptionalSession() { return useContext(SessionContext); }
export function useSession(): SessionContextValue {
  const value = useOptionalSession();
  if (!value) throw new Error("useSession requires SessionProvider");
  return value;
}

export function SessionProvider({ children, onNavigate }: { children: ReactNode; onNavigate: (path: string) => void }) {
  const { style } = useAppearance();
  const [mobileController] = useState(() => isNativeMobile() ? new MobileLoginController({ tokens: mobileTokens, school: SchoolLogin, cookies: schoolCookies, request: mobileAuthRequest, apiBase: mobileApiBase() }) : null);
  const [mobileState, setMobileState] = useState(mobileController?.snapshot);
  const [offline, setOffline] = useState(false);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [session, setSession] = useState<SessionPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false);
  const [demoResetVersion, setDemoResetVersion] = useState(0);
  const generation = useRef(0);
  const personalRevision = useRef(0);
  const acceptedIdentity = useRef<string | null>(null);
  const publicConfig = useRef<{ value?: PublicConfig; pending?: Promise<void>; owner?: string; revision: number }>({ revision: 0 });
  const [personalCache] = useState(() => new PersonalCache({
    request: (key, signal, force) => apiGet(key === "activities" ? `/campus/activities?limit=0${force ? "&refresh=true" : ""}` : `/academic/${key}${force ? "?refresh=true" : ""}`, { signal }),
    persistence: mobileController ? PersonalData : undefined,
    prefetchOnActivate: !mobileController,
    retryUnavailable: mobileController ? async () => {
      await mobileController.checkConnections({ force: true });
      const snapshot = mobileController.snapshot;
      if (snapshot.phase !== "ready" || snapshot.verifying) return;
      if (snapshot.offline || snapshot.schoolSyncUnavailable) setError(snapshot.error ?? "暂时无法同步，请检查网络后重试。");
      else if (!snapshot.session?.jw_session) setError("学校连接需要更新，请先重新连接学校账号。");
    } : undefined,
    onIdentityMismatch: () => { window.dispatchEvent(new Event("xiaowo:personal-identity-changed")); },
    onUnauthorized: () => { if (!mobileController) window.dispatchEvent(new Event("xiaowo:session-expired")); },
  }));
  const acceptPersonalSession = useCallback((next: SessionPayload | null, newLogin = true) => {
    const principal = next?.principal;
    const identity = principal ? `${apiUrl("/")}:${principal.auth_mode}:${principal.id ?? "anonymous"}` : null;
    const changed = acceptedIdentity.current !== identity;
    if (changed || (!mobileController && newLogin)) {
      acceptedIdentity.current = identity;
      advanceAuthEpoch();
      personalRevision.current++;
    }
    if (principal?.authenticated && principal.auth_mode === "cas" && principal.id && (next?.session_version === 2 || next?.jw_session) && (!next.jw_identity?.student_id || next.jw_identity.student_id === principal.id)) {
      const online = !mobileController || (isMobileOnline() && !mobileController.snapshot.offline);
      void personalCache.activate(canonicalApiBase(apiUrl("/"), window.location.href), principal.id, personalRevision.current,
        !!next?.jw_session && online && !mobileController?.snapshot.schoolSyncUnavailable && !mobileController?.snapshot.verifying,
        online);
    } else personalCache.deactivate();
  }, [personalCache, mobileController]);

  const loadMobileConfig = useCallback((force = false): Promise<void> => {
    if (!mobileController || mobileController.snapshot.phase !== "ready") return Promise.resolve();
    const owner = acceptedIdentity.current ?? "anonymous";
    const saved = publicConfig.current;
    if (saved.owner === owner && saved.pending) return saved.pending;
    if (!force && saved.value) { setConfig(saved.value); return Promise.resolve(); }
    // Ready notifications from one recovery must not retry a failed config request.
    if (!force && saved.owner === owner) return Promise.resolve();
    const revision = saved.revision + 1;
    const current = () => publicConfig.current.revision === revision && acceptedIdentity.current === owner
      && mobileController.snapshot.phase === "ready";
    const pending = apiGet<PublicConfig>("/config/public").then((next) => {
      if (!current()) return;
      publicConfig.current.value = next;
      setConfig(next);
      setConfigError(null);
    }).catch((reason) => {
      if (current()) setConfigError(mobileController.snapshot.session?.session_version === 2
        ? "暂时无法连接服务，仍可查看本机数据。" : reason instanceof Error ? reason.message : "无法连接小蛙助手服务。");
    }).finally(() => { if (publicConfig.current.revision === revision) publicConfig.current.pending = undefined; });
    publicConfig.current = { ...saved, owner, revision, pending };
    return pending;
  }, [mobileController]);
  const [theme, setTheme] = useState<Theme>(() => {
    try { return localStorage.getItem("xiaowo-theme") === "dark" ? "dark" : "light"; }
    catch { return "light"; }
  });

  const reload = useCallback(async () => {
    const epoch = ++generation.current;
    const token = mobileTokens.value;
    const current = () => epoch === generation.current && (!mobileController || (mobileController.snapshot.phase === "ready" && token === mobileTokens.value));
    setError(null);
    try {
      if (mobileController && mobileController.snapshot.phase !== "ready") {
        await mobileController.initialize();
        return;
      }
      if (mobileController && mobileTokens.record) {
        await Promise.all([mobileController.checkConnections({ force: true }), loadMobileConfig(true)]);
        return;
      }
      const result = await bootstrap();
      if (!current()) return;
      setConfig(result.config);
      setConfigError(null);
      setSession(result.session);
      acceptPersonalSession(result.session, !mobileController);
    } catch (reason) {
      if (current()) setError(reason instanceof Error ? reason.message : "无法连接小蛙助手服务。");
    }
  }, [mobileController, acceptPersonalSession, loadMobileConfig]);

  useEffect(() => {
    if (!mobileController) {
      void reload();
      const onNetwork = () => setOffline(!navigator.onLine);
      onNetwork();
      window.addEventListener("online", onNetwork);
      window.addEventListener("offline", onNetwork);
      return () => { generation.current++; window.removeEventListener("online", onNetwork); window.removeEventListener("offline", onNetwork); };
    }
    let disposed = false;
    let detach: (() => void) | undefined;
    const unsubscribe = mobileController.subscribe(() => {
      if (disposed) return;
      setMobileState(mobileController.snapshot);
      if (mobileController.snapshot.phase === "ready") {
        const verifiedSession = mobileController.snapshot.session ?? null;
        setError(mobileController.snapshot.error ?? null);
        setLoginOpen(false);
        setSession(verifiedSession);
        if (verifiedSession?.session_version === 2) {
          setConfig((previous) => previous ?? { environment: "production", auth_mode: "anonymous", version: "1.0", features: { chat: true, web_search: false, personal_workspace: true, review_workspace: false, ingestion_worker: false }, time_budget_seconds: { search: 0, evidence: 0, generation: 0, total: 0 } });
        }
        acceptPersonalSession(verifiedSession, verifiedSession?.session_version !== 2);
        void loadMobileConfig();
      } else if (mobileController.snapshot.phase === "login") {
        generation.current++;
        if (acceptedIdentity.current !== null) { acceptedIdentity.current = null; advanceAuthEpoch(); }
        publicConfig.current = { value: publicConfig.current.value, revision: publicConfig.current.revision + 1 };
        setConfigError(null);
        setSession(null);
        if (mobileTokens.value) personalCache.suspend();
        else personalCache.deactivate();
      }
    });
    const expired = (event: Event) => { personalCache.deactivate(); setSession(null); void mobileController.expired((event as CustomEvent<{ message?: string }>).detail?.message).catch(() => { if (!disposed) setError("安全凭据清理失败，请重启后重新登录。"); }); };
    window.addEventListener("xiaowo:mobile-auth-expired", expired);
    const disconnected = () => { if (!disposed) void mobileController.schoolDisconnected(); };
    window.addEventListener("xiaowo:school-disconnected", disconnected);
    document.documentElement.dataset.mobile = "true";
    void attachMobileLifecycle(mobileController, (online) => {
      if (!disposed) {
        setOffline(!online);
        if (mobileController.snapshot.phase === "ready") acceptPersonalSession(mobileController.snapshot.session ?? null, false);
      }
    }, (path) => { if (!disposed) onNavigate(path); }).then((cleanup) => {
      if (disposed) { cleanup(); return; }
      detach = cleanup;
      return mobileController.initialize();
    }).catch(() => { if (!disposed) setMobileState({ phase: "login", error: "移动端安全组件暂不可用，请重启 App 后重试。" }); });
    return () => {
      disposed = true;
      generation.current++;
      publicConfig.current = { value: publicConfig.current.value, revision: publicConfig.current.revision + 1 };
      unsubscribe();
      detach?.();
      window.removeEventListener("xiaowo:mobile-auth-expired", expired);
      window.removeEventListener("xiaowo:school-disconnected", disconnected);
      delete document.documentElement.dataset.mobile;
    };
  }, [mobileController, onNavigate, reload, acceptPersonalSession, personalCache, loadMobileConfig]);

  useEffect(() => {
    const expired = () => { generation.current++; advanceAuthEpoch(); personalCache.deactivate(); setSession(null); setError("登录已过期，请重新登录。"); void reload(); };
    const identityChanged = () => { generation.current++; advanceAuthEpoch(); personalCache.deactivate(); setSession(null); setError("个人数据身份校验不一致，请重新检查连接或连接学校账号。"); };
    window.addEventListener("xiaowo:session-expired", expired);
    window.addEventListener("xiaowo:personal-identity-changed", identityChanged);
    return () => { window.removeEventListener("xiaowo:session-expired", expired); window.removeEventListener("xiaowo:personal-identity-changed", identityChanged); personalCache.dispose(); };
  }, [personalCache, reload]);
  useEffect(() => {
    let active = true;
    const unsubscribe = subscribeDesktopSession(() => { void reload().then(() => { if (active) setLoginOpen(false); }); });
    return () => { active = false; unsubscribe(); };
  }, [reload]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("xiaowo-theme", theme); } catch { /* Theme still works in private storage mode. */ }
    document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')?.setAttribute("content", style === "frog" ? (theme === "dark" ? "#1c1b16" : "#faf7ed") : (theme === "dark" ? "#111722" : "#f6f8fc"));
  }, [theme, style]);

  const demoLogin = useCallback(async () => {
    if (!session) return false;
    generation.current++;
    advanceAuthEpoch();
    personalCache.deactivate();
    setBusy(true); setError(null);
    try {
      const next = await apiMutation<SessionPayload>("/auth/demo", session.csrf_token, { method: "POST", body: "{}" });
      setSession(next); setLoginOpen(false);
      return true;
    } catch (reason) { setError(reason instanceof Error ? reason.message : "演示登录失败。"); return false; }
    finally { setBusy(false); }
  }, [session, personalCache]);

  const logout = useCallback(async () => {
    generation.current++;
    advanceAuthEpoch();
    personalCache.deactivate();
    setSession(null);
    setBusy(true); setError(null);
    try {
      if (mobileController) await mobileController.logout();
      else if (session) {
        await apiMutation("/auth/logout", session.csrf_token, { method: "POST", body: "{}" });
        await reload();
      }
      return true;
    } catch (reason) { setError(reason instanceof Error ? reason.message : "退出登录失败。"); return false; }
    finally { setBusy(false); }
  }, [mobileController, reload, session, personalCache]);

  const demoReset = useCallback(async () => {
    if (!session || session.principal.auth_mode !== "demo") return false;
    setBusy(true); setError(null);
    try {
      await apiMutation("/auth/demo/reset", session.csrf_token, { method: "POST", body: "{}" });
      setDemoResetVersion((value) => value + 1);
      return true;
    } catch (reason) { setError(reason instanceof Error ? reason.message : "恢复演示数据失败。"); return false; }
    finally { setBusy(false); }
  }, [session, personalCache]);
  const beforeChatSend = useCallback((signal?: AbortSignal) => mobileController?.waitForConnectionCheck(signal) ?? Promise.resolve(), [mobileController]);

  return <SessionContext.Provider value={{ config, session, mobile: !!mobileController, mobileState, offline, error: error ?? configError, busy,
    theme, toggleTheme: () => setTheme((value) => value === "light" ? "dark" : "light"),
    loginOpen, openLogin: () => setLoginOpen(true), closeLogin: () => setLoginOpen(false), reload, demoLogin, logout, demoReset, demoResetVersion,
    startSchoolLogin: () => { if (!mobileTokens.record) { personalCache.deactivate(); setSession(null); } void mobileController?.start(); },
    enterAnonymous: () => { if (mobileController?.snapshot.phase === "ready") setLoginOpen(false); else { personalCache.deactivate(); void mobileController?.anonymous(); } },
    retryMobile: () => { void mobileController?.initialize(); },
    beforeChatSend: mobileController ? beforeChatSend : undefined,
    disableAutomaticLogin: () => mobileController?.disableAutomaticLogin() ?? Promise.resolve(),
  }}><PersonalDataProvider store={personalCache}>{children}</PersonalDataProvider></SessionContext.Provider>;
}
