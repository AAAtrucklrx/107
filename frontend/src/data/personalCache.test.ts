import { beforeEach, expect, test, vi } from "vitest";
import { PersonalCache, restoreSnapshot, serializeSnapshot, type CacheState, type ResourceKey } from "./personalCache";
import type { AcademicOverview, AcademicProgram, YoungOverview } from "../types";

const time = "2026-10-28T00:00:00.000Z";
const source = { kind: "real", label: "教务实时数据", stale: false };
const overview = (id = "ACCOUNT_A", gpa = 3): AcademicOverview => ({ schema_version: 1, grade_contract_version: 2, scope: "account", owner: { student_id: id }, fetched_at: time, identity: { id, name: id, major: "测试专业", grade: "2026" }, metrics: { gpa, completed_credits: 20, current_credits: 10, grade_count: 5 }, recent_grades: [], source, limitations: [] });
const young = (): YoungOverview => ({ schema_version: 1, owner: { student_id: "ACCOUNT_A" }, fetched_at: time, source: { kind: "young_live", label: "青春科大 · 本人数据", stale: false }, profile: { total_hours: 20, modules: [] }, labels: [{ id: "1", name: "运动", chosen_at: null }], pending_activities: [], sections: { profile: { status: "ok", fetched_at: time, complete: true }, labels: { status: "ok", fetched_at: time, complete: true }, pending_activities: { status: "ok", fetched_at: time, complete: true } }, limitations: [] });
const deferred = <T,>() => { let resolve!: (value: T) => void; const promise = new Promise<T>((r) => { resolve = r; }); return { promise, resolve }; };
const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
const request = (id = "ACCOUNT_A") => vi.fn(async (key: string): Promise<unknown> => { if (key === "overview") return overview(id); if (key === "young") return { ...young(), owner: { student_id: id } }; throw new Error("unavailable"); });
beforeEach(() => vi.useRealTimers());

test("verified account activation prefetches once and same-account login refreshes, preserving failed resources", async () => {
  const get = request(); const cache = new PersonalCache({ request: get, now: () => Date.parse(time) });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  expect(get).toHaveBeenCalledTimes(5); expect(cache.getSnapshot().resources.overview?.data?.metrics.gpa).toBe(3);
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); expect(get).toHaveBeenCalledTimes(5);
  get.mockRejectedValue(new Error("do not echo upstream sensitive error"));
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 2); await flush();
  expect(get).toHaveBeenCalledTimes(8); expect(cache.getSnapshot().resources.overview).toMatchObject({ fetchedAt: time, data: { metrics: { gpa: 3 } } });
  expect(cache.getSnapshot().resources.program?.error).not.toContain("sensitive");
});

test("switching accounts and logout discard late reads and writes", async () => {
  const old = deferred<AcademicOverview>(); const bridge = { open: vi.fn(async () => ({ lease: "l", snapshot: null })), replace: vi.fn(async (_value: { owner: string; lease: string; snapshot: string }) => {}), clear: vi.fn(async () => {}) };
  const get = request("ACCOUNT_B"); get.mockImplementationOnce(() => old.promise);
  const cache = new PersonalCache({ request: get, persistence: bridge, hashOwner: async (v) => v, now: () => Date.parse(time) });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
  await cache.activate("https://example.test/api/v1", "ACCOUNT_B", 2); await flush();
  old.resolve(overview()); await flush();
  expect(cache.getSnapshot().resources.overview?.data?.identity.id).toBe("ACCOUNT_B");
  cache.deactivate(); expect(cache.getSnapshot().resources).toEqual({}); await flush();
  expect(bridge.clear).toHaveBeenCalled();
  expect(bridge.replace.mock.calls.every(([value]) => !value.snapshot.includes("ACCOUNT_A"))).toBe(true);
});

