import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, vi } from "vitest";
import { WorkspacePanel } from "./WorkspaceActivity";
import { CampusWorkspace } from "./CampusWorkspace";
import type {
  CampusActivities,
  CampusToolApplicationsMine,
  CampusToolNotifications,
  CampusToolsDirectory,
  CampusServices,
  SessionPayload,
} from "../types";

const services: CampusServices = {
  items: [
    {
      name: "本科生综合教务系统",
      url: "https://jw.ustc.edu.cn",
      description: "教务操作",
      category: "教务学习",
      featured: true,
      priority: 1,
    },
    {
      name: "图书馆",
      url: "https://lib.ustc.edu.cn",
      description: "借阅与研讨室",
      category: "生活服务",
      featured: true,
      priority: 4,
    },
    {
      name: "教学质量管理平台（评教）",
      url: "https://tqm.ustc.edu.cn",
      description: "课程评教",
      category: "教务学习",
      featured: false,
      priority: null,
    },
  ],
  categories: ["教务学习", "生活服务"],
  source: { kind: "curated_config", label: "仓库审核官方入口", stale: false },
};

const activities: CampusActivities = {
  items: [
    {
      id: "activity-1",
      title: "公开讲座",
      category: "讲座",
      location: "东区",
      start_time: "2026-09-01T10:00:00+08:00",
      url: "https://young.ustc.edu.cn/activity-1",
    },
  ],
  source: { kind: "young_live", label: "青春科大公开活动", stale: false },
  limitations: [],
};

const tools: CampusToolsDirectory = {
  items: [{
    tool_id: "campus-tool-one",
    application_id: "tool-app-one",
    name: "课程目录速查",
    description: "集中查看课程目录与课程基本信息。",
    display_description: "集中查看课程目录与课程基本信息。",
    category: "study",
    url: "https://catalog.ustc.edu.cn/",
    normalized_url: "https://catalog.ustc.edu.cn/",
    status: "active",
    published_at: 1_788_000_000,
    version: 1,
  }],
  categories: ["study", "life", "information", "community", "other"],
  source: { kind: "demo_fixture", label: "合成演示申请", demo: true, stale: false },
};

const mine: CampusToolApplicationsMine = {
  items: [{
    application_id: "tool-app-rejected",
    applicant_principal_id: "PB25111691",
    applicant_name_snapshot: "测试",
    name: "校园活动聚合",
    description: "",
    display_description: "暂无补充说明",
    category: "community",
    submitted_url: "https://young.ustc.edu.cn/",
    normalized_url: "https://young.ustc.edu.cn/",
    status: "rejected",
    decision_reason: "说明不足，无法确认具体用途。",
    reviewed_at: 1_788_000_100,
    version: 2,
    created_at: 1_788_000_000,
    updated_at: 1_788_000_100,
    tool_id: null,
    tool_status: null,
    unpublish_reason: null,
    unread: true,
  }],
  unread_count: 1,
  namespace: "demo",
};

const notifications: CampusToolNotifications = {
  items: [{
    notification_id: "notification-one",
    notification_type: "tool_rejected",
    title: "校园工具申请未通过",
    body: "“校园活动聚合”未通过审核：说明不足，无法确认具体用途。",
    application_id: "tool-app-rejected",
    tool_id: null,
    read_at: null,
    created_at: 1_788_000_100,
  }],
  namespace: "demo",
};

const anonymousSession: SessionPayload = {
  principal: { id: null, auth_mode: "anonymous", authenticated: false, profile: null, is_admin: false, review_namespace: null },
  capabilities: { public_chat: true, server_history: false, personal_academic: false, knowledge_review: false, production_publish: false },
  csrf_token: "anonymous-csrf",
};

const demoSession: SessionPayload = {
  principal: {
    id: "PB25111691",
    auth_mode: "demo",
    authenticated: true,
    profile: { id: "PB25111691", name: "测试", major: "计算机科学与技术", grade: "2025级" },
    is_admin: false,
    review_namespace: null,
  },
  capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false },
  csrf_token: "demo-csrf",
};

const { apiGetMock, apiMutationMock } = vi.hoisted(() => ({ apiGetMock: vi.fn(), apiMutationMock: vi.fn() }));

