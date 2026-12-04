import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, vi } from "vitest";
import * as Tooltip from "@radix-ui/react-tooltip";
import { ChatWorkspace } from "./ChatWorkspace";
import { AppearanceProvider } from "../appearance/AppearanceProvider";
import { MASCOT_EVENT, PET_FEEDBACK_EVENT, type MascotEvent } from "../mascot/events";
import { petLines } from "../mascot/lines";
import type { PetFeedback } from "../mascot/runtime/floating-pet.js";
import { listLocalConversations } from "../lib/anonymousHistory";
import { ApiClientError, apiGet, apiMutation, streamRunEvents } from "../lib/api";
import type { PublicConfig, SessionPayload, SseEnvelope } from "../types";

const putLocalConversation = vi.fn((_value: unknown) => Promise.resolve());

vi.mock("../lib/anonymousHistory", () => ({
  listLocalConversations: vi.fn(() => Promise.resolve([])),
  putLocalConversation: (value: unknown) => putLocalConversation(value),
  deleteLocalConversation: vi.fn(() => Promise.resolve()),
  clearLocalConversations: vi.fn(() => Promise.resolve()),
}));

vi.mock("../lib/api", () => {
  // 反馈提交失败要断言 ApiClientError 的 message，mock 工厂里必须自带这个类
  class ApiClientError extends Error {
    constructor(public code: string, message: string, public status: number) {
      super(message);
      this.name = "ApiClientError";
    }
  }
  return {
  ApiClientError,
  apiDelete: vi.fn(),
  // 会话列表：返回合法结构，否则 reloadHistory 里 payload.items 会抛未处理的 promise 错
  apiGet: vi.fn(() => Promise.resolve({ items: [] })),
  apiMutation: vi.fn(() => Promise.resolve({
    run_id: "run-fixture",
    conversation_id: null,
    requested_mode: "auto",
    effective_mode: "auto",
    events_url: "/api/v1/chat/runs/run-fixture/events",
  })),
  streamRunEvents: vi.fn(async (_path: string, options: { onEvent: (event: SseEnvelope) => void }) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "stage.changed", at: "2026-08-27T00:00:00Z", data: { stage: "evidence_check" } });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.segment", at: "2026-08-27T00:00:01Z", data: { segment_id: "seg", markdown: "已核验的完整回答。[1]", claim_ids: ["c1"] } });
    options.onEvent({
      id: 3,
      run_id: "run-fixture",
      type: "answer.completed",
      at: "2026-08-27T00:00:02Z",
      data: {
        answer_id: "answer-fixture",
        claims: [],
        sources: [{
          source_id: "s1", title: "教务处来源", display_url: "https://www.teach.ustc.edu.cn/",
          institution: "中国科学技术大学教务处", domain: "www.teach.ustc.edu.cn",
          published_at: null, fetched_at: "2026-08-27T00:00:00Z", level: "official_primary",
          validity: "valid", citation: 1,
        }],
        limitations: [], terminal_reason: "web_evidence_confirmed",
      },
    });
  }),
  };
});

// 2026-09-22：个别用例用 mockImplementation（持久）改写 apiMutation，会污染后续用例
//（新加的卡片用例就被上一个用例的 AUTH_REQUIRED 拒绝实现带崩过）。每个用例前恢复默认实现。
beforeEach(() => {
  vi.mocked(apiMutation).mockImplementation((() => Promise.resolve({
    run_id: "run-fixture",
    conversation_id: null,
    requested_mode: "auto",
    effective_mode: "auto",
    events_url: "/api/v1/chat/runs/run-fixture/events",
  })) as never);
});

const config: PublicConfig = {
  environment: "development", auth_mode: "anonymous", version: "test",
  features: { chat: true, web_search: true, personal_workspace: false, review_workspace: false, ingestion_worker: false },
  time_budget_seconds: { search: 4, evidence: 12, generation: 18, total: 20 },
};

const session: SessionPayload = {
  principal: { id: null, auth_mode: "anonymous", authenticated: false, profile: null, is_admin: false, review_namespace: null },
  capabilities: { public_chat: true, server_history: false, personal_academic: false, knowledge_review: false, production_publish: false },
  csrf_token: "csrf",
};

test.each(["tools", "history"])("leaving chat closes the %s drawer without reopening it on return", async (drawer) => {
  const workspace = (active: boolean) => <Tooltip.Provider><ChatWorkspace config={config} session={session} active={active} seededQuestion="保留的输入" /></Tooltip.Provider>;
  const view = render(workspace(true));
  if (drawer === "tools") await userEvent.click(screen.getByRole("button", { name: "校园工具与搜索设置" }));
  else await act(async () => { window.dispatchEvent(new Event("xiaowo:open-history")); });
  expect(screen.getByRole("dialog", { name: drawer === "tools" ? "校园工具" : "会话历史" })).toBeInTheDocument();
  view.rerender(workspace(false));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  view.rerender(workspace(true));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("a global history event while chat is hidden cannot queue a drawer for the next visit", async () => {
  const workspace = (active: boolean) => <Tooltip.Provider><ChatWorkspace config={config} session={session} active={active} /></Tooltip.Provider>;
  const view = render(workspace(false));
  await act(async () => { window.dispatchEvent(new Event("xiaowo:open-history")); });
  view.rerender(workspace(true));
  expect(screen.queryByRole("dialog", { name: "会话历史" })).not.toBeInTheDocument();
});

test("chat renders verified complete segments, citations, and saves anonymous history locally", async () => {
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "公开校历是什么？");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(screen.getByText(/已核验的完整回答/)).toBeInTheDocument());
  expect(document.querySelector(".markdown-body sup.cite")).not.toBeNull();
  expect(screen.queryByText("核验证据")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByRole("link", { name: /查看原文：教务处来源/ })).toBeInTheDocument();
  expect(putLocalConversation).toHaveBeenCalledTimes(1);
});

test("anonymous web verification sends only the preceding eligible public question from this conversation", async () => {
  const topic = "中科大中区有哪些食堂";
  vi.mocked(apiMutation).mockResolvedValueOnce({
    run_id: "first", events_url: "/first/events", requested_mode: "auto", public_question_eligible: true,
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion={topic} /></Tooltip.Provider>);
  const user = userEvent.setup();
  const send = () => user.click(screen.getByRole("button", { name: "发送" }));
  const ask = async (text: string) => {
    await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), text);
    await send();
  };
  const body = () => JSON.parse(String(vi.mocked(apiMutation).mock.lastCall?.[2]?.body));
  await send();
  await ask("错误");
  expect(body()).not.toHaveProperty("previous_public_question");
  vi.mocked(apiMutation).mockResolvedValueOnce({
    run_id: "again", events_url: "/again/events", requested_mode: "web", public_question_eligible: true,
  });
  await user.click(screen.getAllByRole("button", { name: "联网核实" }).at(-1)!);
  expect(body()).toEqual({ question: "错误", mode: "web", conversation_id: null, previous_public_question: topic });
  await ask("巴黎天气");
  await user.click(screen.getAllByRole("button", { name: "联网核实" }).at(-1)!);
  expect(body()).toEqual({ question: "巴黎天气", mode: "web", conversation_id: null });

  // A private question intervenes. The older eligible topic must not be reused.
  await ask("我的成绩是多少");
  await ask("具体呢");
  await user.click(screen.getAllByRole("button", { name: "联网核实" }).at(-1)!);
  expect(body()).toEqual({ question: "具体呢", mode: "web", conversation_id: null });

  await user.click(screen.getByRole("button", { name: "新建对话" }));
  await ask("错误");
  await user.click(screen.getByRole("button", { name: "联网核实" }));
  expect(body()).toEqual({ question: "错误", mode: "web", conversation_id: null });
});

