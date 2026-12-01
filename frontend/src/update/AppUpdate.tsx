import { Capacitor, registerPlugin, type PluginListenerHandle } from "@capacitor/core";
import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import "./app-update.css";

type AppInfo = { versionName: string; versionCode: number };
type LatestUpdate = AppInfo & {
  apkUrl: string;
  fileName: string;
  sha256: string;
  size: number;
  publishedAt: string;
  releaseNotes: string[];
};
type CheckResult = { current: AppInfo; latest: LatestUpdate; updateAvailable: boolean };
type InstallStatus = "permissionRequired" | "installerLaunched";
type Activity = "idle" | "checking" | "latest" | "downloading" | InstallStatus;

interface AppUpdatePlugin {
  getAppInfo(): Promise<AppInfo>;
  checkUpdate(): Promise<CheckResult>;
  downloadAndInstall(input: Pick<LatestUpdate, "apkUrl" | "sha256" | "versionCode">): Promise<{ status: InstallStatus }>;
  addListener(event: "downloadProgress", listener: (event: { versionCode: number; percent: number }) => void): Promise<PluginListenerHandle>;
  openInstallSettings(): Promise<void>;
  openExternalUrl(input: { url: string }): Promise<void>;
}

const native = registerPlugin<AppUpdatePlugin>("AppUpdate");
const filingUrl = "https://beian.miit.gov.cn/";
const isAndroid = () => Capacitor.isNativePlatform() && Capacitor.getPlatform() === "android";
const dismissalKey = (version: number) => `xiaowa.update.dismissed.${version}`;

function wasDismissed(version: number) {
  try { return localStorage.getItem(dismissalKey(version)) === "1"; }
  catch { return false; }
}

export function useAppUpdate(ready: boolean) {
  const enabled = isAndroid();
  const [current, setCurrent] = useState<AppInfo>();
  const [candidate, setCandidate] = useState<LatestUpdate>();
  const [notice, setNotice] = useState<number>();
  const [activity, setActivity] = useState<Activity>("idle");
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string>();
  const started = useRef(false);
  const installing = useRef(false);
  const manualCheck = useRef(false);
  const pendingCheck = useRef<Promise<CheckResult> | undefined>(undefined);

  const check = useCallback(async (manual: boolean) => {
    if (!enabled || installing.current || (manual && manualCheck.current)) return;
    if (manual) {
      manualCheck.current = true;
      setActivity("checking");
      setError(undefined);
    }
    try {
      const result = await (pendingCheck.current ??= native.checkUpdate());
      setCurrent(result.current);
      setCandidate(result.updateAvailable ? result.latest : undefined);
      if (!result.updateAvailable) setNotice(undefined);
      if (!manual && result.updateAvailable && !wasDismissed(result.latest.versionCode)) {
        setNotice(result.latest.versionCode);
      }
      if (manual) setActivity(result.updateAvailable ? "idle" : "latest");
    } catch {
      if (manual) {
        setActivity("idle");
        setError("检查更新失败，请确认网络后重试。");
      }
    } finally {
      pendingCheck.current = undefined;
      if (manual) manualCheck.current = false;
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled || !ready || started.current) return;
    started.current = true;
    void native.getAppInfo().then(setCurrent).catch(() => {});
    void check(false);
  }, [check, enabled, ready]);

  async function install() {
    if (!candidate || installing.current || pendingCheck.current) return;
    installing.current = true;
    const { apkUrl, sha256, versionCode } = candidate;
    setProgress(0);
    setError(undefined);
    setActivity("downloading");
    let listener: PluginListenerHandle | undefined;
    try {
      listener = await native.addListener("downloadProgress", (event) => {
        if (event.versionCode === versionCode) setProgress(Math.min(100, Math.max(0, event.percent)));
      });
      const result = await native.downloadAndInstall({ apkUrl, sha256, versionCode });
      setActivity(result.status);
    } catch {
      setActivity("idle");
      setError("下载、校验或打开安装器失败。请重试，也可使用浏览器下载。");
    } finally {
      installing.current = false;
      void listener?.remove().catch(() => {});
    }
  }

  function dismiss() {
    if (!candidate) return;
    setNotice(undefined);
    try { localStorage.setItem(dismissalKey(candidate.versionCode), "1"); } catch { /* Storage is optional. */ }
  }

  async function openSettings() {
    setError(undefined);
    try { await native.openInstallSettings(); }
    catch { setError("无法打开安装权限设置，可使用浏览器下载。"); }
  }

  async function openBrowser() {
    if (!candidate) return;
    setError(undefined);
    try { await native.openExternalUrl({ url: candidate.apkUrl }); }
    catch { setError("无法打开外部浏览器，请前往小蛙助手官网下载。"); }
  }

  return { enabled, current, candidate, showNotice: candidate !== undefined && notice === candidate.versionCode,
    activity, progress, error, check: () => check(true), install, dismiss, openSettings, openBrowser };
}

