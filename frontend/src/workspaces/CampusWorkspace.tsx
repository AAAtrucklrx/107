import { RetainedTabContent, useTabScroll, useWorkspaceActive, useWorkspaceDialog } from "./WorkspaceActivity";
import { YoungCard, YoungActivityNotes, canShowYoung } from "../data/YoungCard";
import { usePersonalData } from "../data/PersonalDataProvider";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import * as Dialog from "@radix-ui/react-dialog";
import * as Tabs from "@radix-ui/react-tabs";
import {
  BookOpen,
  Briefcase,
  ChevronDown,
  ChevronRight,
  CreditCard,
  ExternalLink,
  Globe2,
  GraduationCap,
  HeartPulse,
  KeyRound,
  Landmark,
  Library,
  Megaphone,
  Search,
  RefreshCw,
  Sparkles,
  UserRound,
  Wrench,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Limitations, SourceBadge, WorkspaceError, WorkspaceLoading } from "../components/WorkspacePrimitives";
import { apiGet } from "../lib/api";
import type { CampusActivities, CampusActivity, CampusServiceItem, CampusServices, SessionPayload } from "../types";
import { CampusToolsView } from "./CampusToolsView";
import "./campus-mobile.css";

export type CampusTab = "services" | "activities" | "tools";

const ACTIVITY_MODULES = [
  { key: "d", title: "德育", mark: "德" }, { key: "z", title: "智育", mark: "智" },
  { key: "t", title: "体育", mark: "体" }, { key: "m", title: "美育", mark: "美" },
  { key: "l", title: "劳动", mark: "劳" }, { key: "unknown", title: "未分类", mark: "•" },
] as const;
type ActivityModule = typeof ACTIVITY_MODULES[number]["key"];
function activityModuleKey(activity: CampusActivity): ActivityModule {
  // Only the school's explicit module may classify an activity; titles/categories are different axes.
  const value = typeof activity.module === "string" ? activity.module.trim().toLowerCase() : "";
  return ACTIVITY_MODULES.some((module) => module.key === value) ? value as ActivityModule : "unknown";
}

const namedServiceIcons: Record<string, LucideIcon> = {
  "本科生综合教务系统": GraduationCap,
  "课程目录系统": BookOpen,
  "教务处官网": Landmark,
  "图书馆": Library,
  "校团委活动平台（young）": Megaphone,
  "统一身份认证（CAS）": KeyRound,
  "校园缴费平台": CreditCard,
  "就业指导中心": Briefcase,
  "校医院": HeartPulse,
};

const categoryServiceIcons: Record<string, LucideIcon> = {
  教务学习: BookOpen,
  个人事务: UserRound,
  生活服务: Landmark,
  就业发展: Briefcase,
  交流升学: GraduationCap,
  社区工具: Globe2,
};

/** Campus timestamps without an offset use the school's Asia/Shanghai timezone. */
function activityMoment(value: unknown) {
  if (typeof value !== "string") return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,3})?)?(Z|[+-]\d{2}:?\d{2})?)?$/.exec(value.trim());
  if (!match) return null;
  const [, year, month, day, hour, minute, second, offset] = match;
  const calendarDate = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  if (calendarDate.getUTCFullYear() !== Number(year) || calendarDate.getUTCMonth() + 1 !== Number(month)
    || calendarDate.getUTCDate() !== Number(day) || Number(hour ?? 0) > 23
    || Number(minute ?? 0) > 59 || Number(second ?? 0) > 59) return null;
  const timestamp = Date.parse(`${year}-${month}-${day}T${hour ?? "00"}:${minute ?? "00"}:${second ?? "00"}${offset ?? "+08:00"}`);
  if (!Number.isFinite(timestamp)) return null;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(timestamp);
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((item) => item.type === type)?.value ?? "";
  const dateKey = `${part("year")}-${part("month")}-${part("day")}`;
  const monthNumber = Number(part("month"));
  const dayNumber = Number(part("day"));
  const weekday = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", weekday: "short" }).format(timestamp);
  return {
    timestamp, dateKey, month: monthNumber, day: dayNumber,
    clock: hour === undefined ? null : `${part("hour")}:${part("minute")}`,
    dateLabel: `${part("year")}年${monthNumber}月${dayNumber}日 ${weekday}`,
  };
}

function readableTime(value: unknown): string {
  const moment = activityMoment(value);
  return moment ? `${moment.dateLabel} ${moment.clock ?? "时段待确认"}` : "时间待确认";
}

