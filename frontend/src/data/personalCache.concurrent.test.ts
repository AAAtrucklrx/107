import { afterEach, expect, test, vi } from "vitest";
import { PersonalCache, type ResourceKey } from "./personalCache";
import type { AccountActivities, YoungOverview } from "../types";

const stamp = "2026-11-05T00:00:00.000Z";
const activities = (): AccountActivities => ({ schema_version: 1, scope: "account", owner: { student_id: "SYNTHETIC_A" }, fetched_at: stamp, complete: true, total: 1, items: [{ id: "1", title: "合成活动" }], source: { kind: "young_live", label: "当前账号", stale: false }, limitations: [] });
const young = (): YoungOverview => ({ schema_version: 1, owner: { student_id: "SYNTHETIC_A" }, fetched_at: stamp, source: { kind: "young_live", label: "本人概览" }, profile: { total_hours: 2, modules: [] }, labels: [], pending_activities: [], sections: { profile: { status: "ok", fetched_at: stamp, complete: true }, labels: { status: "ok", fetched_at: stamp, complete: true }, pending_activities: { status: "ok", fetched_at: stamp, complete: true } }, limitations: [] });
const deferred = () => { let resolve!: (value: unknown) => void; let reject!: (reason: unknown) => void; const promise = new Promise<unknown>((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
const stores: PersonalCache[] = [];
afterEach(() => { stores.splice(0).forEach((store) => store.dispose()); });
function store(request: (key: ResourceKey, signal: AbortSignal, force: boolean) => Promise<unknown>, persistence?: { open: () => Promise<{ lease: string; snapshot: null }>; replace: () => Promise<void>; clear: () => Promise<void> }) {
  const value = new PersonalCache({ request, persistence, hashOwner: async (_api, id) => id, prefetchOnActivate: false, now: () => Date.parse(stamp) });
  stores.push(value); return value;
}

test("first activities and Young render while schedule remains unfinished without aborting each other", async () => {
  const schedule = deferred();
  const request = vi.fn(async (key: ResourceKey, _signal: AbortSignal) => key === "schedule" ? schedule.promise : key === "activities" ? activities() : young());
  const cache = store(request); await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const academic = cache.refresh(false, ["schedule"]);
  const list = cache.refresh(false, ["activities"]);
  const personal = cache.refresh(false, ["young"]);
  expect(request.mock.calls.map(([key]) => key)).toEqual(["schedule", "activities", "young"]);
  await Promise.all([list, personal]);
  expect(cache.getSnapshot().resources.activities?.data?.items[0].title).toBe("合成活动");
  expect(cache.getSnapshot().resources.young?.data?.profile.total_hours).toBe(2);
  expect(cache.getSnapshot().resources.schedule?.loading).toBe(true);
  expect(request.mock.calls.every(([, signal]) => !signal.aborted)).toBe(true);
  schedule.reject({ status: 503 }); await academic;
  expect(cache.getSnapshot().resources.activities?.data).toBeTruthy();
  expect(cache.getSnapshot().resources.young?.data).toBeTruthy();
});

test("same-key automatic calls join while other keys start immediately", async () => {
  const pending = deferred();
  const request = vi.fn(async (key: ResourceKey) => key === "activities" ? pending.promise : young());
  const cache = store(request); await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const one = cache.refresh(false, ["activities"]), two = cache.refresh(false, ["activities"]);
  await cache.refresh(false, ["young"]);
  expect(request.mock.calls.map(([key]) => key)).toEqual(["activities", "young"]);
  pending.resolve(activities()); await Promise.all([one, two]);
  expect(request).toHaveBeenCalledTimes(2);
});

test("same-key forced calls append one fresh pass after automatic request without holding Young", async () => {
  const auto = deferred(), forced = deferred();
  const request = vi.fn(async (key: ResourceKey, _signal: AbortSignal, force: boolean) => key === "young" ? young() : force ? forced.promise : auto.promise);
  const cache = store(request); await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const initial = cache.refresh(false, ["activities"]);
  const first = cache.refresh(true, ["activities"]), second = cache.refresh(true, ["activities"]);
  const personal = cache.refresh(false, ["young"]);
  expect(request.mock.calls.map(([key, , force]) => [key, force])).toEqual([["activities", false], ["young", false]]);
  await personal; auto.resolve(activities()); await initial;
  await vi.waitFor(() => expect(request.mock.calls.filter(([key, , force]) => key === "activities" && force)).toHaveLength(1));
  const third = cache.refresh(true, ["activities"]);
  forced.resolve({ ...activities(), items: [{ id: "1", title: "强刷更新" }] });
  await Promise.all([first, second, third]);
  expect(request.mock.calls.filter(([key]) => key === "activities")).toHaveLength(2);
  expect(cache.getSnapshot().resources.activities?.data?.items[0].title).toBe("强刷更新");
});

test("logout cancels every resource and queued force; late results cannot write native cache", async () => {
  const pending = deferred();
  const request = vi.fn(async (_key: ResourceKey, _signal: AbortSignal) => pending.promise);
  const bridge = { open: vi.fn(async () => ({ lease: "lease", snapshot: null })), replace: vi.fn(async () => {}), clear: vi.fn(async () => {}) };
  const cache = store(request, bridge); await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const first = cache.refresh(false, ["schedule", "activities", "young"]);
  const queued = cache.refresh(true, ["activities"]);
  cache.deactivate();
  expect(request.mock.calls.map(([key]) => key)).toEqual(["schedule", "activities", "young"]);
  expect(request.mock.calls.every(([, signal]) => signal.aborted)).toBe(true);
  pending.resolve(activities()); await Promise.all([first, queued]);
  expect(request).toHaveBeenCalledTimes(3); expect(cache.getSnapshot().resources).toEqual({});
  expect(bridge.replace).not.toHaveBeenCalled();
});

test("closing Young gate cancels a queued forced retry without widening another resource", async () => {
  const pending = deferred();
  const request = vi.fn(async (_key: ResourceKey, _signal: AbortSignal, _force: boolean) => pending.promise);
  const cache = store(request); await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const first = cache.refresh(false, ["activities"]), forced = cache.refresh(true, ["activities"]);
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1, true, false);
  pending.resolve(activities()); await Promise.all([first, forced]);
  expect(request).toHaveBeenCalledTimes(1);
});

test("a synchronous account change while announcing loading cannot start remaining old scopes", async () => {
  const request = vi.fn(async () => activities());
  const cache = store(request); await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const unsubscribe = cache.subscribe(() => {
    const state = cache.getSnapshot();
    if (state.studentId === "SYNTHETIC_A" && state.resources.schedule?.loading) {
      void cache.activate("https://api.example/v1", "SYNTHETIC_B", 2);
    }
  });
  await cache.refresh(false, ["schedule", "activities", "young"]);
  expect(request).not.toHaveBeenCalled();
  expect(cache.getSnapshot()).toMatchObject({ studentId: "SYNTHETIC_B", resources: {} });
  unsubscribe();
});