test("logout while native open is pending cannot restore old data or submit late replacement", async () => {
  const opened = deferred<{ lease: string; snapshot: string|null }>();
  const bridge = { open: vi.fn(() => opened.promise), replace: vi.fn(async (_value: { owner: string; lease: string; snapshot: string }) => {}), clear: vi.fn(async () => {}) };
  const cache = new PersonalCache({ request: request(), persistence: bridge, hashOwner: async (v) => v, now: () => Date.parse(time) });
  const activation = cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  cache.deactivate(); opened.resolve({ lease: "obsolete", snapshot: JSON.stringify({ schema_version: 1, resources: { overview: { data: overview(), fetchedAt: time } } }) });
  await activation; await flush(); expect(cache.getSnapshot().resources).toEqual({}); expect(bridge.replace).not.toHaveBeenCalled(); expect(bridge.clear).toHaveBeenCalled();
});

test("401 clears account cache immediately whereas Young 409 preserves academic data", async () => {
  const get = request(); const cache = new PersonalCache({ request: get, now: () => Date.parse(time) });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  get.mockRejectedValue({ status: 409, code: "YOUNG_AUTH_REQUIRED" }); await cache.refresh();
  expect(cache.getSnapshot().resources.overview?.data).toBeTruthy();
  get.mockRejectedValue({ status: 401 }); await cache.refresh(); expect(cache.getSnapshot().resources).toEqual({});
});

test("Young partial failure retains only old successful section, timestamp and visible unavailable status", async () => {
  const get = request(); const cache = new PersonalCache({ request: get, now: () => Date.parse(time) });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  const partial = young(); partial.profile.total_hours = 25; partial.labels = []; partial.sections.labels = { status: "unavailable", complete: false, fetched_at: null, error: "不可用" };
  get.mockImplementation(async (key) => key === "young" ? partial : overview()); await cache.refresh();
  const entry = cache.getSnapshot().resources.young;
  expect(entry?.data?.profile.total_hours).toBe(25); expect(entry?.data?.labels).toEqual(young().labels);
  expect(entry?.data?.sections.labels).toMatchObject({ status: "unavailable", fetched_at: time, complete: false }); expect(entry?.stale).toBe(true);
});

test("persistent snapshots reject corrupt, expired, wrong owner and untrusted source data", () => {
  const wrap = (data: unknown, fetchedAt = time) => JSON.stringify({ schema_version: 1, resources: { overview: { data, fetchedAt } } });
  const restore = (value: string) => restoreSnapshot(value, "ACCOUNT_A", Date.parse(time));
  expect(restore("{oops")).toEqual({}); expect(restore(wrap(overview("ACCOUNT_B")))).toEqual({});
  expect(restore(wrap(overview(), "2026-09-01T00:00:00Z"))).toEqual({});
  expect(restore(wrap({ ...overview(), source: { kind: "demo_fixture", label: "sample" } }))).toEqual({});
  expect(restore(wrap(overview())).overview).toMatchObject({ stale: true, fetchedAt: time });
});

test("serialization projects only allowed fields and old cached values expire", async () => {
  const data = { ...overview(), token: "secret", identity: { ...overview().identity, password: "secret" }, source: { ...source, cookie: "secret" } };
  const state = { account: "ACCOUNT_A", studentId: "ACCOUNT_A", refreshAllowed: false, youngRefreshAllowed: false, resources: { overview: { data, fetchedAt: time, stale: false, loading: false } } } as CacheState;
  const text = serializeSnapshot(state, "ACCOUNT_A", Date.parse(time)); expect(text).not.toContain("secret"); expect(text).not.toContain("token");
  expect(serializeSnapshot(state, "ACCOUNT_A", Date.parse(time) + 31 * 86400_000)).not.toContain("ACCOUNT_A");
});

