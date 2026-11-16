import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, vi } from "vitest";
import type { PublicConfig, SessionPayload } from "./types";
import { App } from "./App";

const bootstrapMock = vi.hoisted(() => vi.fn());
const apiMutationMock = vi.hoisted(() => vi.fn());

vi.mock("./lib/api", () => ({
  bootstrap: bootstrapMock,
  apiMutation: apiMutationMock,
}));

vi.mock("./workspaces/ChatWorkspace", () => ({
  ChatWorkspace: () => <div>用户问答工作区</div>,
}));
vi.mock("./workspaces/AcademicWorkspace", () => ({
  AcademicWorkspace: () => { const [draft, setDraft] = useState(""); return <div>学业工作区<input aria-label="学业保留状态" value={draft} onChange={(event) => setDraft(event.target.value)} /></div>; },
}));
vi.mock("./workspaces/CampusWorkspace", () => ({
  CampusWorkspace: ({ activeTab, onTabChange }: { activeTab?: string; onTabChange?: (tab: "tools") => void }) => <div>{activeTab === "activities" ? "校园活动工作区" : activeTab === "tools" ? "校园工具工作区" : "校园服务工作区"}<button onClick={() => onTabChange?.("tools")}>进入校园工具</button></div>,
}));
vi.mock("./workspaces/AdminToolsWorkspace", () => ({
  AdminToolsWorkspace: () => <div>工具审核工作区</div>,
}));
vi.mock("./workspaces/ReviewWorkspace", () => ({
  ReviewWorkspace: () => <div>知识审核工作区</div>,
}));

const config: PublicConfig = {
  environment: "competition",
  auth_mode: "demo",
  version: "test",
  features: {
    chat: true,
    web_search: false,
    personal_workspace: true,
    review_workspace: true,
    ingestion_worker: false,
  },
  time_budget_seconds: { search: 1, evidence: 1, generation: 1, total: 3 },
};

const adminSession: SessionPayload = {
  principal: {
    id: "PB25111691",
    auth_mode: "demo",
    authenticated: true,
    profile: { id: "PB25111691", name: "测试管理员", major: "计算机科学与技术", grade: "2025级" },
    is_admin: true,
    review_namespace: "demo",
  },
  capabilities: {
    public_chat: true,
    server_history: true,
    personal_academic: true,
    knowledge_review: true,
    production_publish: false,
  },
  csrf_token: "csrf-demo",
};

beforeEach(() => {
  bootstrapMock.mockReset();
  apiMutationMock.mockReset();
  window.history.replaceState({}, "", "/");
});
afterEach(() => { delete (document as Partial<Document>).startViewTransition; });

test("opens knowledge review on the bare administrator route（P2-5）", async () => {
  // 2026-09-17 改：裸 /admin 默认进「知识审核」（管理主战场），原来默认落常空的「工具审核」
  window.history.replaceState({}, "", "/admin");
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);

  expect(await screen.findByText("知识审核工作区")).toBeInTheDocument();
  expect(screen.getAllByText("管理后台")).toHaveLength(2);
  expect(window.location.pathname).toBe("/admin/knowledge");
});

test("keeps the explicit tool review route", async () => {
  window.history.replaceState({}, "", "/admin/tools");
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);

  expect(await screen.findByText("工具审核工作区")).toBeInTheDocument();
  expect(window.location.pathname).toBe("/admin/tools");
});

test("redirects the legacy review route to knowledge review", async () => {
  window.history.replaceState({}, "", "/review");
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);

  expect(await screen.findByText("知识审核工作区")).toBeInTheDocument();
  expect(window.location.pathname).toBe("/admin/knowledge");
});

test("keeps non-administrators out of administrator routes", async () => {
  window.history.replaceState({}, "", "/admin");
  bootstrapMock.mockResolvedValue({
    config,
    session: {
      ...adminSession,
      principal: { ...adminSession.principal, is_admin: false, review_namespace: null },
      capabilities: { ...adminSession.capabilities, knowledge_review: false },
    },
  });
  render(<App />);

  expect(await screen.findByText("用户问答工作区")).toBeInTheDocument();
  await waitFor(() => expect(window.location.pathname).toBe("/"));
  expect(screen.queryByText("管理后台")).not.toBeInTheDocument();
});


test("账号菜单进管理后台直达知识审核（P2-5 入口回归）", async () => {
  // 教训：上一次只测了 URL 解析（/admin → 知识审核），但**用户真正的入口是账号菜单**，
  // 而菜单写死 navigateAdmin("tools")，于是"看着没生效"。测试必须走入口。
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);

  // 账号菜单要等会话（bootstrap）加载完才渲染 —— 先等主工作区
  await screen.findByText("用户问答工作区");
  const trigger = await waitFor(() => {
    const node = document.querySelector(
      ".account-trigger:not(.account-trigger--compact)",
    ) as HTMLElement | null;
    expect(node).toBeTruthy();
    return node as HTMLElement;
  });
  await user.click(trigger);

  const items = await screen.findAllByRole("menuitem", { name: /管理后台/ });
  await user.click(items[0]);

  expect(await screen.findByText("知识审核工作区")).toBeInTheDocument();
  expect(window.location.pathname).toBe("/admin/knowledge");
  expect(screen.queryByText("工具审核工作区")).toBeNull();
});


