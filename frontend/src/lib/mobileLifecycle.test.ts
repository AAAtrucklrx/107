import { beforeEach, expect, test, vi } from "vitest";
import { createElement, useState } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as Dialog from "@radix-ui/react-dialog";
import { Sheet } from "../ui/Sheet";
const bridge = vi.hoisted(() => ({
  callbacks: new Map<string, (payload?: never) => void>(),
  removed: [] as string[],
  minimize: vi.fn(async () => {}),
  getState: vi.fn(async () => ({ isActive: true })),
  network: { connected: true },
  launch: undefined as { url: string } | undefined,
}));
vi.mock("@capacitor/core", () => ({
  Capacitor: { isNativePlatform: () => true }, CapacitorCookies: {},
  registerPlugin: () => ({ addListener: async (name: string, callback: (payload?: never) => void) => { bridge.callbacks.set(name, callback); return { remove: async () => { bridge.removed.push(name); } }; } }),
}));
vi.mock("@capacitor/app", () => ({ App: {
  addListener: async (name: string, callback: (payload?: never) => void) => { bridge.callbacks.set(name, callback); return { remove: async () => { bridge.removed.push(name); } }; },
  minimizeApp: bridge.minimize, getLaunchUrl: async () => bridge.launch, getState: bridge.getState,
} }));
vi.mock("@capacitor/network", () => ({ Network: {
  addListener: async (name: string, callback: (payload?: never) => void) => { bridge.callbacks.set(name, callback); return { remove: async () => { bridge.removed.push(name); } }; },
  getStatus: async () => bridge.network,
} }));
import { attachMobileLifecycle, isMobileOnline } from "./mobile";
import { APP_ACTIVITY_EVENT, publishAppActivity, readAppActive } from "./appActivity";
import { MobileLoginController } from "../../../mobile/src/login/controller";
import { MobileTokenStore } from "../../../mobile/src/login/token";
import type { SessionPayload } from "../types";
import { webcrypto } from "node:crypto";

beforeEach(() => { publishAppActivity(true); bridge.getState.mockReset().mockResolvedValue({ isActive: true }); bridge.callbacks.clear(); bridge.removed.length = 0; bridge.minimize.mockClear(); bridge.launch = undefined; bridge.network = { connected: true }; window.history.replaceState({}, "", "/"); });

async function disconnectedController() {
  vi.stubGlobal('crypto', webcrypto);
  const session: SessionPayload = {
    session_version: 2,
    principal: { id: 'SYNTHETIC_A', auth_mode: 'cas', authenticated: true, profile: { id: 'SYNTHETIC_A', name: '合成同学', major: '', grade: '' }, is_admin: false, review_namespace: null },
    capabilities: { public_chat: true, personal_academic: true, server_history: true, knowledge_review: false, production_publish: false },
    csrf_token: '', jw_session: false, jw_identity: { student_id: 'SYNTHETIC_A', name: '合成同学' },
    connections: { jw: { status: 'reconnect_required', checked_at: 1 }, young: { status: 'unknown', checked_at: null } },
  };
  let record: string | undefined;
  const tokens = new MobileTokenStore({ get: async () => ({ value: null, record }), set: async value => { record = value.record; }, remove: async () => { record = undefined; } });
  const now = Date.now() / 1000;
  await tokens.authenticateBundle({ session_version: 2, access_token: 'a'.repeat(43), refresh_token: 'r'.repeat(43), expires_at: now + 3600, expires_in: 3600,
    refresh_expires_at: now + 86400, refresh_idle_expires_at: now + 86400, offline_expires_at: now + 86400, session }, 'https://service.example/api/v1');
  let finish!: () => void;
  const school = { open: vi.fn(async () => {}), close: vi.fn(async () => {}), cleanup: vi.fn(async () => {}), showStatus: vi.fn(async () => {}),
    savedAccount: async () => ({ enabled: true }),
    recover: vi.fn(() => new Promise<{ outcome: 'interaction_required'; passwordSubmitted: boolean }>(resolve => { finish = () => resolve({ outcome: 'interaction_required', passwordSubmitted: false }); })) };
  const controller = new MobileLoginController({ tokens, school, cookies: { getCookies: async () => ({}) }, request: (async () => session) as never, apiBase: 'https://service.example/api/v1' });
  return { controller, school, finish: () => finish() };
}

test('startup keeps verification pending while initial native foreground state is unresolved', async () => {
  const h = await disconnectedController(); let resolveState!: (state: { isActive: boolean }) => void;
  bridge.getState.mockReturnValue(new Promise(resolve => { resolveState = resolve; }));
  const detach = await attachMobileLifecycle(h.controller, () => {}, () => {});
  try {
    await h.controller.initialize();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', verifying: true });
    expect(h.school.recover).not.toHaveBeenCalled();
    resolveState({ isActive: true });
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    h.finish(); await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
  } finally { detach(); }
});