test("completed answers combine sources and limitations without exposing thought reasons", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "thought.step", at: "now", data: { round: 1, decision: "call_tool", reason: "PRIVATE_REASON_MUST_NOT_RENDER" } });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.completed", at: "now", data: {
      markdown: "已查询公开资料。", sources: [], claims: [], limitations: ["历史资料可能已过期。"],
    } });
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "查公开通知");
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("已查询公开资料。");
  expect(screen.queryByRole("button", { name: /思考过程|逐条核查/ })).not.toBeInTheDocument();
  expect(screen.queryByText("历史资料可能已过期。")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByText("历史资料可能已过期。")).toBeInTheDocument();
  expect(screen.queryByText("PRIVATE_REASON_MUST_NOT_RENDER")).not.toBeInTheDocument();
});

test("request boundaries emit pet feedback but streaming tokens and stages do not", async () => {
  const cues: Array<{ kind: string; id: string }> = [];
  const record = (event: Event) => cues.push((event as CustomEvent).detail);
  window.addEventListener(PET_FEEDBACK_EVENT, record);
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "stage.changed", at: "2026-10-29", data: { stage: "answering" } });
    for (let n = 0; n < 100; n++) options.onEvent({ id: n + 2, run_id: "run-fixture", type: "answer.delta", at: "2026-10-29", data: { delta: "答" } });
    options.onEvent({ id: 103, run_id: "run-fixture", type: "answer.completed", at: "2026-10-29", data: { terminal_reason: "completed", claims: [], sources: [] } });
  });
  try {
    render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
    await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "校历是什么？");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(cues.map(cue => cue.kind)).toEqual(["question", "complete"]));
    expect(cues[0].id).toBe(cues[1].id);
  } finally { window.removeEventListener(PET_FEEDBACK_EVENT, record); }
});

test.each([
  ["中国奶蛙大学", "laugh", "universityEgg"], ["遇事不决量子力学", "confused", "quantumEgg"],
  ["不要命的上科大", "sway", "ustcEgg"],
] as const)("Easter phrase %s stays in the normal QA request and produces one pet action", async (phrase, action, pool) => {
  const question = phrase + "，顺便查下代码 PRIVATE_SUFFIX";
  const states: MascotEvent[] = [];
  const recordState = (event: Event) => states.push((event as CustomEvent<MascotEvent>).detail);
  window.addEventListener(MASCOT_EVENT, recordState);
  const cues: PetFeedback[] = [];
  const record = (event: Event) => cues.push((event as CustomEvent<PetFeedback>).detail);
  window.addEventListener(PET_FEEDBACK_EVENT, record);
  try {
    render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion={question} /></Tooltip.Provider>);
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(cues.map(cue => cue.kind)).toEqual(["question", "complete"]));
    const call = vi.mocked(apiMutation).mock.calls.filter(([path]) => path === "/chat/runs").at(-1);
    expect(JSON.parse(String(call?.[2]?.body))).toMatchObject({ question, mode: "auto" });
    expect(cues[0]).toMatchObject({ action, message: petLines[pool][0] });
    expect(petLines.complete).toContain(cues[1].message);
    expect(JSON.stringify(cues)).not.toContain("PRIVATE_SUFFIX");
    expect(states.find(state => state.type === "think")?.message).toBe(petLines.think[0]);
  } finally {
    window.removeEventListener(MASCOT_EVENT, recordState);
    window.removeEventListener(PET_FEEDBACK_EVENT, record);
  }
});

test("one actual room lookup has one mouse opportunity across plan, completion note and duplicate tables", async () => {
  const states: MascotEvent[] = [];
  const record = (event: Event) => states.push((event as CustomEvent<MascotEvent>).detail);
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    let id = 0;
    const emit = (type: string, data: SseEnvelope["data"]) => options.onEvent({ id: ++id, run_id: "run-fixture", at: "now", type, data });
    emit("stage.changed", { stage: "action", message: "正在查询：空教室" });
    emit("stage.changed", { stage: "action", message: "已获取空教室结果" });
    for (let i = 0; i < 2; i++) emit("data.table", { title: "空教室", source_tool: "find_empty_room", columns: ["楼"], rows: [["一教"]] });
    emit("answer.completed", { markdown: "一教", terminal_reason: "completed" });
  });
  window.addEventListener(MASCOT_EVENT, record);
  try {
    render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="有空教室吗" /></Tooltip.Provider>);
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(states.map(state => state.type)).toEqual(["think", "think", "success"]));
    expect(states.filter(state => state.cameo === "mouse")).toHaveLength(1);
    expect(states[0].cameo).toBeUndefined();
    expect(petLines.classroom).toContain(states[1].message);
  } finally { window.removeEventListener(MASCOT_EVENT, record); }
});

test("live progress follows the current backend step and folds into evidence after the table arrives", async () => {
  let publish!: (event: SseEnvelope) => void;
  let finish!: () => void;
  vi.mocked(streamRunEvents).mockImplementationOnce((_path, options) => {
    publish = options.onEvent;
    return new Promise<void>(resolve => { finish = resolve; });
  });
  let id = 0;
  const emit = (type: string, data: SseEnvelope["data"]) =>
    publish({ id: ++id, run_id: "run-fixture", at: "now", type, data });
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="查通知" /></Tooltip.Provider>);
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(publish).toBeTypeOf("function"));
  act(() => {
    emit("stage.changed", { stage: "local_retrieval", message: "正在检索教务处通知" });
    emit("answer.segment", { placeholder: true });
  });
  const timeline = screen.getByRole("list", { name: "回答进度" });
  expect(within(timeline).getByRole("status")).toHaveTextContent("检索本地资料");
  expect(within(timeline).getByText("正在检索教务处通知")).toBeVisible();
  act(() => {
    emit("stage.changed", { stage: "action", message: "正在查询校历" });
    emit("stage.changed", { stage: "evidence_check", message: "正在核对时间" });
    emit("stage.changed", { stage: "action", message: "正在读取教务处原文" });
    emit("data.table", { title: "校历安排", columns: ["事项"], rows: [["报到"]] });
  });
  expect(within(timeline).getByRole("status")).toHaveTextContent("正在读取教务处原文");
  expect(within(timeline).getByText("核验证据")).toBeVisible();
  const table = await screen.findByRole("region", { name: "校历安排" });
  await act(async () => {
    emit("answer.completed", { markdown: "已查到安排。" });
    finish();
  });
  expect(screen.queryByRole("list", { name: "回答进度" })).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "校历安排" })).toBe(table);
  await user.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByText("证据检查")).toBeVisible();
});

