import { Capacitor, CapacitorCookies, registerPlugin, type PluginListenerHandle } from "@capacitor/core";
import { App as CapacitorApp } from "@capacitor/app";
import { Network } from "@capacitor/network";
import type { MobileLoginController, SchoolLoginBridge, SchoolSavedAccountState } from "../../../mobile/src/login/controller";
import { MobileTokenStore, type SecureTokenBridge } from "../../../mobile/src/login/token";
import { mobileDeepLinkPath, resolveMobileApiBase } from "./mobileConfig";
import { publishAppActivity } from "./appActivity";

import type { PersonalDataBridge } from "../../../mobile/src/login/personal-data";

export const PersonalData = registerPlugin<PersonalDataBridge>("PersonalData");

interface SchoolPlugin extends SchoolLoginBridge {
  savedAccount(): Promise<SchoolSavedAccountState>;
  forgetSavedAccount(): Promise<void>;
  addListener(event: "landed", listener: (payload: { url: string }) => void): Promise<PluginListenerHandle>;
  addListener(event: "cancelled" | "retry", listener: () => void): Promise<PluginListenerHandle>;
}
export const SchoolLogin = registerPlugin<SchoolPlugin>("SchoolLogin");
const SecureToken = registerPlugin<SecureTokenBridge>("SecureToken");
export const mobileTokens = new MobileTokenStore(SecureToken);
export const schoolCookies = CapacitorCookies;
export const isNativeMobile = (): boolean => Capacitor.isNativePlatform();
export const isAndroidMobile = (): boolean => Capacitor.isNativePlatform() && Capacitor.getPlatform() === "android";
export const mobileApiBase = (): string => resolveMobileApiBase(import.meta.env.VITE_MOBILE_API_BASE, import.meta.env.MODE, import.meta.env.VITE_MOBILE_DEBUG);
let connected = true;
export const isMobileOnline = (): boolean => connected;

export async function attachMobileLifecycle(
  controller: MobileLoginController,
  onNetwork: (online: boolean) => void,
  navigate: (path: string) => void,
): Promise<() => void> {
  const handles: PluginListenerHandle[] = [];
  let disposed = false;
  let activityRevision = 0;
  let networkRevision = 0;
  let connectionMonitor: ReturnType<typeof setInterval> | undefined;
  let stateRead: Promise<void> | undefined;
  let stateTimeout: ReturnType<typeof setTimeout> | undefined;
  const readNativeActivity = (retry = false): Promise<void> => {
    if (disposed || stateRead) return stateRead ?? Promise.resolve();
    const revision = activityRevision;
    const run = (async () => {
      for (let attempt = 0; attempt < (retry ? 2 : 1); attempt++) {
        try {
          const { isActive } = await Promise.race([
            CapacitorApp.getState(),
            new Promise<never>((_, reject) => { stateTimeout = setTimeout(() => reject(new Error("Native activity unavailable")), 2000); }),
          ]);
          if (!disposed && activityRevision === revision) {
            controller.setAppActive?.(isActive);
            publishAppActivity(isActive);
          }
          return;
        } catch {
          if (disposed || activityRevision !== revision) return;
        } finally {
          clearTimeout(stateTimeout); stateTimeout = undefined;
        }
      }
      if (retry && !disposed && activityRevision === revision) controller.setAppActive?.(null);
    })();
    stateRead = run;
    void run.finally(() => { if (stateRead === run) stateRead = undefined; });
    return run;
  };
  // Visibility is a wake-up hint only: a WebView can remain visible in the background.
  const recheckActivity = () => { void readNativeActivity(); };
  const removeActivityFallback = () => {
    clearInterval(connectionMonitor);
    clearTimeout(stateTimeout);
    window.removeEventListener("focus", recheckActivity);
    document.removeEventListener("visibilitychange", recheckActivity);
  };
  controller.setAppActive?.(undefined);
  try {
    handles.push(await SchoolLogin.addListener("landed", (event) => { void controller.handleLanded(event); }));
    handles.push(await SchoolLogin.addListener("cancelled", () => { void controller.cancel(); }));
    handles.push(await SchoolLogin.addListener("retry", () => { void controller.retry(); }));
    handles.push(await Network.addListener("networkStatusChange", (status) => {
      if (disposed) return;
      networkRevision++;
      connected = status.connected;
      controller.setNetworkOnline?.(connected, status.connectionType);
      onNetwork(connected);
    }));
    handles.push(await CapacitorApp.addListener("appStateChange", ({ isActive }) => {
      if (disposed) return;
      activityRevision++;
      controller.setAppActive?.(isActive);
      publishAppActivity(isActive);
      if (isActive) void controller.checkConnections?.();
    }));
    window.addEventListener("focus", recheckActivity);
    document.addEventListener("visibilitychange", recheckActivity);
    // One bounded retry repairs a transient initial bridge failure without blocking startup.
    void readNativeActivity(true);
    handles.push(await CapacitorApp.addListener("appUrlOpen", ({ url }) => {
      const path = mobileDeepLinkPath(url);
      if (path !== null) navigate(path);
    }));
    handles.push(await CapacitorApp.addListener("backButton", () => {
      const dialogs = Array.from(document.querySelectorAll<HTMLElement>(
        '[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]',
      ));
      const dialog = dialogs.length ? dialogs[dialogs.length - 1] : undefined;
      if (dialog) {
        // Radix routes Escape to its topmost layer and restores trigger focus.
        // A dialog may veto dismissal; either way this Back press is consumed.
        const focused = document.activeElement;
        const target = focused && dialog.contains(focused) ? focused : dialog;
        target.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true }));
        return;
      }
      if (["opening", "authorizing", "welcome"].includes(controller.snapshot.phase)) void controller.cancel();
      else if (window.location.pathname !== "/") navigate("/");
      else void CapacitorApp.minimizeApp();
    }));
    const initialNetworkRevision = networkRevision;
    const initialNetwork = await Network.getStatus();
    if (initialNetworkRevision === networkRevision) {
      connected = initialNetwork.connected;
      controller.setNetworkOnline?.(connected, initialNetwork.connectionType);
    }
    onNetwork(connected);
    // App-wide observation: no workspace visit is needed. The controller owns
    // foreground, cooldown, retry and single-flight decisions.
    connectionMonitor = setInterval(() => { if (!disposed) void controller.checkConnections?.(); }, 60_000);
    const launch = await CapacitorApp.getLaunchUrl();
    if (launch) {
      const path = mobileDeepLinkPath(launch.url);
      if (path !== null) navigate(path);
    }
    return () => {
      if (disposed) return;
      disposed = true;
      removeActivityFallback();
      controller.setAppActive?.(false);
      handles.forEach((handle) => { void handle.remove(); });
    };
  } catch (error) {
    disposed = true;
    removeActivityFallback();
    await Promise.allSettled(handles.map((handle) => handle.remove()));
    throw error;
  }
}