vi.mock("../lib/api", () => ({
  apiGet: apiGetMock,
  apiMutation: apiMutationMock,
}));

beforeEach(() => {
  vi.unstubAllGlobals();
  apiGetMock.mockReset();
  apiMutationMock.mockReset();
  apiMutationMock.mockResolvedValue({ application_id: "submitted-tool", status: "pending" });
  apiGetMock.mockImplementation((path: string) => {
    if (path.startsWith("/campus/tools/applications/mine")) return Promise.resolve(mine);
    if (path.startsWith("/campus/tools/notifications")) return Promise.resolve(notifications);
    if (path.startsWith("/campus/tools")) return Promise.resolve(tools);
    if (path.startsWith("/campus/services")) {
      if (path.includes("query=")) return Promise.resolve({ ...services, items: [services.items[1]] });
      return Promise.resolve(services);
    }
    if (path.startsWith("/campus/activities")) return Promise.resolve(activities);
    return Promise.reject(new Error(`Unexpected path: ${path}`));
  });
});

async function openLegacyActivityModule(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: /^未分类，/ }));
}

test("campus renders curated featured launch tiles and the remaining directory", async () => {
  render(<CampusWorkspace session={anonymousSession} />);

  expect(await screen.findByRole("heading", { name: "常用入口" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "打开 本科生综合教务系统" })).toHaveAttribute("href", "https://jw.ustc.edu.cn");
  expect(screen.getByRole("link", { name: "打开 图书馆" })).toHaveAttribute("href", "https://lib.ustc.edu.cn");
  expect(screen.getByRole("link", { name: "打开 教学质量管理平台（评教）" })).toBeInTheDocument();
  expect(screen.getByText("仓库审核官方入口")).toBeInTheDocument();
  expect(document.querySelectorAll(".launch-tile")).toHaveLength(0);
});

test("service and activity searches keep independent requests and state", async () => {
  const user = userEvent.setup();
  render(<CampusWorkspace session={anonymousSession} />);
  await screen.findByRole("heading", { name: "常用入口" });
  apiGetMock.mockClear();

  const serviceSearch = screen.getByRole("textbox", { name: "搜索校园服务" });
  await user.type(serviceSearch, "图书馆");
  await user.click(screen.getByRole("button", { name: "搜索" }));

  await waitFor(() => expect(apiGetMock).toHaveBeenCalledTimes(1));
  expect(decodeURIComponent(String(apiGetMock.mock.calls[0][0]))).toBe("/campus/services?query=图书馆");
  expect(screen.queryByRole("heading", { name: "常用入口" })).not.toBeInTheDocument();
  expect(screen.getAllByRole("link", { name: "打开 图书馆" })).toHaveLength(1);

  await user.click(screen.getByRole("tab", { name: /活动/ }));
  await openLegacyActivityModule(user);
  const activitySearch = screen.getByRole("textbox", { name: "搜索校园活动" });
  expect(activitySearch).toHaveValue("");
  apiGetMock.mockClear();
  await user.type(activitySearch, "讲座");
  await user.click(screen.getByRole("button", { name: "搜索" }));

  // The already loaded complete list is searched locally, with no additional request.
  expect(apiGetMock).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /公开讲座/ })).toBeInTheDocument();
});