test("the user bubble and answer toolbar copy the corresponding message", async () => {
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="公开校历是什么？" /></Tooltip.Provider>);
  await user.click(screen.getByRole("button", { name: "发送" }));
  await user.click(await screen.findByRole("button", { name: "复制提问" }));
  expect(await navigator.clipboard.readText()).toBe("公开校历是什么？");
  await user.click(await screen.findByRole("button", { name: "复制回答" }));
  expect(await navigator.clipboard.readText()).toBe("已核验的完整回答。[1]");
});

test("a completed run with only a limitation still exposes its evidence disclosure", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", at: "now", type: "answer.completed",
      data: { markdown: "", limitations: ["教务处原文暂不可用。"] } });
  });
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="查原文" /></Tooltip.Provider>);
  await user.click(screen.getByRole("button", { name: "发送" }));
  await user.click(await screen.findByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByText("教务处原文暂不可用。")).toBeVisible();
});

test.each(["server", "local"])("a %s stop replaces the live timeline with a stopped notice", async (origin) => {
  let cancel!: () => void;
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    const data = origin === "server" ? { delta: "已收到的部分回答" } : { placeholder: true };
    options.onEvent({ id: 1, run_id: "run-fixture", at: "now", type: origin === "server" ? "answer.delta" : "answer.segment", data });
    await new Promise<void>(resolve => {
      options.signal.addEventListener("abort", () => resolve(), { once: true });
      cancel = () => {
        options.onEvent({ id: 2, run_id: "run-fixture", at: "now", type: "run.cancelled", data: {} });
        resolve();
      };
    });
  });
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="校历" /></Tooltip.Provider>);
  await user.click(screen.getByRole("button", { name: "发送" }));
  if (origin === "server") {
    await screen.findByText("已收到的部分回答");
    await act(async () => cancel());
    expect(screen.getByText("已收到的部分回答")).toBeVisible();
  } else {
    await screen.findByText("小蛙助手正在为你整理答案，请稍候…");
    await user.click(screen.getByRole("button", { name: "停止回答" }));
    expect(screen.queryByText(/请稍候/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "复制回答" })).not.toBeInTheDocument();
  }
  expect(screen.getByText("已停止生成。")).toBeVisible();
  expect(screen.queryByRole("list", { name: "回答进度" })).not.toBeInTheDocument();
});

test("server placeholders use the current brand and disappear before the first answer delta", async () => {
  let continueStream: () => void = () => {};
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "answer.segment", at: "2026-10-26", data: { placeholder: true, markdown: "小蜗正在为你整理答案，请稍候…" } });
    await new Promise<void>((resolve) => { continueStream = resolve; });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.delta", at: "2026-10-26", data: { delta: "真实的增量回答" } });
    options.onEvent({ id: 3, run_id: "run-fixture", type: "answer.completed", at: "2026-10-26", data: { terminal_reason: "completed", claims: [], sources: [] } });
  });
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "校历？");
  await user.click(screen.getByRole("button", { name: "发送" }));
  expect(await screen.findByText("小蛙助手正在为你整理答案，请稍候…")).toBeInTheDocument();
  expect(screen.queryByText(/小蜗正在/)).not.toBeInTheDocument();
  continueStream();
  expect(await screen.findByText("真实的增量回答")).toBeInTheDocument();
  expect(screen.queryByText(/正在为你整理答案/)).not.toBeInTheDocument();
});

test.each(["answer.completed", "run.cancelled", "run.failed"])("a late tool resets the prefix before %s", async (terminal) => {
  let publish!: (event: SseEnvelope) => void;
  let finish!: () => void;
  vi.mocked(streamRunEvents).mockImplementationOnce((_path, options) => {
    publish = options.onEvent;
    return new Promise<void>(resolve => { finish = resolve; });
  });
  let id = 0;
  const emit = (type: string, data: SseEnvelope["data"]) =>
    act(() => publish({ id: ++id, run_id: "run-fixture", at: "now", type, data }));
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="查校历" /></Tooltip.Provider>);
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(publish).toBeTypeOf("function"));
  emit("answer.delta", { delta: "需要撤回的前缀" });
  await screen.findByText("需要撤回的前缀");
  emit("answer.segment", { placeholder: true });
  expect(await screen.findByText("小蛙助手正在为你整理答案，请稍候…")).toBeVisible();
  expect(within(screen.getByRole("list", { name: "回答进度" })).getByRole("status")).toHaveTextContent("处理中");
  expect(screen.queryByText(/需要撤回的前缀/)).not.toBeInTheDocument();
  if (terminal === "answer.completed") {
    emit("answer.delta", { delta: "工具返回后的草稿" });
    await screen.findByText("工具返回后的草稿");
  }
  emit(terminal, { markdown: "校历最终正文。", message: "校历查询失败。" });
  await act(async () => finish());
  expect(screen.queryByText(/请稍候|需要撤回的前缀|工具返回后的草稿/)).not.toBeInTheDocument();
  if (terminal === "answer.completed") {
    expect(await screen.findByText("校历最终正文。")).toBeVisible();
    expect(putLocalConversation).toHaveBeenLastCalledWith(expect.objectContaining({
      messages: expect.arrayContaining([expect.objectContaining({ role: "assistant", content: "校历最终正文。" })]),
    }));
  } else {
    expect(screen.getByText(terminal === "run.failed" ? "校历查询失败。" : "已停止生成。")).toBeVisible();
  }
});

test("public starter prompt fills and focuses the composer without sending", async () => {
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);

  await user.click(screen.getByRole("button", { name: "找自习室" }));
  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  expect(input).toHaveValue("帮我找一个适合自习的空教室。");
  await waitFor(() => expect(input).toHaveFocus());
  expect(screen.queryByText(/已核验的完整回答/)).not.toBeInTheDocument();
});

test("personal academic capability selects valid personal starter prompts", async () => {
  const personalSession: SessionPayload = {
    ...session,
    principal: {
      ...session.principal,
      id: "PB25111691",
      auth_mode: "demo",
      authenticated: true,
      profile: { id: "PB25111691", name: "测试", major: "计算机科学与技术", grade: "2025级" },
    },
    capabilities: { ...session.capabilities, server_history: true, personal_academic: true },
  };
  render(<Tooltip.Provider><ChatWorkspace config={config} session={personalSession} /></Tooltip.Provider>);

  // 今日弹窗（Radix 模态）打开时背景为 aria-hidden，先关闭再校验启动提示
  expect(screen.queryByRole("dialog", { name: /^今日/ })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /今日课表/ })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "找自习室" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "选课建议" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /独立冲突检查/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /本学期校历/ })).not.toBeInTheDocument();
});