test("actual personal-program source and authenticated schedule fallback are accepted, Young accepts only its live source", async () => {
  const get = request();
  const metadata = { schema_version: 1, grade_contract_version: 2, scope: "account", owner: { student_id: "ACCOUNT_A" }, fetched_at: time };
  get.mockImplementation(async (key) => {
    if (key === "program") return { ...metadata, program: { name: "本人培养方案", personal: true, modules: [], courses: [] }, progress: null, banner: null, limitations: [], source: { kind: "personal", label: "个人培养方案" } };
    if (key === "schedule") return { ...metadata, semester: "2026", semester_code: "2026", semester_start: "2026-09-01", total_weeks: 18, current_week: 8, courses: [], unparsed_courses: [], limitations: [], source: { kind: "fallback", label: "本账号缓存", stale: true } };
    if (key === "young") return { ...young(), source };
    return overview();
  });
  const cache = new PersonalCache({ request: get, now: () => Date.parse(time) });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  expect(cache.getSnapshot().resources.program?.data?.program.name).toBe("本人培养方案");
  expect(cache.getSnapshot().resources.schedule?.data).toBeTruthy();
  expect(cache.getSnapshot().resources.young?.data).toBeUndefined();
});

test("an owner mismatch in any resource clears the entire cache and revalidates the session", async () => {
  const changed = vi.fn(); const get = request();
  const cache = new PersonalCache({ request: get, onIdentityMismatch: changed, now: () => Date.parse(time) });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  get.mockResolvedValue({ ...overview("ACCOUNT_B") }); await cache.refresh();
  expect(cache.getSnapshot().resources).toEqual({}); expect(changed).toHaveBeenCalledTimes(1);
});

test("manual refresh during native open still installs the lease and persists the matching account", async () => {
  const opened = deferred<{ lease: string; snapshot: null }>();
  const bridge = { open: vi.fn(() => opened.promise), replace: vi.fn(async (_value: { owner: string; lease: string; snapshot: string }) => {}), clear: vi.fn(async () => {}) };
  const cache = new PersonalCache({ request: request(), persistence: bridge, hashOwner: async (v) => v, now: () => Date.parse(time) });
  const activation = cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  const refresh = cache.refresh(); opened.resolve({ lease: "current", snapshot: null }); await activation; await refresh; await flush();
  expect(bridge.replace).toHaveBeenCalled(); expect(bridge.replace.mock.calls[0][0].lease).toBe("current");
});

test("an old Young section expires independently when other sections keep refreshing", async () => {
  vi.useFakeTimers(); vi.setSystemTime(new Date(time));
  const get = request(); const cache = new PersonalCache({ request: get });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  vi.setSystemTime(new Date(Date.parse(time) + 29 * 86400_000));
  const partial = young(); partial.fetched_at = new Date().toISOString(); partial.sections.profile.fetched_at = partial.fetched_at; partial.sections.pending_activities.fetched_at = partial.fetched_at; partial.sections.labels = { status: "unavailable", fetched_at: null, complete: false }; partial.labels = [];
  get.mockImplementation(async (key) => key === "young" ? partial : overview()); await cache.refresh();
  expect(cache.getSnapshot().resources.young?.data?.labels).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(86400_000 + 1);
  expect(cache.getSnapshot().resources.young?.data?.labels).toEqual([]);
  expect(cache.getSnapshot().resources.young?.data?.sections.labels.fetched_at).toBeNull(); cache.dispose();
});

test("an all-unavailable Young response does not invent a new successful update time", async () => {
  let now = Date.parse(time); const get = request(); const cache = new PersonalCache({ request: get, now: () => now });
  await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
  now += 60_000;
  const failed = young(); failed.labels = []; failed.profile = { total_hours: null, modules: [] };
  for (const section of Object.values(failed.sections)) { section.status = "unavailable"; section.complete = false; section.fetched_at = null; }
  get.mockImplementation(async (key) => key === "young" ? failed : overview()); await cache.refresh();
  expect(cache.getSnapshot().resources.young?.fetchedAt).toBe(time);
  expect(cache.getSnapshot().resources.young?.data?.profile.total_hours).toBe(20); cache.dispose();
});