test("campus tools allow public browsing but require identity for submission", async () => {
  const user = userEvent.setup();
  render(<CampusWorkspace session={anonymousSession} />);
  await user.click(screen.getByRole("tab", { name: /校园工具/ }));

  const tool = await screen.findByRole("link", { name: "打开 课程目录速查" });
  expect(tool).toHaveAttribute("href", "https://catalog.ustc.edu.cn/");
  expect(tool).toHaveTextContent("管理员审核");
  expect(screen.getByRole("tab", { name: "全部工具" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "我的申请" })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: /提交工具/ }));
  expect(screen.getByText("登录学校账号后，才能提交校园工具申请。")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("authenticated user submits a tool and sees rejection notification history", async () => {
  const user = userEvent.setup();
  render(<CampusWorkspace session={demoSession} />);
  await user.click(screen.getByRole("tab", { name: /校园工具/ }));
  await screen.findByRole("link", { name: "打开 课程目录速查" });

  await user.click(screen.getByRole("button", { name: /提交工具/ }));
  await user.type(screen.getByLabelText("工具名称"), "校历速查");
  await user.type(screen.getByLabelText("HTTPS 链接"), "https://calendar.ustc.edu.cn/");
  await user.type(screen.getByLabelText("功能说明（可选）"), "快速查看教学周安排。");
  await user.click(screen.getByRole("button", { name: "提交审核" }));

  await waitFor(() => expect(apiMutationMock).toHaveBeenCalledTimes(1));
  expect(apiMutationMock.mock.calls[0][0]).toBe("/campus/tools/applications");
  expect(JSON.parse(String(apiMutationMock.mock.calls[0][2].body))).toMatchObject({
    name: "校历速查",
    url: "https://calendar.ustc.edu.cn/",
    category: "study",
  });
  expect(await screen.findByText("申请已提交，管理员审核通过后会面向全校展示。")).toBeInTheDocument();
  expect(screen.getByText("校园工具申请未通过")).toBeInTheDocument();
  expect(screen.getAllByText(/说明不足，无法确认具体用途/).length).toBeGreaterThan(0);
  expect(screen.getByText("驳回原因：")).toBeInTheDocument();
});


test("活动描述里的 HTML 与实体不外露，详情显示完整正文（乱码/截断回归）", async () => {
  const user = userEvent.setup();
  const tail = "完整正文结尾：包含英文 SAIDS2026 与符号，验证不再被截断。";
  const long = "<p><strong>演出时间：9月19日（周六）19:00</strong><br />"
    + "活动书籍：伊恩&middot;瓦特《小说的兴起》</p>"
    + "补充说明。".repeat(30)
    + tail;
  apiGetMock.mockImplementation((path: string) => {
    if (path.startsWith("/campus/services")) return Promise.resolve(services);
    if (path.startsWith("/campus/activities")) return Promise.resolve({
      items: [{
        id: "act-1", title: "原创话剧《种子》", name: "原创话剧《种子》",
        category: "文艺演出", description: long,
      }],
      count: 1, total: 1, fetched_at: "2026-09-17 10:00",
      source: { kind: "young_live", label: "青春科大", stale: false }, limitations: [],
    });
    if (path.startsWith("/campus/tools/notifications")) return Promise.resolve(notifications);
    if (path.startsWith("/campus/tools")) return Promise.resolve(tools);
    return Promise.reject(new Error(`Unexpected path: ${path}`));
  });
  render(<CampusWorkspace session={anonymousSession} />);
  await screen.findByRole("heading", { name: "常用入口" });
  await user.click(screen.getByRole("tab", { name: /活动/ }));

  await openLegacyActivityModule(user);
  // 列表只展示关键安排，长正文在详情中完整清洗展示。
  const card = await screen.findByRole("button", { name: /原创话剧/ });
  expect(card.textContent).not.toContain("<p>");
  expect(card.textContent).not.toContain("<strong>");
  expect(card.textContent).not.toContain("&middot;");
  expect(card.textContent).not.toContain("演出时间：9月19日");
  expect(card.textContent).not.toContain("伊恩·瓦特");

  // 详情弹窗：显示完整正文（含 120 字之后的结尾）
  await user.click(card);
  const dialog = await screen.findByRole("dialog");
  expect(dialog.textContent).not.toContain("<strong>");
  expect(dialog.textContent).toContain("SAIDS2026");
  expect(dialog.textContent).toContain("伊恩·瓦特");
  expect(dialog.textContent).not.toContain("&middot;");
});


function mobileViewport() {
  vi.stubGlobal("matchMedia", vi.fn().mockReturnValue({
    matches: true, media: "(max-width: 639px)", addEventListener: vi.fn(), removeEventListener: vi.fn(),
  }));
}

test("mobile limits quick services to four and keeps overflow entries in expandable categories", async () => {
  mobileViewport();
  const user = userEvent.setup();
  const manyServices = { ...services, items: Array.from({ length: 6 }, (_, index) => ({
    ...services.items[0], name: `官方服务${index + 1}`, url: `https://service${index + 1}.ustc.edu.cn/`,
    description: `服务${index + 1}的详细办事说明`, priority: index,
  })) };
  apiGetMock.mockImplementation((path: string) => Promise.resolve(path.startsWith("/campus/services") ? manyServices : activities));
  render(<CampusWorkspace session={anonymousSession} />);
  const quick = await screen.findByRole("region", { name: "常用入口" });
  expect(within(quick).getAllByRole("button")).toHaveLength(4);
  expect(screen.queryByText("服务1的详细办事说明")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看 官方服务5" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "展开教务学习" })).toHaveTextContent("教务学习");
  await user.click(screen.getByRole("button", { name: "展开教务学习" }));
  await user.click(screen.getByRole("button", { name: "查看 官方服务5" }));
  const detail = await screen.findByRole("dialog");
  expect(detail).toHaveTextContent("服务5的详细办事说明");
  expect(within(detail).getByRole("link", { name: /打开服务入口/ })).toHaveAttribute("href", "https://service5.ustc.edu.cn/");
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "查看 官方服务5" })).toHaveFocus();
});