test("seeded academic question suppresses starters until a new conversation", async () => {
  const user = userEvent.setup();
  const onSeedConsumed = vi.fn();
  render(
    <Tooltip.Provider>
      <ChatWorkspace config={config} session={session} seededQuestion="请点评离散数学" onSeedConsumed={onSeedConsumed} />
    </Tooltip.Provider>,
  );

  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("请点评离散数学");
  expect(screen.queryByRole("heading", { name: "常见问题" })).not.toBeInTheDocument();
  expect(onSeedConsumed).toHaveBeenCalledTimes(1);

  await user.click(screen.getByRole("button", { name: "新建对话" }));
  expect(screen.getByRole("heading", { name: "常见问题" })).toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("");
});

test("structured cards dedupe by content: identical pushes collapse, same-shape distinct cards both survive", async () => {
  const cardA = {
    title: "课程搜索结果", source_tool: "search_courses",
    columns: ["课程码", "课程"], rows: [["A1", "甲课"]],
  };
  // 同标题 / 同工具 / 同行数，但内容不同 —— 不能被去重键误删
  const cardB = {
    title: "课程搜索结果", source_tool: "search_courses",
    columns: ["课程码", "课程"], rows: [["B1", "乙课"]],
  };
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    // 同一张卡推两次：模拟「act 节点实时推 + run 结束重推」
    options.onEvent({ id: 1, run_id: "run-fixture", type: "data.table", at: "2026-08-27T00:00:00Z", data: cardA });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "data.table", at: "2026-08-27T00:00:01Z", data: cardA });
    options.onEvent({ id: 3, run_id: "run-fixture", type: "data.table", at: "2026-08-27T00:00:02Z", data: cardB });
    options.onEvent({
      id: 4, run_id: "run-fixture", type: "answer.segment", at: "2026-08-27T00:00:03Z",
      data: { segment_id: "seg-cards", markdown: "两张卡的回答。", claim_ids: [] },
    });
    options.onEvent({
      id: 5, run_id: "run-fixture", type: "answer.completed", at: "2026-08-27T00:00:04Z",
      data: { answer_id: "answer-cards", claims: [], sources: [], limitations: [], terminal_reason: "local_answer" },
    });
  });

  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "组合数学");
  await user.click(screen.getByRole("button", { name: "发送" }));

  await waitFor(() => expect(screen.getByText(/两张卡的回答/)).toBeInTheDocument());
  // 三张卡里第一张重复 → 折叠为 2 张（甲课 + 乙课），且乙课未被同形去重键误删
  expect(document.querySelectorAll(".structured-table")).toHaveLength(2);
  expect(screen.getByText("甲课")).toBeInTheDocument();
  expect(screen.getByText("乙课")).toBeInTheDocument();
});

test("structured table scores and give-scores carry semantic cell levels", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({
      id: 1, run_id: "run-fixture", type: "data.table", at: "2026-08-27T00:00:00Z",
      data: {
        title: "评课对比", source_tool: "analyze_teacher",
        columns: ["班级/教师", "评分", "给分"],
        rows: [["邵帅", "9.3", "超好"], ["姜晓枫", "6.4", "杀手"], ["吕敏", "6.5", "一般"]],
      },
    });
    options.onEvent({
      id: 2, run_id: "run-fixture", type: "answer.segment", at: "2026-08-27T00:00:01Z",
      data: { segment_id: "seg-level", markdown: "看表。", claim_ids: [] },
    });
    options.onEvent({
      id: 3, run_id: "run-fixture", type: "answer.completed", at: "2026-08-27T00:00:02Z",
      data: { answer_id: "a", claims: [], sources: [], limitations: [], terminal_reason: "local_answer" },
    });
  });

  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "离散数学各班老师");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(screen.getByText("看表。")).toBeInTheDocument());

  // 两条轻量预览保留评分原值与语义；完整明细在详情中。
  expect(document.querySelectorAll('.result-card [data-level="high"]')).toHaveLength(2);
  expect(document.querySelectorAll('.result-card [data-level="low"]')).toHaveLength(1);
  expect(document.querySelectorAll('.result-card [data-level="mid"]')).toHaveLength(1);
  // 内容不得被改写
  expect(screen.getByText("9.3")).toBeInTheDocument();
  expect(screen.getByText("杀手")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "查看全部数据（3 条）" }));
  expect(document.querySelectorAll('.result-details dd[data-level]')).toHaveLength(6);
});


test("反馈提交失败会说明原因并保持可重试（P1-2 回归）", async () => {
  const user = userEvent.setup();
  const personalSession: SessionPayload = {
    ...session,
    principal: {
      ...session.principal,
      id: "PB25111691",
      auth_mode: "demo",
      authenticated: true,
      profile: { id: "PB25111691", name: "测试", major: "计算机科学与技术", grade: "2025级" },
    },
    capabilities: { ...session.capabilities, server_history: true, personal_academic: true },
  };
  render(<Tooltip.Provider><ChatWorkspace config={config} session={personalSession} /></Tooltip.Provider>);
  // 演示身份会自动弹「今日」弹窗，先关掉
  expect(screen.queryByRole("dialog", { name: /^今日/ })).not.toBeInTheDocument();

  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "公开校历是什么？");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(screen.getByText(/已核验的完整回答/)).toBeInTheDocument());

  // 第一次提交：服务端 422（说明含个人信息）—— 必须看到原因且能重试
  vi.mocked(apiMutation).mockImplementation((path: string) =>
    String(path).includes("/feedback")
      ? Promise.reject(new ApiClientError("FEEDBACK_SENSITIVE", "反馈说明包含个人或凭证信息，请删除后重试。", 422))
      : Promise.resolve({
        run_id: "run-fixture", conversation_id: null, requested_mode: "auto",
        effective_mode: "auto", events_url: "/api/v1/chat/runs/run-fixture/events",
      } as never),
  );

  await user.click(screen.getByRole("button", { name: "回答有问题" }));
  const dialog = await screen.findByRole("dialog");
  await user.type(within(dialog).getByLabelText("补充说明（可选）"), "这是测试说明");
  await user.click(within(dialog).getByRole("button", { name: "提交" }));

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("反馈说明包含个人或凭证信息");
  expect(within(dialog).getByRole("button", { name: "提交" })).toBeEnabled();
  expect(screen.queryByText("反馈已记录")).not.toBeInTheDocument();

  // 改好文案后重试成功
  vi.mocked(apiMutation).mockImplementation(() => Promise.resolve({ feedback_id: 1 } as never));
  await user.click(within(dialog).getByRole("button", { name: "提交" }));
  await waitFor(() => expect(screen.getByText("反馈已记录")).toBeInTheDocument());
});


test("匿名问个人数据时给登录引导而不是故障（P3-10 回归）", async () => {
  const user = userEvent.setup();
  vi.mocked(apiMutation).mockImplementation(() =>
    Promise.reject(new ApiClientError("AUTH_REQUIRED", "个人学业问题需要先登录。", 401)),
  );
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);

  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "我的GPA是多少");
  await user.click(screen.getByRole("button", { name: "发送" }));

  const card = await screen.findByRole("note");
  expect(card).toHaveTextContent("个人学业问题需要先登录。");
  expect(card).toHaveTextContent("前往「我的」连接学校账号");
  expect(screen.queryByText("本次回答未完成")).toBeNull();
});



