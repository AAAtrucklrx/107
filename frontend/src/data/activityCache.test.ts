import { expect, test, vi } from "vitest";
import { PersonalCache, serializeSnapshot, restoreSnapshot } from "./personalCache";
import type { AccountActivities } from "../types";

const stamp = "2026-11-05T00:00:00.000Z";
const activities = (owner = "SYNTHETIC_A"): AccountActivities => ({ schema_version: 1, scope: "account", owner: { student_id: owner }, fetched_at: stamp, complete: true, total: 2, items: [{ id: "1", title: "合成讲座", category: "讲座" }, { id: "2", title: "合成志愿", category: "志愿" }], source: { kind: "young_live", label: "当前账号可报名活动", stale: false }, limitations: [] });

test("activity list uses Young availability, persists whole lists and reads offline across startup", async () => {
  let saved: string | null = null;
  const bridge = { open: vi.fn(async () => ({ lease: "lease", snapshot: saved })), replace: vi.fn(async ({ snapshot }: { snapshot: string }) => { saved = snapshot; }), clear: vi.fn(async () => { saved = null; }) };
  const request = vi.fn(async () => activities());
  const options = { request, persistence: bridge, hashOwner: async () => "owner", prefetchOnActivate: false, now: () => Date.parse(stamp) };
  const first = new PersonalCache(options);
  await first.activate("https://api.example/v1", "SYNTHETIC_A", 1, false, true);
  await first.refresh(false, ["activities"]);
  expect(first.getSnapshot().resources.activities?.data?.items).toHaveLength(2);
  await vi.waitFor(() => expect(saved).toContain("合成讲座"));
  first.dispose();
  const reopened = new PersonalCache(options);
  await reopened.activate("https://api.example/v1", "SYNTHETIC_A", 1, false, false);
  expect(reopened.getSnapshot().resources.activities?.data?.items).toHaveLength(2);
  await reopened.refresh(false, ["activities"]);
  expect(request).toHaveBeenCalledTimes(1);
  reopened.dispose();
});

test("fresh activities suppress repeated requests, force refresh and 15-minute age fetch again", async () => {
  let now = Date.parse(stamp);
  const request = vi.fn(async () => ({ ...activities(), fetched_at: new Date(now).toISOString() }));
  const cache = new PersonalCache({ request, prefetchOnActivate: false, now: () => now });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  await cache.refresh(false, ["activities"]); await cache.refresh(false, ["activities"]);
  expect(request).toHaveBeenCalledTimes(1);
  await cache.refresh(true, ["activities"]); expect(request).toHaveBeenCalledTimes(2);
  now += 15 * 60_000; await cache.refresh(false, ["activities"]); expect(request).toHaveBeenCalledTimes(3);
  cache.dispose();
});

test("filtered or incomplete activity result cannot replace a complete snapshot", async () => {
  const request = vi.fn(async () => activities());
  const cache = new PersonalCache({ request, prefetchOnActivate: false, now: () => Date.parse(stamp) });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1); await cache.refresh(false, ["activities"]);
  request.mockResolvedValue({ ...activities(), items: activities().items.slice(0, 1), complete: false });
  await cache.refresh(true, ["activities"]);
  expect(cache.getSnapshot().resources.activities?.data?.items).toHaveLength(2);
  expect(cache.getSnapshot().resources.activities?.error).toBeTruthy();
  cache.dispose();
});

test("activities are owner-isolated, expire after 30 days and whitelist display DTO", () => {
  const entry = { data: { ...activities(), total: 1, cookie: "secret", items: [{ id: "1", title: "合成", token: "secret" }] }, fetchedAt: stamp, loading: false, stale: false };
  const saved = serializeSnapshot({ account: "x", studentId: "SYNTHETIC_A", resources: { activities: entry } }, "SYNTHETIC_A", Date.parse(stamp));
  expect(saved).toContain("合成"); expect(saved).not.toContain("secret");
  expect(restoreSnapshot(saved, "SYNTHETIC_A", Date.parse(stamp)).activities?.data).toBeTruthy();
  expect(restoreSnapshot(saved, "SYNTHETIC_B", Date.parse(stamp))).toEqual({});
  expect(restoreSnapshot(saved, "SYNTHETIC_A", Date.parse(stamp) + 30 * 86400_000)).toEqual({});
});