test("valid JSON with corrupt nested courses cannot hydrate a crashing UI", () => {
  const data = { schema_version: 1, grade_contract_version: 2, scope: "account", owner: { student_id: "ACCOUNT_A" }, fetched_at: time, courses: [null], grades: [], source, limitations: [] };
  expect(restoreSnapshot(JSON.stringify({ schema_version: 1, resources: { courses: { data, fetchedAt: time } } }), "ACCOUNT_A", Date.parse(time))).toEqual({});
});

test('offline account opens native snapshot without a network request; manual cache deletion cannot be undone by late fetch', async()=>{
 const saved=serializeSnapshot({account:'x',studentId:'ACCOUNT_A',resources:{overview:{data:overview(),fetchedAt:time,loading:false,stale:false}}},'ACCOUNT_A',Date.parse(time));
 const bridge={open:vi.fn(async()=>({lease:'offline',snapshot:saved})),replace:vi.fn(async()=>{}),clear:vi.fn(async()=>{})};const get=request();
 const cache=new PersonalCache({request:get,persistence:bridge,hashOwner:async()=> 'owner',now:()=>Date.parse(time)});
 await cache.activate('https://example.test/api/v1','ACCOUNT_A',1,false);expect(cache.getSnapshot().resources.overview?.data).toBeTruthy();expect(get).not.toHaveBeenCalled();
 await cache.clearLocal();expect(cache.getSnapshot().resources).toEqual({});expect(bridge.clear).toHaveBeenCalled();cache.dispose();
});
test('automatic refresh respects resource freshness while manual refresh remains available',async()=>{const get=request();const cache=new PersonalCache({request:get,now:()=>Date.parse(time)});await cache.activate('https://example.test/api/v1','ACCOUNT_A',1);await flush();get.mockClear();await cache.refresh(false);expect(get.mock.calls.some(([key])=>key==='overview'||key==='young')).toBe(false);await cache.refresh();expect(get.mock.calls.some(([key])=>key==='overview')).toBe(true);cache.dispose();});

test('server encrypted personal cache preserves original capture time and cannot extend expired data',async()=>{
 const get=request();let captured='2026-10-27T00:00:00.000Z';
 get.mockImplementation(async(key)=>{if(key!=='overview')throw Error('unavailable');return {...overview(),fetched_at:captured,source:{kind:'personal_cache',label:'服务器个人缓存',stale:true}};});
 const cache=new PersonalCache({request:get,now:()=>Date.parse(time)});
 await cache.activate('https://example.test/api/v1','ACCOUNT_A',1);await flush();
 expect(cache.getSnapshot().resources.overview?.fetchedAt).toBe(captured);
 captured='2026-09-01T00:00:00.000Z';await cache.refresh();
 expect(cache.getSnapshot().resources.overview?.fetchedAt).toBe('2026-10-27T00:00:00.000Z');
});

test('an open page marks data stale at the resource interval without extending retention',async()=>{
 vi.useFakeTimers();vi.setSystemTime(new Date(time));const get=request();const cache=new PersonalCache({request:get});
 await cache.activate('https://example.test/api/v1','ACCOUNT_A',1);await flush();
 expect(cache.getSnapshot().resources.young?.stale).toBe(false);
 await vi.advanceTimersByTimeAsync(15*60_000);
 expect(cache.getSnapshot().resources.young?.stale).toBe(true);
 expect(cache.getSnapshot().resources.overview?.stale).toBe(false);
 cache.deactivate();vi.useRealTimers();
});

