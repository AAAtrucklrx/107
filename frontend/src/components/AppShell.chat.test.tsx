import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { App } from "../App";
import { PET_FEEDBACK_EVENT } from "../mascot/events";
import { listLocalConversations } from "../lib/anonymousHistory";
import type { SseEnvelope } from "../types";

const streamRunEventsMock = vi.hoisted(() => vi.fn());

const anonymous = {
  principal: { id: null, auth_mode: "anonymous", authenticated: false, profile: null, is_admin: false, review_namespace: null },
  capabilities: { public_chat: true, server_history: false, personal_academic: false, knowledge_review: false, production_publish: false }, csrf_token: "test-csrf",
};
vi.mock("../lib/api", () => ({
  bootstrap: async () => ({ config: { environment: "development", auth_mode: "anonymous", features: { chat: true }, version: "test", time_budget_seconds: { total: 150 } }, session: anonymous }),
  apiGet: async () => ({ items: [] }),
  apiMutation: async () => ({ run_id: "run-tab-switch", conversation_id: null, requested_mode: "auto", effective_mode: "auto", events_url: "/api/v1/chat/runs/run-tab-switch/events" }),
  apiDelete: vi.fn(),
  streamRunEvents: streamRunEventsMock,
}));
vi.mock("../lib/anonymousHistory", () => ({ listLocalConversations: vi.fn(async () => []), putLocalConversation: vi.fn(), deleteLocalConversation: vi.fn(), clearLocalConversations: vi.fn() }));

test("the application shell supplies tooltip context to the real chat workspace", async () => {
  window.history.replaceState({}, "", "/");
  render(<App />);
  expect(await screen.findByRole("textbox", { name: "向小蛙助手提问" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "发送" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: /今天想了解什么/ })).toBeInTheDocument();
});

describe("desktop recent chats", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/");
    vi.stubGlobal("innerWidth", 1025);
    vi.mocked(listLocalConversations).mockResolvedValueOnce([
      { conversation_id: "english", title: "English 选课", created_at: "2026-11-01", updated_at: "2026-11-03", mode: "auto", messages: [
        { id: "saved-question", role: "user", content: "英语课怎么选？", createdAt: "2026-11-03", status: "completed" },
      ] },
      { conversation_id: "bus", title: "校车时刻", created_at: "2026-11-01", updated_at: "2026-11-02", mode: "auto", messages: [] },
    ]);
  });
  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  test("filter local history and return keyboard focus to the composer on selection and creation", async () => {
    const user = userEvent.setup();
    render(<App />);
    const rail = within(await screen.findByRole("region", { name: "最近会话" }));
    const toggle = rail.getByRole("button", { name: "最近会话" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const search = rail.getByRole("searchbox", { name: "搜索会话" });
    await user.type(search, "找不到");
    expect(rail.getByRole("status")).toHaveTextContent("没有匹配的会话");
    await user.clear(search);
    await user.type(search, "  ENGL  ");
    expect(rail.queryByRole("button", { name: "校车时刻" })).not.toBeInTheDocument();
    rail.getByRole("button", { name: "English 选课" }).focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByText("英语课怎么选？")).toBeInTheDocument();
    expect(rail.getByRole("button", { name: "English 选课" })).toHaveAttribute("aria-current", "true");
    const composer = screen.getByRole("textbox", { name: "向小蛙助手提问" });
    expect(composer).toHaveFocus();
    await user.type(composer, "新问题草稿");
    rail.getByRole("button", { name: "新建对话" }).focus();
    await user.keyboard("{Enter}");
    expect(screen.queryByText("英语课怎么选？")).not.toBeInTheDocument();
    expect(composer).toHaveValue("");
    expect(composer).toHaveFocus();
  });

  test("retain the desktop preference across reloads while smaller viewports keep their history sheet", async () => {
    const user = userEvent.setup();
    const view = render(<App />);
    await user.click(await screen.findByRole("button", { name: "最近会话" }));
    await user.click(screen.getByRole("button", { name: "我的" }));
    expect(screen.queryByRole("region", { name: "最近会话" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "问答" }));
    act(() => { vi.stubGlobal("innerWidth", 1024); window.dispatchEvent(new Event("resize")); });
    expect(screen.queryByRole("region", { name: "最近会话" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "全部" }));
    expect(screen.getByRole("dialog", { name: "会话历史" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "全部" })).toHaveFocus();
    act(() => { vi.stubGlobal("innerWidth", 390); window.dispatchEvent(new Event("resize")); });
    expect(screen.queryByRole("region", { name: "最近会话" })).not.toBeInTheDocument();

    view.unmount();
    vi.stubGlobal("innerWidth", 1440);
    render(<App />);
    expect(await screen.findByRole("button", { name: "最近会话" })).toHaveAttribute("aria-expanded", "true");
  });
});