test("activity response arriving after account switch or logout cannot repopulate the vault", async () => {
  let release!: (value: AccountActivities) => void;
  const request = vi.fn(() => new Promise<AccountActivities>((resolve) => { release = resolve; }));
  const bridge = { open: vi.fn(async () => ({ lease: "new", snapshot: null })), replace: vi.fn(async () => {}), clear: vi.fn(async () => {}) };
  const cache = new PersonalCache({ request, persistence: bridge, hashOwner: async (_api, id) => id, prefetchOnActivate: false, now: () => Date.parse(stamp) });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  const pending = cache.refresh(false, ["activities"]);
  await cache.activate("https://api.example/v1", "SYNTHETIC_B", 2);
  release(activities()); await pending;
  expect(cache.getSnapshot().resources.activities).toBeUndefined(); expect(bridge.replace).not.toHaveBeenCalled();
  const second = cache.refresh(false, ["activities"]); cache.deactivate(); release(activities("SYNTHETIC_B")); await second;
  expect(cache.getSnapshot().resources).toEqual({}); expect(bridge.replace).not.toHaveBeenCalled();
  cache.dispose();
});

test("activity refresh failure preserves the last successful list and original timestamp", async () => {
  const request = vi.fn(async () => activities());
  const cache = new PersonalCache({ request, prefetchOnActivate: false, now: () => Date.parse(stamp) });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1); await cache.refresh(false, ["activities"]);
  request.mockRejectedValue({ code: "NETWORK_ERROR" }); await cache.refresh(true, ["activities"]);
  expect(cache.getSnapshot().resources.activities).toMatchObject({ fetchedAt: stamp, stale: true, data: { total: 2 } });
  cache.dispose();
});

test("full activity snapshots retain supplied modules across sanitizing and persistence without guessing missing modules", async () => {
  const items = ["d", "z", "t", "m", "l", "future-module", "", null].map((module, index) => ({
    id: `item-${index}`, title: "合成艺术志愿讲座", category: "系列项目", module, upstreamSecret: "must-not-persist",
  }));
  const data: AccountActivities = {
    ...activities(), total: 9, items: [...items, { id: "legacy", title: "体育志愿合成活动", category: "单次项目" }],
  };
  const cache = new PersonalCache({ request: async () => data, prefetchOnActivate: false, now: () => Date.parse(stamp) });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  await cache.refresh(false, ["activities"]);
  const live = cache.getSnapshot().resources.activities?.data;
  const saved = serializeSnapshot(cache.getSnapshot(), "SYNTHETIC_A", Date.parse(stamp));
  const restored = restoreSnapshot(saved, "SYNTHETIC_A", Date.parse(stamp)).activities?.data;
  for (const snapshot of [live, restored]) {
    expect(snapshot?.items.map((item) => item.module)).toEqual(["d", "z", "t", "m", "l", "future-module", "", null, undefined]);
    expect(snapshot).toMatchObject({ complete: true, total: 9, owner: { student_id: "SYNTHETIC_A" } });
    expect(snapshot?.items).toHaveLength(9);
    expect(snapshot?.items[8]).not.toHaveProperty("module");
    expect(snapshot?.items[0].category).toBe("系列项目");
  }
  expect(saved).not.toContain("must-not-persist");
  cache.dispose();
});

test("legacy activity snapshots without modules remain readable without renewal or reclassification", () => {
  const legacy = JSON.stringify({ schema_version: 1, resources: { activities: { data: activities(), fetchedAt: stamp } } });
  const restored = restoreSnapshot(legacy, "SYNTHETIC_A", Date.parse(stamp) + 60_000);
  expect(restored.activities).toMatchObject({ stale: true, fetchedAt: stamp, data: { complete: true, total: 2 } });
  expect(restored.activities?.data?.items).toEqual([
    { id: "1", title: "合成讲座", category: "讲座" },
    { id: "2", title: "合成志愿", category: "志愿" },
  ]);
});

test.each([
  { name: "filtered list", patch: { complete: false } },
  { name: "missing page", patch: { total: 3 } },
  { name: "duplicate ID", patch: { items: [{ id: "1", title: "合成甲", module: "d" }, { id: "1", title: "合成乙", module: "m" }] } },
])("module-bearing snapshots still reject $name on save and restore", ({ patch }) => {
  const data = { ...activities(), items: [{ id: "1", title: "合成甲", module: "d" }, { id: "2", title: "合成乙", module: "m" }], ...patch };
  const entry = { data, fetchedAt: stamp, stale: false, loading: false };
  const raw = JSON.stringify({ schema_version: 1, resources: { activities: entry } });
  expect(restoreSnapshot(raw, "SYNTHETIC_A", Date.parse(stamp))).toEqual({});
  const saved = serializeSnapshot({ account: "owner", studentId: "SYNTHETIC_A", resources: { activities: entry } }, "SYNTHETIC_A", Date.parse(stamp));
  expect(JSON.parse(saved).resources).toEqual({});
});
