import { Select } from "../ui/Select";
import { useWorkspaceDialog } from "./WorkspaceActivity";
import { authEpoch } from "../lib/authEpoch";
import { usePersonalData, PersonalSyncStatus } from "../data/PersonalDataProvider";
import { HomeWelcome } from "../components/HomeWelcome";
import { CopyButton } from "../components/CopyButton";
import { RecentChatSidebar } from "../components/RecentChatSidebar";
import { StructuredResult } from "../components/StructuredResult";
import * as Dialog from "@radix-ui/react-dialog";
import * as Tooltip from "@radix-ui/react-tooltip";
import { AlertTriangle, ArrowDown, Bot, CalendarRange, Check, Clipboard, Database, Globe2, History, Library, Menu, Plus, ChevronRight, MessageSquarePlus, Moon, Pencil, RotateCcw, Search, Send, Sparkles, Square, Sun, ThumbsDown, ThumbsUp, Trash2, X, LogIn } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useAppearance } from "../appearance/AppearanceProvider";
import { Sheet } from "../ui/Sheet";
import { Skeleton } from "../ui/Skeleton";
import { useVisualViewport } from "../hooks/useVisualViewport";
import { emitMascot, emitPetFeedback } from "../mascot/events";
import { questionReaction, stageReaction, toolReaction } from "../mascot/reactions";
import "../styles/chat.css";
import { ConfirmDialog } from "../components/WorkspacePrimitives";
import { starterPromptsFor } from "../data/starterPrompts";
import type { StarterPromptIcon } from "../data/starterPrompts";
import {
  clearLocalConversations,
  deleteLocalConversation,
  listLocalConversations,
  putLocalConversation,
  type LocalConversation,
} from "../lib/anonymousHistory";
import { ApiClientError, apiDelete, apiGet, apiMutation, streamRunEvents } from "../lib/api";
import type {
  AcademicSchedule,
  ChatMessage,
  ChatRunCreated,
  CampusActivity,
  ConversationDetail,
  ConversationSummary,
  PublicConfig,
  RetrievalMode,
  SessionPayload,
  Source,
  SseEnvelope,
  Theme,
  StructuredBlock,
} from "../types";

const STREAM_PLACEHOLDER = "小蛙助手正在为你整理答案，请稍候…";
const STOPPED_NOTICE = "已停止生成。";
const CONTINUE_ANSWER = "请从刚才的回答截断处继续往下写";
const PUBLIC_WEB_FOLLOW_UP = /^(?:错误|错了|不对|不正确|再查一次|再查一下|重新查一下|重新查|再核实一下|请再核实一下|具体呢|具体点|详细点|真的吗|确定吗)[。！？!?…]*$/u;

const loadRenderedAnswer = () => import("../components/RenderedAnswer");
const RenderedAnswer = lazy(() => loadRenderedAnswer().then((module) => ({ default: module.RenderedAnswer })));

interface ChatWorkspaceProps {
  beforeChatSend?: (signal?: AbortSignal) => Promise<void>;
  active?: boolean;
  config: PublicConfig;
  session: SessionPayload;
  theme?: Theme;
  onThemeToggle?: () => void;
  seededQuestion?: string;
  onSeedConsumed?: () => void;
}

const stageLabels: Record<string, string> = {
  queued: "已进入队列",
  local_retrieval: "检索本地资料",
  web_search: "联网搜索",
  web_fetch: "读取公开页面",
  evidence_check: "核验证据",
  answering: "组织回答",
  action: "处理中",
  缓存命中: "读取已存回答",
};

const starterPromptIcons: Record<StarterPromptIcon, LucideIcon> = {
  calendar: CalendarRange,
  rules: Clipboard,
  reviews: ThumbsUp,
  services: Globe2,
  activities: Sparkles,
  library: Library,
  schedule: CalendarRange,
  grades: Check,
  program: Database,
  recommend: Search,
  conflict: AlertTriangle,
  agenda: History,
};

function nowIso(): string {
  return new Date().toISOString();
}

function greetingParts(now = new Date()): { greet: string; date: string } {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { hour: "numeric", hourCycle: "h23", timeZone: "Asia/Shanghai" }).format(now));
  const greet = hour < 12 ? "早上好" : hour < 18 ? "下午好" : "晚上好";
  const date = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", weekday: "long", timeZone: "Asia/Shanghai" }).format(now);
  return { greet, date };
}

function withStage(message: ChatMessage, stage: string, actionMessage?: string): ChatMessage {
  return {
    ...message,
    stage,
    stages: message.stages?.includes(stage) ? message.stages : [...(message.stages ?? []), stage],
    stageMessage: actionMessage ?? (stage === message.stage ? message.stageMessage : ""),
  };
}

// The same table may be pushed more than once or reordered in the final payload.
function tableKey(table: StructuredBlock): string {
  return `${table.title}|${table.source_tool ?? ""}|${JSON.stringify(table.rows ?? [])}`;
}

interface TodayCourse {
  name: string;
  start: string;
  end: string;
  location: string;
}

function todaysCourses(schedule: AcademicSchedule | null): TodayCourse[] {
  if (!schedule || schedule.current_week == null) return [];
  const dayName = new Intl.DateTimeFormat("en-US", { weekday: "short", timeZone: "Asia/Shanghai" }).format(new Date());
  const weekday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(dayName) + 1;
  return schedule.courses
    .flatMap((course) =>
      (course.meetings ?? [])
        .filter((meeting) => meeting.weekday === weekday && meeting.week_numbers.includes(schedule.current_week as number))
        .map((meeting) => ({
          name: course.course_name ?? "课程",
          start: meeting.start_time,
          end: meeting.end_time,
          location: meeting.location,
        })),
    )
    .sort((a, b) => a.start.localeCompare(b.start));
}