test("课程卡片可点追问：点击行/按钮只填充输入框、不自动发送（2026-09-22）", async () => {
  const card = {
    title: "课程推荐",
    source_tool: "recommend_courses",
    columns: ["课程", "评分·样本"],
    rows: [["量子物理", "1.5分·83条"]],
    row_questions: ["量子物理有哪些老师？"],
    actions: [{ label: "量子物理 的评论原文", question: "量子物理的评论" }],
  };
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "data.table", at: "2026-09-22T00:00:00Z", data: card });
    options.onEvent({
      id: 2, run_id: "run-fixture", type: "answer.segment", at: "2026-09-22T00:00:01Z",
      data: { segment_id: "seg-ask", markdown: "量子物理的评课情况。", claim_ids: [] },
    });
    options.onEvent({
      id: 3, run_id: "run-fixture", type: "answer.completed", at: "2026-09-22T00:00:02Z",
      data: { answer_id: "answer-ask", claims: [], sources: [], limitations: [], terminal_reason: "local_answer" },
    });
  });

  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "量子物理怎么样");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(screen.getByText(/量子物理的评课情况/)).toBeInTheDocument());

  const callsBefore = vi.mocked(apiMutation).mock.calls.length;

  // ① 整行可点 → 把该行的追问问句填进输入框
  await user.click(screen.getByLabelText("点击追问：量子物理有哪些老师？"));
  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("量子物理有哪些老师？");
  await waitFor(() => expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveFocus());

  // ② 卡片级快捷按钮同理
  await user.click(screen.getByRole("button", { name: "查看全部数据（1 条）" }));
  await user.click(screen.getByRole("button", { name: "量子物理 的评论原文" }));
  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("量子物理的评论");

  // ③ 只填充、不自动发送（没有新的 run 请求）
  expect(vi.mocked(apiMutation).mock.calls.length).toBe(callsBefore);
});

test("没有追问问句的卡片保持纯展示：无提示、点击不填充（2026-09-22）", async () => {
  const plainCard = {
    title: "当日空闲教室", source_tool: "find_empty_room",
    columns: ["教室", "空闲时段"], rows: [["3C301", "14:00-16:00"]],
  };
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "data.table", at: "2026-09-22T00:00:00Z", data: plainCard });
    options.onEvent({
      id: 2, run_id: "run-fixture", type: "answer.segment", at: "2026-09-22T00:00:01Z",
      data: { segment_id: "seg-plain", markdown: "空闲教室如下。", claim_ids: [] },
    });
    options.onEvent({
      id: 3, run_id: "run-fixture", type: "answer.completed", at: "2026-09-22T00:00:02Z",
      data: { answer_id: "answer-plain", claims: [], sources: [], limitations: [], terminal_reason: "local_answer" },
    });
  });

  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "现在有哪些空教室");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(screen.getByText(/空闲教室如下/)).toBeInTheDocument());

  expect(screen.queryByText("点击任意一行可继续追问")).not.toBeInTheDocument();
  expect(document.querySelector(".structured-table-row--ask")).toBeNull();
  await user.click(screen.getByText("3C301"));
  // 纯展示卡片：点行不填充任何东西（发送后输入框本就是空的）
  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("");
});

test("mascot follows request completion and settles when the workspace unmounts", async () => {
  const states: string[] = [];
  const listener = (event: Event) => states.push((event as CustomEvent<{ type: string }>).detail.type);
  const view = render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  window.addEventListener("xiaowo:mascot", listener);
  try {
    await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "图书馆在哪里？");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(states).toEqual(["think", "success"]));
    view.unmount();
    expect(states.at(-1)).toBe("idle");
  } finally { window.removeEventListener("xiaowo:mascot", listener); }
});

test("a school login requirement gives mascot guidance without a failure expression", async () => {
  vi.mocked(apiMutation).mockRejectedValueOnce(new ApiClientError("AUTH_REQUIRED", "个人学业问题需要先登录。", 401));
  const events: { type: string; message?: string }[] = [];
  const listener = (event: Event) => events.push((event as CustomEvent<{ type: string; message?: string }>).detail);
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  window.addEventListener("xiaowo:mascot", listener);
  try {
    await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "我的课表？");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    await screen.findByRole("note");
    expect(events.map(event => event.type)).toEqual(["think", "idle"]);
    expect(events[1].message).toContain("学校账号");
  } finally { window.removeEventListener("xiaowo:mascot", listener); }
});

test("late run creation cannot animate another workspace after unmount", async () => {
  let resolveCreate!: (value: unknown) => void;
  vi.mocked(apiMutation).mockImplementationOnce(() => new Promise(resolve => { resolveCreate = resolve; }) as never);
  const states: string[] = [];
  const listener = (event: Event) => states.push((event as CustomEvent<{ type: string }>).detail.type);
  const view = render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  window.addEventListener("xiaowo:mascot", listener);
  try {
    await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "公开校历？");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    view.unmount();
    resolveCreate({ run_id: "late", conversation_id: null, requested_mode: "auto", effective_mode: "auto", events_url: "/late" });
    await new Promise(resolve => setTimeout(resolve, 30));
    expect(states).toEqual(["think", "idle"]);
  } finally { window.removeEventListener("xiaowo:mascot", listener); }
});

test("insufficient evidence gives a no-result reaction instead of celebrating", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "answer.completed", at: "2026-10-26T00:00:00Z", data: { answer_id: "empty", claims: [], sources: [], terminal_reason: "EVIDENCE_INSUFFICIENT" } });
  });
  const states: string[] = [];
  const listener = (event: Event) => states.push((event as CustomEvent<{ type: string }>).detail.type);
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  window.addEventListener("xiaowo:mascot", listener);
  try {
    await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "未知的政策？");
    await userEvent.click(screen.getByRole("button", { name: "发送" }));
    await waitFor(() => expect(states).toEqual(["think", "error"]));
  } finally { window.removeEventListener("xiaowo:mascot", listener); }
});

test("stop works while run creation is pending and ignores its late response", async () => {
  let resolveCreate!: (value: unknown) => void;
  let createSignal: AbortSignal | null | undefined;
  const streamsBefore = vi.mocked(streamRunEvents).mock.calls.length;
  vi.mocked(apiMutation).mockImplementationOnce((_path, _csrf, options) => {
    createSignal = options?.signal;
    return new Promise(resolve => { resolveCreate = resolve; }) as never;
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "课程推荐？");
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  await userEvent.click(screen.getByRole("button", { name: "停止回答" }));
  expect(createSignal?.aborted).toBe(true);
  expect(screen.getByRole("button", { name: "发送" })).toBeInTheDocument();
  resolveCreate({ run_id: "late-stopped", conversation_id: null, events_url: "/late-stopped" });
  await new Promise(resolve => setTimeout(resolve, 20));
  expect(vi.mocked(streamRunEvents).mock.calls.length).toBe(streamsBefore);
});


test("pocket tools keep search controls off the home and preserve the typed draft", async () => {
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "还没写完的问题");
  await user.click(screen.getByRole("button", { name: "校园工具与搜索设置" }));
  const sheet = screen.getByRole("dialog", { name: "校园工具" });
  await user.click(within(sheet).getByRole("switch"));
  await user.click(within(sheet).getByRole("button", { name: "关闭面板" }));
  expect(input).toHaveValue("还没写完的问题");
  expect(screen.getByRole("button", { name: "校园工具与搜索设置" })).toHaveFocus();
  await user.click(screen.getByRole("button", { name: "校园工具与搜索设置" }));
  expect(within(screen.getByRole("dialog")).getByRole("switch")).toHaveAttribute("aria-checked", "false");
});