test("controlled campus navigation opens activities directly and preserves separate searches", async () => {
  const user = userEvent.setup();
  const onTabChange = vi.fn();
  const { rerender } = render(<CampusWorkspace session={anonymousSession} activeTab="activities" onTabChange={onTabChange} />);
  await openLegacyActivityModule(user);
  expect(await screen.findByRole("button", { name: /公开讲座/ })).toBeInTheDocument();
  await user.type(screen.getByRole("textbox", { name: "搜索校园活动" }), "星空");
  await user.click(screen.getByRole("tab", { name: "办事入口" }));
  expect(onTabChange).toHaveBeenCalledWith("services");
  rerender(<CampusWorkspace session={anonymousSession} activeTab="services" onTabChange={onTabChange} />);
  expect(screen.getByRole("textbox", { name: "搜索校园服务" })).toHaveValue("");
  rerender(<CampusWorkspace session={anonymousSession} activeTab="activities" onTabChange={onTabChange} />);
  expect(screen.getByRole("textbox", { name: "搜索校园活动" })).toHaveValue("星空");
});

test("activities sort by campus date, expose arrangements, and retain invalid or missing times without guessing", async () => {
  const user = userEvent.setup();
  const datedActivities = { ...activities, items: [
    { id: "late", title: "下午讲座", start_time: "2026-10-30 15:00:00", end_time: "2026-10-30 16:00:00", deadline: "2026-10-29 18:00:00", location: "东区礼堂", organizer: "主办单位详情", description: "详细讲座内容" },
    { id: "bad", title: "非法日期活动", start_time: "2026-02-30 10:00:00", deadline: "随时", location: "" },
    { id: "early", title: "上午志愿", start_time: "2026-10-30T01:00:00Z", end_time: "2026-10-30T02:00:00Z", deadline: "2026-10-29T09:00:00+08:00", location: "西区图书馆" },
    { id: "missing", title: "未定时间活动", deadline: "2026-10-29T18:00:00+08:00" },
    { id: "date-only", title: "仅有日期活动", start_time: "2026-10-31" },
  ] };
  apiGetMock.mockImplementation((path: string) => Promise.resolve(path.startsWith("/campus/services") ? services : datedActivities));
  render(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  await openLegacyActivityModule(user);
  const list = await screen.findByRole("list", { name: "按日期排列的活动" });
  const cards = within(list).getAllByRole("button");
  expect(cards.map((card) => card.textContent?.match(/上午志愿|下午讲座|非法日期活动|未定时间活动|仅有日期活动/)?.[0]))
    .toEqual(["上午志愿", "下午讲座", "仅有日期活动", "非法日期活动", "未定时间活动"]);
  expect(cards[0]).toHaveTextContent("09:00–10:00");
  expect(cards[0]).toHaveTextContent("西区图书馆");
  expect(cards[1]).not.toHaveTextContent("截止");
  expect(cards[1]).not.toHaveTextContent("详细讲座内容");
  expect(cards[1]).not.toHaveTextContent("主办单位详情");
  expect(cards[2]).toHaveTextContent("时段待确认");
  expect(cards[2]).not.toHaveTextContent("00:00");
  expect(cards[3]).toHaveTextContent("时间待确认");
  expect(cards[3]).toHaveTextContent("地点待确认");
  expect(cards[3]).not.toHaveTextContent("截止");
  expect(cards[4]).toHaveTextContent("时间待确认");
  await user.click(cards[1]);
  expect(await screen.findByRole("dialog")).toHaveTextContent("主办单位详情");
  expect(screen.getByRole("dialog")).toHaveTextContent("详细讲座内容");
  expect(screen.getByRole("dialog")).toHaveTextContent("报名截止");
  expect(screen.getByRole("dialog")).toHaveTextContent("18:00");
});

test("service and activity detail never create unsafe external links", async () => {
  mobileViewport();
  const user = userEvent.setup();
  const unsafeServices = { ...services, items: [{ ...services.items[0], url: "javascript:alert(1)" }] };
  const unsafeActivities = { ...activities, items: [{ ...activities.items[0], url: "data:text/html,bad" }] };
  apiGetMock.mockImplementation((path: string) => Promise.resolve(path.startsWith("/campus/services") ? unsafeServices : unsafeActivities));
  const { rerender } = render(<CampusWorkspace session={anonymousSession} activeTab="services" />);
  await user.click(await screen.findByRole("button", { name: "查看 本科生综合教务系统" }));
  expect(within(screen.getByRole("dialog")).queryByRole("link")).not.toBeInTheDocument();
  expect(screen.getByRole("dialog")).toHaveTextContent("链接待核验");
  await user.keyboard("{Escape}");
  rerender(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  await openLegacyActivityModule(user);
  await user.click(await screen.findByRole("button", { name: /公开讲座/ }));
  expect(within(screen.getByRole("dialog")).queryByRole("link")).not.toBeInTheDocument();
});

test("activity filters reuse all records locally and retain categories for switching back", async () => {
  const user = userEvent.setup();
  apiGetMock.mockImplementation((path: string) => Promise.resolve(path.startsWith("/campus/services") ? services : {
    ...activities,
    items: path.includes("category=") ? activities.items : [...activities.items, { id: "volunteer", title: "校园志愿", category: "志愿" }],
    source: { kind: "young_snapshot", label: "青春科大历史快照", stale: true },
    limitations: ["请在报名前核验官方信息。"],
  }));
  render(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  await openLegacyActivityModule(user);
  await screen.findByRole("button", { name: /校园志愿/ });
  await user.click(screen.getByRole("button", { name: "项目类型：全部" }));
  await user.click(screen.getByRole("menuitemradio", { name: "讲座" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: /校园志愿/ })).not.toBeInTheDocument());
  expect(apiGetMock).toHaveBeenCalledTimes(1);
  expect(apiGetMock).toHaveBeenCalledWith("/campus/activities?limit=0");
  await user.click(screen.getByRole("button", { name: "项目类型：讲座" }));
  expect(screen.getByRole("menuitemradio", { name: "志愿" })).toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(screen.getByText("青春科大历史快照")).toHaveAttribute("data-stale", "true");
  expect(screen.getByText("请在报名前核验官方信息。")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "清除筛选" }));
  expect(await screen.findByRole("button", { name: /校园志愿/ })).toBeInTheDocument();
});

