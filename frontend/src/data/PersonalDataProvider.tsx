import { createContext, useContext, useSyncExternalStore, type ReactNode } from "react";
import type { PersonalCache, CacheState, ResourceEntry } from "./personalCache";

const Context = createContext<PersonalCache | null>(null);
const empty: CacheState = { account: null, studentId: null, resources: {}, refreshAllowed: false, youngRefreshAllowed: false };
const emptySnapshot = () => empty;
const emptySubscribe = () => () => {};
export function PersonalDataProvider({ store, children }: { store: PersonalCache; children: ReactNode }) {
  return <Context.Provider value={store}>{children}</Context.Provider>;
}
export function usePersonalData() {
  const store = useContext(Context);
  const state = useSyncExternalStore(store?.subscribe ?? emptySubscribe, store?.getSnapshot ?? emptySnapshot);
  return { state, store, refresh: store?.refresh ?? (async () => {}) };
}
export function PersonalSyncStatus({ entry, onRefresh }: { entry?: ResourceEntry<unknown>; onRefresh: () => void }) {
  const time = entry?.fetchedAt ? new Date(entry.fetchedAt).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) : null;
  return <div className="personal-sync" role="status">
    <span>{entry?.loading ? "正在刷新…" : entry?.stale ? "上次成功数据 · 待更新" : entry?.data ? "已更新" : "尚未获取"}{time ? ` · ${time}` : ""}{entry?.error ? ` · ${entry.error}` : ""}</span>
    <button type="button" disabled={entry?.loading} onClick={onRefresh}>刷新</button>
  </div>;
}