test("anonymous academic navigation shows a login gate without mounting personal data", async () => {
  window.history.replaceState({}, "", "/academic");
  bootstrapMock.mockResolvedValue({ config, session: {
    ...adminSession,
    principal: { ...adminSession.principal, id: null, authenticated: false, auth_mode: "anonymous", profile: null, is_admin: false, review_namespace: null },
    capabilities: { ...adminSession.capabilities, personal_academic: false, knowledge_review: false },
  } });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "连接你的学业生活" })).toBeInTheDocument();
  expect(screen.queryByText("学业工作区")).not.toBeInTheDocument();
  expect(window.location.pathname).toBe("/academic");
  await userEvent.click(screen.getByRole("button", { name: "登录后查看学业" }));
  expect(await screen.findByRole("heading", { name: "连接你的校园" })).toBeInTheDocument();
});

test("profile route displays verified school identity and retains campus navigation", async () => {
  window.history.replaceState({}, "", "/profile");
  bootstrapMock.mockResolvedValue({ config, session: {
    ...adminSession, jw_session: true, jw_identity: { name: "真实同学", student_id: "TEST009", college: "测试学院" },
  } });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "真实同学" })).toBeInTheDocument();
  expect(screen.getAllByText("TEST009").length).toBeGreaterThan(0);
  expect(screen.getByText("测试学院")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /浏览校园服务/ }));
  expect(await screen.findByText("校园服务工作区")).toBeInTheDocument();
});

test("profile connection management disconnects school identity through the shared session", async () => {
  window.history.replaceState({}, "", "/profile");
  const connected = { ...adminSession, jw_session: true, jw_identity: { name: "连接同学", student_id: "TEST010", college: "测试学院" } };
  const disconnected = { ...adminSession, jw_session: false, jw_identity: null,
    principal: { ...adminSession.principal, id: null, authenticated: false, auth_mode: "anonymous", profile: null, is_admin: false, review_namespace: null },
    capabilities: { ...adminSession.capabilities, personal_academic: false, knowledge_review: false },
  };
  bootstrapMock.mockResolvedValueOnce({ config, session: connected }).mockResolvedValue({ config, session: disconnected });
  apiMutationMock.mockResolvedValue({});
  render(<App />);
  await screen.findByRole("heading", { name: "连接同学" });
  await userEvent.click(screen.getByRole("button", { name: /管理教务连接/ }));
  expect(await screen.findByRole("heading", { name: "管理教务连接" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "连接你的校园" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "断开教务连接" }));
  await waitFor(() => expect(apiMutationMock).toHaveBeenCalledWith("/auth/sso_cookie", "csrf-demo", expect.objectContaining({ method: "DELETE" })));
  await screen.findByRole("heading", { name: "连接你的校园" });
  await userEvent.click(screen.getByRole("button", { name: "先匿名体验" }));
  expect(await screen.findByRole("heading", { name: "未登录" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "连接同学" })).not.toBeInTheDocument();
  expect(screen.queryByText("TEST010")).not.toBeInTheDocument();
});

test("an authenticated profile without a school connection can still open school login", async () => {
  window.history.replaceState({}, "", "/profile");
  bootstrapMock.mockResolvedValue({ config, session: { ...adminSession, jw_session: false } });
  render(<App />);
  await screen.findByRole("heading", { name: "测试管理员" });
  await userEvent.click(screen.getByRole("button", { name: /连接学校账号/ }));
  expect(await screen.findByRole("heading", { name: "连接你的校园" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "如何连接学校账号" })).toBeInTheDocument();
});


test("activities has a direct route and returns to the single preserved chat", async () => {
  window.history.replaceState({}, "", "/activities");
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  const { container } = render(<App />);
  expect(await screen.findByText("校园活动工作区")).toBeVisible();
  expect(screen.getByRole("button", { name: "活动" })).toHaveAttribute("aria-current", "page");
  expect(container.querySelectorAll(".persistent-chat")).toHaveLength(0);
  expect(screen.queryByText("用户问答工作区")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "问答" }));
  expect(screen.getByText("用户问答工作区")).toBeVisible();
  expect(window.location.pathname).toBe("/");
  await userEvent.click(screen.getByRole("button", { name: "活动" }));
  expect(await screen.findByText("校园活动工作区")).toBeVisible();
  expect(window.location.pathname).toBe("/activities");
  expect(container.querySelectorAll(".persistent-chat")).toHaveLength(1);
});

 test("service navigation returns from tools to the campus directory", async () => {
  window.history.replaceState({}, "", "/campus");
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);
  await screen.findByText("校园服务工作区");
  await userEvent.click(screen.getByRole("button", { name: "进入校园工具" }));
  expect(await screen.findByText("校园工具工作区")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /^(校园服务|服务)$/ }));
  expect(await screen.findByText("校园服务工作区")).toBeVisible();
  expect(screen.queryByText("校园工具工作区")).not.toBeInTheDocument();
});


