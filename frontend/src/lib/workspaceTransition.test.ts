import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createWorkspaceTransition, preloadableModule } from "./workspaceTransition";

function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

beforeEach(() => {
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: false })));
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); delete (document as Partial<Document>).startViewTransition; });

function nativeTransitions() {
  const transitions: Array<{ update: () => void; ready: ReturnType<typeof deferred<void>>; finished: ReturnType<typeof deferred<void>>; skipTransition: ReturnType<typeof vi.fn> }> = [];
  const start = vi.fn((update: () => void) => {
    const entry = { update, ready: deferred(), finished: deferred(), skipTransition: vi.fn() };
    transitions.push(entry);
    return { ready: entry.ready.promise, finished: entry.finished.promise, updateCallbackDone: Promise.resolve(), skipTransition: entry.skipTransition, types: new Set<string>() };
  });
  document.startViewTransition = start as typeof document.startViewTransition;
  return { start, transitions };
}

test("unsupported and reduced-motion browsers commit immediately without snapshots", async () => {
  const coordinator = createWorkspaceTransition(), update = vi.fn();
  await coordinator.run(update);
  expect(update).toHaveBeenCalledTimes(1);
  const { start } = nativeTransitions();
  vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: true })));
  await coordinator.run(update);
  expect(start).not.toHaveBeenCalled();
  expect(update).toHaveBeenCalledTimes(2);
});

test("a cold destination keeps the existing page until its code is ready; last navigation wins", async () => {
  const coordinator = createWorkspaceTransition(), chunk = deferred();
  const academic = vi.fn(), profile = vi.fn();
  const cold = coordinator.run(academic, { prepare: () => chunk.promise });
  expect(academic).not.toHaveBeenCalled();
  await coordinator.run(profile);
  chunk.resolve(); await cold;
  expect(profile).toHaveBeenCalledTimes(1);
  expect(academic).not.toHaveBeenCalled();
});

test("late callbacks from a skipped transition cannot undo a newer selection", async () => {
  const coordinator = createWorkspaceTransition(), { transitions } = nativeTransitions();
  const first = vi.fn(), last = vi.fn();
  await coordinator.run(first);
  await coordinator.run(last);
  expect(transitions[0].skipTransition).toHaveBeenCalledTimes(1);
  transitions[1].update(); transitions[0].update();
  transitions[0].ready.reject(new Error("skipped"));
  await Promise.resolve();
  expect(first).not.toHaveBeenCalled();
  expect(last).toHaveBeenCalledTimes(1);
});

test("snapshot rejection commits once even if the native update callback runs afterward", async () => {
  const coordinator = createWorkspaceTransition(), { transitions } = nativeTransitions(), update = vi.fn();
  await coordinator.run(update);
  transitions[0].ready.reject(new Error("capture skipped"));
  await Promise.resolve(); transitions[0].update();
  expect(update).toHaveBeenCalledTimes(1);
});

test("identity cancellation discards pending chunks and captured old-account updates", async () => {
  const coordinator = createWorkspaceTransition(), { transitions } = nativeTransitions(), update = vi.fn();
  await coordinator.run(update);
  coordinator.cancel(); transitions[0].update();
  expect(transitions[0].skipTransition).toHaveBeenCalledTimes(1);
  const chunk = deferred(); let owner = "old";
  const pending = coordinator.run(update, { prepare: () => chunk.promise, current: () => owner === "old" });
  owner = "new"; chunk.resolve(); await pending;
  expect(update).not.toHaveBeenCalled();
});

test("a native startup failure or hidden document leaves navigation usable", async () => {
  const coordinator = createWorkspaceTransition(), update = vi.fn();
  document.startViewTransition = vi.fn(() => { throw new Error("unavailable"); });
  await coordinator.run(update);
  expect(update).toHaveBeenCalledTimes(1);
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  await coordinator.run(update);
  expect(document.startViewTransition).toHaveBeenCalledTimes(1);
  expect(update).toHaveBeenCalledTimes(2);
});

test("a failed preload or native skip cannot block the newest navigation", async () => {
  const coordinator = createWorkspaceTransition(), { transitions } = nativeTransitions();
  const old = vi.fn(), next = vi.fn();
  await coordinator.run(old);
  transitions[0].skipTransition.mockImplementation(() => { throw new Error("disposed"); });
  await coordinator.run(next, { animate: false, prepare: () => Promise.reject(new Error("chunk unavailable")) });
  transitions[0].update();
  expect(old).not.toHaveBeenCalled();
  expect(next).toHaveBeenCalledTimes(1);
});

test("preloading shares one import with navigation, exposes the resolved module and permits retry", async () => {
  const chunk = deferred<{ name: string }>(), importer = vi.fn(() => chunk.promise), module = preloadableModule(importer);
  const first = module.load(), next = module.load();
  expect(first).toBe(next); expect(importer).toHaveBeenCalledTimes(1); expect(module.peek()).toBeUndefined();
  chunk.resolve({ name: "workspace" }); await first;
  expect(module.peek()).toEqual({ name: "workspace" });
  expect(await module.load()).toEqual({ name: "workspace" });
  const retry = vi.fn().mockRejectedValueOnce(new Error("network")).mockResolvedValue("ready");
  const retriable = preloadableModule(retry);
  await expect(retriable.load()).rejects.toThrow("network");
  expect(await retriable.load()).toBe("ready");
});