test("the compact schedule entry still gives anonymous users the login boundary", async () => {
  vi.mocked(apiMutation).mockRejectedValueOnce(new ApiClientError("AUTH_REQUIRED", "个人学业问题需要先登录。", 401));
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await user.click(screen.getByRole("button", { name: "今日课表" }));
  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("请查询我今天的课表，并按时间列出课程和地点。");
  await user.click(screen.getByRole("button", { name: "发送" }));
  expect(await screen.findByRole("note")).toHaveTextContent("个人学业问题需要先登录");
});

test("home only offers the latest saved conversation and restores its actual messages", async () => {
  vi.mocked(listLocalConversations).mockResolvedValueOnce([
    { conversation_id: "local-recent", title: "我的自习地点", created_at: "2026-10-25T00:00:00Z", updated_at: "2026-10-26T00:00:00Z", mode: "local", messages: [{ id: "saved-q", role: "user", content: "东区哪里能自习？", createdAt: "2026-10-26T00:00:00Z", status: "completed" }] },
    { conversation_id: "local-older", title: "以前聊过的校历", created_at: "2026-10-24T00:00:00Z", updated_at: "2026-10-25T00:00:00Z", mode: "auto", messages: [] },
  ]);
  const user = userEvent.setup();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  const latest = await screen.findByRole("button", { name: "我的自习地点" });
  expect(screen.queryByText("以前聊过的校历")).not.toBeInTheDocument();
  await user.click(latest);
  expect(screen.getByText("东区哪里能自习？")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "打开会话历史" }));
  expect(within(screen.getByRole("dialog")).getByRole("button", { name: /^以前聊过的校历/ })).toBeInTheDocument();
});

test("the floating-companion layout keeps the draft without a second character stage", async () => {
  const user = userEvent.setup();
  render(<AppearanceProvider><Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider></AppearanceProvider>);
  const input = screen.getByRole("textbox", { name: "向小蛙助手提问" });
  await user.type(input, "准备问的问题");
  expect(screen.queryByRole("group", { name: "选择陪伴角色" })).not.toBeInTheDocument();
  expect(input).toHaveValue("准备问的问题");
  expect(screen.queryByRole("heading", { name: "最近聊过" })).not.toBeInTheDocument();
});

test("an inactive personal chat defers its today portal until opened and remembers dismissal", async () => {
  const personalSession: SessionPayload = {
    ...session,
    principal: { ...session.principal, id: "TEST-ACTIVE", auth_mode: "demo", authenticated: true },
    capabilities: { ...session.capabilities, server_history: true, personal_academic: true },
  };
  const user = userEvent.setup();
  const workspace = (active: boolean) => <Tooltip.Provider><ChatWorkspace config={config} session={personalSession} active={active} /></Tooltip.Provider>;
  const view = render(workspace(false));
  expect(screen.queryByRole("dialog", { name: /^今日/ })).not.toBeInTheDocument();

  view.rerender(workspace(true));
  expect(screen.queryByRole("dialog", { name: /^今日/ })).not.toBeInTheDocument();
  await user.click(screen.getByText("今日安排", { selector: "summary" }));
  expect(await screen.findByRole("region", { name: "今日安排内容" })).toBeInTheDocument();
  await user.click(screen.getByText("今日安排", { selector: "summary" }));
  view.rerender(workspace(false));
  view.rerender(workspace(true));
  expect(screen.queryByRole("dialog", { name: /^今日/ })).not.toBeInTheDocument();
});

const historySession:SessionPayload={...session,principal:{...session.principal,id:'SYNTHETIC_HISTORY_A',auth_mode:'cas',authenticated:true},capabilities:{...session.capabilities,server_history:true}};
const historyRow={conversation_id:'synthetic-history',title:'合成历史列表标题',created_at:'2026-10-29T00:00:00Z',updated_at:'2026-10-29T00:00:00Z'};
const historyDetail={...historyRow,messages:[{message_id:'m1',role:'user',content:'删除后不能恢复的合成正文',created_at:'2026-10-29T00:00:00Z',metadata:{}}]};
test('deleting history ends the pet wait and ignores late run creation', async () => {
 let finish!: (value: unknown) => void;
 vi.mocked(apiMutation).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }) as never);
 const states: string[] = [];
 const listener = (event: Event) => states.push((event as CustomEvent<{ type: string }>).detail.type);
 render(<Tooltip.Provider><ChatWorkspace config={config} session={session}/></Tooltip.Provider>);
 window.addEventListener('xiaowo:mascot', listener);
 try {
  await userEvent.type(screen.getByRole('textbox', { name: '向小蛙助手提问' }), '第二课堂活动？');
  await userEvent.click(screen.getByRole('button', { name: '发送' }));
  await waitFor(() => expect(finish).toBeTypeOf('function'));
  act(() => window.dispatchEvent(new Event('xiaowa:history-deleting')));
  expect(states).toEqual(['think', 'idle']);
  await act(async () => finish({ run_id: 'deleted-run', conversation_id: null, events_url: '/deleted-run' }));
  expect(states).toEqual(['think', 'idle']);
  expect(screen.queryByRole('button', { name: '停止回答' })).not.toBeInTheDocument();
 } finally { window.removeEventListener('xiaowo:mascot', listener); }
});
test('deleting all history rejects a delayed detail response even if transport ignores abort',async()=>{
 let finish!:(v:unknown)=>void;
 vi.mocked(apiGet).mockImplementation(((path:string)=>path.startsWith('/conversations?')?Promise.resolve({items:[historyRow]}):new Promise(resolve=>finish=resolve)) as never);
 render(<Tooltip.Provider><ChatWorkspace config={config} session={historySession}/></Tooltip.Provider>);
 await userEvent.click(await screen.findByRole('button',{name:/合成历史列表标题/}));await waitFor(()=>expect(finish).toBeTypeOf('function'));
 act(()=>window.dispatchEvent(new Event('xiaowa:history-deleting')));
 await act(async()=>finish(historyDetail));
 expect(screen.queryByText('删除后不能恢复的合成正文')).not.toBeInTheDocument();
 vi.mocked(apiGet).mockResolvedValue({items:[]});
});
test('deleting all history rejects a delayed list response',async()=>{
 let finish!:(v:unknown)=>void;vi.mocked(apiGet).mockImplementation((()=>new Promise(resolve=>finish=resolve)) as never);
 render(<Tooltip.Provider><ChatWorkspace config={config} session={historySession}/></Tooltip.Provider>);
 await waitFor(()=>expect(finish).toBeTypeOf('function'));act(()=>window.dispatchEvent(new Event('xiaowa:history-deleting')));
 await act(async()=>finish({items:[historyRow]}));expect(screen.queryByRole('button',{name:/合成历史列表标题/})).not.toBeInTheDocument();
 vi.mocked(apiGet).mockResolvedValue({items:[]});
});
test('starting a new conversation rejects a prior delayed detail response',async()=>{
 let finish!:(v:unknown)=>void;vi.mocked(apiGet).mockImplementation(((path:string)=>path.startsWith('/conversations?')?Promise.resolve({items:[historyRow]}):new Promise(resolve=>finish=resolve)) as never);
 render(<Tooltip.Provider><ChatWorkspace config={config} session={historySession} seededQuestion="新问题"/></Tooltip.Provider>);
 await userEvent.click(await screen.findByRole('button',{name:/合成历史列表标题/}));await waitFor(()=>expect(finish).toBeTypeOf('function'));
 await userEvent.click(screen.getByRole('button',{name:'新建对话'}));await act(async()=>finish(historyDetail));
 expect(screen.queryByText('删除后不能恢复的合成正文')).not.toBeInTheDocument();vi.mocked(apiGet).mockResolvedValue({items:[]});
});