test('two failed initial native reads end verification as unavailable and leave manual login usable', async () => {
  const h = await disconnectedController(); bridge.getState.mockRejectedValue(new Error('native unavailable'));
  const detach = await attachMobileLifecycle(h.controller, () => {}, () => {});
  try {
    await h.controller.initialize();
    await vi.waitFor(() => expect(bridge.getState).toHaveBeenCalledTimes(2));
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', schoolSyncUnavailable: true });
    expect(h.controller.snapshot.verifying).not.toBe(true);
    expect(h.school.recover).not.toHaveBeenCalled();
    await h.controller.start(); expect(h.school.open).toHaveBeenCalledOnce();
  } finally { detach(); }
});
test('hung initial native reads terminate after four seconds and a later foreground read can recover', async () => {
  const h = await disconnectedController(); bridge.getState.mockImplementation(() => new Promise(() => {}));
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  const detach = await attachMobileLifecycle(h.controller, () => {}, () => {});
  try {
    await h.controller.initialize();
    expect(h.controller.snapshot.verifying).toBe(true);
    await vi.advanceTimersByTimeAsync(3999);
    expect(h.controller.snapshot.verifying).toBe(true);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', verifying: false, schoolSyncUnavailable: true });
    expect(bridge.getState).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
    bridge.getState.mockResolvedValue({ isActive: true });
    window.dispatchEvent(new Event('focus'));
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    h.finish(); await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
  } finally { vi.useRealTimers(); detach(); }
});
test("native network, deep link and return events update only supported app state", async () => {
  const controller = { snapshot: { phase: "ready" }, handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn() };
  const online = vi.fn(); const navigate = vi.fn();
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, online, navigate);
  bridge.callbacks.get("networkStatusChange")?.({ connected: false } as never);
  expect(isMobileOnline()).toBe(false);
  expect(online).toHaveBeenLastCalledWith(false);
  bridge.callbacks.get("appUrlOpen")?.({ url: "xiaowo://app/academic" } as never);
  expect(navigate).toHaveBeenLastCalledWith("/academic");
  bridge.callbacks.get("appUrlOpen")?.({ url: "xiaowo://app/admin?access_token=test" } as never);
  expect(navigate).toHaveBeenCalledTimes(1);
  window.history.replaceState({}, "", "/academic");
  bridge.callbacks.get("backButton")?.();
  expect(navigate).toHaveBeenLastCalledWith("/");
  window.history.replaceState({}, "", "/");
  bridge.callbacks.get("backButton")?.();
  expect(bridge.minimize).toHaveBeenCalledOnce();
  detach();
  expect(bridge.removed.sort()).toEqual(["appStateChange", "appUrlOpen", "backButton", "cancelled", "landed", "networkStatusChange", "retry"]);
});
test("school events feed the controller and back cancels an active login", async () => {
  const controller = { snapshot: { phase: "authorizing" }, handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn() };
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
  bridge.callbacks.get("landed")?.({ url: "https://jw.ustc.edu.cn/home" } as never);
  expect(controller.handleLanded).toHaveBeenCalledWith({ url: "https://jw.ustc.edu.cn/home" });
  bridge.callbacks.get("retry")?.();
  expect(controller.retry).toHaveBeenCalledOnce();
  bridge.callbacks.get("backButton")?.();
  expect(controller.cancel).toHaveBeenCalledOnce();
  expect(bridge.minimize).not.toHaveBeenCalled();
  detach();
});

test("Android Back dismisses an open sheet with a focused input before navigating or minimizing", async () => {
  function Details() {
    const [open, setOpen] = useState(false);
    return createElement(Sheet, { title: "课程详情", open, onOpenChange: setOpen,
      trigger: createElement("button", null, "查看课程"),
      children: createElement("input", { "aria-label": "筛选课程" }),
    });
  }
  render(createElement(Details));
  const controller = { snapshot: { phase: "ready" }, cancel: vi.fn() };
  const navigate = vi.fn();
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, navigate);
  try {
    await userEvent.click(screen.getByRole("button", { name: "查看课程" }));
    const input = screen.getByRole("textbox", { name: "筛选课程" });
    await userEvent.click(input);
    expect(input).toHaveFocus();
    await act(async () => bridge.callbacks.get("backButton")?.());
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(navigate).not.toHaveBeenCalled();
    expect(bridge.minimize).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "查看课程" })).toHaveFocus();
  } finally { detach(); }
});