function activityTimeRange(activity: CampusActivity): string {
  const start = activityMoment(activity.start_time);
  const end = activityMoment(activity.end_time);
  if (!start) return "时间待确认";
  if (!start.clock) return "时段待确认";
  if (!end?.clock || end.timestamp < start.timestamp) return `${start.clock} · 结束时间待确认`;
  const endLabel = end.dateKey === start.dateKey ? end.clock : `${end.month}月${end.day}日 ${end.clock}`;
  return `${start.clock}–${endLabel}`;
}


function safeExternalHref(value: unknown): string | null {
  if (typeof value !== "string" || !value.trim() || /[\u0000-\u0020\u007f]/.test(value.trim())) return null;
  try {
    const url = new URL(value.trim());
    return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? value.trim() : null;
  } catch {
    return null;
  }
}

function activityTitle(item: CampusActivity): string {
  return String(item.title || item.name || "未命名活动");
}

const RICH_ENTITIES: Record<string, string> = {
  amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ",
  ldquo: "“", rdquo: "”", lsquo: "‘", rsquo: "’", middot: "·",
  mdash: "—", ndash: "–", hellip: "…", times: "×", bull: "•",
  copy: "©", reg: "®", trade: "™", deg: "°", laquo: "«", raquo: "»",
};

/** 富文本 → 可读纯文本（不使用 innerHTML，避免注入）。
 *
 *  2026-09-17 增强：后端已在工具出口清洗活动描述，这里是**兜底** —— 万一还有残留标签
 *  或实体（历史快照、其它来源），也绝不让用户看到 `<p>`/`&ldquo;` 这种东西。
 *  只处理文本，不解析 HTML，因此不存在注入面。
 */
function decodeRichText(value: string): string {
  let text = String(value ?? "");
  // 块级/换行标签 → 换行，其余标签剥掉
  text = text.replace(/<\s*(?:br|\/p|\/div|\/li|\/h[1-6]|\/tr)\s*\/?\s*>/gi, "\n");
  text = text.replace(/<[^>]{0,200}>/g, "");
  // 实体解码（两遍，兼容 &amp;ldquo; 这类二次转义）
  for (let pass = 0; pass < 2; pass += 1) {
    // 已知实体解码；**未知的也丢掉**：后端已用标准库解过，这里是兜底，
    // 不能让 `&ograve;` 这类既不在表里、又长得像残留的东西显示给用户
    text = text.replace(/&([a-zA-Z][a-zA-Z0-9]{1,9});/g, (_match, name: string) =>
      RICH_ENTITIES[name.toLowerCase()] ?? "");
    text = text.replace(/&#(x?[0-9a-fA-F]{1,7});/g, (match, raw: string) => {
      const code = raw[0] === "x" || raw[0] === "X"
        ? Number.parseInt(raw.slice(1), 16)
        : Number.parseInt(raw, 10);
      return Number.isFinite(code) && code > 0 && code <= 0x10ffff
        ? String.fromCodePoint(code)
        : match;
    });
  }
  return text.replace(/[ \t\u00a0]+/g, " ").replace(/\n{3,}/g, "\n\n").trim();
}

function groupBy<T>(items: T[], getKey: (item: T) => string): Array<[string, T[]]> {
  const groups = new Map<string, T[]>();
  items.forEach((item) => {
    const key = getKey(item);
    groups.set(key, [...(groups.get(key) ?? []), item]);
  });
  return Array.from(groups.entries());
}

function readableHost(value: string): string {
  try {
    return new URL(value).hostname.replace(/^www\./, "");
  } catch {
    return "公开来源";
  }
}

function serviceIcon(service: CampusServiceItem): LucideIcon {
  return namedServiceIcons[service.name] ?? categoryServiceIcons[service.category] ?? Landmark;
}

