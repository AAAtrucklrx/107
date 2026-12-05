import type { AcademicOverview, AcademicProgram, AcademicCourses, AcademicSchedule, YoungOverview, YoungSection, AccountActivities } from "../types";
import { MAX_PERSONAL_SNAPSHOT_BYTES, type PersonalDataBridge } from "../../../mobile/src/login/personal-data";
import { credentialOwner } from "../../../mobile/src/login/api-identity";

export interface ResourceData { overview: AcademicOverview; program: AcademicProgram; courses: AcademicCourses; schedule: AcademicSchedule; young: YoungOverview; activities: AccountActivities }
export type ResourceKey = keyof ResourceData;
export const RESOURCE_KEYS: ResourceKey[] = ["overview", "program", "courses", "schedule", "young", "activities"];
const PREFETCH_KEYS = RESOURCE_KEYS.filter((key) => key !== "activities");
const isYoungResource = (key: ResourceKey) => key === "young" || key === "activities";
export const CACHE_TTL = 30 * 86400_000;
export const REFRESH_INTERVAL: Record<ResourceKey, number> = { overview: 86400_000, courses: 30 * 60_000, schedule: 30 * 60_000, program: 7 * 86400_000, young: 15 * 60_000, activities: 15 * 60_000 };
export interface ResourceEntry<T> { data?: T; fetchedAt?: string; loading: boolean; stale: boolean; error?: string }
export type Resources = { [K in ResourceKey]?: ResourceEntry<ResourceData[K]> };
export interface CacheState { account: string | null; studentId: string | null; resources: Resources; refreshAllowed: boolean; youngRefreshAllowed: boolean; opening?: boolean; storageError?: string }