test("visited workspace state survives main navigation and clears on logout", async () => {
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);
  await screen.findByText("用户问答工作区");
  expect(screen.queryByLabelText("学业保留状态")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "学业" }));
  await userEvent.type(await screen.findByLabelText("学业保留状态"), "第十二周");
  await userEvent.click(screen.getByRole("button", { name: "问答" }));
  expect(screen.getByLabelText("学业保留状态")).not.toBeVisible();
  expect(screen.getByLabelText("学业保留状态").closest("[inert]")).not.toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "学业" }));
  expect(screen.getByLabelText("学业保留状态")).toHaveValue("第十二周");
  await userEvent.click(screen.getByRole("button", { name: "我的" }));
  bootstrapMock.mockResolvedValue({ config, session: { ...adminSession,
    principal: { ...adminSession.principal, id: null, authenticated: false, auth_mode: "anonymous", profile: null, is_admin: false },
    capabilities: { ...adminSession.capabilities, personal_academic: false, server_history: false, knowledge_review: false },
  } });
  apiMutationMock.mockResolvedValue({});
  await userEvent.click(screen.getByRole("button", { name: "退出登录" }));
  await waitFor(() => expect(screen.queryByLabelText("学业保留状态")).not.toBeInTheDocument());
});


test("a replacement session for the same owner clears retained workspace state", async () => {
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  window.history.replaceState({}, "", "/academic");
  render(<App />);
  await userEvent.type(await screen.findByLabelText("学业保留状态"), "旧会话的选择");
  fireEvent(window, new Event("xiaowo:session-expired"));
  await waitFor(() => expect(screen.getByLabelText("学业保留状态")).toHaveValue(""));
});

test("demo reset clears every retained workspace even when the owner is unchanged", async () => {
  bootstrapMock.mockResolvedValue({ config: { ...config, features: { ...config.features, demo_reset_enabled: true } }, session: adminSession });
  apiMutationMock.mockResolvedValue({});
  const prompt = vi.spyOn(window, "prompt").mockReturnValue("重置");
  window.history.replaceState({}, "", "/academic");
  render(<App />);
  await userEvent.type(await screen.findByLabelText("学业保留状态"), "重置前的选择");
  await userEvent.click(screen.getByRole("button", { name: "我的" }));
  await userEvent.click(screen.getByRole("button", { name: /恢复演示初始状态/ }));
  await waitFor(() => expect(screen.queryByLabelText("学业保留状态")).not.toBeInTheDocument());
  await userEvent.click(screen.getByRole("button", { name: "学业" }));
  expect(await screen.findByLabelText("学业保留状态")).toHaveValue("");
  prompt.mockRestore();
});

function captureNavigationUpdates() {
  const updates: Array<() => void> = [];
  const skipped = vi.fn();
  document.startViewTransition = vi.fn((callback: () => void) => {
    updates.push(callback);
    return { ready: Promise.resolve(), finished: new Promise<void>(() => {}), updateCallbackDone: Promise.resolve(), skipTransition: skipped, types: new Set<string>() };
  }) as typeof document.startViewTransition;
  return { updates, skipped };
}

test("native navigation keeps the current content until capture and honors the latest destination", async () => {
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);
  await screen.findByText("用户问答工作区");
  const { updates, skipped } = captureNavigationUpdates();
  await userEvent.click(screen.getByRole("button", { name: "学业" }));
  await waitFor(() => expect(updates).toHaveLength(1));
  expect(screen.getByText("用户问答工作区")).toBeVisible();
  expect(screen.queryByText("正在载入工作区")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "我的" }));
  await waitFor(() => expect(updates).toHaveLength(2));
  act(() => { updates[0](); updates[1](); });
  expect(skipped).toHaveBeenCalled();
  expect(screen.getByRole("heading", { name: "测试管理员" })).toBeVisible();
  expect(screen.queryByLabelText("学业保留状态")).not.toBeInTheDocument();
  expect(window.location.pathname).toBe("/profile");
});

test("session replacement cancels old-account snapshots and their delayed navigation", async () => {
  bootstrapMock.mockResolvedValue({ config, session: adminSession });
  render(<App />);
  await screen.findByText("用户问答工作区");
  const { updates, skipped } = captureNavigationUpdates();
  await userEvent.click(screen.getByRole("button", { name: "学业" }));
  await waitFor(() => expect(updates).toHaveLength(1));
  fireEvent(window, new Event("xiaowo:session-expired"));
  await screen.findByText("用户问答工作区");
  act(() => updates[0]());
  expect(skipped).toHaveBeenCalled();
  expect(screen.queryByLabelText("学业保留状态")).not.toBeInTheDocument();
  expect(window.location.pathname).toBe("/");
});