test("an activity ending before its start is unconfirmed in both list and detail", async () => {
  const user = userEvent.setup();
  apiGetMock.mockImplementation((path: string) => Promise.resolve(path.startsWith("/campus/services") ? services : {
    ...activities, items: [{ id: "reversed", title: "时间冲突活动", start_time: "2026-10-30 15:00:00", end_time: "2026-10-30 13:00:00", deadline: "2026-10-29" }],
  }));
  render(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  await openLegacyActivityModule(user);
  const card = await screen.findByRole("button", { name: /时间冲突活动/ });
  expect(card).toHaveTextContent("结束时间待确认");
  expect(card).not.toHaveTextContent("截止");
  expect(card).not.toHaveTextContent("00:00");
  await user.click(card);
  expect(screen.getByRole("dialog")).toHaveTextContent("结束时间待确认");
  expect(screen.getByRole("dialog")).not.toHaveTextContent("13:00");
  expect(screen.getByRole("dialog")).toHaveTextContent("时段待确认");
});

test("mobile tools remain reachable from services and can return without a top level tab", async () => {
  mobileViewport();
  const user = userEvent.setup();
  render(<CampusWorkspace session={anonymousSession} />);
  await screen.findByRole("heading", { name: "常用入口" });
  await user.click(screen.getByRole("button", { name: /校园工具\s*浏览与提交/ }));
  expect(await screen.findByRole("link", { name: "打开 课程目录速查" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "返回校园服务" }));
  expect(screen.getByRole("heading", { name: "常用入口" })).toBeInTheDocument();
});

test("mobile service search results can still be collapsed and reopened", async () => {
  mobileViewport();
  const user = userEvent.setup();
  render(<CampusWorkspace session={anonymousSession} />);
  await screen.findByRole("heading", { name: "常用入口" });
  await user.type(screen.getByRole("textbox", { name: "搜索校园服务" }), "图书馆");
  await user.click(screen.getByRole("button", { name: "搜索" }));
  expect(await screen.findByRole("button", { name: "查看 图书馆" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "收起生活服务" }));
  expect(screen.queryByRole("button", { name: "查看 图书馆" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "展开生活服务" }));
  expect(screen.getByRole("button", { name: "查看 图书馆" })).toBeInTheDocument();
});

test.each([640, 700, 760])("service categories stay open without an inert collapse button at %ipx", async (width) => {
  vi.stubGlobal("matchMedia", vi.fn().mockImplementation((query: string) => ({
    matches: width <= Number(query.match(/max-width:\s*(\d+)px/)?.[1] ?? 0),
    media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  })));
  render(<CampusWorkspace session={anonymousSession} />);
  expect(await screen.findByRole("link", { name: "打开 教学质量管理平台（评教）" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^(收起|展开)教务学习$/ })).not.toBeInTheDocument();
});

test("controlled tab changes dismiss and clear both service and activity details", async () => {
  mobileViewport();
  const user = userEvent.setup();
  const { rerender } = render(<CampusWorkspace session={anonymousSession} activeTab="services" />);
  await user.click(await screen.findByRole("button", { name: "查看 图书馆" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("借阅与研讨室");
  rerender(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  rerender(<CampusWorkspace session={anonymousSession} activeTab="services" />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  rerender(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  await openLegacyActivityModule(user);
  await user.click(await screen.findByRole("button", { name: /公开讲座/ }));
  expect(screen.getByRole("dialog")).toHaveTextContent("公开讲座");
  rerender(<CampusWorkspace session={anonymousSession} activeTab="services" />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  rerender(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("campus loads only the visible directory and reuses it across tab changes", async () => {
  const view = render(<CampusWorkspace session={anonymousSession} activeTab="tools" />);
  await waitFor(() => expect(apiGetMock).toHaveBeenCalled());
  expect(apiGetMock.mock.calls.some(([path]) => String(path).startsWith("/campus/services") || String(path).startsWith("/campus/activities"))).toBe(false);
  view.rerender(<CampusWorkspace session={anonymousSession} activeTab="services" />);
  await screen.findByRole("heading", { name: "常用入口" });
  expect(apiGetMock.mock.calls.filter(([path]) => String(path).startsWith("/campus/services"))).toHaveLength(1);
  expect(apiGetMock.mock.calls.filter(([path]) => String(path).startsWith("/campus/activities"))).toHaveLength(0);
  view.rerender(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  await waitFor(() => expect(apiGetMock.mock.calls.filter(([path]) => String(path).startsWith("/campus/activities"))).toHaveLength(1));
  view.rerender(<CampusWorkspace session={anonymousSession} activeTab="services" />);
  expect(apiGetMock.mock.calls.filter(([path]) => String(path).startsWith("/campus/services"))).toHaveLength(1);
});

test("five-education overview groups only explicit modules and filters the full list locally", async () => {
  const user = userEvent.setup();
  apiGetMock.mockImplementation((path: string) => Promise.resolve(path.startsWith('/campus/services') ? services : {
    ...activities, items: [
      { id: 'z1', title: '合成智育单次', module: 'z', category: '单次项目' },
      { id: 'z2', title: '合成智育系列', module: 'z', category: '系列项目' },
      { id: 'm1', title: '合成美育', module: 'm', category: '单次项目' },
      { id: 'legacy', title: '名字含体育也不能推断', category: '体育' },
      { id: 'unknown', title: '上游未知模块', module: 'x', category: '系列项目' },
    ],
  }));
  render(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  const overview = await screen.findByRole('list', { name: '按五育分类的活动' });
  expect(within(overview).getByRole('button', { name: '智育，2 项活动' })).toBeInTheDocument();
  expect(within(overview).getByRole('button', { name: '体育，0 项活动' })).toBeInTheDocument();
  expect(within(overview).getByRole('button', { name: '未分类，2 项活动' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /合成智育单次/ })).not.toBeInTheDocument();
  expect(apiGetMock).toHaveBeenCalledTimes(1);
  await user.click(within(overview).getByRole('button', { name: '智育，2 项活动' }));
  expect(screen.getByRole('button', { name: /合成智育单次/ })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /合成美育/ })).not.toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: '项目类型：全部' }));
  await user.click(screen.getByRole('menuitemradio', { name: '系列项目' }));
  expect(screen.queryByRole('button', { name: /合成智育单次/ })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: /合成智育系列/ })).toBeInTheDocument();
  const input = screen.getByRole('textbox', { name: '搜索校园活动' });
  await user.type(input, '不存在');
  await user.click(screen.getByRole('button', { name: '搜索' }));
  expect(screen.getByText('暂无匹配的公开活动')).toBeInTheDocument();
  expect(input).toBe(screen.getByRole('textbox', { name: '搜索校园活动' }));
  expect(apiGetMock).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole('button', { name: '返回活动分类' }));
  expect(screen.getByRole('button', { name: '智育，2 项活动' })).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: '未分类，2 项活动' }));
  expect(screen.getByRole('button', { name: /名字含体育也不能推断/ })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /上游未知模块/ })).toBeInTheDocument();
  expect(apiGetMock).toHaveBeenCalledTimes(1);
});


