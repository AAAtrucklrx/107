import type { SessionPayload } from "../../../frontend/src/types";
import { createPkce } from "./pkce";
import { MobileTokenStore, type TokenBundle } from "./token";

export interface SchoolRecoveryResult {
  outcome: "landed" | "interaction_required" | "unavailable" | "not_started";
  passwordSubmitted: boolean;
}
export type SchoolSaveResult = "not_requested" | "no_candidate" | "saved" | "storage_failed";
export interface SchoolSavedAccountState {
  enabled: boolean;
  saveResult?: SchoolSaveResult;
}
export interface SchoolLoginBridge {
  open(options?: { automatic?: boolean; allowAutoSubmit?: boolean; expectedStudentId?: string }): Promise<void>;
  recover?(options: { expectedStudentId: string }): Promise<SchoolRecoveryResult>;
  /** Presence only. Account passwords never cross the native bridge. */
  savedAccount?(): Promise<SchoolSavedAccountState>;
  forgetSavedAccount?(): Promise<void>;
  /** Close the dedicated browser/process, preserving the school session. */
  close(): Promise<void>;
  /** Explicit logout: close first, then destroy the dedicated school profile. */
  cleanup(): Promise<void>;
  showStatus(options: { state: "loading" | "error" | "success"; message: string; verifiedStudentId?: string }): Promise<void>;
}
export interface LoginSnapshot {
  phase: "booting" | "login" | "opening" | "authorizing" | "welcome" | "ready";
  session?: SessionPayload;
  offline?: boolean;
  verifying?: boolean;
  schoolSyncUnavailable?: boolean;
  schoolRecoveryStopped?: boolean;
  error?: string;
  schoolLoginError?: string;
}
export interface LoginDependencies {
  school: SchoolLoginBridge;
  cookies: { getCookies(options: { url: string }): Promise<Record<string, string>> };
  tokens: MobileTokenStore;
  request<T>(path: string, init?: RequestInit, token?: string | null): Promise<T>;
  apiBase?: string;
  pkce?: typeof createPkce;
  delay?: (milliseconds: number) => Promise<void>;
}
const SSO = "https://id.ustc.edu.cn/cas/login";
const JW = "https://jw.ustc.edu.cn/";
const allowed: Record<string, readonly string[]> = {
  "id.ustc.edu.cn": ["SOURCEID_TGC", "SVRNAME", "rememberToken", "deviceID", "device"],
  "jw.ustc.edu.cn": ["SESSION", "SVRNAME", "rememberToken", "deviceID", "device"],
};
function message(error: unknown): string {
  return error instanceof Error ? error.message : "登录暂未完成，请重试。";
}
function unauthorized(error: unknown): boolean {
  return !!error && typeof error === "object" && "status" in error && error.status === 401;
}