function uniqueServices(items: CampusServiceItem[]): CampusServiceItem[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = item.url.trim().toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function requestSuffix(query: string, category: string): string {
  const parameters = new URLSearchParams();
  if (query.trim()) parameters.set("query", query.trim());
  if (category) parameters.set("category", category);
  return parameters.size ? `?${parameters.toString()}` : "";
}

function useMobileCatalog(): boolean {
  const [mobile, setMobile] = useState(() => (
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 639px)").matches
      : false
  ));

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const query = window.matchMedia("(max-width: 639px)");
    const update = () => setMobile(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  return mobile;
}

function ServicesSkeleton() {
  return (
    <div className="campus-services-skeleton" role="status" aria-label="正在载入校园入口">
      <div className="section-kicker skeleton-line" />
      <div className="launch-grid launch-grid--featured">
        {Array.from({ length: 8 }, (_, index) => (
          <div className="launch-tile launch-tile--skeleton" key={index} aria-hidden="true">
            <span className="skeleton-line skeleton-line--short" />
            <span className="skeleton-line skeleton-line--title" />
            <span className="skeleton-line" />
            <span className="skeleton-line skeleton-line--short" />
          </div>
        ))}
      </div>
    </div>
  );
}

export function CampusWorkspace({ session, activeTab: controlledTab, onTabChange }: {
  session: SessionPayload;
  activeTab?: CampusTab;
  onTabChange?: (tab: CampusTab) => void;
}) {
  const active = useWorkspaceActive();
  const [filterOpen, setFilterOpen] = useWorkspaceDialog();
  const mobileCatalog = useMobileCatalog();
  const personal = usePersonalData();
  const accountActivities = session.principal.auth_mode === "cas" && session.principal.authenticated && !!personal.store;
  const activityEntry = personal.state.studentId === session.principal.id ? personal.state.resources.activities : undefined;
  const [internalTab, setInternalTab] = useState<CampusTab>("services");
  const activeTab = controlledTab ?? internalTab;
  const tabScroll = useTabScroll(activeTab);
  const setActiveTab = (tab: CampusTab) => { setInternalTab(tab); onTabChange?.(tab); };
  const detailTrigger = useRef<HTMLButtonElement | null>(null);
  const [selectedService, setSelectedService] = useState<CampusServiceItem | null>(null);
  const [services, setServices] = useState<CampusServices | null>(null);
  const [localActivities, setActivities] = useState<CampusActivities | null>(null);
  const [serviceSearch, setServiceSearch] = useState("");
  const [serviceQuery, setServiceQuery] = useState("");
  const [serviceCategory, setServiceCategory] = useState("");
  const [activitySearch, setActivitySearch] = useState("");
  const [activityQuery, setActivityQuery] = useState("");
  const [activityCategory, setActivityCategory] = useState("");
  const [activityModule, setActivityModule] = useState<ActivityModule | null>(null);
  const moduleButtons = useRef(new Map<ActivityModule, HTMLButtonElement>());
  const returnModuleFocus = useRef<ActivityModule | null>(null);
  const overviewScrollTop = useRef(0);
  const [openCategories, setOpenCategories] = useState<Map<string, boolean>>(() => new Map());
  const [serviceError, setServiceError] = useState<string | null>(null);
  const [localActivityError, setActivityError] = useState<string | null>(null);
  const [serviceLoading, setServiceLoading] = useState(true);
  const [localActivityLoading, setActivityLoading] = useState(true);
  const [selectedActivity, setSelectedActivity] = useState<CampusActivity | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailAttempt, setDetailAttempt] = useState(0);
  const detailCache = useRef(new Map<string, { item: CampusActivity; at: number }>());
  const activityLoading = accountActivities ? !!(activityEntry?.loading || personal.state.opening) : localActivityLoading;
  const activityError = accountActivities ? activityEntry?.error ?? null : localActivityError;
  const fullActivities = accountActivities ? activityEntry?.data ?? null : localActivities;
  const activityCategories = useMemo(() => Array.from(new Set((fullActivities?.items ?? [])
    .filter((item) => activityModule === null || activityModuleKey(item) === activityModule)
    .map((item) => String(item.category || "").trim()).filter(Boolean))), [fullActivities, activityModule]);
  const activities = useMemo(() => {
    if (!fullActivities) return null;
    const needle = activityQuery.toLocaleLowerCase();
    return { ...fullActivities, items: fullActivities.items.filter((item) =>
      (activityModule === null || activityModuleKey(item) === activityModule)
      && (!activityCategory || String(item.category || "").trim() === activityCategory)
      && (!needle || `${item.title || item.name || ""} ${item.description || ""} ${item.organizer || ""}`.toLocaleLowerCase().includes(needle))) };
  }, [fullActivities, activityQuery, activityCategory, activityModule]);
  const moduleCounts = useMemo(() => {
    const counts = new Map<ActivityModule, number>();
    for (const item of fullActivities?.items ?? []) {
      const key = activityModuleKey(item); counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [fullActivities]);
  useLayoutEffect(() => {
    if (tabScroll.ref.current) tabScroll.ref.current.scrollTop = activityModule === null ? overviewScrollTop.current : 0;
  }, [activityModule, tabScroll.ref]);
  useEffect(() => {
    if (active && activityModule === null && returnModuleFocus.current) {
      moduleButtons.current.get(returnModuleFocus.current)?.focus({ preventScroll: true }); returnModuleFocus.current = null;
    }
  }, [active, activityModule]);
  const openActivityModule = (key: ActivityModule) => {
    overviewScrollTop.current = tabScroll.ref.current?.scrollTop ?? 0;
    setActivityModule(key); setActivitySearch(""); setActivityQuery(""); setActivityCategory("");
  };
  const backToActivityModules = () => {
    returnModuleFocus.current = activityModule;
    setActivityModule(null); setActivitySearch(""); setActivityQuery(""); setActivityCategory("");
  };
  useEffect(() => {
    const id = selectedActivity?.id;
    setDetailError(null); setDetailLoading(false);
    if (!active || activeTab !== "activities" || !id || !accountActivities) return;
    const saved = detailCache.current.get(String(id));
    if (saved && Date.now() - saved.at < 15 * 60_000) {
      setSelectedActivity((current) => current?.id === id ? { ...current, ...saved.item } : current);
      return;
    }
    if (!personal.state.youngRefreshAllowed) { setDetailError("当前无法更新详情，显示已保存的活动信息。"); return; }
    const controller = new AbortController();
    setDetailLoading(true);
    void apiGet<{ item: CampusActivity; owner: { student_id: string }; stale?: boolean }>(`/campus/activities/${encodeURIComponent(String(id))}`, { signal: controller.signal }).then((value) => {
      if (controller.signal.aborted) return;
      if (value.owner?.student_id !== session.principal.id || String(value.item?.id) !== String(id)) throw new Error("活动详情账号不一致。");
      if (!value.stale) detailCache.current.set(String(id), { item: value.item, at: Date.now() });
      setSelectedActivity((current) => current?.id === id ? { ...current, ...value.item } : current);
      if (value.stale) setDetailError("显示上次成功详情，报名信息请到学校平台确认。");
    }).catch(() => { if (!controller.signal.aborted) setDetailError("详情暂时无法更新，已保留活动摘要。"); })
      .finally(() => { if (!controller.signal.aborted) setDetailLoading(false); });
    return () => controller.abort();
  }, [active, activeTab, selectedActivity?.id, accountActivities, personal.state.youngRefreshAllowed, session.principal.id, detailAttempt]);

  useEffect(() => {
    // A route change must not leave a detail sheet covering the new tab.
    detailTrigger.current = null;
    setSelectedService(null);
    setSelectedActivity(null);
  }, [activeTab, active]);

  const loadServices = useCallback(async (search = "", category = "") => {
    const cleanSearch = search.trim();
    setServiceQuery(cleanSearch);
    setOpenCategories(new Map());
    setServiceError(null);
    setServiceLoading(true);
    try {
      setServices(await apiGet<CampusServices>(`/campus/services${requestSuffix(cleanSearch, category)}`));
    } catch (reason) {
      setServiceError(reason instanceof Error ? reason.message : "无法加载校园入口。");
    } finally {
      setServiceLoading(false);
    }
  }, []);

  const loadActivities = useCallback(async (search = "", _category = "", force = false) => {
    const cleanSearch = search.trim();
    setActivityQuery(cleanSearch);
    if (accountActivities) {
      if (personal.state.studentId === session.principal.id) await personal.refresh(force, ["activities"]);
      return;
    }
    setActivityError(null);
    setActivityLoading(true);
    try {
      // limit=0 = 全量：活动界面展示**全部**报名中活动。
      // 后端默认 12、且旧实现硬顶 20，导致平台上 86 条活动只露出十几条。
      const parameters = new URLSearchParams();
      parameters.set("limit", "0");
      const result = await apiGet<CampusActivities>(`/campus/activities?${parameters.toString()}`);
      setActivities(result);
    } catch (reason) {
      setActivityError(reason instanceof Error ? reason.message : "无法加载校园活动。");
    } finally {
      setActivityLoading(false);
    }
  }, [accountActivities, personal.refresh, personal.state.studentId, session.principal.id]);

  useEffect(() => {
    if (active && activeTab === "activities" && accountActivities && personal.state.studentId === session.principal.id && personal.state.youngRefreshAllowed)
      void personal.refresh(false, ["activities"]);
  }, [active, activeTab, accountActivities, personal.state.studentId, personal.state.youngRefreshAllowed, session.principal.id, personal.refresh]);

  const requestedTabs = useRef(new Set<CampusTab>());
  useEffect(() => {
    if (!active || activeTab === "tools" || requestedTabs.current.has(activeTab)) return;
    requestedTabs.current.add(activeTab);
    if (activeTab === "services") void loadServices();
    else void loadActivities();
  }, [active, activeTab, loadActivities, loadServices]);

  const categories = services?.categories ?? [];
  const allServices = useMemo(() => uniqueServices(services?.items ?? []), [services]);
  const servicesFiltered = Boolean(serviceQuery || serviceCategory);
  const featuredServices = useMemo(
    () => allServices
      .filter((service) => service.featured)
      .sort((left, right) => (left.priority ?? Number.MAX_SAFE_INTEGER) - (right.priority ?? Number.MAX_SAFE_INTEGER)),
    [allServices],
  );
  const visibleFeatured = mobileCatalog ? featuredServices.slice(0, 4) : featuredServices;
  const directoryServices = servicesFiltered ? allServices : allServices.filter((service) => !visibleFeatured.includes(service));
  const serviceGroups = useMemo(
    () => groupBy(directoryServices, (service) => service.category || "其他入口"),
    [directoryServices],
  );
  const activityGroups = useMemo(() => {
    const sorted = (activities?.items ?? []).map((activity, index) => ({ activity, index, start: activityMoment(activity.start_time) }))
      .sort((left, right) => (left.start?.timestamp ?? Infinity) - (right.start?.timestamp ?? Infinity) || left.index - right.index);
    return groupBy(sorted, ({ start }) => start?.dateKey ?? "unknown");
  }, [activities]);
  const activitiesFiltered = Boolean(activityQuery || activityCategory);

  const currentSearch = activeTab === "services" ? serviceSearch : (activeTab === "activities" ? activitySearch : "");
  const currentCategory = activeTab === "services" ? serviceCategory : (activeTab === "activities" ? activityCategory : "");
  const currentCategories = activeTab === "services" ? categories : activityCategories;
  const currentLoading = activeTab === "services" ? serviceLoading : activityLoading;

  const submitSearch = () => {
    if (activeTab === "services") void loadServices(serviceSearch, serviceCategory);
    else if (activeTab === "activities") setActivityQuery(activitySearch.trim());
  };

  const changeCategory = (category: string) => {
    if (activeTab === "services") {
      setServiceCategory(category);
      void loadServices(serviceSearch, category);
    } else {
      setActivityCategory(category);
    }
  };

  const clearFilters = () => {
    if (activeTab === "services") {
      setServiceSearch("");
      setServiceCategory("");
      void loadServices();
    } else {
      setActivitySearch("");
      setActivityCategory("");
      setActivityQuery("");
    }
  };

  const toggleCategory = (category: string) => {
    setOpenCategories((current) => {
      const next = new Map(current);
      next.set(category, !(current.get(category) ?? servicesFiltered));
      return next;
    });
  };

  const serviceEntry = (service: CampusServiceItem, _index: number, quick = false) => {
    const href = safeExternalHref(service.url);
    const Icon = serviceIcon(service);
    if (!mobileCatalog && href) return <a key={service.url} className="campus-service-row" href={href}
      target="_blank" rel="noopener noreferrer" aria-label={`打开 ${service.name}`}>
      <span className="campus-service-icon"><Icon size={18} aria-hidden="true" /></span>
      <strong>{service.name}</strong><ChevronRight size={15} aria-hidden="true" />
    </a>;
    return <button key={service.url} className={quick ? "campus-quick-service" : "campus-service-row"}
      type="button" aria-label={`查看 ${service.name}`} onClick={(event) => { detailTrigger.current = event.currentTarget; setSelectedService(service); }}>
      <span className="campus-service-icon"><Icon size={20} aria-hidden="true" /></span>
      <strong>{service.name}</strong>
      <ChevronRight size={15} aria-hidden="true" />
    </button>;
  };

  const showPersonalOverview = activeTab === "activities" && activityModule === null && canShowYoung(session);
  const workspaceHeading = <>
      {!showPersonalOverview && <header className="workspace-header campus-header">
        <div className="campus-heading-row">
          {activeTab === "tools" && <button className="icon-button campus-module-back" type="button" aria-label="返回校园服务" onClick={() => setActiveTab("services")}><ChevronRight size={18} aria-hidden="true" /></button>}
          {activeTab === "activities" && activityModule !== null && <button className="icon-button campus-module-back" type="button" aria-label="返回活动分类" onClick={backToActivityModules}><ChevronRight size={18} aria-hidden="true" /></button>}
          <h1>{activeTab === "activities" ? activityModule === null ? "校园活动" : `${ACTIVITY_MODULES.find((module) => module.key === activityModule)?.title}活动` : activeTab === "tools" ? "校园工具" : "校园服务"}</h1>
        </div>
        {(activeTab === "services" || (activeTab === "activities" && activityModule !== null)) && <form className="campus-search" onSubmit={(event) => { event.preventDefault(); submitSearch(); }}>
          <Search size={17} aria-hidden="true" />
          <input
            aria-label={activeTab === "services" ? "搜索校园服务" : "搜索校园活动"}
            value={currentSearch}
            onChange={(event) => {
              if (activeTab === "services") setServiceSearch(event.target.value);
              else setActivitySearch(event.target.value);
            }}
            placeholder={activeTab === "services" ? "搜索办事入口" : "搜索本类活动"}
            enterKeyHint="search"
          />
          <button type="submit" disabled={currentLoading}>搜索</button>
        </form>}
      </header>}
      <div className="campus-toolbar">
        <Tabs.List className="tabs-list tabs-list--compact campus-primary-tabs" aria-label="校园信息类型">
          <Tabs.Trigger value="services"><Landmark size={15} />办事入口</Tabs.Trigger>
          <Tabs.Trigger value="activities"><Sparkles size={15} />活动</Tabs.Trigger>
          <Tabs.Trigger value="tools"><Wrench size={15} />校园工具</Tabs.Trigger>
        </Tabs.List>
        {(activeTab === "services" || (activeTab === "activities" && activityModule !== null)) && <div className="compact-select campus-filter"> <span>{activeTab === "activities" ? "项目类型" : "类别"}</span>
          <DropdownMenu.Root open={filterOpen} onOpenChange={setFilterOpen}>
            <DropdownMenu.Trigger asChild><button type="button" className="campus-filter-trigger" aria-label={`${activeTab === "activities" ? "项目类型" : "类别"}：${currentCategory || "全部"}`}><span>{currentCategory || "全部"}</span><ChevronDown size={16} aria-hidden="true" /></button></DropdownMenu.Trigger>
            <DropdownMenu.Portal><DropdownMenu.Content className="campus-filter-menu" align="start" sideOffset={6} collisionPadding={12}>
              <DropdownMenu.RadioGroup value={currentCategory} onValueChange={changeCategory}>
                {["", ...currentCategories].map((category) => <DropdownMenu.RadioItem className="campus-filter-option" key={category} value={category}><span>{category || "全部"}</span><DropdownMenu.ItemIndicator>✓</DropdownMenu.ItemIndicator></DropdownMenu.RadioItem>)}
              </DropdownMenu.RadioGroup>
            </DropdownMenu.Content></DropdownMenu.Portal>
          </DropdownMenu.Root>
        </div>}
        {activeTab !== "tools" && (currentSearch || currentCategory) && (
          <button className="text-command" type="button" onClick={clearFilters}>清除筛选</button>
        )}
      </div>
  </>;
  return (
    <Tabs.Root data-personal-overview={showPersonalOverview} className="workspace-tabs campus-workspace" data-controlled={controlledTab !== undefined} data-campus-tab={activeTab} data-activity-overview={activeTab === "activities" && activityModule === null} value={activeTab} onValueChange={(value) => setActiveTab(value as CampusTab)}>
      {activeTab === "activities" && workspaceHeading}
      <div className="tabs-scroll" {...tabScroll}>
        {activeTab !== "activities" && workspaceHeading}
        <RetainedTabContent activeValue={activeTab} value="services" className="campus-content" data-loading={serviceLoading}>
          {serviceError && services && <div className="inline-alert" role="alert">{serviceError}</div>}
          {serviceLoading && !services ? <ServicesSkeleton /> : !services ? (
            <WorkspaceError message={serviceError ?? "校园入口暂不可用。"} onRetry={() => void loadServices(serviceSearch, serviceCategory)} />
          ) : (
            <>
              {!servicesFiltered && featuredServices.length > 0 && (
                <section className="campus-featured" aria-labelledby="campus-featured-title">
                  <header className="campus-section-heading">
                    <div><span>QUICK ACCESS</span><h2 id="campus-featured-title">常用入口</h2></div>
                  </header>
                  <div className="campus-quick-services">
                    {visibleFeatured.map((service, index) => serviceEntry(service, index, true))}
                  </div>
                </section>
              )}
              <section className="campus-directory" aria-labelledby="campus-directory-title">
                <header className="campus-section-heading campus-section-heading--directory">
                  <div><span>{servicesFiltered ? "SEARCH RESULT" : "DIRECTORY"}</span><h2 id="campus-directory-title">{servicesFiltered ? "筛选结果" : "全部服务"}</h2></div>
                </header>
                {directoryServices.length ? (
                  <div className="catalog-groups catalog-groups--tiles">
                    {serviceGroups.map(([category, items]) => {
                      const open = !mobileCatalog || (openCategories.get(category) ?? servicesFiltered);
                      return (
                        <section className="catalog-group catalog-group--tiles" data-open={open} key={category}>
                          <header className="catalog-group__heading">
                            <h3>{mobileCatalog ? <button className="catalog-category-toggle" type="button"
                              aria-label={`${open ? "收起" : "展开"}${category}`} aria-expanded={open}
                              onClick={() => toggleCategory(category)}>
                              <span>{category}</span><small>{items.length}</small><ChevronDown size={17} aria-hidden="true" />
                            </button> : category}</h3>
                            {!mobileCatalog && <span>{items.length} 个入口</span>}
                          </header>
                          {open && <div className="campus-service-list">
                            {items.map((service, index) => serviceEntry(service, index))}
                          </div>}
                        </section>
                      );
                    })}
                  </div>
                ) : <div className="empty-result">{servicesFiltered ? "没有匹配的校园入口" : "所有入口已显示在常用服务中"}</div>}
              </section>
              <div className="campus-source-note"><SourceBadge source={services.source} /></div>
            </>
          )}
          {mobileCatalog && <button className="campus-tools-entry" type="button" onClick={() => setActiveTab("tools")}>
            <Wrench size={17} aria-hidden="true" /><span>校园工具</span><small>浏览与提交</small><ChevronRight size={17} aria-hidden="true" />
          </button>}
        </RetainedTabContent>
        <RetainedTabContent activeValue={activeTab} value="activities" className="campus-content" data-loading={activityLoading}>
          {activityModule === null && <YoungCard session={session} />}
          {showPersonalOverview && <h2 className="campus-activities-title">校园活动</h2>}
          {accountActivities && <div className="personal-sync campus-activity-meta" role="status">
            <span>{activities && `${activities.items.length} 项活动 · `}{activityLoading ? "正在更新…" : activityEntry?.stale ? "本机缓存 · 待更新" : activities ? "已更新" : "尚未获取活动"}
              {activityEntry?.fetchedAt && ` · ${new Date(activityEntry.fetchedAt).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })}`}
            </span>
            <button type="button" aria-label="刷新活动" disabled={activityLoading || !personal.state.youngRefreshAllowed} onClick={() => void loadActivities(activitySearch, activityCategory, true)}><RefreshCw size={15} aria-hidden="true" /></button>
          </div>}
          {activityError && activities && <div className="inline-alert" role="alert">{activityError}</div>}
          {activityLoading && !activities ? <WorkspaceLoading label="正在汇集校园公开活动" /> : !activities ? (
            <WorkspaceError message={activityError ?? (accountActivities && !personal.state.youngRefreshAllowed ? "当前离线，尚无本机活动数据。" : "校园活动暂不可用。")} onRetry={() => void loadActivities(activitySearch, activityCategory, true)} />
          ) : (
            <>
              {!accountActivities && <div className="content-source-row">
                <span>{activitiesFiltered ? `${activities.items.length} 条匹配活动` : `${activities.items.length} 条公开活动`}</span>
                <SourceBadge source={activityEntry?.stale ? { ...activities.source, stale: true, label: "本机缓存 · 青春科大" } : activities.source} />
              </div>}
              {activityModule === null ? (
                <ul className="campus-module-list" aria-label="按五育分类的活动">
                  {ACTIVITY_MODULES.map((module) => {
                    const count = moduleCounts.get(module.key) ?? 0;
                    return <li key={module.key}><button type="button" className="campus-module-row" data-module={module.key}
                      aria-label={`${module.title}，${count} 项活动`}
                      ref={(button) => { if (button) moduleButtons.current.set(module.key, button); else moduleButtons.current.delete(module.key); }}
                      onClick={() => openActivityModule(module.key)}>
                      <span className={`campus-module-mark campus-module-mark--${module.key}`} aria-hidden="true">{module.mark}</span>
                      <strong>{module.title}</strong><span>{count} 项</span><ChevronRight size={15} aria-hidden="true" />
                    </button></li>;
                  })}
                </ul>
              ) : activities.items.length ? (
                <ul className="campus-activity-groups" aria-label="按日期排列的活动">
                  {activityGroups.map(([date, items]) => (
                    <li className="campus-activity-group" key={date}>
                      <header className="campus-activity-date-heading"><h2>{items[0].start?.dateLabel ?? "时间待确认"}</h2><span>{items.length} 场</span></header>
                      <div className="campus-activity-list">
                        {items.map(({ activity, index }) => (
                          <button className="campus-activity-row" data-module={activityModuleKey(activity)} type="button"
                            key={`${String(activity.id ?? activityTitle(activity))}-${index}`}
                            onClick={(event) => { detailTrigger.current = event.currentTarget; setSelectedActivity(activity); }}>
                            <span className="campus-activity-info">
                              <strong>{activityTitle(activity)}</strong>
                              <span className="campus-activity-arrangement">{activityTimeRange(activity)} · {String(activity.location || "").trim() || "地点待确认"}</span>
                            </span>
                            <ChevronRight className="campus-activity-chevron" size={15} aria-hidden="true" />
                          </button>
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : <div className="empty-result">暂无匹配的公开活动</div>}
              <Limitations items={activities.limitations} />
            </>
          )}
          {activityModule === null && <YoungActivityNotes session={session} />}
        </RetainedTabContent>
        <Dialog.Root open={active && activeTab === "activities" && selectedActivity !== null} onOpenChange={(open) => { if (!open) setSelectedActivity(null); }}>
          <Dialog.Portal>
            <Dialog.Overlay className="dialog-overlay" />
            <Dialog.Content className="dialog-content activity-detail campus-detail-sheet" onCloseAutoFocus={(event) => { event.preventDefault(); if (active) detailTrigger.current?.focus(); }}>
              {selectedActivity && (() => {
                const a = selectedActivity;
                const sourceHref = safeExternalHref(a.url);
                const meta: Array<[string, string]> = [
                  ["活动时间", `${activityMoment(a.start_time)?.dateLabel ?? ""} ${activityTimeRange(a)}`.trim()],
                  ["报名截止", a.deadline ? readableTime(a.deadline) : "截止待确认"],
                  ["活动地点", String(a.location || "").trim() || "地点待确认"],
                  ["主办方", String(a.organizer || "")],
                  ["联系方式", String(a.contact || "")],
                ].filter(([, value]) => value.trim()) as Array<[string, string]>;
                return (
                  <>
                    <div className="dialog-heading">
                      <div>
                        <Dialog.Title>{activityTitle(a)}</Dialog.Title>
                        <Dialog.Description>{a.category || "校园活动"}{a.form ? ` · ${String(a.form)}` : ""}</Dialog.Description>
                      </div>
                      <Dialog.Close className="icon-button" aria-label="关闭"><X size={18} /></Dialog.Close>
                    </div>
                    {detailLoading && <p role="status">正在补充活动详情…</p>}
                    {detailError && <p role="status">{detailError}{personal.state.youngRefreshAllowed && <button className="text-command" type="button" onClick={() => setDetailAttempt((value) => value + 1)}>重试详情</button>}</p>}
                    <dl className="activity-detail__meta">
                      {meta.map(([label, value]) => (
                        <div key={label} className="activity-detail__meta-row">
                          <dt>{label}</dt>
                          <dd>{value}</dd>
                        </div>
                      ))}
                    </dl>
                    {a.description && (
                      <p className="activity-detail__body">{decodeRichText(String(a.description))}</p>
                    )}
                    {sourceHref && (
                      <a className="command-button activity-detail__link" href={sourceHref} target="_blank" rel="noopener noreferrer">
                        <ExternalLink size={15} />查看活动来源
                      </a>
                    )}
                  </>
                );
              })()}
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
        <Dialog.Root open={active && activeTab === "services" && selectedService !== null} onOpenChange={(open) => { if (!open) setSelectedService(null); }}>
          <Dialog.Portal>
            <Dialog.Overlay className="dialog-overlay" />
            <Dialog.Content className="dialog-content campus-detail-sheet campus-service-detail" onCloseAutoFocus={(event) => { event.preventDefault(); if (active) detailTrigger.current?.focus(); }}>
              {selectedService && <>
                <div className="dialog-heading"><div><Dialog.Title>{selectedService.name}</Dialog.Title><Dialog.Description>{selectedService.category} · 配置审核入口</Dialog.Description></div><Dialog.Close className="icon-button" aria-label="关闭"><X size={18} /></Dialog.Close></div>
                <p className="activity-detail__body">{selectedService.description || "暂无补充说明。"}</p>
                <dl className="activity-detail__meta"><div className="activity-detail__meta-row"><dt>入口域名</dt><dd>{safeExternalHref(selectedService.url) ? readableHost(selectedService.url) : "链接待核验"}</dd></div></dl>
                {services && <SourceBadge source={services.source} />}
                {safeExternalHref(selectedService.url) && <a className="command-button activity-detail__link" href={safeExternalHref(selectedService.url)!} target="_blank" rel="noopener noreferrer"><ExternalLink size={16} aria-hidden="true" />打开服务入口</a>}
              </>}
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
        <RetainedTabContent activeValue={activeTab} value="tools" className="campus-content campus-content--tools">
          <CampusToolsView session={session} />
        </RetainedTabContent>
      </div>
    </Tabs.Root>
  );
}