test("leaving activities preserves the module and filters without another request or open detail", async () => {
  const content = <CampusWorkspace session={anonymousSession} activeTab="activities" />;
  const { rerender } = render(<WorkspacePanel active>{content}</WorkspacePanel>);
  const user = userEvent.setup();
  await openLegacyActivityModule(user);
  await user.type(screen.getByRole("textbox", { name: "搜索校园活动" }), "讲座");
  await user.click(screen.getByRole("button", { name: "搜索" }));
  await user.click(screen.getByRole("button", { name: /公开讲座/ }));
  expect(screen.getByRole("dialog")).toBeVisible();
  apiGetMock.mockClear();
  rerender(<WorkspacePanel active={false}>{content}</WorkspacePanel>);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "搜索校园活动" })).not.toBeInTheDocument();
  rerender(<WorkspacePanel active>{content}</WorkspacePanel>);
  expect(screen.getByRole("textbox", { name: "搜索校园活动" })).toHaveValue("讲座");
  expect(screen.getByRole("button", { name: "返回活动分类" })).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(apiGetMock).not.toHaveBeenCalled();
});

test("activity category navigation starts at top and restores the overview scroll position", async () => {
  const user = userEvent.setup();
  const { container } = render(<CampusWorkspace session={anonymousSession} activeTab="activities" />);
  const category = await screen.findByRole("button", { name: "未分类，1 项活动" });
  const scroller = container.querySelector(".tabs-scroll") as HTMLDivElement;
  scroller.scrollTop = 640;
  await user.click(category);
  expect(scroller.scrollTop).toBe(0);
  scroller.scrollTop = 90;
  await user.click(screen.getByRole("button", { name: "返回活动分类" }));
  expect(scroller.scrollTop).toBe(640);
  expect(screen.getByRole("button", { name: "未分类，1 项活动" })).toHaveFocus();
});