export type AppUpdateController = ReturnType<typeof useAppUpdate>;

function UpdateActions({ update, compact = false }: { update: AppUpdateController; compact?: boolean }) {
  const { activity, progress, error, candidate } = update;
  if (!candidate) return null;
  const downloading = activity === "downloading";
  const busy = downloading || activity === "checking";
  const needsPermission = activity === "permissionRequired";
  return <div className="app-update-actions">
    {downloading && <div className="app-update-progress">
      <label htmlFor={compact ? "notice-download" : "profile-download"}>{progress === 100 ? "安装包已校验" : `正在下载 ${progress}%`}</label>
      <progress id={compact ? "notice-download" : "profile-download"} max={100} value={progress} />
    </div>}
    {needsPermission && <p role="status">请在系统设置中允许小蛙助手安装未知应用，返回后点「继续安装」。</p>}
    {activity === "installerLaunched" && <p role="status">安装包已校验，请在系统安装器中确认更新。</p>}
    <div className="app-update-buttons">
      {needsPermission && <button type="button" className="profile-primary" onClick={() => void update.openSettings()}>打开安装权限设置</button>}
      {!downloading && <button type="button" className={needsPermission ? "profile-text-button" : "profile-primary"} disabled={busy} onClick={() => void update.install()}>{needsPermission ? "继续安装" : activity === "installerLaunched" ? "重新打开安装器" : "立即更新"}</button>}
      {(!compact || activity !== "idle" || error) && <button type="button" className="profile-text-button" disabled={busy} onClick={() => void update.openBrowser()}>浏览器下载</button>}
      {compact && <button type="button" className="profile-text-button" disabled={busy} onClick={update.dismiss}>暂不更新</button>}
    </div>
  </div>;
}

export function AppUpdateNotice({ update }: { update: AppUpdateController }) {
  if (!update.showNotice || !update.candidate) return null;
  return <aside className="inline-alert app-update-notice" aria-label="应用更新">
    <strong role="status">发现新版本 v{update.candidate.versionName}</strong>
    <UpdateActions update={update} compact />
    {update.error && <p role="status">{update.error}</p>}
  </aside>;
}

export function ProfileAppUpdate({ update }: { update: AppUpdateController }) {
  if (!update.enabled) return null;
  const { current, candidate, activity, error } = update;
  return <section className="profile-settings profile-app-update" aria-labelledby="profile-app-update">
    <h2 id="profile-app-update">版本与更新</h2>
    <div className="profile-app-update__version">
      <span>{current ? `当前版本 v${current.versionName}` : "当前版本暂不可用"}</span>
      <button type="button" className="profile-text-button" disabled={activity === "checking" || activity === "downloading"} onClick={() => void update.check()}>
        {activity === "checking" ? "正在检查…" : "检查更新"}
      </button>
    </div>
    {activity === "latest" && <p role="status">当前已是最新版本。</p>}
    {candidate && <div className="profile-app-update__release">
      <p><strong>发现新版本 v{candidate.versionName}</strong></p>
      {candidate.releaseNotes.length > 0 && <ul>{candidate.releaseNotes.map((note, index) => <li key={index}>{note}</li>)}</ul>}
      <UpdateActions update={update} />
    </div>}
    {error && <p role="status">{error}</p>}
  </section>;
}

export function AppFilingLink() {
  const [failed, setFailed] = useState(false);
  function openFiling(event: MouseEvent<HTMLAnchorElement>) {
    if (!isAndroid()) return;
    event.preventDefault();
    setFailed(false);
    void native.openExternalUrl({ url: filingUrl }).catch(() => setFailed(true));
  }
  return <footer className="profile-app-filing">
    <a href={filingUrl} target="_blank" rel="noopener noreferrer" onClick={openFiling}>湘ICP备2026051478号-2A</a>
    {failed && <p role="status">无法打开外部浏览器。</p>}
  </footer>;
}