test('account replacement rejects prior history details and list ownership',async()=>{
 let finish!:(v:unknown)=>void;let lists=0;vi.mocked(apiGet).mockImplementation(((path:string)=>path.startsWith('/conversations?')?Promise.resolve({items:++lists===1?[historyRow]:[]}):new Promise(resolve=>finish=resolve)) as never);
 const view=render(<Tooltip.Provider><ChatWorkspace config={config} session={historySession}/></Tooltip.Provider>);
 await userEvent.click(await screen.findByRole('button',{name:/合成历史列表标题/}));await waitFor(()=>expect(finish).toBeTypeOf('function'));
 view.rerender(<Tooltip.Provider><ChatWorkspace config={config} session={{...historySession,principal:{...historySession.principal,id:'SYNTHETIC_HISTORY_B'}}}/></Tooltip.Provider>);
 await waitFor(()=>expect(lists).toBe(2));await act(async()=>finish(historyDetail));
 expect(screen.queryByText('删除后不能恢复的合成正文')).not.toBeInTheDocument();expect(screen.queryByRole('button',{name:/合成历史列表标题/})).not.toBeInTheDocument();vi.mocked(apiGet).mockResolvedValue({items:[]});
});

test("final markdown preserves all paragraphs and never displays an insufficient claim", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "answer.delta", at: "2026-10-29", data: { delta: "尚未核验的流式草稿" } });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.completed", at: "2026-10-29", data: {
      markdown: "已核实的第一段。\n\n完整第二段。", terminal_reason: "web_evidence_confirmed", sources: [],
      claims: [{ text: "应过滤的虚构补贴", status: "insufficient" }, { text: "已核实的第一段。", status: "confirmed" }],
    } });
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "公告是什么？");
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(await screen.findByText("完整第二段。")).toBeInTheDocument();
  expect(screen.queryByText("应过滤的虚构补贴")).not.toBeInTheDocument();
  expect(screen.queryByText("尚未核验的流式草稿")).not.toBeInTheDocument();
});

test("legacy final event keeps the complete segment instead of substituting its first claim", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "answer.segment", at: "2026-10-29", data: { markdown: "旧协议完整第一段。\n\n旧协议完整第二段。" } });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.completed", at: "2026-10-29", data: { claims: [{ text: "只是一条声明", status: "confirmed" }], sources: [] } });
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "继续说明公告");
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(await screen.findByText("旧协议完整第二段。")).toBeInTheDocument();
  expect(screen.queryByText("只是一条声明")).not.toBeInTheDocument();
});

test("cards follow the conclusion and preview two rows with complete details in a sheet", async () => {
  const table = { title: "合成课程预览", columns: ["课程"], rows: Array.from({ length: 8 }, (_, i) => [`示例课程${i + 1}`]), source_tool: "query_grade", scope: "account", range_label: "2026秋季", source_label: "教务系统" };
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "data.table", at: "2026-10-29", data: table });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.segment", at: "2026-10-29", data: { markdown: "先看结论，再按需查看课程。" } });
    options.onEvent({ id: 3, run_id: "run-fixture", type: "answer.completed", at: "2026-10-29", data: { markdown: "先看结论，再按需查看课程。", claims: [], sources: [], structured: [table] } });
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "看看课程");
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  const conclusion = await screen.findByText("先看结论，再按需查看课程。");
  const card = document.querySelector(".structured-table")!;
  expect(conclusion.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByText("示例课程2")).toBeInTheDocument();
  expect(screen.queryByText("示例课程3")).not.toBeInTheDocument();
  expect(screen.queryByText("示例课程4")).not.toBeInTheDocument();
  expect(screen.getByText(/2026秋季/)).toBeInTheDocument();
  expect(screen.getByText(/教务系统/)).toBeInTheDocument();
  const expand = screen.getByRole("button", { name: /查看全部数据.*8/ });
  expect(expand).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(expand);
  expect(screen.getByText("示例课程8")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "关闭面板" }));
  expect(screen.queryByText("示例课程8")).not.toBeInTheDocument();
  expect(expand).toHaveFocus();
});

test("reopening server history restores cards and the partial-answer marker", async () => {
  const detail = { ...historyRow, messages: [{ message_id: "persisted-answer", role: "assistant", content: "历史中的部分回答。", created_at: historyRow.created_at, metadata: {
    terminal_reason: "GENERATION_TIMEOUT_PARTIAL", truncated: true,
    structured: [{ title: "保留的课程", columns: ["课程"], rows: [["历史课程甲"]], source_tool: "query_grade", scope: "account" }],
  } }] };
  vi.mocked(apiGet).mockImplementation(((path: string) => Promise.resolve(path.startsWith("/conversations?") ? { items: [historyRow] } : detail)) as never);
  try {
    render(<Tooltip.Provider><ChatWorkspace config={config} session={historySession} /></Tooltip.Provider>);
    await userEvent.click(await screen.findByRole("button", { name: /合成历史列表标题/ }));
    expect(await screen.findByText("历史课程甲")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "继续生成" })).toBeInTheDocument();
    expect(screen.getByText(/未完成.*保留|保留.*部分/)).toBeInTheDocument();
  } finally { vi.mocked(apiGet).mockResolvedValue({ items: [] }); }
});

test("reopened history keeps source excerpts and citation navigation without old reasoning", async () => {
  const detail = { ...historyRow, messages: [{ message_id: "saved-evidence", role: "assistant", content: "办理流程见资料[1]。", created_at: historyRow.created_at, metadata: {
    sources: [{ source_id: "saved-source", title: "公开办理指南", citation: 1, display_url: null, level: "local_curated", validity: "active", published_at: null, fetched_at: null, excerpt: "办理申请通过学校系统提交。", excerpt_kind: "local_chunk" }],
    thoughts: [{ round: 1, reason: "OLD_PRIVATE_REASON" }],
  } }] };
  vi.mocked(apiGet).mockImplementation(((path: string) => Promise.resolve(path.startsWith("/conversations?") ? { items: [historyRow] } : detail)) as never);
  try {
    render(<Tooltip.Provider><ChatWorkspace config={config} session={historySession} /></Tooltip.Provider>);
    await userEvent.click(await screen.findByRole("button", { name: /合成历史列表标题/ }));
    await userEvent.click(await screen.findByRole("button", { name: "查看来源 1" }));
    expect(screen.getByText("办理申请通过学校系统提交。")).toBeInTheDocument();
    expect(screen.queryByText("OLD_PRIVATE_REASON")).not.toBeInTheDocument();
  } finally { vi.mocked(apiGet).mockResolvedValue({ items: [] }); }
});