// Explicit DTO projection: arbitrary backend fields never reach the native vault.
type Shape = "scalar" | "weekDates" | { [key: string]: Shape } | readonly [Shape];
const scalar = "scalar";
const fields = (names: string): Record<string, Shape> => Object.fromEntries(names.split(" ").map((name) => [name, scalar]));
const source = fields("kind label demo stale");
const grade = fields("semester semester_id train_type_id course_name course_code lesson_code credits score score_display grade_point can_see passed");
const meeting = { ...fields("meeting_id weekday day weeks period_label start_time end_time location raw"), week_numbers: [scalar], periods: [scalar], teachers: [scalar] } as const;
const course = { ...fields("lesson_id lesson_code course_code course_name teacher credits time location semester reason raw_schedule"), meetings: [meeting] } as const;
const section = fields("status fetched_at complete error");
const metadata = { schema_version: scalar, scope: scalar, owner: fields("student_id"), fetched_at: scalar } as const;
const shapes: Record<ResourceKey, Shape> = {
  overview: { ...metadata, grade_contract_version: scalar, transcript: fields("id name"), identity: fields("id name major grade profile_source logged_in"), metrics: fields("gpa completed_credits current_credits grade_count total_credits weighted_score arithmetic_score failed_credits"), recent_grades: [grade], grades: [grade], source, limitations: [scalar] },
  program: { ...metadata, grade_contract_version: scalar, program: { ...fields("program_id name college grade personal source fallback_from_personal totalCredits total_credits"), modules: [fields("category required_credits course_count")], courses: [fields("code name required credit term category")] }, progress: { ...fields("taken_courses_known percent credits_taken credits_required"), modules_progress: [fields("category taken total")] }, source, banner: scalar, limitations: [scalar] },
  courses: { ...metadata, grade_contract_version: scalar, transcript: fields("id name"), courses: [course], grades: [grade], source, limitations: [scalar] },
  schedule: { ...metadata, ...fields("semester semester_code semester_start semester_end total_weeks current_week server_date server_weekday week_start_day calendar_source"), week_dates: "weekDates", teach_week: fields("currentSemester weekIndex dayIndex isInSemester source"), courses: [course], unparsed_courses: [course], source, limitations: [scalar] },
  young: { schema_version: scalar, owner: fields("student_id"), fetched_at: scalar, source, profile: { total_hours: scalar, modules: [fields("key name hours score")] }, labels: [fields("id name chosen_at")], pending_activities: [fields("id item_id name start_time end_time state")], sections: { profile: section, labels: section, pending_activities: section }, limitations: [scalar] },
  activities: { ...metadata, complete: scalar, total: scalar, source, items: [fields("id title name category module description location start_time end_time deadline organizer contact form")], limitations: [scalar] },
};
const record = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
function project(value: unknown, shape: Shape, nullable = false): unknown {
  if (value === null) { if (shape === scalar || nullable) return null; throw new Error("Invalid personal data"); }
  if (shape === scalar) {
    if (typeof value === "string") return value.slice(0, 8192);
    if (typeof value === "boolean" || (typeof value === "number" && Number.isFinite(value))) return value;
    throw new Error("Invalid personal data");
  }
  if (shape === "weekDates") {
    if (!record(value) || Object.keys(value).length > 60) throw new Error("Invalid calendar dates");
    return Object.fromEntries(Object.entries(value).map(([week, days]) => {
      if (!/^[1-9]\d?$/.test(week) || !record(days)) throw new Error("Invalid calendar week");
      return [week, Object.fromEntries(Object.entries(days).map(([day, date]) => {
        if (!/^[1-7]$/.test(day) || typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(Date.parse(date))) throw new Error("Invalid calendar date");
        return [day, date];
      }))];
    }));
  }
  if (Array.isArray(shape)) {
    if (!Array.isArray(value) || value.length > 10000) throw new Error("Invalid personal data");
    return value.map((item) => project(item, shape[0]));
  }
  if (!record(value)) throw new Error("Invalid personal data");
  return Object.fromEntries(Object.entries(shape).filter(([key]) => Object.prototype.hasOwnProperty.call(value, key)).map(([key, sub]) => [key, project(value[key], sub, key === "progress" || key === "teach_week" || key === "transcript")]));
}
class IdentityMismatch extends Error {}
function sanitize<K extends ResourceKey>(key: K, value: unknown, studentId: string): ResourceData[K] {
  if (!record(value) || !record(value.owner)) throw new Error("Missing personal owner");
  if (value.owner.student_id !== studentId) throw new IdentityMismatch("Personal owner mismatch");
  if (value.schema_version !== 1 || (key !== "young" && value.scope !== "account")) throw new Error("Invalid account scope");
  const data = project(value, shapes[key]) as ResourceData[K];
  const allowedSources = key === "activities" ? ["young_live", "young_snapshot"] : key === "young" ? ["young_live"] : key === "program" ? ["personal", "generic"] : ["real", "mixed", "fallback", "course_cache", "personal_cache"];
  if (!data?.source || data.source.demo || !allowedSources.includes(data.source.kind) || !Array.isArray(data.limitations)) throw new Error("Unavailable personal data");
  if (key === "overview") {
    const row = data as AcademicOverview;
    if (row.identity?.id !== studentId) throw new IdentityMismatch("Personal identity mismatch");
    if (!row.metrics || !Array.isArray(row.recent_grades)) throw new Error("Invalid personal identity");
  } else if (key === "program") {
    if (!(data as AcademicProgram).program) throw new Error("Invalid personal data");
  } else if (key === "courses" || key === "schedule") {
    if (!Array.isArray((data as AcademicCourses).courses)) throw new Error("Invalid personal data");
    if (key === "courses" && !Array.isArray((data as AcademicCourses).grades)) throw new Error("Invalid personal data");
    if (key === "schedule" && !Array.isArray((data as AcademicSchedule).unparsed_courses)) throw new Error("Invalid personal data");
  } else if (key === "activities") {
    const row = data as AccountActivities;
    if (row.complete !== true || !Array.isArray(row.items) || row.total !== row.items.length
      || row.items.some((item) => !item.id || typeof item.title !== "string")
      || new Set(row.items.map((item) => String(item.id))).size !== row.items.length) throw new Error("Incomplete activity snapshot");
  } else {
    const row = data as YoungOverview;
    if (row.schema_version !== 1 || row.owner?.student_id !== studentId || !row.profile || !Array.isArray(row.profile.modules) || !Array.isArray(row.labels) || !Array.isArray(row.pending_activities)) throw new Error("Invalid personal identity");
    for (const name of YOUNG_SECTIONS) if (!["ok", "unavailable"].includes(row.sections?.[name]?.status)) throw new Error("Invalid personal data");
  }
  return data;
}
const YOUNG_SECTIONS: YoungSection[] = ["profile", "labels", "pending_activities"];
const validTime = (value: unknown, now: number): value is string => typeof value === "string" && Number.isFinite(Date.parse(value)) && Date.parse(value) <= now + 60_000 && now - Date.parse(value) < CACHE_TTL;
function expireYoung(data: YoungOverview, now: number): YoungOverview {
  for (const key of YOUNG_SECTIONS) if (!validTime(data.sections[key].fetched_at, now)) {
    if (key === "profile") data.profile = { total_hours: null, modules: [] };
    else data[key] = [];
    data.sections[key] = { status: "unavailable", fetched_at: null, complete: false, error: "暂无可用数据，请刷新。" };
  }
  return data;
}
export function restoreSnapshot(text: string | null, studentId: string, now = Date.now()): Resources {
  if (!text || new TextEncoder().encode(text).length > MAX_PERSONAL_SNAPSHOT_BYTES) return {};
  try {
    const snapshot = JSON.parse(text);
    if (snapshot.schema_version !== 1 || !record(snapshot.resources)) return {};
    // If any identity-bearing resource belongs to another account, discard the whole snapshot.
    for (const key of RESOURCE_KEYS) if (snapshot.resources[key] && snapshot.resources[key].data?.owner?.student_id !== studentId) return {};
    const resources: Resources = {};
    for (const key of RESOURCE_KEYS) {
      const entry = snapshot.resources[key];
      if (!entry || !validTime(entry.fetchedAt, now)) continue;
      if ((key === "overview" || key === "courses") && entry.data?.grade_contract_version !== 2) continue;
      try {
        let data = sanitize(key, entry.data, studentId);
        if (key === "young") data = expireYoung(data as YoungOverview, now);
        if (key === "program" && (data as AcademicProgram).grade_contract_version !== 2) data = { ...data, progress: null } as AcademicProgram;
        Object.assign(resources, { [key]: { data, fetchedAt: entry.fetchedAt, loading: false, stale: true } });
      } catch { /* A corrupt resource cannot displace valid resources. */ }
    }
    return resources;
  } catch { return {}; }
}
export function serializeSnapshot(state: Pick<CacheState, "account" | "studentId" | "resources">, studentId: string, now = Date.now()): string {
  const resources: Record<string, unknown> = {};
  for (const key of RESOURCE_KEYS) {
    const entry = state.resources[key];
    if (!entry?.data || !validTime(entry.fetchedAt, now)) continue;
    if ((key === "overview" || key === "courses") && (entry.data as AcademicOverview | AcademicCourses).grade_contract_version !== 2) continue;
    try {
      let data = sanitize(key, entry.data, studentId);
      if (key === "program" && data.source.kind === "generic") continue;
      if (key === "young") data = expireYoung(data as YoungOverview, now);
      resources[key] = { data, fetchedAt: entry.fetchedAt };
    } catch { /* Invalid data is never persisted. */ }
  }
  const text = JSON.stringify({ schema_version: 1, resources });
  if (new TextEncoder().encode(text).length > MAX_PERSONAL_SNAPSHOT_BYTES) throw new Error("Personal snapshot too large");
  return text;
}
export async function personalOwner(apiBase: string, studentId: string): Promise<string> {
  return credentialOwner(apiBase, studentId);
}
export function canonicalApiBase(value: string, base: string): string {
  const url = new URL(value, base);
  if (url.username || url.password || !["http:", "https:"].includes(url.protocol)) throw new Error("Invalid API source");
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
}
function failureMessage(error: unknown): string {
  const code = record(error) ? error.code : undefined;
  if (code === "YOUNG_AUTH_REQUIRED") return "青春科大会话需要重新连接学校账号。";
  if (code === "OFFLINE" || code === "NETWORK_ERROR") return "当前无法连接网络，联网后重试。";
  if (code === "REQUEST_TIMEOUT") return "读取超时，请稍后重试。";
  return "暂时无法刷新，请稍后重试。";
}
interface Options {
  request: (key: ResourceKey, signal: AbortSignal, force: boolean) => Promise<unknown>;
  persistence?: PersonalDataBridge;
  hashOwner?: (apiBase: string, studentId: string) => Promise<string>;
  now?: () => number;
  onUnauthorized?: () => void;
  onIdentityMismatch?: () => void;
  retryUnavailable?: () => Promise<void>;
  prefetchOnActivate?: boolean;
}
interface ResourceFlight { promise: Promise<void>; controller: AbortController; force: boolean; queued?: Promise<void> }
/** One verified account, independent resource successes, cancellable generation and native leases. */
export class PersonalCache {
  private state: CacheState = { account: null, studentId: null, resources: {}, refreshAllowed: false, youngRefreshAllowed: false };
  private listeners = new Set<() => void>();
  private epoch = 0;
  private revision: unknown;
  private lease?: { owner: string; lease: string };
  private io: Promise<unknown> = Promise.resolve();
  private opening?: Promise<void>;
  private flights = new Map<ResourceKey, ResourceFlight>();
  private retrying?: Promise<void>;
  private expiry?: ReturnType<typeof setTimeout>;
  constructor(private options: Options) {}
  getSnapshot = () => this.state;
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  private now = () => (this.options.now ?? Date.now)();
  private emit(state: CacheState) { this.state = state; this.listeners.forEach((listener) => listener()); this.scheduleExpiry(); }
  private scheduleExpiry() {
    clearTimeout(this.expiry);
    const times = RESOURCE_KEYS.flatMap((key) => { const entry = this.state.resources[key]; if (!entry?.fetchedAt) return []; const captured = Date.parse(entry.fetchedAt); return [captured + CACHE_TTL, ...(!entry.stale ? [captured + REFRESH_INTERVAL[key]] : [])]; });
    for (const section of Object.values(this.state.resources.young?.data?.sections ?? {})) if (section.fetched_at) times.push(Date.parse(section.fetched_at) + CACHE_TTL);
    if (!times.length) return;
    this.expiry = setTimeout(() => {
      const resources = { ...this.state.resources };
      for (const key of RESOURCE_KEYS) {
        const entry = resources[key]; if (!entry?.fetchedAt) continue;
        if (!validTime(entry.fetchedAt, this.now())) delete resources[key];
        else if (this.now() - Date.parse(entry.fetchedAt) >= REFRESH_INTERVAL[key]) Object.assign(resources, { [key]: { ...entry, stale: true } });
      }
      if (resources.young?.data) {
        const current = resources.young;
        const cloned = typeof structuredClone === "function" ? structuredClone(current.data!) : JSON.parse(JSON.stringify(current.data!));
        const data = expireYoung(cloned, this.now());
        const stale = Object.values(data.sections).some((section) => section.status !== "ok");
        resources.young = { ...current, data, stale: stale || current.stale };
      }
      this.emit({ ...this.state, resources }); this.persist(this.epoch);
    }, Math.max(1, Math.min(2147483647, Math.min(...times) - this.now())));
  }
  private enqueue<T>(operation: () => Promise<T>): Promise<T> { const next = this.io.then(operation, operation); this.io = next.catch(() => {}); return next; }
  async activate(apiBase: string, studentId: string, revision: unknown, allowRefresh = true, allowYoungRefresh = allowRefresh): Promise<void> {
    const account = `${apiBase}:cas:${studentId}`;
    const allowedChanged = allowRefresh !== this.state.refreshAllowed || allowYoungRefresh !== this.state.youngRefreshAllowed;
    const newlyAllowed = (allowRefresh && !this.state.refreshAllowed) || (allowYoungRefresh && !this.state.youngRefreshAllowed);
    if (account === this.state.account && revision === this.revision) {
      if (allowedChanged) {
        this.emit({ ...this.state, refreshAllowed: allowRefresh, youngRefreshAllowed: allowYoungRefresh });
        if (newlyAllowed && this.options.prefetchOnActivate !== false && !this.retrying) void this.refresh(false, PREFETCH_KEYS);
      }
      return;
    }
    const same = account === this.state.account;
    this.revision = revision; this.cancelRefresh(); const epoch = this.epoch; this.lease = undefined;
    const resources: Resources = same ? Object.fromEntries(Object.entries(this.state.resources).map(([key, entry]) => [key, { ...entry, loading: false }])) : {};
    this.emit({ account, studentId, resources, refreshAllowed: allowRefresh, youngRefreshAllowed: allowYoungRefresh, opening: true });
    if (this.options.persistence) {
      const opening = (async () => {
        try {
          const owner = await (this.options.hashOwner ?? personalOwner)(apiBase, studentId);
          if (epoch !== this.epoch) return;
          const opened = await this.enqueue(() => this.options.persistence!.open({ owner }));
          if (epoch !== this.epoch) return;
          this.lease = { owner, lease: opened.lease };
          const restored = restoreSnapshot(opened.snapshot, studentId, this.now());
          this.emit({ ...this.state, resources: { ...restored, ...this.state.resources } });
        } catch { if (epoch === this.epoch) this.emit({ ...this.state, storageError: "安全缓存暂不可用，本次数据仅在内存中保留。" }); }
      })();
      this.opening = opening;
      await opening;
      if (this.opening === opening) this.opening = undefined;
    }
    if (epoch === this.epoch) { this.emit({ ...this.state, opening: false }); if (this.options.prefetchOnActivate !== false && !this.retrying) void this.refresh(false, PREFETCH_KEYS); }
  }
  private cancelRefresh() {
    this.epoch++;
    for (const flight of this.flights.values()) flight.controller.abort();
    this.flights.clear(); this.retrying = undefined; this.opening = undefined;
  }
  dispose = () => { this.cancelRefresh(); clearTimeout(this.expiry); };
  suspend = () => {
    this.cancelRefresh(); this.lease = undefined; this.revision = undefined;
    this.emit({ account: null, studentId: null, resources: {}, refreshAllowed: false, youngRefreshAllowed: false });
  };
  deactivate = () => {
    this.suspend();
    if (this.options.persistence) void this.enqueue(() => this.options.persistence!.clear()).catch(() => {});
  };
  clearLocal = async (): Promise<void> => {
    this.cancelRefresh(); this.lease = undefined;
    this.emit({ ...this.state, resources: {}, opening: false });
    if (this.options.persistence) await this.enqueue(() => this.options.persistence!.clear());
    // A later explicit refresh may reacquire a lease; clearing never starts a fetch itself.
    this.revision = undefined;
    const account = this.state.account, studentId = this.state.studentId, epoch = this.epoch;
    if (this.options.persistence && account && studentId) {
      const apiBase = account.slice(0, account.lastIndexOf(":cas:"));
      const owner = await (this.options.hashOwner ?? personalOwner)(apiBase, studentId);
      if (epoch !== this.epoch) return;
      const opened = await this.enqueue(() => this.options.persistence!.open({ owner }));
      if (epoch === this.epoch) this.lease = { owner, lease: opened.lease };
    }
  };
  refresh = (force = true, keys: readonly ResourceKey[] = RESOURCE_KEYS): Promise<void> => {
    if (!this.state.account) return Promise.resolve();
    const epoch = this.epoch;
    const requests = new Map(keys.map((key) => [key, force]));
    const allowed = this.refreshResources(requests);
    const blockedJw = keys.filter((key) => !isYoungResource(key) && !this.state.refreshAllowed);
    if (!force || !blockedJw.length || !this.options.retryUnavailable) return allowed;
    if (!this.retrying) {
      const retry = Promise.resolve().then(() => {
        if (epoch === this.epoch) return this.options.retryUnavailable!();
      });
      this.retrying = retry;
      const clearRetry = () => { if (this.retrying === retry) this.retrying = undefined; };
      void retry.then(clearRetry, clearRetry);
    }
    const retried = this.retrying.then(() => {
      if (epoch === this.epoch && this.state.refreshAllowed) return this.refreshResources(new Map(blockedJw.map((key) => [key, true])));
    });
    return Promise.all([allowed, retried]).then(() => {});
  };
  private refreshResources = (requested: ReadonlyMap<ResourceKey, boolean>): Promise<void> => {
    if (!this.state.account) return Promise.resolve();
    const epoch = this.epoch;
    if (this.opening) return this.opening.then(() => { if (epoch === this.epoch) return this.refreshResources(requested); });
    const requests = new Map([...requested].filter(([key, force]) => {
      if (!(isYoungResource(key) ? this.state.youngRefreshAllowed : this.state.refreshAllowed)) return false;
      const entry = this.state.resources[key];
      return force || (key === "program" && this.state.resources.program?.data?.grade_contract_version !== 2) || !entry?.data || !entry.fetchedAt || this.now() - Date.parse(entry.fetchedAt) >= REFRESH_INTERVAL[key];
    }));
    return Promise.all([...requests].map(([key, force]) => epoch === this.epoch ? this.refreshResource(key, force) : undefined)).then(() => {});
  };
  private refreshResource(key: ResourceKey, force: boolean): Promise<void> {
    const epoch = this.epoch;
    const active = this.flights.get(key);
    if (active) {
      if (!force || active.force) return active.promise;
      // A manual retry of an automatic read gets one subsequent fresh read.
      // Other resources never join this wait or share its AbortController.
      active.queued ??= active.promise.then(() => {
        if (epoch === this.epoch) return this.refreshResources(new Map([[key, true]]));
      });
      return active.queued;
    }
    let resolve!: () => void, reject!: (error: unknown) => void;
    const promise = new Promise<void>((yes, no) => { resolve = yes; reject = no; });
    const flight: ResourceFlight = { promise, controller: new AbortController(), force };
    // Register before notifying subscribers so a same-key refresh also joins.
    this.flights.set(key, flight);
    const clear = () => { if (this.flights.get(key) === flight) this.flights.delete(key); };
    void this.runRefresh(key, force, flight.controller, epoch).then(
      () => { clear(); resolve(); },
      (error) => { clear(); reject(error); },
    );
    return promise;
  }
  private runRefresh = async (key: ResourceKey, force: boolean, controller: AbortController, epoch: number): Promise<void> => {
    const studentId = this.state.studentId; if (!studentId) return;
    const entry = this.state.resources[key];
    this.emit({ ...this.state, resources: { ...this.state.resources, [key]: { ...entry, loading: true, stale: entry?.stale ?? false, error: undefined } }, opening: false });
    if (epoch !== this.epoch || controller.signal.aborted) return;
    try {
      const result = await this.options.request(key, controller.signal, force);
      if (epoch !== this.epoch) return;
      let data = sanitize(key, result, studentId);
      let stale = !!data.source.stale;
      // Never renew an old server cache by stamping the local read time.
      if (data.fetched_at && !validTime(data.fetched_at, this.now())) throw new Error("Expired source data");
      if (stale && !data.fetched_at && key !== "young") throw new Error("Missing cache capture time");
      let fetchedAt: string | undefined = data.fetched_at || new Date(this.now()).toISOString();
      stale = stale || this.now() - Date.parse(fetchedAt) >= REFRESH_INTERVAL[key];
      if (key === "young") {
        const next = data as YoungOverview; const previous = this.state.resources.young?.data;
        const succeeded = YOUNG_SECTIONS.filter((name) => next.sections[name].status === "ok" && next.sections[name].complete && validTime(next.sections[name].fetched_at, this.now()));
        fetchedAt = succeeded.length ? new Date(Math.max(...succeeded.map((name) => Date.parse(next.sections[name].fetched_at!)))).toISOString() : this.state.resources.young?.fetchedAt;
        for (const name of YOUNG_SECTIONS) if (!succeeded.includes(name)) {
          stale = true;
          if (previous && validTime(previous.sections[name].fetched_at, this.now())) {
            Object.assign(next, { [name]: previous[name] });
            next.sections[name] = { ...next.sections[name], status: "unavailable", complete: false, fetched_at: previous.sections[name].fetched_at };
          }
        }
        data = next;
      }
      const entry = { data, fetchedAt, loading: false, stale, ...(stale ? { error: "部分数据未更新，显示上次成功结果。" } : {}) };
      this.emit({ ...this.state, resources: { ...this.state.resources, [key]: entry } }); this.persist(epoch);
    } catch (error) {
      if (epoch !== this.epoch) return;
      if (error instanceof IdentityMismatch) { this.deactivate(); this.options.onIdentityMismatch?.(); return; }
      if (record(error) && error.status === 401) { this.deactivate(); this.options.onUnauthorized?.(); return; }
      const previous = this.state.resources[key];
      this.emit({ ...this.state, resources: { ...this.state.resources, [key]: { ...previous, loading: false, stale: !!previous?.data, error: failureMessage(error) } } });
    }
  };
  private persist(epoch: number) {
    const lease = this.lease; const studentId = this.state.studentId;
    if (!lease || !studentId || !this.options.persistence) return;
    let snapshot: string;
    try { snapshot = serializeSnapshot(this.state, studentId, this.now()); }
    catch { this.emit({ ...this.state, storageError: "个人数据较多，本次仅在内存中保留。" }); return; }
    void this.enqueue(async () => { if (epoch === this.epoch && this.lease === lease) await this.options.persistence!.replace({ ...lease, snapshot }); }).catch(() => {
      if (epoch === this.epoch) this.emit({ ...this.state, storageError: "安全缓存暂不可用，本次数据仅在内存中保留。" });
    });
  }
}