test("Android Back dismisses only the topmost dialog before returning to the underlying sheet", async () => {
  function NestedDetails() {
    const [outerOpen, setOuterOpen] = useState(false);
    const [innerOpen, setInnerOpen] = useState(false);
    return createElement(Sheet, { title: "选课结果", open: outerOpen, onOpenChange: setOuterOpen,
      trigger: createElement("button", null, "查看结果"),
      children: createElement(Sheet, { title: "单门课程", open: innerOpen, onOpenChange: setInnerOpen,
        trigger: createElement("button", null, "查看图论"), children: "课程完整信息",
      }),
    });
  }
  render(createElement(NestedDetails));
  const controller = { snapshot: { phase: "ready" }, cancel: vi.fn() };
  const navigate = vi.fn();
  window.history.replaceState({}, "", "/academic");
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, navigate);
  try {
    await userEvent.click(screen.getByRole("button", { name: "查看结果" }));
    await userEvent.click(screen.getByRole("button", { name: "查看图论" }));
    expect(screen.getByRole("dialog", { name: "单门课程" })).toBeInTheDocument();
    await act(async () => bridge.callbacks.get("backButton")?.());
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "单门课程" })).not.toBeInTheDocument());
    expect(within(screen.getByRole("dialog", { name: "选课结果" })).getByRole("button", { name: "查看图论" })).toHaveFocus();
    expect(navigate).not.toHaveBeenCalled();
    expect(bridge.minimize).not.toHaveBeenCalled();
    await act(async () => bridge.callbacks.get("backButton")?.());
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(navigate).not.toHaveBeenCalled();
    await act(async () => bridge.callbacks.get("backButton")?.());
    expect(navigate).toHaveBeenCalledExactlyOnceWith("/");
    expect(bridge.minimize).not.toHaveBeenCalled();
  } finally { detach(); }
});

test("a dialog can cancel the synthetic Escape without Android Back minimizing the app", async () => {
  render(createElement(Dialog.Root, { defaultOpen: true },
    createElement(Dialog.Portal, null,
      createElement(Dialog.Content, { "aria-describedby": undefined, onEscapeKeyDown: (event) => event.preventDefault() },
        createElement(Dialog.Title, null, "正在保存"), "请稍候",
      ),
    ),
  ));
  const controller = { snapshot: { phase: "ready" }, cancel: vi.fn() };
  const navigate = vi.fn();
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, navigate);
  try {
    await act(async () => bridge.callbacks.get("backButton")?.());
    expect(screen.getByRole("dialog", { name: "正在保存" })).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
    expect(bridge.minimize).not.toHaveBeenCalled();
  } finally { detach(); }
});

test('returning to the foreground rechecks device and school connection without launching login',async()=>{
 const controller={snapshot:{phase:'ready'},handleLanded:vi.fn(),cancel:vi.fn(),retry:vi.fn(),checkConnections:vi.fn(async()=>{})};
 const detach=await attachMobileLifecycle(controller as unknown as MobileLoginController,()=>{},()=>{});
 bridge.callbacks.get('appStateChange')?.({isActive:false} as never);expect(controller.checkConnections).not.toHaveBeenCalled();
 bridge.callbacks.get('appStateChange')?.({isActive:true} as never);expect(controller.checkConnections).toHaveBeenCalledOnce();expect(controller.retry).not.toHaveBeenCalled();detach();
});

test("native activity publishes only its boolean and ignores callbacks after detach", async () => {
  const controller = { snapshot: { phase: "ready" }, handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn(), checkConnections: vi.fn(async () => {}) };
  const observed: unknown[] = [];
  const receive = (event: Event) => observed.push((event as CustomEvent<unknown>).detail);
  window.addEventListener(APP_ACTIVITY_EVENT, receive);
  let detach: (() => void) | undefined;
  try {
    detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
    observed.length = 0;
    const activity = bridge.callbacks.get("appStateChange")!;
    activity({ isActive: false, unrelated: "must not be forwarded" } as never);
    expect(observed).toEqual([false]);
    expect(controller.checkConnections).not.toHaveBeenCalled();
    activity({ isActive: true } as never);
    expect(observed).toEqual([false, true]);
    expect(controller.checkConnections).toHaveBeenCalledOnce();
    detach();
    activity({ isActive: false } as never);
    activity({ isActive: true } as never);
    expect(observed).toEqual([false, true]);
    expect(controller.checkConnections).toHaveBeenCalledOnce();
  } finally {
    detach?.();
    window.removeEventListener(APP_ACTIVITY_EVENT, receive);
  }
});

test("registration reads an initially inactive app without a connection check", async () => {
  const controller = { snapshot: { phase: "ready" }, handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn(), checkConnections: vi.fn(async () => {}) };
  bridge.getState.mockResolvedValue({ isActive: false });
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
  try {
    await vi.waitFor(() => expect(readAppActive()).toBe(false));
    expect(controller.checkConnections).not.toHaveBeenCalled();
  } finally { detach(); }
});