test("old grade snapshots are discarded without losing unrelated resources", () => {
 const old = overview(); delete (old as Partial<AcademicOverview>).grade_contract_version;
 const saved = JSON.stringify({ schema_version: 1, resources: { overview: { data: old, fetchedAt: time }, courses: { data: { schema_version: 1, scope: "account", owner: { student_id: "ACCOUNT_A" }, courses: [], grades: [], source, limitations: [] }, fetchedAt: time }, young: { data: young(), fetchedAt: time } } });
 const restored = restoreSnapshot(saved, "ACCOUNT_A", Date.parse(time)); expect(restored.overview).toBeUndefined(); expect(restored.courses).toBeUndefined(); expect(restored.young?.data).toBeTruthy();
});
test("offline projection retains official grade display, nullable metrics and schedule calendar metadata", () => {
 const data = { ...overview(), transcript: { id: 7, name: "主修" }, metrics: { ...overview().metrics, weighted_score: null, arithmetic_score: 88.5, failed_credits: 0, total_credits: 23 }, grades: [{ semester_id: 12, train_type_id: 7, course_name: "合成课", course_code: "A", lesson_code: "A-1", score_display: "通过", score: null, grade_point: null, passed: true, can_see: true }] };
 const schedule = { schema_version: 1, scope: "account", owner: { student_id: "ACCOUNT_A" }, fetched_at: time, semester: "2026", semester_code: "2026", semester_start: "2026-08-30", semester_end: "2027-01-15", total_weeks: 20, current_week: 9, week_start_day: 0, week_dates: { "9": { "7": "2026-10-25" } }, courses: [{ lesson_id: "123", lesson_code: "A-1", meetings: [] }], unparsed_courses: [], source, limitations: [] };
 const saved = serializeSnapshot({ account: "x", studentId: "ACCOUNT_A", refreshAllowed: false, youngRefreshAllowed: false, resources: { overview: { data, fetchedAt: time, stale: false, loading: false }, schedule: { data: schedule, fetchedAt: time, stale: false, loading: false } } } as CacheState, "ACCOUNT_A", Date.parse(time));
 const restored = restoreSnapshot(saved, "ACCOUNT_A", Date.parse(time)); expect(restored.overview?.data).toMatchObject(data); expect(restored.schedule?.data).toMatchObject(schedule);
});
test("explicit refresh reaches the upstream request and concurrent refreshes share one request per resource", async () => {
 const get = vi.fn(async (key: string, _signal: AbortSignal, _force: boolean): Promise<unknown> => key === "young" ? young() : overview());
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time) }); await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
 expect(get.mock.calls.every(([, , force]) => force === false)).toBe(true); get.mockClear();
 const blocked = deferred<unknown>(); get.mockImplementation(() => blocked.promise); const first = cache.refresh(); const second = cache.refresh();
 expect(get).toHaveBeenCalledTimes(6); expect(get.mock.calls.every(([, , force]) => force === true)).toBe(true);
 blocked.resolve(overview()); await Promise.all([first, second]); cache.dispose();
});
test("manual refresh arriving during automatic fetch runs one fresh pass after it", async () => {
 const automatic = deferred<unknown>(); const get = vi.fn(async (_key: string, _signal: AbortSignal, force: boolean): Promise<unknown> => force ? overview("ACCOUNT_A", 4) : automatic.promise);
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time) }); await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); const first = cache.refresh(); const second = cache.refresh();
 automatic.resolve(overview()); await Promise.all([first, second]); expect(get.mock.calls.filter(([, , force]) => force === true)).toHaveLength(6); expect(cache.getSnapshot().resources.overview?.data?.metrics.gpa).toBe(4); cache.dispose();
});

test("stale source without capture time cannot renew the last successful academic snapshot", async () => {
 let now = Date.parse(time); const get = request(); const cache = new PersonalCache({ request: get, now: () => now }); await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
 now += 60_000; const stale: Partial<AcademicOverview> = { ...overview(), source: { kind: "personal_cache", label: "上次数据", stale: true } }; delete stale.fetched_at;
 get.mockResolvedValue(stale); await cache.refresh(); const entry = cache.getSnapshot().resources.overview;
 expect(entry?.fetchedAt).toBe(time); expect(entry?.stale).toBe(true); expect(entry?.error).toBeTruthy(); cache.dispose();
});