export function TodayPopup({ open, session }: { open: boolean; onClose: () => void; session: SessionPayload }) {
  const personalData = usePersonalData();
  const cas = session.principal.auth_mode === "cas";
  const cached = personalData.state.studentId === session.principal.id ? personalData.state.resources.schedule : undefined;
  const [localSchedule, setSchedule] = useState<AcademicSchedule | null>(null);
  const schedule = cas ? cached?.data ?? null : localSchedule;
  const [scheduleError, setScheduleError] = useState(false);
  // 2026-09-05 审核修复：区分「加载中/失败/真的无课」三态，加载与失败不再闪现「今日无课」
  const [scheduleLoaded, setScheduleLoaded] = useState(false);
  const [localActivities, setActivities] = useState<CampusActivity[] | null>(null);
  const sharedActivities = cas && !!personalData.store;
  const activityEntry = personalData.state.studentId === session.principal.id ? personalData.state.resources.activities : undefined;
  const today = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Shanghai" }).format(new Date());
  const activities = sharedActivities ? activityEntry?.data?.items.filter((item) => {
    const start = String(item.start_time || "").slice(0, 10);
    const end = String(item.end_time || item.start_time || "").slice(0, 10);
    return start ? start <= today && today <= end : String(item.deadline || "").slice(0, 10) === today;
  }) ?? null : localActivities;
  const personal = session.capabilities.personal_academic;
  useEffect(() => {
    if (open && personal && cas && personalData.state.studentId === session.principal.id && personalData.state.refreshAllowed) void personalData.refresh(false, ["schedule"]);
  }, [open, personal, cas, session.principal.id, personalData.state.studentId, personalData.state.refreshAllowed, personalData.refresh]);
  useEffect(() => {
    if (open && personal && sharedActivities && personalData.state.studentId === session.principal.id && personalData.state.youngRefreshAllowed)
      void personalData.refresh(false, ["activities"]);
  }, [open, personal, sharedActivities, session.principal.id, personalData.state.studentId, personalData.state.youngRefreshAllowed, personalData.refresh]);

  useEffect(() => {
    if (!open || !personal) return;
    let alive = true;
    setScheduleLoaded(false); setScheduleError(false);
    if (!cas) Promise.resolve(apiGet<AcademicSchedule>("/academic/schedule"))
      .then((data) => { if (alive && data) setSchedule(data); })
      .catch(() => { if (alive) setScheduleError(true); })
      .finally(() => { if (alive) setScheduleLoaded(true); });
    if (!sharedActivities) Promise.resolve(apiGet<{ items?: CampusActivity[] }>("/campus/activities?time_window=今日&limit=3"))
      .then((data) => { if (alive && data && Array.isArray(data.items)) setActivities(data.items); })
      .catch(() => { /* 静默 */ });
    return () => { alive = false; };
  }, [open, personal, cas, sharedActivities, session.principal.id]);

  if (!open || !personal) return null;
  const beijingDate = (value: Date) => new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Shanghai" }).format(value);
  const dateConfirmed = !cas || (!!cached?.fetchedAt && beijingDate(new Date(cached.fetchedAt)) === beijingDate(new Date()));
  const courses = dateConfirmed ? todaysCourses(schedule) : [];
  const loaded = cas ? !cached?.loading : scheduleLoaded;
  const failed = cas ? !!cached?.error || !schedule || !dateConfirmed : scheduleError || !schedule;
  return (
    <section className="today-card" aria-label="今日安排内容">
          <div className="dialog-heading"><h2>今日{schedule?.semester ? ` · ${schedule.semester}` : ""}{schedule?.current_week != null ? ` 第${schedule.current_week}周` : ""}</h2></div>
          <div className="today-popup-section">
            <div className="today-popup-section-title">📚 今日课程</div>
            {cas && <PersonalSyncStatus entry={cached} onRefresh={() => void personalData.refresh(true, ["schedule"])} />}
            {!loaded && !schedule ? (
              <div className="today-popup-empty">正在加载今日日程…</div>
            ) : !schedule || (courses.length === 0 && (failed || schedule.current_week == null)) ? (
              <div className="today-popup-empty">暂无法确认今日日程，请刷新课表。</div>
            ) : courses.length === 0 ? (
              <div className="today-popup-empty">今日无课</div>
            ) : (
              <ul className="today-popup-list">
                {courses.slice(0, 5).map((course, index) => (
                  <li key={`${course.start}-${course.name}-${index}`}>
                    <b>{course.start}</b> {course.name} · {course.location}
                  </li>
                ))}
              </ul>
            )}
          </div>
          {activities && activities.length > 0 && (
            <div className="today-popup-section">
              <div className="today-popup-section-title">🎯 今日可以报名</div>
              {sharedActivities && activityEntry?.stale && <small>上次保存的活动 · 报名前请刷新确认</small>}
              <ul className="today-popup-list today-popup-activities">
                {activities.slice(0, 3).map((item, index) => (
                  <li key={`${item.start_time}-${item.title}-${index}`} title={String(item.location ?? "")}>
                    <span className="today-popup-activity-name">📌 {item.title}</span>
                    <span className="today-popup-activity-meta">
                      {item.start_time ? String(item.start_time).slice(11, 16) : ""}
                      {item.location ? ` · ${item.location}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
    </section>
  );
}

function randomId(prefix: string): string {
  // crypto.randomUUID 仅在 HTTPS/localhost 安全上下文可用(HTTP 部署如 8850 会抛错),
  // 用时间戳+随机数组合替代,不依赖安全上下文。
  const rand = typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function"
    ? crypto.getRandomValues(new Uint32Array(1))[0].toString(36)
    : Math.random().toString(36).slice(2, 10);
  return `${prefix}-${Date.now().toString(36)}-${rand}`;
}

function toChatMessages(detail: ConversationDetail): ChatMessage[] {
  return detail.messages.map((message) => ({
    id: message.message_id,
    role: message.role,
    content: message.content,
    createdAt: message.created_at,
    runId: message.run_id ?? undefined,
    answerId: message.metadata?.answer_id,
    mode: message.metadata?.mode,
    claims: message.metadata?.claims,
    structured: message.metadata?.structured,
    sources: message.metadata?.sources,
    limitations: message.metadata?.limitations,
    terminalReason: message.metadata?.terminal_reason,
    truncated: message.metadata?.truncated,
    status: "completed",
  }));
}

function HistoryPanel({
  conversations,
  activeId,
  onSelect,
  onDelete,
  onClear,
}: {
  conversations: ConversationSummary[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onClear: () => void;
}) {
  return (
    <div className="chat-history">
      <div className="chat-history__header">
        <strong>最近记录</strong>
      </div>
      <div className="chat-history__list">
        {conversations.length === 0 ? (
          <div className="chat-history__empty">暂无历史记录</div>
        ) : conversations.map((conversation) => (
          <div className="history-row" data-active={conversation.conversation_id === activeId} key={conversation.conversation_id}>
            <button type="button" onClick={() => onSelect(conversation.conversation_id)}>
              <span>{conversation.title}</span>
              <small>{new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit" }).format(new Date(conversation.updated_at))}</small>
            </button>
            <ConfirmDialog
              title="删除这条会话？"
              description={`“${conversation.title}”删除后无法恢复。`}
              confirmLabel="删除会话"
              destructive
              onConfirm={() => onDelete(conversation.conversation_id)}
              trigger={(
                <button className="history-row__delete" type="button" aria-label={`删除会话 ${conversation.title}`}>
                  <Trash2 size={15} />
                </button>
              )}
            />
          </div>
        ))}
      </div>
      {conversations.length > 0 && (
        <ConfirmDialog
          title="清空全部历史？"
          description="当前账号或浏览器中的全部会话都会被永久删除。"
          confirmLabel="清空全部"
          destructive
          onConfirm={onClear}
          trigger={(
            <button className="text-command text-command--danger chat-history__clear" type="button">
              <Trash2 size={15} />清空历史
            </button>
          )}
        />
      )}
    </div>
  );
}

function RetrievalControl({ value, disabled, webEnabled, onChange }: {
  value: RetrievalMode;
  disabled: boolean;
  webEnabled: boolean;
  onChange: (mode: RetrievalMode) => void;
}) {
  // 2026-09-16：三选一（自动/联网/本地）收敛成一个「联网搜索」开关。
  // 「纯联网」不再是可选模式——联网只在**本地答不出来**时自动兜底；
  // 需要强制联网核一遍时，用回答下方的「强制联网重答」。
  const online = webEnabled && value !== "local";
  return (
    <div className="retrieval-control" role="group" aria-label="联网搜索">
      <button
        type="button"
        role="switch"
        aria-checked={online}
        data-active={online}
        disabled={disabled || !webEnabled}
        title={webEnabled
          ? (online ? "已开启：本地答不出来时会联网补充" : "已关闭：只用本地资料")
          : "联网服务当前未启用"}
        onClick={() => {
          if (!webEnabled) return;
          onChange(online ? "local" : "auto");
        }}
      >
        <Globe2 size={13} />联网搜索 · {online ? "开" : "关"}
      </button>
    </div>
  );
}

function StageStrip({ message }: { message: ChatMessage }) {
  if (message.status === "cancelled") return <p className="answer-stopped" role="status">{STOPPED_NOTICE}</p>;
  const current = message.stage;
  if (message.status !== "streaming" || !current) return null;
  return (
    <ol className="answer-timeline" aria-label="回答进度">
      {message.stages?.filter(stage => stage !== current).map(stage => (
        <li key={stage}><Check size={12} aria-hidden="true" />{stageLabels[stage] ?? "处理请求"}</li>
      ))}
      <li aria-current="step">
        <span className="answer-timeline__dot" aria-hidden="true" />
        <span role="status" className="answer-timeline__status">
          <strong>{stageLabels[current] ?? "正在处理"}</strong>
          {message.stageMessage && <span>{message.stageMessage}</span>}
        </span>
      </li>
    </ol>
  );
}

function answerBody(message: ChatMessage): string {
  if (message.status === "cancelled" && [STREAM_PLACEHOLDER, STOPPED_NOTICE].includes(message.content)) return "";
  return message.content;
}

// B1: 打字机渲染 — 流式期间逐块渐显 markdown, 完成后一次全显
function TypewrittenAnswer({ message, onAsk }: { message: ChatMessage; onAsk?: (question: string) => void }) {
  const active = message.status === "streaming";
  const full = answerBody(message);
  const cards = useMemo(() => message.structured?.map(table => (
    <StructuredResult key={tableKey(table)} table={table} onAsk={onAsk} />
  )), [message.structured, onAsk]);
  const [shown, setShown] = useState(active ? 0 : full.length);
  useEffect(() => {
    if (!active) {
      setShown((prev) => (prev === full.length ? prev : full.length));
      return;
    }
    let raf = 0;
    const tick = () => {
      setShown((prev) => {
        if (prev >= full.length) return prev;
        const step = Math.max(4, Math.ceil(full.length / 150));
        return Math.min(full.length, prev + step);
      });
      raf = window.requestAnimationFrame(tick);
    };
    raf = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(raf);
  }, [active, full]);
  return (
    <>
      <RenderedAnswer
        content={full.slice(0, shown)}
        sources={message.sources ?? []}
        claims={active ? [] : message.claims ?? []}
        limitations={message.limitations ?? []}
        stages={active ? [] : message.stages ?? []}
      >
        {active && <span className="streaming-cursor" aria-label="正在生成" />}
        {cards}
      </RenderedAnswer>
    </>
  );
}

// B5: 编辑态输入框
function UserMessageEditor({ message, onCancel, onSave }: {
  message: ChatMessage;
  onCancel: (message: ChatMessage) => void;
  onSave: (message: ChatMessage, text: string) => void;
}) {
  const [text, setText] = useState(message.content);
  return (
    <div className="user-message-editor">
      <textarea
        aria-label="编辑问题"
        value={text}
        onChange={(event) => setText(event.target.value)}
        rows={2}
        maxLength={8000}
        autoFocus
      />
      <div className="user-message-editor__actions">
        <button className="secondary-button" type="button" onClick={() => onCancel(message)}>取消</button>
        <button className="command-button" type="button" disabled={!text.trim()} onClick={() => onSave(message, text)}>重新生成</button>
      </div>
    </div>
  );
}

function FeedbackDialog({
  message,
  csrfToken,
  initialCategory,
}: {
  message: ChatMessage;
  csrfToken: string;
  initialCategory: "helpful" | "incorrect";
}) {
  const [open, setOpen] = useWorkspaceDialog();
  const [category, setCategory] = useState(initialCategory);
  const [detail, setDetail] = useState("");
  const [status, setStatus] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState<string | null>(null);
  if (!message.answerId || !message.runId) return null;

  const submit = async () => {
    setStatus("sending");
    setError(null);
    try {
      await apiMutation(`/answers/${message.answerId}/feedback`, csrfToken, {
        method: "POST",
        body: JSON.stringify({ run_id: message.runId, category, detail }),
      });
      setStatus("sent");
    } catch (reason) {
      // 2026-09-17 修 P1-2：原来没有 try/catch —— 提交失败（如 422 说明含个人信息、
      // 网络错误）会让弹窗永远停在「提交中」，按钮禁用且没有任何提示，用户只能关掉重来。
      setStatus("idle");
      setError(reason instanceof Error ? reason.message : "反馈提交失败，请稍后重试。");
    }
  };
  const PositiveIcon = initialCategory === "helpful" ? ThumbsUp : ThumbsDown;
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button className="message-action" type="button" aria-label={initialCategory === "helpful" ? "回答有帮助" : "回答有问题"}>
          <PositiveIcon size={15} />
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content feedback-dialog">
          <div className="dialog-heading">
            <Dialog.Title>帮助小蛙助手校准答案</Dialog.Title>
            <Dialog.Close className="icon-button" aria-label="关闭"><X size={17} /></Dialog.Close>
          </div>
          {status === "sent" ? (
            <div className="feedback-success"><Check size={20} /><span>反馈已记录</span></div>
          ) : (
            <>
              <label className="field-label" htmlFor={`feedback-${message.id}`}>问题类型</label>
              <Select id={`feedback-${message.id}`} value={category} onValueChange={(selectedValue) => setCategory(selectedValue as typeof category)}>
                <option value="helpful">有帮助</option>
                <option value="incorrect">内容不正确</option>
                <option value="outdated">信息已过期</option>
                <option value="source_issue">来源有问题</option>
                <option value="other">其他</option>
              </Select>
              <label className="field-label" htmlFor={`feedback-detail-${message.id}`}>补充说明（可选）</label>
              <textarea id={`feedback-detail-${message.id}`} maxLength={1000} value={detail} onChange={(event) => setDetail(event.target.value)} rows={4} />
              {error && <p className="feedback-error" role="alert">{error}</p>}
              <div className="dialog-actions"><Dialog.Close className="secondary-button">取消</Dialog.Close><button className="command-button" disabled={status === "sending"} onClick={() => void submit()}>提交</button></div>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function ChatWorkspace({ config, session, theme, onThemeToggle, seededQuestion, onSeedConsumed, active = true, beforeChatSend }: ChatWorkspaceProps) {
  useVisualViewport();
  const { style } = useAppearance();
  const authenticated = session.capabilities.server_history;
  // 今日弹窗（2026-09-05）：登录（个人课表能力）打开即弹；演示阶段每次打开都显示
  const [todayPopupOpen, setTodayPopupOpen] = useState<boolean>(false);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [localConversations, setLocalConversations] = useState<LocalConversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("auto");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const toolsReturnFocus = useRef<HTMLElement | null>(null);
  const historyReturnFocus = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!active) {
      setHistoryOpen(false);
      setToolsOpen(false);
    }
  }, [active]);
  const openHistory = useCallback(() => {
    if (!active) return;
    historyReturnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setHistoryOpen(true);
  }, [active]);
  
    // 顶条/移动顶栏的历史按钮通过全局事件打开抽屉（状态在本组件内）
    useLayoutEffect(() => {
      if (!active) return;
      const open = openHistory;
      window.addEventListener("xiaowo:open-history", open);
      return () => window.removeEventListener("xiaowo:open-history", open);
    }, [active, openHistory]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [starterPromptsSuppressed, setStarterPromptsSuppressed] = useState(Boolean(seededQuestion));
  const streamController = useRef<AbortController | null>(null);
  const requestGeneration = useRef(0);
  const historyGeneration = useRef(0);
  const historyListController = useRef<AbortController | null>(null);
  const historyDetailController = useRef<AbortController | null>(null);
  const cancelHistoryDetail = useCallback(() => {
    historyDetailController.current?.abort();
    historyDetailController.current = null;
  }, []);
  const invalidateHistoryReads = useCallback(() => {
    historyGeneration.current++;
    historyListController.current?.abort();
    historyListController.current = null;
    cancelHistoryDetail();
  }, [cancelHistoryDetail]);
  const activeRun = useRef<string | null>(null);
  const messageScroll = useRef<HTMLDivElement | null>(null);
  const composerInput = useRef<HTMLTextAreaElement | null>(null);
  const composerForm = useRef<HTMLFormElement | null>(null);
  const followOutput = useRef(true);
  const endAnchor = useRef<HTMLDivElement | null>(null);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);
  const starterPrompts = useMemo(
    () => starterPromptsFor(session.capabilities.personal_academic),
    [session.capabilities.personal_academic],
  );

  const reloadHistory = useCallback(async () => {
    const generation = historyGeneration.current;
    historyListController.current?.abort();
    const controller = new AbortController();
    historyListController.current = controller;
    const current = () => generation === historyGeneration.current && historyListController.current === controller && !controller.signal.aborted;
    try {
      if (authenticated) {
        const payload = await apiGet<{ items: ConversationSummary[] }>("/conversations?limit=50", { signal: controller.signal });
        if (current()) setConversations(payload.items);
      } else {
        const items = await listLocalConversations();
        if (current()) { setLocalConversations(items); setConversations(items); }
      }
    } catch (reason) {
      if (current()) setError(reason instanceof Error ? reason.message : "无法读取历史。");
    }
  }, [authenticated]);

  useEffect(() => {
    invalidateHistoryReads();
    setConversations([]);
    setLocalConversations([]);
    setActiveId(null);
    setMessages([]);
    setBusy(false);
    activeRun.current = null;
    setStarterPromptsSuppressed(Boolean(seededQuestion));
    void reloadHistory().catch((reason) => setError(reason instanceof Error ? reason.message : "无法读取历史。"));
    return () => { requestGeneration.current++; invalidateHistoryReads(); streamController.current?.abort(); emitMascot("idle"); };
  }, [reloadHistory, session.principal.id, invalidateHistoryReads]);

  useEffect(() => {
    if (seededQuestion) {
      setDraft(seededQuestion);
      setStarterPromptsSuppressed(true);
      onSeedConsumed?.();
    }
  }, [onSeedConsumed, seededQuestion]);

  // Grow with the draft, with internal scrolling after six lines.
  useEffect(() => {
    const input = composerInput.current;
    if (!input || !active) return;
    input.style.height = "auto";
    input.style.height = `${Math.min(132, Math.max(44, input.scrollHeight))}px`;
  }, [draft, active]);

  useEffect(() => {
    const form = composerForm.current;
    if (!form || typeof ResizeObserver === "undefined") return;
    const update = () => document.documentElement.style.setProperty("--composer-height", `${form.getBoundingClientRect().height + 20}px`);
    const observer = new ResizeObserver(update);
    observer.observe(form);
    update();
    return () => { observer.disconnect(); document.documentElement.style.removeProperty("--composer-height"); };
  }, []);

  const selectStarterPrompt = useCallback((question: string) => {
    setDraft(question);
    window.setTimeout(() => {
      composerInput.current?.focus();
      composerInput.current?.setSelectionRange(question.length, question.length);
    }, 0);
  }, []);

  useEffect(() => {
    if (!active) return;
    if (messages.length === 0) {
      if (messageScroll.current) messageScroll.current.scrollTop = 0;
      return;
    }
    if (!followOutput.current) return;
    endAnchor.current?.scrollIntoView({ behavior: busy ? "auto" : "smooth", block: "end" });
  }, [active, busy, messages]);

  const handleMessageScroll = useCallback(() => {
    const element = messageScroll.current;
    if (!element) return;
    const nearBottom = element.scrollHeight - element.scrollTop - element.clientHeight < 120;
    if (nearBottom === followOutput.current) return;
    followOutput.current = nearBottom;
    setShowJumpToLatest(!nearBottom);
  }, []);

  const jumpToLatest = useCallback(() => {
    followOutput.current = true;
    setShowJumpToLatest(false);
    endAnchor.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, []);

  const persistLocal = useCallback(async (nextMessages: ChatMessage[], conversationId: string, selectedMode: RetrievalMode) => {
    const existing = localConversations.find((item) => item.conversation_id === conversationId);
    const timestamp = nowIso();
    const title = nextMessages.find((item) => item.role === "user")?.content.slice(0, 48) || "新对话";
    await putLocalConversation({
      conversation_id: conversationId,
      title,
      created_at: existing?.created_at ?? timestamp,
      updated_at: timestamp,
      mode: selectedMode,
      messages: nextMessages,
    });
    await reloadHistory();
  }, [localConversations, reloadHistory]);

  const updateAssistant = useCallback((messageId: string, updater: (message: ChatMessage) => ChatMessage) => {
    setMessages((current) => current.map((message) => message.id === messageId ? updater(message) : message));
  }, []);

  const failAnswer = useCallback((assistantId: string, reason: string, loginRequired: boolean,
    conversationId: string | null, selectedMode: RetrievalMode) => {
    setMessages(current => {
      const next = current.map(message => {
        if (message.id !== assistantId) return message;
        const content = [STREAM_PLACEHOLDER, STOPPED_NOTICE].includes(message.content) ? "" : message.content;
        if (content.trim() || message.sources?.length || message.structured?.length) {
          return { ...message, content, status: "failed" as const, truncated: true, terminalReason: "STREAM_INTERRUPTED",
            limitations: [...(message.limitations ?? []), reason] };
        }
        return { ...message, content: reason, status: loginRequired ? "login_required" as const : "failed" as const };
      });
      if (!authenticated && conversationId && next.some(item => item.id === assistantId && item.truncated)) {
        void persistLocal(next, conversationId, selectedMode);
      }
      return next;
    });
  }, [authenticated, persistLocal]);

  const handleEvent = useCallback((event: SseEnvelope, assistantId: string, conversationId: string | null, selectedMode: RetrievalMode) => {
    const data = event.data as Record<string, unknown>;
    if (event.type === "stage.changed" || event.type === "run.created") {
      const stage = String(data.stage ?? "queued");
      const note = String(data.message ?? "");
      const reaction = stageReaction(stage, note);
      if (reaction) emitMascot("think", reaction);
      updateAssistant(assistantId, (message) => withStage(message, stage, note));
      return;
    }
    if (event.type === "data.table") {
      const table = data as unknown as StructuredBlock;
      const reaction = toolReaction(String(table.source_tool ?? ""));
      if (reaction) emitMascot("think", reaction);
      updateAssistant(assistantId, (message) => {
        // 同一张卡服务端可能推两次（act 节点实时推 + run 结束重推），按内容指纹覆盖去重。
        // 键必须含内容指纹：只用 title|source_tool|行数 会把「内容不同但同形」的卡误删。
        const incomingKey = tableKey(table);
        const existing = (message.structured ?? []).filter((t) => tableKey(t) !== incomingKey);
        return { ...message, structured: [...existing, table] };
      });
      return;
    }
    if (event.type === "source.found") {
      updateAssistant(assistantId, (message) => ({
        ...message,
        sources: [...(message.sources ?? []).filter((source) => source.source_id !== data.source_id), data as unknown as Source],
      }));
      return;
    }
    // Legacy thought events contain model reasons, not observable query actions.
    if (event.type === "thought.step") return;
    if (event.type === "answer.delta") {
      updateAssistant(assistantId, (message) => ({
        ...withStage(message, "answering"), content: message.content + String(data.delta ?? ""),
      }));
      return;
    }
    if (event.type === "answer.segment") {
      updateAssistant(assistantId, (message) => data.placeholder === true
        ? { ...withStage(message, message.stage === "answering" ? "action" : message.stage ?? "queued"), content: "" }
        : { ...withStage(message, "answering"), content: String(data.markdown ?? message.content) });
      return;
    }
    if (event.type === "answer.completed") {
      const terminalReason = String(data.terminal_reason ?? "completed");
      const incomplete = ["EVIDENCE_INSUFFICIENT", "CRAWL_BLOCKED", "GENERATION_TIMEOUT_PARTIAL"].includes(terminalReason);
      emitMascot(incomplete ? "error" : "success", incomplete ? { message: "诶？这次还没查到完整结果。" } : undefined);
      emitPetFeedback(incomplete ? "error" : "complete", assistantId);
      activeRun.current = null;
      setBusy(false);
      // Final prose has an explicit contract. Claims include rejected evidence
      // and must never overwrite the complete answer. Older servers already
      // sent a final answer.segment; preserve that segment or streamed text.
      const finalText = typeof data.markdown === "string" ? data.markdown : undefined;
      setMessages((current) => {
        const next = current.map((message) => message.id === assistantId ? {
          ...withStage(message, "completed"),
          content: finalText ?? (message.content || "本次未返回完整正文，请重试。"),
          answerId: String(data.answer_id ?? ""),
          status: "completed" as const,
          sources: (data.sources as Source[] | undefined) ?? message.sources ?? [],
          claims: (data.claims as ChatMessage["claims"]) ?? [],
          limitations: (data.limitations as string[] | undefined) ?? [],
          terminalReason: String(data.terminal_reason ?? "completed"),
          truncated: Boolean(data.truncated),
          publicContinuation: typeof data.public_continuation === "string" ? data.public_continuation : undefined,
          structured: Array.isArray(data.structured) ? data.structured as StructuredBlock[] : message.structured,
        } : message);
        if (!authenticated && conversationId) void persistLocal(next, conversationId, selectedMode);
        return next;
      });
      if (authenticated) void reloadHistory();
      return;
    }
    if (event.type === "run.cancelled") {
      emitMascot("idle");
      activeRun.current = null;
      setBusy(false);
      updateAssistant(assistantId, (message) => ({ ...withStage(message, "cancelled"), status: "cancelled" }));
      return;
    }
    if (event.type === "run.failed") {
      emitMascot("error", { message: "刚才没接上，再试一次吧。" });
      emitPetFeedback("error", assistantId);
      activeRun.current = null;
      setBusy(false);
      failAnswer(assistantId, String(data.message ?? "回答失败，请重试。"), false, conversationId, selectedMode);
    }
  }, [authenticated, failAnswer, persistLocal, reloadHistory, updateAssistant]);

  const submitQuestion = useCallback(async (question: string, selectedMode: RetrievalMode, historyEnd = messages.length, selectedAnswer?: ChatMessage) => {
    const clean = question.trim();
    if (!clean || busy) return;
    cancelHistoryDetail();
    const generation = ++requestGeneration.current;
    const ownerEpoch = authEpoch();
    const current = () => generation === requestGeneration.current && ownerEpoch === authEpoch();
    const controller = new AbortController();
    streamController.current = controller;
    emitMascot("think", questionReaction(clean));
    setError(null);
    setBusy(true);
    setDraft("");
    followOutput.current = true;
    setShowJumpToLatest(false);
    void loadRenderedAnswer();
    const localId = authenticated ? activeId : (activeId ?? randomId("local"));
    const recent = messages.slice(0, historyEnd).reverse();
    const previous = recent.find(item => item.role === "user");
    const target = selectedAnswer ?? recent[0];
    const continuation = (clean.includes(CONTINUE_ANSWER) || /^(?:请)?(?:继续|继续生成|继续写|接着写|往下写|续写)[。！？!?…]*$/u.test(clean))
      && target?.role === "assistant" && (target.truncated || target.sources?.length) ? target : undefined;
    const publicContext = selectedMode === "web" && !session.principal.authenticated && activeId
      && PUBLIC_WEB_FOLLOW_UP.test(clean) && previous?.publicQuestionEligible === true
      && [...previous.content].length <= 300 ? previous.content : undefined;
    if (!authenticated && !activeId) setActiveId(localId);
    const userMessage: ChatMessage = { id: randomId("user"), role: "user", content: clean, createdAt: nowIso(), mode: selectedMode, status: "completed" };
    const assistantId = randomId("assistant");
    emitPetFeedback("question", assistantId, { action: questionReaction(clean).action === "look" ? "look" : "confused", message: questionReaction(clean).message });
    const assistantMessage: ChatMessage = { id: assistantId, role: "assistant", content: "", createdAt: nowIso(), mode: selectedMode, stage: "queued", stages: ["queued"], status: "streaming" };
    setMessages((current) => [...current, userMessage, assistantMessage]);

    try {
      await beforeChatSend?.(controller.signal);
      if (!current() || controller.signal.aborted) return;
      const created = await apiMutation<ChatRunCreated>("/chat/runs", session.csrf_token, {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          question: clean,
          mode: selectedMode,
          conversation_id: authenticated ? activeId : null,
          previous_public_question: publicContext,
          previous_public_continuation: !authenticated ? continuation?.publicContinuation : undefined,
          continue_from_run_id: authenticated || !continuation?.publicContinuation ? continuation?.runId : undefined,
        }),
      });
      if (!current() || controller.signal.aborted) return;
      if (!session.principal.authenticated && created.public_question_eligible === true) {
        setMessages(current => current.map(message => message.id === userMessage.id
          ? { ...message, publicQuestionEligible: true } : message));
      }
      activeRun.current = created.run_id;
      if (authenticated && created.conversation_id) setActiveId(created.conversation_id);
      updateAssistant(assistantId, (message) => ({ ...message, runId: created.run_id, mode: created.requested_mode }));
      let lastEventId = 0;
      let terminal = false;
      for (let attempt = 0; attempt < 3 && !terminal; attempt += 1) {
        try {
          await streamRunEvents(created.events_url, {
            signal: controller.signal,
            afterEventId: lastEventId,
            onEvent: (event) => {
              if (!current() || controller.signal.aborted) return;
              lastEventId = Math.max(lastEventId, event.id);
              terminal = ["answer.completed", "run.cancelled", "run.failed"].includes(event.type);
              handleEvent(event, assistantId, localId, selectedMode);
            },
          });
        } catch (streamError) {
          if (controller.signal.aborted) throw streamError;
          if (attempt >= 2) throw streamError;
        }
        if (!terminal && !controller.signal.aborted) {
          await new Promise((resolve) => window.setTimeout(resolve, 250 * (attempt + 1)));
        }
      }
      if (!terminal && !controller.signal.aborted) {
        throw new Error("回答流意外中断，请按原模式重试。");
      }
    } catch (reason) {
      if (!current()) return;
      if ((reason as DOMException)?.name === "AbortError") { emitMascot("idle"); return; }
      activeRun.current = null;
      setBusy(false);
      const message = reason instanceof Error ? reason.message : "请求失败，请重试。";
      setError(message);
      // 2026-09-17 修 P3-10：匿名问个人数据时后端返回 401 AUTH_REQUIRED —— 这是**设计好的引导**，
      // 不是故障。原来一律渲染成"本次回答未完成"，看着像坏了，而且没告诉用户怎么登录。
      const loginRequired = reason instanceof ApiClientError && reason.code === "AUTH_REQUIRED";
      emitMascot(loginRequired ? "idle" : "error", { message: loginRequired ? "连接学校账号后，我就能帮你查啦。" : "刚才没接上，再试一次吧。" });
      if (!loginRequired) emitPetFeedback("error", assistantId);
      failAnswer(assistantId, message, loginRequired, localId, selectedMode);
    }
  }, [activeId, authenticated, beforeChatSend, busy, cancelHistoryDetail, failAnswer, handleEvent, messages, session.csrf_token, session.principal.authenticated, updateAssistant]);

  const selectConversation = useCallback(async (conversationId: string) => {
    if (busy) return;
    cancelHistoryDetail();
    const generation = historyGeneration.current;
    const controller = new AbortController();
    historyDetailController.current = controller;
    const current = () => generation === historyGeneration.current && historyDetailController.current === controller && !controller.signal.aborted;
    setError(null);
    setActiveId(conversationId);
    setMessages([]);
    setHistoryOpen(false);
    followOutput.current = true;
    setShowJumpToLatest(false);
    try {
      if (authenticated) {
        const detail = await apiGet<ConversationDetail>(`/conversations/${conversationId}`, { signal: controller.signal });
        if (current()) setMessages(toChatMessages(detail));
      } else {
        const item = localConversations.find((value) => value.conversation_id === conversationId);
        if (current()) { setMessages(item?.messages ?? []); if (item) setMode(item.mode); }
      }
    } catch (reason) {
      if (current()) setError(reason instanceof Error ? reason.message : "无法打开会话。");
    }
  }, [authenticated, busy, cancelHistoryDetail, localConversations]);

  const newConversation = useCallback(() => {
    if (busy) return;
    cancelHistoryDetail();
    setActiveId(null);
    setMessages([]);
    setHistoryOpen(false);
    setDraft("");
    setStarterPromptsSuppressed(false);
    followOutput.current = true;
    setShowJumpToLatest(false);
  }, [busy, cancelHistoryDetail]);

  const deleteConversation = useCallback(async (conversationId: string) => {
    invalidateHistoryReads();
    const generation = historyGeneration.current;
    if (authenticated) await apiDelete(`/conversations/${conversationId}`, session.csrf_token);
    else await deleteLocalConversation(conversationId);
    if (generation !== historyGeneration.current) return;
    if (activeId === conversationId) newConversation();
    await reloadHistory();
  }, [activeId, authenticated, invalidateHistoryReads, newConversation, reloadHistory, session.csrf_token]);

  const clearHistory = useCallback(async () => {
    window.dispatchEvent(new Event("xiaowa:history-deleting"));
    const generation = historyGeneration.current;
    if (authenticated) await apiDelete("/conversations", session.csrf_token);
    else await clearLocalConversations();
    if (generation !== historyGeneration.current) return;
    newConversation();
    await reloadHistory();
  }, [authenticated, newConversation, reloadHistory, session.csrf_token]);

  const stop = useCallback(async () => {
    const runId = activeRun.current;
    const generation = requestGeneration.current;
    if (!runId) {
      requestGeneration.current++;
      streamController.current?.abort();
      setBusy(false);
      emitMascot("idle");
      setMessages((current) => current.map((message) => message.status === "streaming" ? { ...withStage(message, "cancelled"), status: "cancelled" } : message));
      return;
    }
    try {
      await apiMutation(`/chat/runs/${runId}/cancel`, session.csrf_token, { method: "POST", body: "{}" });
    } catch (reason) {
      if (generation === requestGeneration.current) setError(reason instanceof Error ? reason.message : "未能通知服务停止，已在本机停止接收。");
    } finally {
      if (generation !== requestGeneration.current || activeRun.current !== runId) return;
      requestGeneration.current++;
      emitMascot("idle");
      streamController.current?.abort();
      activeRun.current = null;
      setBusy(false);
      setMessages((current) => current.map((message) => message.runId === runId ? { ...withStage(message, "cancelled"), status: "cancelled" } : message));
    }
  }, [session.csrf_token]);

  const lastUserQuestion = useCallback((assistantIndex: number) => {
    for (let index = assistantIndex - 1; index >= 0; index -= 1) {
      if (messages[index].role === "user") return messages[index].content;
    }
    return "";
  }, [messages]);

  // B4: 回答触顶截断 → 以续写指令发起新一轮(历史含原问答, LLM 从断处继续)
  const continueGenerating = useCallback((message: ChatMessage) => {
    void submitQuestion(
      `${CONTINUE_ANSWER}（不要重复已经写过的内容）`,
      message.mode ?? "auto", messages.length, message,
    );
  }, [messages.length, submitQuestion]);

  // B5: 编辑已发问题重新生成(本地截断到该问题, 服务端同一会话追加新回答)
  const startEdit = useCallback((message: ChatMessage) => {
    updateAssistant(message.id, (item) => ({ ...item, editing: true }));
  }, [updateAssistant]);

  const cancelEdit = useCallback((message: ChatMessage) => {
    updateAssistant(message.id, (item) => ({ ...item, editing: false }));
  }, [updateAssistant]);

  const saveEdit = useCallback((message: ChatMessage, newText: string) => {
    const cleaned = newText.trim();
    if (!cleaned) return;
    const index = messages.indexOf(message);
    if (index < 0) return;
    setMessages((current) => current.slice(0, index));
    void submitQuestion(cleaned, mode, index);
  }, [messages, mode, submitQuestion]);

  useEffect(() => {
    const deleted = () => { requestGeneration.current++; invalidateHistoryReads(); streamController.current?.abort(); activeRun.current = null; setBusy(false); emitMascot("idle"); setMessages([]); setConversations([]); setLocalConversations([]); setActiveId(null); };
    window.addEventListener("xiaowa:history-deleting", deleted);
    return () => window.removeEventListener("xiaowa:history-deleting", deleted);
  }, [invalidateHistoryReads]);

  const historyProps = useMemo(() => ({
    conversations,
    activeId,
    onSelect: (id: string) => void selectConversation(id).catch((reason) => setError(reason instanceof Error ? reason.message : "无法打开会话。")),
    onNew: newConversation,
    onDelete: (id: string) => void deleteConversation(id).catch((reason) => setError(reason instanceof Error ? reason.message : "删除失败。")),
    onClear: () => void clearHistory().catch((reason) => setError(reason instanceof Error ? reason.message : "清空失败。")),
  }), [activeId, clearHistory, conversations, deleteConversation, newConversation, selectConversation]);

  return (
    <>

    <section className="chat-workspace">
      <RecentChatSidebar key={session.principal.id ?? "guest"} {...historyProps} busy={busy} composerRef={composerInput} />
      <div className="conversation-pane">
        {(messages.length > 0 || starterPromptsSuppressed) && <header className="conversation-header">
          <button className="icon-button" type="button" onClick={openHistory} aria-label="打开会话历史"><Menu size={18} /></button>
          <span className="conversation-title">{conversations.find((item) => item.conversation_id === activeId)?.title || "和小蛙聊聊"}</span>
          <button className="icon-button" type="button" onClick={historyProps.onNew} aria-label="新建对话"><MessageSquarePlus size={18} /></button>
        </header>}
        {error && <div className="conversation-error" role="alert"><AlertTriangle size={15} />{error}</div>}
        <div className="message-scroll" ref={messageScroll} onScroll={handleMessageScroll} aria-label="对话内容">
          {messages.length === 0 ? (
            <div className="chat-empty">
              {session.principal.authenticated && <details className="today-inline-card" onToggle={(event) => setTodayPopupOpen(event.currentTarget.open)}><summary>今日安排</summary><TodayPopup open={active && todayPopupOpen} onClose={() => setTodayPopupOpen(false)} session={session} /></details>}
              <HomeWelcome
                personal={session.capabilities.personal_academic}
                greeting={greetingParts().greet}
                name={session.jw_identity?.name || session.principal.profile?.name || (session.principal.authenticated ? "同学" : undefined)}
                date={greetingParts().date}
                showPrompts={!starterPromptsSuppressed}
                onSelectPrompt={selectStarterPrompt}
              />
              {conversations[0] && <section className="pocket-recent" aria-labelledby="pocket-recent-title">
                <div className="pocket-recent__heading"><h2 id="pocket-recent-title">最近聊过</h2><button type="button" onClick={openHistory}>全部<ChevronRight size={14} /></button></div>
                <button className="pocket-recent__item" type="button" onClick={() => historyProps.onSelect(conversations[0].conversation_id)}>
                  <span>{conversations[0].title}</span><ChevronRight size={16} aria-hidden="true" />
                </button>
              </section>}
            </div>
          ) : messages.map((message, index) => (
            <article key={message.id} className={`message message--${message.role}`} data-status={message.status}>
              <div className="message__identity">{message.role === "assistant" ? <>{style === "frog" ? <Sparkles size={15} aria-hidden="true" /> : <Bot size={15} />}小蛙助手</> : "你"}</div>
              <div className="message__body">
                {message.role === "assistant" && <StageStrip message={message} />}
                {message.status === "streaming" && !message.content && <p>{STREAM_PLACEHOLDER}</p>}
                {message.role === "user" && (message.editing ? (
                  <UserMessageEditor message={message} onCancel={cancelEdit} onSave={saveEdit} />
                ) : (
                  <div className="user-message">
                    {message.content && <div className="markdown-body"><p>{message.content}</p></div>}
                    <div className="user-message__actions">
                      <CopyButton text={message.content} label="复制提问" className="message-action" />
                      {!busy && (
                        <button
                          className="message-action message-edit-button"
                          type="button"
                          onClick={() => startEdit(message)}
                          aria-label="编辑并重新生成"
                          title="编辑并重新生成"
                        >
                          <Pencil size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
                {message.role === "assistant" && (message.status === "completed" || message.content || !!message.sources?.length || !!message.structured?.length) && (
                  <Suspense fallback={<Skeleton label="正在呈现回答" lines={2} />}>
                    <TypewrittenAnswer message={message} onAsk={selectStarterPrompt} />
                  </Suspense>
                )}
                {message.role === "assistant" && message.truncated && message.status !== "streaming" && (
                  <div className="truncated-bar">
                    <span>回答未完成，已保留部分内容。</span>
                    {message.terminalReason !== "STREAM_INTERRUPTED" && <button type="button" disabled={busy} onClick={() => void continueGenerating(message)}>继续生成</button>}
                  </div>
                )}
                {message.status === "failed" && <div className="message-failure"><AlertTriangle size={15} />本次回答未完成</div>}
                {message.status === "login_required" && (
                  <div className="message-login-required" role="note">
                    <LogIn size={15} />
                    <span>{message.content || "个人学业问题需要先登录。"}</span>
                    <small>前往「我的」连接学校账号，登录后重试。</small>
                  </div>
                )}
                {!!message.claims?.some((claim) => claim.status === "conflict") && (
                  <div className="claim-conflict"><AlertTriangle size={15} /><span><strong>信息存在分歧</strong>请结合下方来源核验，不以模型猜测替代证据。</span></div>
                )}
                {message.role === "assistant" && message.status !== "streaming" && (
                  <div className="message-actions">
                    {answerBody(message) && <CopyButton text={message.content} label="复制回答" className="message-action" />}
                    <button className="message-action" type="button" disabled={busy} onClick={() => void submitQuestion(lastUserQuestion(index), message.mode ?? "auto", index - 1)} aria-label="按原模式重试"><RotateCcw size={15} /></button>
                    {!(/(?:我的|本人|我这|我还|我已).*(?:成绩|课表|学时|五育|学业|待参与|培养方案)|(?:query_grade|query_schedule|get_my_young)/.test(lastUserQuestion(index) + " " + (message.structured ?? []).map(block => block.source_tool).join(" "))) && <button className="message-action message-action--web" type="button" disabled={busy || !config.features.web_search} title="使用公开资料联网核实" onClick={() => void submitQuestion(lastUserQuestion(index), "web", index - 1)} aria-label="联网核实"><Globe2 size={15} /></button>}
                    <FeedbackDialog message={message} csrfToken={session.csrf_token} initialCategory="helpful" />
                    <FeedbackDialog message={message} csrfToken={session.csrf_token} initialCategory="incorrect" />
                  </div>
                )}
              </div>
            </article>
          ))}
          <div ref={endAnchor} />
        </div>
        {showJumpToLatest && (
          <button className="jump-to-latest" type="button" onClick={jumpToLatest} aria-label="回到最新">
            <ArrowDown size={18} />
          </button>
        )}
        <form className="composer" ref={composerForm} onSubmit={(event) => { event.preventDefault(); void submitQuestion(draft, mode); }}>
          <button className="composer-tools" type="button" aria-label="校园工具与搜索设置" title={mode === "local" ? "校园工具 · 联网关闭" : "校园工具 · 联网开启"} onClick={() => { toolsReturnFocus.current = document.activeElement as HTMLElement; setToolsOpen(true); }}><Plus size={21} /></button>
          <textarea
            ref={composerInput}
            aria-label="向小蛙助手提问"
            placeholder="想问什么，尽管说"
            maxLength={8000}
            rows={1}
            value={draft}
            disabled={busy}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                void submitQuestion(draft, mode);
              }
            }}
          />
          {busy ? (
              <button className="send-button send-button--stop" type="button" onClick={() => void stop()} aria-label="停止回答"><Square size={15} fill="currentColor" /></button>
            ) : (
              <button className="send-button" type="submit" disabled={!draft.trim()} aria-label="发送"><Send size={17} /></button>
          )}
        </form>
      </div>

      <Sheet title="校园工具" open={active && toolsOpen} onOpenChange={setToolsOpen} returnFocusRef={toolsReturnFocus}>
        <div className="pocket-tools">
          <div className="pocket-tools__search"><RetrievalControl value={mode} disabled={busy} webEnabled={config.features.web_search} onChange={setMode} /><small>{config.features.web_search ? "需要时补充公开网络资料" : "联网服务暂未启用"}</small></div>
          <div className="pocket-tools__list">{starterPrompts.map((prompt) => {
            const Icon = starterPromptIcons[prompt.icon];
            return <button type="button" key={prompt.id} onClick={() => { setToolsOpen(false); selectStarterPrompt(prompt.question); }}><Icon size={18} /><span>{prompt.title}</span><ChevronRight size={16} /></button>;
          })}</div>
          {onThemeToggle && <button className="pocket-tools__theme" type="button" onClick={onThemeToggle}>{theme === "light" ? <Moon size={17} /> : <Sun size={17} />}{theme === "light" ? "深色主题" : "浅色主题"}</button>}
        </div>
      </Sheet>
      <Sheet title="会话历史" description={authenticated ? "保留最近的对话，随时继续。" : "对话仅保存在当前浏览器。"} open={active && historyOpen} onOpenChange={setHistoryOpen} returnFocusRef={historyReturnFocus}>
        <HistoryPanel {...historyProps} />
      </Sheet>
    </section>
    </>
  );
}