test("switching to profile and back preserves the unfinished chat draft", async () => {
  window.history.replaceState({}, "", "/");
  render(<App />);
  const input = await screen.findByRole("textbox", { name: "向小蛙助手提问" });
  await userEvent.type(input, "还没发出的选课问题");
  await userEvent.click(screen.getByRole("button", { name: "我的" }));
  expect(await screen.findByRole("heading", { name: "我的" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "问答" }));
  expect(await screen.findByRole("textbox", { name: "向小蛙助手提问" })).toHaveValue("还没发出的选课问题");
});

test("navigation feedback IDs stay distinct when the shell remounts", async () => {
  const ids: string[] = [];
  const record = (event: Event) => { const detail = (event as CustomEvent).detail; if (detail.kind === "navigate") ids.push(detail.id); };
  window.addEventListener(PET_FEEDBACK_EVENT, record);
  try {
    window.history.replaceState({}, "", "/");
    const first = render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "我的" }));
    first.unmount();
    window.history.replaceState({}, "", "/");
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "我的" }));
    expect(ids).toHaveLength(2);
    expect(ids[0]).not.toBe(ids[1]);
  } finally { window.removeEventListener(PET_FEEDBACK_EVENT, record); }
});


test("an answer keeps streaming across a profile visit and is available on return", async () => {
  window.history.replaceState({}, "", "/");
  let streamOptions: { signal: AbortSignal; onEvent: (event: SseEnvelope) => void } | undefined;
  let finishStream: () => void = () => {};
  streamRunEventsMock.mockImplementationOnce(async (_path, options) => {
    streamOptions = options;
    options.onEvent({ id: 1, run_id: "run-tab-switch", type: "answer.segment", at: "2026-10-26T00:00:00Z", data: { segment_id: "first", markdown: "先整理问题。", claim_ids: [] } });
    await new Promise<void>((resolve) => { finishStream = resolve; });
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByRole("textbox", { name: "向小蛙助手提问" }), "图书馆周末开门吗？");
  await user.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(streamOptions).toBeDefined());
  expect(screen.getByRole("button", { name: "停止回答" })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "我的" }));
  expect(await screen.findByRole("heading", { name: "我的" })).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "向小蛙助手提问" })).not.toBeInTheDocument();
  expect(streamOptions?.signal.aborted).toBe(false);
  await act(async () => {
    streamOptions?.onEvent({ id: 2, run_id: "run-tab-switch", type: "answer.segment", at: "2026-10-26T00:00:01Z", data: { segment_id: "first", markdown: "在后台完成的图书馆回答。", claim_ids: [] } });
    streamOptions?.onEvent({ id: 3, run_id: "run-tab-switch", type: "answer.completed", at: "2026-10-26T00:00:02Z", data: { answer_id: "answer-tab-switch", claims: [], sources: [], limitations: [], terminal_reason: "local_answer" } });
    finishStream();
  });
  expect(streamOptions?.signal.aborted).toBe(false);

  await user.click(screen.getByRole("button", { name: "问答" }));
  expect(await screen.findByText("在后台完成的图书馆回答。")).toBeVisible();
  expect(screen.getByText("图书馆周末开门吗？")).toBeVisible();
  expect(screen.queryByRole("button", { name: "停止回答" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "发送" })).toBeInTheDocument();
});