const programData = (): AcademicProgram => ({ schema_version: 1, scope: "account", owner: { student_id: "ACCOUNT_A" }, fetched_at: time, program: { name: "合成个人方案", personal: true, courses: [], modules: [] }, progress: { taken_courses_known: true, credits_taken: 22, credits_required: 160, percent: 13.75 }, source: { kind: "personal", label: "个人培养方案" }, banner: null, limitations: [] });
test("old program snapshots retain the plan but drop grade-derived progress and refresh automatically", async () => {
 const snapshot = JSON.stringify({ schema_version: 1, resources: { program: { data: programData(), fetchedAt: time } } });
 const restored = restoreSnapshot(snapshot, "ACCOUNT_A", Date.parse(time)); expect(restored.program?.data?.program.name).toBe("合成个人方案"); expect(restored.program?.data?.progress).toBeNull(); expect(restored.program).toMatchObject({ fetchedAt: time, stale: true });
 const bridge = { open: vi.fn(async () => ({ lease: "l", snapshot })), replace: vi.fn(async () => {}), clear: vi.fn(async () => {}) }; const get = request();
 const cache = new PersonalCache({ request: get, persistence: bridge, hashOwner: async () => "owner", now: () => Date.parse(time) }); await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
 expect(get.mock.calls.some(([key]) => key === "program")).toBe(true); expect(cache.getSnapshot().resources.program?.data?.progress).toBeNull(); cache.dispose();
});
test("versioned program snapshots preserve official-grade progress and provenance", () => {
 const data = { ...programData(), grade_contract_version: 2 as const }; const saved = serializeSnapshot({ account: "a", studentId: "ACCOUNT_A", resources: { program: { data, fetchedAt: time, stale: false, loading: false } } }, "ACCOUNT_A", Date.parse(time));
 const restored = restoreSnapshot(saved, "ACCOUNT_A", Date.parse(time)); expect(restored.program?.data).toMatchObject(data);
});

test("APK activation restores data without prefetch, including when connection allowance returns", async () => {
 const saved = serializeSnapshot({ account: "x", studentId: "ACCOUNT_A", resources: { overview: { data: overview(), fetchedAt: time, loading: false, stale: false } } }, "ACCOUNT_A", Date.parse(time));
 const bridge = { open: vi.fn(async () => ({ lease: "local", snapshot: saved })), replace: vi.fn(async () => {}), clear: vi.fn(async () => {}) };
 const get = request(); const cache = new PersonalCache({ request: get, persistence: bridge, hashOwner: async () => "owner", now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, false, false);
 expect(cache.getSnapshot().resources.overview?.data?.metrics.gpa).toBe(3);
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, true, true); await flush();
 expect(cache.getSnapshot()).toMatchObject({ refreshAllowed: true, youngRefreshAllowed: true });
 expect(get).not.toHaveBeenCalled(); cache.dispose();
});