export class MobileLoginController {
  snapshot: LoginSnapshot = { phase: "booting" };
  private listeners = new Set<() => void>();
  private epoch = 0;
  private abort?: AbortController;
  private windowOpen = false;
  private landedUrl: string | null = null;
  private pending = false;
  private schoolLoginError?: string;
  private rotation?: Promise<boolean>;
  private checking?: Promise<void>;
  private recovery?: Promise<void>;
  private schoolPreparation?: Promise<boolean>;
  private interactionRequired = new Map<string, string>();
  private manualAutoAttempted = new Set<string>();
  private recoveryAttempts = new Map<string, { count: number; nextAt: number }>();
  private retryTimer?: ReturnType<typeof setTimeout>;
  private networkOnline = true;
  private networkType?: string;
  private networkRevision = 0;
  private wakePending = false;
  private automaticDisabled = false;
  private credentialConsentRevision = 0;
  private unownedManualAttempted = false;
  private recoveryPauseRevision = 0;
  private expectedStudentId?: string;
  private automatic = false;
  // undefined: initial native read pending; null: its bounded reads failed.
  private appActive: boolean | null | undefined = true;
  private lastCheck?: { owner: string; apiBase?: string; finishedAt: number; success: boolean };
  constructor(private readonly dependencies: LoginDependencies) {
    dependencies.tokens.refreshAccess = () => this.refreshAccess();
  }
  private clearRetry(): void {
    clearTimeout(this.retryTimer); this.retryTimer = undefined;
  }
  private scheduleRecoveryCheck(epoch: number, nextAt: number): void {
    if (!this.networkOnline || this.appActive !== true || this.automaticDisabled) return;
    this.clearRetry();
    this.retryTimer = setTimeout(() => {
      this.retryTimer = undefined;
      if (epoch === this.epoch) void this.checkConnections({ force: true });
    }, Math.max(0, nextAt - Date.now()));
  }
  private clearRecovery(owner: string): void {
    this.interactionRequired.delete(owner);
    this.manualAutoAttempted.delete(owner);
    this.recoveryAttempts.delete(owner);
    this.clearRetry();
  }
  private resumePendingCheck(): void {
    if (!this.wakePending || this.checking || this.recovery || !this.networkOnline || this.appActive !== true) return;
    this.wakePending = false;
    void this.checkConnections({ force: true });
  }
  setNetworkOnline(online: boolean, connectionType?: string): void {
    const changed = online !== this.networkOnline || (online && !!connectionType
      && this.networkType !== undefined && connectionType !== this.networkType);
    this.networkOnline = online;
    if (connectionType) this.networkType = connectionType;
    if (changed) this.networkRevision++;
    if (!online) {
      if (changed) this.recoveryPauseRevision++;
      this.clearRetry();
      if (this.recovery && this.windowOpen) {
        this.windowOpen = false; this.abort?.abort();
        this.schoolPreparation = this.settleSchoolWindow(this.epoch);
      }
      if (this.snapshot.phase === "ready") this.update({ ...this.snapshot, offline: true, verifying: false });
    } else if (changed) {
      // Recheck the backend immediately. An ambiguous submission still observes its cooldown.
      this.wakePending = true;
      this.resumePendingCheck();
    }
  }
  /** Runtime API observations share the same server/session-first recovery path. */
  async schoolDisconnected(): Promise<void> {
    if (!this.dependencies.tokens.record || this.snapshot.phase !== "ready") return;
    await this.checkConnections({ force: true });
  }
  async disableAutomaticLogin(): Promise<void> {
    // Block before awaiting native deletion: consent reads and late exchanges lose authority.
    this.automaticDisabled = true;
    this.credentialConsentRevision++;
    const epoch = this.next();
    this.windowOpen = false;
    this.update({ ...this.snapshot, verifying: false });
    if (!this.dependencies.school.forgetSavedAccount) throw new Error("本机自动登录设置暂不可用，请重试。");
    await this.dependencies.school.forgetSavedAccount();
    if (epoch === this.epoch) {
      // Deletion cancels the old attempt, but later Cookie-only recovery needs no
      // password consent. Native deletion/close has completed before reopening it.
      this.automaticDisabled = false;
      const record = this.dependencies.tokens.record;
      if (record) {
        this.clearRecovery(record.owner);
        this.update({ phase: "ready", session: record.session });
      }
    }
  }
  setAppActive(active: boolean | null | undefined): void {
    const previous = this.appActive;
    this.appActive = active;
    if (!active && previous === true) this.recoveryPauseRevision++;
    if (!active) this.clearRetry();
    if (!active && this.recovery && this.automatic && this.windowOpen) {
      this.windowOpen = false;
      this.abort?.abort();
      this.schoolPreparation = this.settleSchoolWindow(this.epoch);
    }
    if (active === null && !this.recovery && this.snapshot.phase === "ready"
        && this.snapshot.verifying && this.lastCheck?.success === false) {
      this.update({ ...this.snapshot, verifying: false, schoolSyncUnavailable: true });
    }
    // The native initial-state result may arrive after an otherwise finished check.
    if (active && this.lastCheck) {
      if (previous === false && (this.recovery || this.checking)) this.wakePending = true;
      this.resumePendingCheck();
      void this.checkConnections({ force: previous === null || previous === false });
    }
  }
  async refreshAccess(): Promise<boolean> {
    if (this.rotation) return this.rotation;
    const run = this.rotate(); this.rotation = run;
    try { return await run; } finally { if (this.rotation === run) this.rotation = undefined; }
  }
  private async rotate(): Promise<boolean> {
    const { tokens, request, apiBase } = this.dependencies;
    if (!tokens.record || !apiBase) return false;
    const epoch = this.epoch; const refresh = tokens.record.refresh_token;
    const current = () => epoch === this.epoch && tokens.record?.refresh_token === refresh;
    const pending = await tokens.beginRotation("refresh");
    if (!current()) return false;
    try {
      const bundle = await request<TokenBundle>("/auth/mobile/refresh", { method: "POST", body: JSON.stringify({ refresh_token: refresh, request_id: pending.request_id }) }, null);
      if (!current()) return false;
      return await tokens.authenticateBundle(bundle, apiBase, current);
    } catch (error) {
      if (current() && unauthorized(error)) await this.expired("设备登录已到期或被撤销，请重新登录。");
      throw error;
    }
  }
  private async upgrade(epoch: number): Promise<boolean> {
    const { tokens, request, apiBase } = this.dependencies;
    if (!apiBase || tokens.record || !tokens.value) return false;
    const token = tokens.value; const pending = await tokens.beginRotation("upgrade");
    const current = () => epoch === this.epoch && tokens.value === token;
    if (!current()) return false;
    let bundle: TokenBundle;
    try { bundle = await request<TokenBundle>("/auth/mobile/upgrade", { method: "POST", body: JSON.stringify({ request_id: pending.request_id }) }, token); }
    catch (error) { if (error && typeof error === "object" && "status" in error && error.status === 404) return false; throw error; }
    if (!current()) return false;
    return tokens.authenticateBundle(bundle, apiBase, current);
  }
  async checkConnections(options: { force?: boolean } = {}): Promise<void> {
    if (this.windowOpen || this.recovery) return;
    if (!["ready", "booting", "login"].includes(this.snapshot.phase)) return;
    if (this.checking) return this.checking;
    const run = Promise.resolve().then(() => this.checkOnline(!!options.force)); this.checking = run;
    try { await run; } finally {
      if (this.checking === run) this.checking = undefined;
      this.resumePendingCheck();
    }
  }
  waitForConnectionCheck(signal?: AbortSignal): Promise<void> {
    const pending = this.checking;
    if (signal?.aborted) return Promise.reject(new DOMException("已取消请求", "AbortError"));
    if (!pending) return Promise.resolve();
    if (!signal) return pending;
    return new Promise<void>((resolve, reject) => {
      const cancel = () => { signal.removeEventListener("abort", cancel); reject(new DOMException("已取消请求", "AbortError")); };
      signal.addEventListener("abort", cancel, { once: true });
      pending.then(resolve, reject).finally(() => signal.removeEventListener("abort", cancel));
    });
  }
  private async checkOnline(force: boolean): Promise<void> {
    const { tokens, request } = this.dependencies; if (!tokens.record) return;
    const epoch = this.epoch;
    const owner = tokens.record.owner;
    if (!this.networkOnline) {
      this.update(tokens.record.offline_expires_at > Date.now() / 1000
        ? { phase: "ready", session: tokens.record.session, offline: true, verifying: false }
        : { phase: "login", error: "本机身份验证已过期，请联网后重试。" });
      return;
    }
    if (this.appActive === false) return;
    const networkRevision = this.networkRevision;
    const current = () => epoch === this.epoch && tokens.record?.owner === owner && networkRevision === this.networkRevision;
    let checkingSchool = false;
    let renewalAttempted = false;
    const renewAccess = () => { renewalAttempted = true; return this.refreshAccess(); };
    const authenticatedRequest = async (path: string, init: RequestInit = {}): Promise<SessionPayload | undefined> => {
      const token = tokens.value;
      try { return await request<SessionPayload>(path, init, token); }
      catch (error) {
        if (!unauthorized(error) || !current()) throw error;
        // Reuse a concurrent rotation, or spend this recovery's one renewal attempt.
        if (token === tokens.value) {
          if (renewalAttempted) throw error;
          await renewAccess();
        }
        if (!current()) return;
        return request<SessionPayload>(path, init, tokens.value);
      }
    };
    try {
      // Device credentials must renew even when school probing is throttled.
      if (tokens.record.pending_request || tokens.record.expires_at <= Date.now() / 1000 + 30) await renewAccess();
      if (!current()) return;
      const previous = this.lastCheck;
      if (!force && previous?.owner === owner && previous.apiBase === this.dependencies.apiBase
          && Date.now() - previous.finishedAt < (previous.success ? 300_000 : 30_000)) {
        if (!previous.success && !this.snapshot.offline && !this.snapshot.schoolSyncUnavailable
            && this.snapshot.session?.connections?.jw.status === "reconnect_required") this.restoreSchoolOnce(owner, epoch);
        return;
      }
      let session = await authenticatedRequest("/auth/mobile/session");
      if (!current() || !session) return;
      await tokens.updateSession(session);
      if (!current()) return;
      this.update({ phase: "ready", session, verifying: true });
      checkingSchool = true;
      session = await authenticatedRequest("/auth/mobile/connections/check", { method: "POST", body: "{}" });
      if (!current() || !session) return;
      await tokens.updateSession(session);
      if (current()) {
        this.lastCheck = { owner, apiBase: this.dependencies.apiBase, finishedAt: Date.now(), success: !!session.jw_session };
        if (session.jw_session) {
          this.clearRecovery(owner);
          this.update({ phase: "ready", session });
        } else {
          // Keep the existing restoring state until the local path is scheduled.
          this.update({ phase: "ready", session, verifying: true });
          const scheduled = session.connections?.jw.status === "reconnect_required" && this.restoreSchoolOnce(owner, epoch);
          if (!scheduled) {
            const waitingForActivity = !!this.dependencies.school.recover && !this.interactionRequired.has(owner)
              && session.connections?.jw.status === "reconnect_required" && this.appActive !== true && this.appActive !== null;
            this.update({ phase: "ready", session, verifying: waitingForActivity,
              error: this.interactionRequired.get(owner),
              schoolSyncUnavailable: ((this.recoveryAttempts.get(owner)?.count ?? 0) > 0 && !this.interactionRequired.has(owner))
                || (!!this.dependencies.school.recover && this.appActive === null) });
          }
        }
      }
    } catch (error) {
      if (!current()) return;
      if (unauthorized(error)) { await this.expired(); return; }
      this.lastCheck = { owner, apiBase: this.dependencies.apiBase, finishedAt: Date.now(), success: false };
      const record = tokens.record;
      const code = error && typeof error === "object" && "code" in error ? error.code : undefined;
      // The backend's school probe can fail before checking the local profile.
      // A fresh school session from this phone can still be accepted by authorize.
      if (checkingSchool && code === "SCHOOL_UNAVAILABLE" && record) {
        this.update({ phase: "ready", session: record.session, schoolSyncUnavailable: true,
          error: this.interactionRequired.get(owner) ?? "学校暂时无法同步，显示上次数据。" });
        this.restoreSchoolOnce(owner, epoch);
        return;
      }
      // A metadata/refresh 5xx is a service failure, not evidence that this
      // device lost its network. Keep the same classification at every stage.
      const offline = code === "OFFLINE" || code === "NETWORK_ERROR";
      if (record && record.offline_expires_at > Date.now() / 1000) this.update({ phase: "ready", session: record.session, offline,
        schoolSyncUnavailable: !offline,
        error: offline ? "暂时无法同步，显示本机保存的数据。"
          : checkingSchool ? "学校暂时无法同步，显示上次数据。" : "连接服务暂时不可用，显示本机保存的数据。" });
      else this.update({ phase: "login", error: "本机身份验证已过期，请联网后重试。" });
    }
  }