test("wide selection results stay compact and keep every field in searchable details", async () => {
  const table = { title: "轻量选课建议", source_tool: "recommend_courses", columns: ["课程码", "课程", "教师", "学分", "推荐依据"], rows: Array.from({ length: 8 }, (_, index) => [`SYN${index}`, `合成课程${index + 1}`, "合成教师", "3", "这是需要在详情查看的长推荐依据。".repeat(8)]), row_questions: Array.from({ length: 8 }, (_, index) => `点评合成课程${index + 1}`), source_label: "合成数据", stale: true };
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "run-fixture", type: "data.table", at: "2026-11-01", data: table });
    options.onEvent({ id: 2, run_id: "run-fixture", type: "answer.completed", at: "2026-11-01", data: { markdown: "先看这两门，再按需查看全部。", structured: [table], sources: [], claims: [] } });
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} /></Tooltip.Provider>);
  await userEvent.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "推荐课程");
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  await screen.findByText("合成课程1");
  expect(screen.queryByText("合成课程3")).not.toBeInTheDocument();
  expect(screen.queryByText(table.rows[0][4])).not.toBeInTheDocument();
  expect(screen.getByText(/缓存数据/)).toBeInTheDocument();
  const details = screen.getByRole("button", { name: "查看全部数据（8 条）" });
  await userEvent.click(details);
  const dialog = screen.getByRole("dialog", { name: "轻量选课建议" });
  await userEvent.type(within(dialog).getByRole("searchbox", { name: "筛选结果" }), "合成课程8");
  await userEvent.click(within(dialog).getByText("合成课程8"));
  expect(within(dialog).getByText(table.rows[7][4])).toBeVisible();
  const before = vi.mocked(apiMutation).mock.calls.length;
  await userEvent.click(within(dialog).getByRole("button", { name: "继续追问这条结果" }));
  expect(screen.queryByRole("dialog", { name: "轻量选课建议" })).not.toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("点评合成课程8");
  expect(vi.mocked(apiMutation).mock.calls.length).toBe(before);
});

test("a question waits for the existing connection check and can be cancelled before it sends", async () => {
  const user = userEvent.setup(); let release!: () => void;
  const waiting = new Promise<void>((resolve) => { release = resolve; });
  const beforeChatSend = vi.fn(() => waiting);
  vi.mocked(apiMutation).mockClear();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} beforeChatSend={beforeChatSend} /></Tooltip.Provider>);
  await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "我的课表");
  await user.click(screen.getByRole("button", { name: "发送" }));
  expect(beforeChatSend).toHaveBeenCalledTimes(1);
  expect(apiMutation).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "停止回答" }));
  await act(async () => { release(); });
  expect(apiMutation).not.toHaveBeenCalled();
});

test("a question proceeds after the existing recovery attempt settles", async () => {
  const user = userEvent.setup(); let release!: () => void;
  const waiting = new Promise<void>((resolve) => { release = resolve; });
  vi.mocked(apiMutation).mockClear();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} beforeChatSend={() => waiting} /></Tooltip.Provider>);
  await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "你好");
  await user.click(screen.getByRole("button", { name: "发送" }));
  expect(apiMutation).not.toHaveBeenCalled();
  await act(async () => { release(); });
  await waitFor(() => expect(apiMutation).toHaveBeenCalledTimes(1));
});

test("identity invalidated in the same batch as recovery release cannot send an old question", async () => {
  const { advanceAuthEpoch } = await import("../lib/authEpoch");
  const user = userEvent.setup(); let release!: () => void;
  const waiting = new Promise<void>((resolve) => { release = resolve; });
  vi.mocked(apiMutation).mockClear();
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} beforeChatSend={() => waiting} /></Tooltip.Provider>);
  await user.type(screen.getByRole("textbox", { name: "向小蛙助手提问" }), "我的课表");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await act(async () => { advanceAuthEpoch(); release(); });
  expect(apiMutation).not.toHaveBeenCalled();
});

test("continuing an anonymous partial answer posts only the server-issued public context", async () => {
  vi.mocked(streamRunEvents).mockImplementationOnce(async (_path, options) => {
    options.onEvent({ id: 1, run_id: "guest", type: "answer.completed", at: "2026-12-02", data: {
      markdown: "公告第一部分。", sources: [], truncated: true, public_continuation: "signed-public-context",
    } });
  });
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="校园公告" /></Tooltip.Provider>);
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  await userEvent.click(await screen.findByRole("button", { name: "继续生成" }));
  const body = JSON.parse(String(vi.mocked(apiMutation).mock.lastCall?.[2]?.body));
  expect(body.previous_public_continuation).toBe("signed-public-context");
  expect(body.question).toContain("请从刚才的回答截断处继续往下写");
  expect(body.question).not.toContain("公告第一部分");
});

test.each(["run.failed", "transport"])("keeps delivered prose and sources when %s interrupts a stream", async (failure) => {
  putLocalConversation.mockClear();
  const interrupted = async (_path: string, options: Parameters<typeof streamRunEvents>[1]) => {
    if (!options.afterEventId) {
      options.onEvent({ id: 1, run_id: "partial", type: "source.found", at: "", data: {
        source_id: "source-public", title: "已收到的公告", citation: 1, display_url: "https://example.org/a",
      } });
      options.onEvent({ id: 2, run_id: "partial", type: "answer.delta", at: "", data: { delta: "应保留的正文[1]。" } });
    }
    if (failure === "run.failed") {
      options.onEvent({ id: 3, run_id: "partial", type: failure, at: "", data: { message: "测试断流" } });
    } else {
      throw new Error("测试断流");
    }
  };
  vi.mocked(streamRunEvents).mockImplementationOnce(interrupted);
  if (failure === "transport") vi.mocked(streamRunEvents).mockImplementationOnce(interrupted).mockImplementationOnce(interrupted);
  render(<Tooltip.Provider><ChatWorkspace config={config} session={session} seededQuestion="校园公告" /></Tooltip.Provider>);
  await userEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(putLocalConversation).toHaveBeenCalledWith(expect.objectContaining({
    messages: expect.arrayContaining([expect.objectContaining({
      content: "应保留的正文[1]。", truncated: true, limitations: expect.arrayContaining(["测试断流"]),
      sources: expect.arrayContaining([expect.objectContaining({ source_id: "source-public" })]),
    })]),
  })), { timeout: 2500 });
  expect(await screen.findByRole("button", { name: "查看来源 1" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "按原模式重试" })).toBeInTheDocument();
  expect(screen.queryByText(/输出上限/)).not.toBeInTheDocument();
});