test("scoped automatic and forced refresh only load the requested resource and preserve freshness", async () => {
 const get = request(); const cache = new PersonalCache({ request: get, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
 await cache.refresh(false, ["overview", "overview"]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["overview"]);
 expect(Object.keys(cache.getSnapshot().resources)).toEqual(["overview"]);
 await cache.refresh(false, ["overview"]); expect(get).toHaveBeenCalledTimes(1);
 await cache.refresh(true, ["overview"]); expect(get).toHaveBeenCalledTimes(2); cache.dispose();
});

test("different active scopes start immediately and preserve each force flag", async () => {
 const blocked = deferred<unknown>();
 const get = vi.fn(async (key: ResourceKey, _signal: AbortSignal, force: boolean): Promise<unknown> => key === "overview" && !force ? blocked.promise : key === "young" ? young() : overview("ACCOUNT_A", 4));
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
 const initial = cache.refresh(false, ["overview"]);
 const duplicate = cache.refresh(false, ["overview"]);
 const switched = cache.refresh(false, ["young"]);
 const forced = cache.refresh(true, ["overview"]);
 const repeated = cache.refresh(false, ["young"]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["overview", "young"]);
 expect(cache.getSnapshot().resources.young?.loading).toBe(true);
 blocked.resolve(overview()); await Promise.all([initial, duplicate, switched, forced, repeated]);
 expect(get.mock.calls.map(([key, , force]) => [key, force])).toEqual([["overview", false], ["young", false], ["overview", true]]);
 expect(cache.getSnapshot().resources.overview?.data?.metrics.gpa).toBe(4);
 expect(cache.getSnapshot().resources.young?.data?.profile.total_hours).toBe(20); cache.dispose();
});

test("a forced new scope during another forced request is fetched once", async () => {
 const blocked = deferred<unknown>();
 const get = vi.fn(async (key: ResourceKey, _signal: AbortSignal, _force: boolean): Promise<unknown> => key === "overview" ? blocked.promise : young());
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
 const initial = cache.refresh(true, ["overview"]); const next = cache.refresh(true, ["young"]); const duplicate = cache.refresh(true, ["young"]);
 blocked.resolve(overview()); await Promise.all([initial, next, duplicate]);
 expect(get.mock.calls.map(([key, , force]) => [key, force])).toEqual([["overview", true], ["young", true]]); cache.dispose();
});

test("switching accounts cancels all active scopes and ignores old in-flight results", async () => {
 const blocked = deferred<unknown>();
 const get = vi.fn(async (_key: ResourceKey, _signal: AbortSignal, _force: boolean): Promise<unknown> => blocked.promise);
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
 const initial = cache.refresh(false, ["overview"]); const queued = cache.refresh(true, ["young"]);
 await cache.activate("https://example.test/api/v1", "ACCOUNT_B", 2);
 expect(get.mock.calls.map(([, signal]) => signal.aborted)).toEqual([true, true]);
 blocked.resolve(overview()); await Promise.all([initial, queued]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["overview", "young"]);
 expect(cache.getSnapshot()).toMatchObject({ studentId: "ACCOUNT_B", resources: {} }); cache.dispose();
});

test("scoped refresh waits for the matching native open without widening its resource list", async () => {
 const opened = deferred<{ lease: string; snapshot: null }>();
 const bridge = { open: vi.fn(() => opened.promise), replace: vi.fn(async () => {}), clear: vi.fn(async () => {}) };
 const get = request(); const cache = new PersonalCache({ request: get, persistence: bridge, hashOwner: async () => "owner", now: () => Date.parse(time), prefetchOnActivate: false });
 const activation = cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
 const pending = cache.refresh(true, ["young"]); expect(get).not.toHaveBeenCalled();
 opened.resolve({ lease: "current", snapshot: null }); await Promise.all([activation, pending]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["young"]);
 expect(cache.getSnapshot().resources.young?.data?.profile.total_hours).toBe(20); cache.dispose();
});

test("a refresh waiting for native open cannot leak its scope into the next account", async () => {
 const opened = deferred<{ lease: string; snapshot: null }>();
 const bridge = { open: vi.fn(() => opened.promise), replace: vi.fn(async () => {}), clear: vi.fn(async () => {}) };
 const get = request("ACCOUNT_B"); const cache = new PersonalCache({ request: get, persistence: bridge, hashOwner: async () => "owner", now: () => Date.parse(time), prefetchOnActivate: false });
 const old = cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1); await flush();
 const pending = cache.refresh(true, ["young"]);
 const next = cache.activate("https://example.test/api/v1", "ACCOUNT_B", 2); await flush();
 opened.resolve({ lease: "current", snapshot: null }); await Promise.all([old, next, pending]);
 expect(get).not.toHaveBeenCalled(); expect(cache.getSnapshot().resources).toEqual({}); cache.dispose();
});

test("Young is independently allowed when JW is unavailable and does not trigger JW retry", async () => {
 const get = request(); const retry = vi.fn(async () => {});
 const cache = new PersonalCache({ request: get, retryUnavailable: retry, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, false, true);
 await cache.refresh(false, ["overview"]); await cache.refresh(true, ["young"]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["young"]); expect(retry).not.toHaveBeenCalled();
 expect(cache.getSnapshot()).toMatchObject({ refreshAllowed: false, youngRefreshAllowed: true });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, false, false);
 await cache.refresh(true, ["young"]); expect(get).toHaveBeenCalledTimes(1); cache.dispose();
});

test("full explicit refresh includes allowed Young and one JW retry without repeating Young", async () => {
 const check = deferred<void>(); const get = request();
 const retry = vi.fn(() => check.promise);
 const cache = new PersonalCache({ request: get, retryUnavailable: retry, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, false, true);
 const refresh = cache.refresh(); await flush();
 expect(get.mock.calls.map(([key]) => key)).toEqual(["young", "activities"]); expect(retry).toHaveBeenCalledTimes(1);
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, true, true); check.resolve(); await refresh;
 expect(get.mock.calls.map(([key]) => key)).toEqual(["young", "activities", "overview", "program", "courses", "schedule"]); cache.dispose();
});

test("concurrent blocked JW scopes share one retry and retain both scopes", async () => {
 const check = deferred<void>(); const get = request(); const retry = vi.fn(() => check.promise);
 const cache = new PersonalCache({ request: get, retryUnavailable: retry, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, false, true);
 const first = cache.refresh(true, ["overview"]); const second = cache.refresh(true, ["courses"]); await flush();
 expect(retry).toHaveBeenCalledTimes(1); expect(get).not.toHaveBeenCalled();
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, true, true); check.resolve(); await Promise.all([first, second]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["overview", "courses"]); cache.dispose();
});

test("failed JW retry is bounded and an account change cancels a successful old retry", async () => {
 const get = request(); const retry = vi.fn(async () => {});
 const cache = new PersonalCache({ request: get, retryUnavailable: retry, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, false, true);
 await cache.refresh(true, ["overview"]); expect(retry).toHaveBeenCalledTimes(1); expect(get).not.toHaveBeenCalled();
 const check = deferred<void>(); retry.mockImplementation(() => check.promise);
 const pending = cache.refresh(true, ["overview"]); await flush();
 await cache.activate("https://example.test/api/v1", "ACCOUNT_B", 2, true, true); check.resolve(); await pending;
 expect(get).not.toHaveBeenCalled(); expect(cache.getSnapshot().resources).toEqual({}); cache.dispose();
});

test("with default prefetch closing one gate never starts requests for other unavailable resources", async () => {
 const get = request(); const cache = new PersonalCache({ request: get, now: () => Date.parse(time) });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, true, true); await flush(); get.mockClear();
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, true, false); await flush();
 expect(get).not.toHaveBeenCalled(); expect(cache.getSnapshot()).toMatchObject({ refreshAllowed: true, youngRefreshAllowed: false }); cache.dispose();
});