test.each([false, true])("a late initial state cannot overwrite a newer active=%s event", async (active) => {
  const controller = { snapshot: { phase: "ready" }, handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn(), checkConnections: vi.fn(async () => {}) };
  let resolveState!: (state: { isActive: boolean }) => void;
  const pendingState = new Promise<{ isActive: boolean }>(resolve => { resolveState = resolve; });
  bridge.getState.mockReturnValue(pendingState);
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
  try {
    expect(bridge.getState).toHaveBeenCalledOnce();
    bridge.callbacks.get("appStateChange")?.({ isActive: active } as never);
    expect(readAppActive()).toBe(active);
    resolveState({ isActive: !active });
    await pendingState;
    expect(readAppActive()).toBe(active);
    expect(controller.checkConnections).toHaveBeenCalledTimes(active ? 1 : 0);
  } finally { detach(); }
});

test("an initial native state failure is retried once and restores the controller's foreground state", async () => {
  const controller = { snapshot: { phase: "ready" }, setAppActive: vi.fn(), handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn(), checkConnections: vi.fn(async () => {}) };
  bridge.getState.mockRejectedValueOnce(new Error("native activity unavailable")).mockResolvedValue({ isActive: true });
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
  try {
    await vi.waitFor(() => expect(controller.setAppActive).toHaveBeenLastCalledWith(true));
    expect(bridge.getState).toHaveBeenCalledTimes(2);
    expect(readAppActive()).toBe(true);
    expect(controller.checkConnections).not.toHaveBeenCalled();
    bridge.callbacks.get("landed")?.({ url: "https://jw.ustc.edu.cn/home" } as never);
    expect(controller.handleLanded).toHaveBeenCalledWith({ url: "https://jw.ustc.edu.cn/home" });
  } finally { detach(); }
});

test("document visibility only requests native state and cannot override a newer inactive event", async () => {
  const controller = { snapshot: { phase: "ready" }, setAppActive: vi.fn(), handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn(), checkConnections: vi.fn(async () => {}) };
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
  try {
    let resolveState!: (state: { isActive: boolean }) => void;
    bridge.getState.mockImplementationOnce(() => new Promise(resolve => { resolveState = resolve; }));
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.waitFor(() => expect(resolveState).toBeTypeOf('function'));
    bridge.callbacks.get('appStateChange')?.({ isActive: false } as never);
    resolveState({ isActive: true }); await Promise.resolve();
    expect(controller.setAppActive).toHaveBeenLastCalledWith(false);
  } finally { detach(); }
});

test("a pending initial state cannot publish after detach", async () => {
  const controller = { snapshot: { phase: "ready" }, handleLanded: vi.fn(), cancel: vi.fn(), retry: vi.fn() };
  let resolveState!: (state: { isActive: boolean }) => void;
  const pendingState = new Promise<{ isActive: boolean }>(resolve => { resolveState = resolve; });
  bridge.getState.mockReturnValue(pendingState);
  const detach = await attachMobileLifecycle(controller as unknown as MobileLoginController, () => {}, () => {});
  expect(bridge.getState).toHaveBeenCalledOnce();
  detach();
  resolveState({ isActive: false });
  await pendingState;
  expect(readAppActive()).toBe(true);
});

test('network observations reach the controller and detach stops delivery', async () => {
 const controller={snapshot:{phase:'ready'},handleLanded:vi.fn(),cancel:vi.fn(),retry:vi.fn(),setNetworkOnline:vi.fn(),checkConnections:vi.fn(async()=>{})};
 const online=vi.fn();const detach=await attachMobileLifecycle(controller as unknown as MobileLoginController,online,()=>{});
 const network=bridge.callbacks.get('networkStatusChange')!;
 expect(controller.setNetworkOnline).toHaveBeenLastCalledWith(true, undefined);
 network({connected:false,connectionType:'none'} as never); expect(controller.setNetworkOnline).toHaveBeenLastCalledWith(false, 'none');
 network({connected:true,connectionType:'cellular'} as never); expect(controller.setNetworkOnline).toHaveBeenLastCalledWith(true, 'cellular');
 const delivered=controller.setNetworkOnline.mock.calls.length;detach();network({connected:false} as never);
 expect(controller.setNetworkOnline).toHaveBeenCalledTimes(delivered);
});
test('app-wide monitor checks without a workspace visit and stops after detach', async () => {
 vi.useFakeTimers();
 const controller={snapshot:{phase:'ready'},checkConnections:vi.fn(async()=>{})};
 const detach=await attachMobileLifecycle(controller as unknown as MobileLoginController,()=>{},()=>{});
 try {
   await vi.advanceTimersByTimeAsync(60000); expect(controller.checkConnections).toHaveBeenCalledOnce();
   detach(); await vi.advanceTimersByTimeAsync(120000); expect(controller.checkConnections).toHaveBeenCalledOnce();
 } finally {detach();vi.useRealTimers();}
});