  private restoreSchoolOnce(owner: string, epoch: number): boolean {
    const { school, tokens } = this.dependencies;
    const current = () => epoch === this.epoch && tokens.record?.owner === owner
      && this.snapshot.phase === "ready" && !this.windowOpen && this.appActive === true && this.networkOnline;
    const attempts = this.recoveryAttempts.get(owner);
    if (!school.recover || this.recovery || this.automaticDisabled || this.interactionRequired.has(owner) || !current()) return false;
    if (attempts && Date.now() < attempts.nextAt) {
      this.scheduleRecoveryCheck(epoch, attempts.nextAt);
      return false;
    }
    this.clearRetry();
    this.update({ phase: "ready", session: this.snapshot.session, verifying: true });
    // Schedule after installing the single-flight marker, including instant native results.
    const run = Promise.resolve().then(() => this.recoverSchool(owner, epoch));
    this.recovery = run;
    void run.finally(() => {
      if (this.recovery === run) this.recovery = undefined;
      this.resumePendingCheck();
    });
    return true;
  }

  private async recoverSchool(owner: string, epoch: number): Promise<void> {
    const { school, tokens } = this.dependencies;
    const current = () => epoch === this.epoch && tokens.record?.owner === owner;
    const pauseRevision = this.recoveryPauseRevision;
    const count = (this.recoveryAttempts.get(owner)?.count ?? 0) + 1;
    try {
      // Startup/foreground cleanup must finish before another native session begins.
      if (this.schoolPreparation && !await this.schoolPreparation && current()) {
        this.schoolPreparation = this.settleSchoolWindow(epoch);
        if (!await this.schoolPreparation) {
          if (current()) this.recoveryAttempts.set(owner, { count, nextAt: 0 });
          return;
        }
      }
      if (!current() || !this.appActive || !this.networkOnline || this.automaticDisabled) return;
      const expectedStudentId = tokens.record?.session.principal.id;
      if (!expectedStudentId || !school.recover) return;
      this.expectedStudentId = expectedStudentId;
      this.automatic = true;
      this.abort = new AbortController();
      this.windowOpen = true;
      this.recoveryAttempts.set(owner, { count, nextAt: 0 });
      const result = await school.recover({ expectedStudentId });
      if (!current()) return;
      // A known background cancellation before submission is not a failed login.
      if (result.outcome === "not_started" && !result.passwordSubmitted && pauseRevision !== this.recoveryPauseRevision) {
        if (count === 1) this.recoveryAttempts.delete(owner);
        else this.recoveryAttempts.set(owner, { count: count - 1, nextAt: Date.now() });
      }
      if (result.outcome === "interaction_required") {
        this.interactionRequired.set(owner, "请打开学校验证完成登录、验证码或账号密码确认。");
      }
      if (result.outcome === "landed" && this.appActive && this.networkOnline && this.windowOpen) {
        this.landedUrl = JW;
        await this.exchange();
      } else {
        this.windowOpen = false; // Native non-success results have already closed their session.
        this.lastCheck = { owner, apiBase: this.dependencies.apiBase, finishedAt: Date.now(), success: false };
        const session = this.snapshot.session;
        const interaction = result.outcome === "interaction_required";
        this.update({ phase: "ready", session: interaction && session ? { ...session, jw_session: false } : session, verifying: true,
          schoolSyncUnavailable: !interaction, error: interaction ? undefined : "学校暂时无法同步，将自动重试。" });
      }
    } catch (error) {
      if (!current()) return;
      const code = error && typeof error === "object" && "code" in error ? error.code : undefined;
      const interaction = code === "SCHOOL_IDENTITY_MISMATCH";
      if (interaction) this.interactionRequired.set(owner, message(error));
      this.lastCheck = { owner, apiBase: this.dependencies.apiBase, finishedAt: Date.now(), success: false };
      this.update({ phase: "ready", session: this.snapshot.session, verifying: true, schoolSyncUnavailable: !interaction,
        error: interaction ? message(error) : "学校暂时无法同步，本机数据仍可查看。" });
    } finally {
      if (current()) {
        if (this.windowOpen) await this.settleSchoolWindow(epoch);
        else if (this.schoolPreparation) await this.schoolPreparation;
        if (current()) {
          this.windowOpen = false;
          this.pending = false;
          this.automatic = false;
          this.recovery = undefined;
          const attempts = this.recoveryAttempts.get(owner);
          if (attempts?.nextAt === 0 && this.lastCheck?.success === false && !this.interactionRequired.has(owner)) {
            attempts.nextAt = Date.now() + Math.min(300_000, 30_000 * 2 ** Math.min(attempts.count - 1, 4));
            this.scheduleRecoveryCheck(epoch, attempts.nextAt);
          }
          this.update({ ...this.snapshot, verifying: false, offline: !this.networkOnline || this.snapshot.offline,
            error: this.interactionRequired.get(owner) ?? this.snapshot.error });
        }
      }
    }
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private update(snapshot: LoginSnapshot): void {
    const owner = this.dependencies.tokens.record?.owner;
    const stopped = this.automaticDisabled || (!!owner && this.interactionRequired.has(owner));
    this.snapshot = { ...snapshot, schoolLoginError: this.schoolLoginError,
      schoolRecoveryStopped: snapshot.phase === "ready" && !snapshot.verifying && !snapshot.session?.jw_session && stopped };
    this.listeners.forEach((listener) => listener());
  }
  private next(): number {
    this.clearRetry(); this.wakePending = false;
    // A superseded native operation may have submitted just before its close.
    if (this.recovery && this.automatic && this.dependencies.tokens.record) {
      const owner = this.dependencies.tokens.record.owner;
      const attempts = this.recoveryAttempts.get(owner);
      if (attempts?.nextAt === 0) attempts.nextAt = Date.now() + 30_000;
    }
    this.epoch += 1;
    this.abort?.abort();
    this.abort = new AbortController();
    this.pending = false;
    this.checking = undefined; this.rotation = undefined; this.recovery = undefined;
    this.lastCheck = undefined;
    return this.epoch;
  }
  private async error(error: unknown, epoch: number): Promise<void> {
    if (epoch !== this.epoch) return;
    this.update(this.dependencies.tokens.record ? { phase: "ready", session: this.dependencies.tokens.record.session, error: message(error) } : { phase: "login", error: message(error) });
    if (this.windowOpen) {
      await this.dependencies.school.showStatus({ state: "error", message: message(error) }).catch(() => {});
    }
  }

  private async settleSchoolWindow(epoch: number, clear = false): Promise<boolean> {
    try {
      if (clear) await this.dependencies.school.cleanup();
      else await this.dependencies.school.close();
      if (epoch === this.epoch && this.schoolLoginError) {
        this.schoolLoginError = undefined;
        this.update(this.snapshot);
      }
      return true;
    } catch (error) {
      if (epoch === this.epoch) {
        const requiresUpdate = !!error && typeof error === "object" && "code" in error && error.code === "WEBVIEW_UPDATE_REQUIRED";
        this.schoolLoginError = requiresUpdate
          ? "请更新 Android System WebView（或 Chrome）后重新检查；学校登录暂不可用，仍可匿名体验或使用已有会话。"
          : clear ? "学校登录数据尚未清理完成，请重试退出后再登录。仍可匿名体验或使用已有会话。"
          : "学校浏览器暂未准备好，请重新检查后再连接。仍可匿名体验或使用已有会话。";
        this.update(this.snapshot);
      }
      return false;
    }
  }

  async initialize(): Promise<void> {
    const epoch = this.next();
    this.windowOpen = false;
    this.landedUrl = null;
    this.update({ phase: "booting" });
    try {
      // Protected account recovery is independent of the school WebView lifecycle.
      const preparing = this.settleSchoolWindow(epoch);
      this.schoolPreparation = preparing;
      const token = await this.dependencies.tokens.restore(this.dependencies.apiBase);
      // Storage can finish after logout, cancellation or a newer login starts.
      // Its result must not publish a ready screen or schedule another check.
      if (epoch !== this.epoch) return;
      if (this.dependencies.tokens.record) {
        const record = this.dependencies.tokens.record;
        if (record.offline_expires_at > Date.now() / 1000) this.update({ phase: "ready", session: record.session, verifying: true });
        await this.checkConnections();
        await preparing;
        return;
      }
      await preparing;
      if (epoch !== this.epoch) return;
      if (!token) { this.update({ phase: "login" }); return; }
      if (this.dependencies.apiBase && await this.upgrade(epoch)) {
        if (epoch === this.epoch) this.update({ phase: "ready", session: this.dependencies.tokens.record!.session });
        return;
      }
      const session = await this.dependencies.request<SessionPayload>("/auth/session", { signal: this.abort?.signal }, token);
      if (epoch !== this.epoch) return;
      if (!session.principal.authenticated || !session.jw_session) {
        await this.dependencies.tokens.clear();
        if (epoch !== this.epoch) return;
        this.update({ phase: "login", error: "教务连接已过期，请重新登录。" });
        return;
      }
      this.update({ phase: "ready", session });
    } catch (error) {
      if (epoch !== this.epoch) return;
      if (unauthorized(error)) await this.dependencies.tokens.clear();
      await this.error(error, epoch);
    }
  }

  async start(options: { automatic?: boolean } = {}): Promise<void> {
    if (this.schoolLoginError) return;
    const replacingRecovery = !!this.recovery;
    if (["opening", "authorizing", "welcome"].includes(this.snapshot.phase) || (!replacingRecovery && this.windowOpen)) return;
    this.expectedStudentId = this.dependencies.tokens.record?.session.principal.id ?? undefined;
    const epoch = this.next();
    this.automatic = !!options.automatic;
    this.landedUrl = null;
    this.update({ phase: "opening" });
    try {
      if (replacingRecovery) {
        this.windowOpen = false;
        const closed = await this.settleSchoolWindow(epoch);
        if (epoch !== this.epoch) return;
        if (!closed) {
          const record = this.dependencies.tokens.record;
          this.update(record ? { phase: "ready", session: record.session, schoolSyncUnavailable: true } : { phase: "login" });
          return;
        }
      }
      const owner = this.dependencies.tokens.record?.owner;
      const allowAutoSubmit = !this.automaticDisabled && (owner
        ? !this.interactionRequired.has(owner) && !this.manualAutoAttempted.has(owner)
          && !(Date.now() < (this.recoveryAttempts.get(owner)?.nextAt ?? 0))
        : !this.unownedManualAttempted);
      // Reserve before crossing the bridge: cancellation can lose the submit outcome.
      // Reopening a challenged/failed window may fill, but cannot submit again.
      if (allowAutoSubmit) {
        if (owner) this.manualAutoAttempted.add(owner);
        else this.unownedManualAttempted = true;
      }
      await this.dependencies.school.open({ automatic: this.automatic, allowAutoSubmit, expectedStudentId: this.expectedStudentId });
      if (epoch !== this.epoch) return;
      this.windowOpen = true;
      if (this.landedUrl) await this.exchange();
    } catch (error) { await this.error(error, epoch); }
  }

  async handleLanded(event: { url?: string }): Promise<void> {
    if (this.automatic || (!this.windowOpen && this.snapshot.phase !== "opening") || this.pending) return;
    try {
      const url = new URL(event.url || "");
      if (url.protocol !== "https:" || url.hostname !== "jw.ustc.edu.cn" || url.port || url.username || url.password) return;
      const path = decodeURIComponent(url.pathname).toLowerCase();
      if (path.includes("ucas-sso/login") || /^\/(?:cas\/)?login\/?$/.test(path)) return;
      this.landedUrl = url.href;
    } catch { return; }
    if (this.windowOpen) await this.exchange();
  }
  async retry(): Promise<void> {
    if (this.windowOpen && this.landedUrl) await this.exchange();
    else await this.start();
  }
  private async exchange(): Promise<void> {
    if (this.pending) return;
    const epoch = this.epoch;
    const automatic = this.automatic;
    const consentRevision = this.credentialConsentRevision;
    const current = () => epoch === this.epoch && this.windowOpen && (!automatic || (this.appActive === true && this.networkOnline && !this.automaticDisabled));
    const { school, cookies, tokens, request } = this.dependencies;
    const owner = tokens.record?.owner;
    // A verified same-account write survives school-window cancellation. Explicit
    // logout still invalidates it through TokenStore's own revision and cleared owner.
    const commitCurrent = automatic ? () => tokens.record?.owner === owner && !this.automaticDisabled
      && consentRevision === this.credentialConsentRevision : current;
    this.pending = true;
    this.update(automatic ? { phase: "ready", session: tokens.record?.session, verifying: true } : { phase: "authorizing" });
    let issued: string | null = null;
    let committed = false;
    try {
      await school.showStatus({ state: "loading", message: "正在安全连接教务…" });
      const [sso, jw] = await Promise.all([cookies.getCookies({ url: SSO }), cookies.getCookies({ url: JW })]);
      if (!current()) return;
      if (!sso.SOURCEID_TGC?.trim()) throw Object.assign(new Error("尚未取得统一认证会话，请在学校页面完成登录后重试。"), { code: "SCHOOL_SESSION_REQUIRED" });
      const selected = [["id.ustc.edu.cn", sso], ["jw.ustc.edu.cn", jw]] as const;
      const payload = selected.flatMap(([domain, entries]) => Object.entries(entries)
        .filter(([name, value]) => allowed[domain].includes(name) && value.trim())
        .map(([name, value]) => ({ domain, name, value, path: "/" })));
      const pkce = await (this.dependencies.pkce ?? createPkce)();
      if (!current()) return;
      const grant = await request<{ code: string }>("/auth/mobile/authorize", {
        method: "POST", signal: this.abort?.signal,
        body: JSON.stringify({ cookies: payload, code_challenge: pkce.challenge, code_challenge_method: "S256" }),
      }, null);
      if (!current()) return;
      const result = await request<TokenBundle>("/auth/mobile/exchange", {
        method: "POST", signal: this.abort?.signal, body: JSON.stringify({ code: grant.code, code_verifier: pkce.verifier, ...(this.dependencies.apiBase ? { session_version: 2 } : {}) }),
      }, null);
      issued = result.access_token;
      if (!current()) return;
      const session = result.session_version === 2 ? result.session : await request<SessionPayload>("/auth/session", { signal: this.abort?.signal }, issued);
      if (!current()) return;
      if (!session.principal.authenticated || !session.jw_session || !session.jw_identity?.name || !session.jw_identity.student_id) {
        throw Object.assign(new Error("未能验证真实教务身份，请在学校页面重新登录。"), { code: "SCHOOL_IDENTITY_REQUIRED" });
      }
      if (this.expectedStudentId && session.jw_identity.student_id !== this.expectedStudentId) {
        throw Object.assign(new Error("学校账号与当前账号不一致。如需切换账号，请先退出登录。"), { code: "SCHOOL_IDENTITY_MISMATCH" });
      }
      const stored = result.session_version === 2 && this.dependencies.apiBase ? await tokens.authenticateBundle(result, this.dependencies.apiBase, commitCurrent, automatic) : await tokens.authenticate(issued, commitCurrent);
      if (!stored || !commitCurrent()) return;
      committed = true;
      if (epoch !== this.epoch) return;
      if (automatic && owner) {
        this.clearRecovery(owner);
        this.lastCheck = { owner, apiBase: this.dependencies.apiBase, finishedAt: Date.now(), success: true };
      }
      this.update(automatic ? { phase: "ready", session, verifying: true } : { phase: "welcome", session });
      if (!current()) return;
      // Only this backend-verified success can confirm native credential storage.
      // Failure to show/save the native status must not discard a valid app login.
      await school.showStatus({ state: "success", message: `✅ 欢迎，${session.jw_identity.name}`, verifiedStudentId: session.jw_identity.student_id }).catch(() => {});
      if (!automatic) await (this.dependencies.delay ?? ((ms) => new Promise<void>((resolve) => setTimeout(resolve, ms))))(2000);
      if (!current()) return;
      await school.close();
      if (epoch !== this.epoch) return;
      this.windowOpen = false;
      issued = null;
      if (tokens.record) this.clearRecovery(tokens.record.owner);
      if (!automatic) this.automaticDisabled = false;
      this.unownedManualAttempted = false;
      this.update({ phase: "ready", session });
    } catch (error) {
      if (!committed && issued && tokens.value === issued) await tokens.clear();
      if (automatic && !committed) throw error;
      await this.error(error, epoch);
    } finally {
      // A token returned after cancellation must also be revoked when reachable.
      if (issued && (!committed || tokens.value !== issued)) await request("/auth/logout", { method: "POST", body: "{}" }, issued).catch(() => {});
      if (epoch === this.epoch) this.pending = false;
    }
  }

  async cancel(): Promise<void> {
    if (this.automaticDisabled && this.snapshot.phase === "ready") return;
    const hadWelcome = this.snapshot.phase === "welcome";
    const epoch = this.next();
    this.windowOpen = false;
    this.landedUrl = null;
    this.update({ phase: "booting" });
    try {
      if (hadWelcome && !this.expectedStudentId) await this.dependencies.tokens.clear();
      await this.settleSchoolWindow(epoch);
      if (epoch === this.epoch) this.update(this.dependencies.tokens.record ? { phase: "ready", session: this.dependencies.tokens.record.session } : { phase: "login" });
    } catch (error) { await this.error(error, epoch); }
  }

  async anonymous(): Promise<void> {
    const epoch = this.next();
    this.update({ phase: "booting" });
    try {
      await this.settleSchoolWindow(epoch);
      if (epoch !== this.epoch) return;
      const result = await this.dependencies.request<{ access_token: string }>("/auth/mobile/bootstrap", { method: "POST", body: "{}", signal: this.abort?.signal }, null);
      if (epoch !== this.epoch) return;
      const session = await this.dependencies.request<SessionPayload>("/auth/session", { signal: this.abort?.signal }, result.access_token);
      if (epoch !== this.epoch) return;
      if (!await this.dependencies.tokens.anonymous(result.access_token, () => epoch === this.epoch)) return;
      this.update({ phase: "ready", session });
    } catch (error) { await this.error(error, epoch); }
  }

  async logout(): Promise<void> {
    const epoch = this.next();
    this.windowOpen = false;
    this.landedUrl = null;
    const token = this.dependencies.tokens.value;
    this.update({ phase: "booting" });
    const results = await Promise.allSettled([this.dependencies.tokens.clear(), this.settleSchoolWindow(epoch, true)]);
    if (epoch === this.epoch) this.update({ phase: "login" });
    let remoteConfirmed = !token;
    for (const path of ["/auth/sso_cookie", "/auth/logout"]) {
      if (!token) break;
      try {
        await this.dependencies.request(path, { method: path.endsWith("sso_cookie") ? "DELETE" : "POST", body: "{}" }, token);
        remoteConfirmed = true;
      } catch { /* A 401 alone does not confirm that the device was revoked. */ }
    }
    const errors = [
      ...(results.some((r) => r.status === "rejected") ? ["设备凭据清理未完成，请重试退出。"] : []),
      ...(!remoteConfirmed ? ["本机已退出；服务器撤销尚未确认，远程凭据将按有效期到期。"] : []),
    ];
    if (epoch === this.epoch) this.update({ phase: "login", error: errors.join(" ") || undefined });
  }

  async expired(reason = "登录已过期，请重新登录。"): Promise<void> {
    const epoch = this.next();
    this.windowOpen = false;
    this.landedUrl = null;
    try {
      await Promise.all([this.dependencies.tokens.clear(), this.settleSchoolWindow(epoch)]);
      if (epoch === this.epoch) this.update({ phase: "login", error: reason });
    } catch { await this.error(new Error("登录已过期，安全凭据清理失败，请重启后重新登录。"), epoch); }
  }
}