test.each(["deactivate", "clearLocal"] as const)("%s cancels queued forced reads of the same scope", async (action) => {
 const blocked = deferred<unknown>(); const get = vi.fn(async (_key: ResourceKey): Promise<unknown> => blocked.promise);
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
 const pending = cache.refresh(false, ["overview"]); const queued = cache.refresh(true, ["overview"]);
 await cache[action](); blocked.resolve(overview()); await Promise.all([pending, queued]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["overview"]); expect(cache.getSnapshot().resources).toEqual({}); cache.dispose();
});

test("queued forced reads recheck resource allowance after the active request finishes", async () => {
 const blocked = deferred<unknown>(); const get = vi.fn(async (_key: ResourceKey): Promise<unknown> => blocked.promise);
 const cache = new PersonalCache({ request: get, now: () => Date.parse(time), prefetchOnActivate: false });
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1);
 const pending = cache.refresh(false, ["young"]); const queued = cache.refresh(true, ["young"]);
 await cache.activate("https://example.test/api/v1", "ACCOUNT_A", 1, true, false);
 blocked.resolve(young()); await Promise.all([pending, queued]);
 expect(get.mock.calls.map(([key]) => key)).toEqual(["young"]); expect(cache.getSnapshot().resources.young?.data?.profile.total_hours).toBe(20); cache.dispose();
});
