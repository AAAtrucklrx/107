import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { CampusWorkspace } from "./CampusWorkspace";
import { TodayPopup } from "./ChatWorkspace";
import { PersonalDataProvider } from "../data/PersonalDataProvider";
import { PersonalCache } from "../data/personalCache";
import type { AccountActivities, SessionPayload } from "../types";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../lib/api", () => ({ apiGet: get, apiMutation: vi.fn() }));
const session: SessionPayload = { session_version: 2, principal: { id: "SYNTHETIC_A", auth_mode: "cas", authenticated: true, profile: null, is_admin: false, review_namespace: null }, capabilities: { public_chat: true, personal_academic: true, server_history: false, knowledge_review: false, production_publish: false }, csrf_token: "" };
const data: AccountActivities = { schema_version: 1, scope: "account", owner: { student_id: "SYNTHETIC_A" }, fetched_at: new Date().toISOString(), complete: true, total: 2, items: [{ id: "1", title: "合成讲座", category: "讲座", description: "列表摘要" }, { id: "2", title: "合成志愿", category: "志愿" }], source: { kind: "young_live", label: "当前账号活动", stale: false }, limitations: [] };
const view = (cache: PersonalCache) => <PersonalDataProvider store={cache}><CampusWorkspace session={session} activeTab="activities" /></PersonalDataProvider>;

test("account activity remount and local filtering reuse the full list; manual refresh is explicit", async () => {
  get.mockReset();
  const user = userEvent.setup();
  const request = vi.fn(async (_key: string, _signal: AbortSignal, _force: boolean) => data);
  const cache = new PersonalCache({ request, prefetchOnActivate: false });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1, false, true);
  const page = render(view(cache));
  await user.click(await screen.findByRole("button", { name: "未分类，2 项活动" }));
  expect(await screen.findByText("合成讲座")).toBeInTheDocument();
  expect(request).toHaveBeenCalledTimes(1);
  page.unmount(); render(view(cache));
  await user.click(await screen.findByRole("button", { name: "未分类，2 项活动" }));
  expect(screen.getByText("合成讲座")).toBeInTheDocument();
  await user.type(screen.getByRole("textbox", { name: "搜索校园活动" }), "讲座");
  await user.click(screen.getByRole("button", { name: "搜索" }));
  expect(screen.queryByText("合成志愿")).not.toBeInTheDocument();
  expect(cache.getSnapshot().resources.activities?.data?.items).toHaveLength(2);
  expect(request).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", { name: "刷新活动" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  expect(request.mock.calls[1][2]).toBe(true);
  cache.dispose();
});

test("detail opens immediately with cached summary then requests detail only on click", async () => {
  let finish!: (value: unknown) => void;
  get.mockReset(); get.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  const user = userEvent.setup();
  const cache = new PersonalCache({ request: async () => data, prefetchOnActivate: false });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1); await cache.refresh(false, ["activities"]);
  render(view(cache));
  expect(get).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "未分类，2 项活动" }));
  expect(get).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: /合成讲座/ }));
  expect(screen.getByRole("dialog")).toHaveTextContent("列表摘要");
  expect(get.mock.calls[0][0]).toBe("/campus/activities/1");
  finish({ owner: { student_id: "SYNTHETIC_A" }, item: { id: "1", location: "合成活动室", description: "补充完整介绍" } });
  expect(await screen.findByText("补充完整介绍")).toBeInTheDocument();
  cache.dispose();
});

test("offline legacy activity cache remains browsable without a module or new requests", async () => {
  get.mockReset();
  const user = userEvent.setup();
  const request = vi.fn(async () => data);
  const cache = new PersonalCache({ request, prefetchOnActivate: false });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1);
  await cache.refresh(false, ["activities"]);
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1, false, false);
  render(view(cache));
  expect(screen.getByRole("button", { name: "刷新活动" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "未分类，2 项活动" }));
  await user.type(screen.getByRole("textbox", { name: "搜索校园活动" }), "讲座");
  await user.click(screen.getByRole("button", { name: "搜索" }));
  expect(screen.queryByText("合成志愿")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /合成讲座/ }));
  expect(screen.getByRole("dialog")).toHaveTextContent("列表摘要");
  expect(screen.getByRole("dialog")).toHaveTextContent("当前无法更新详情，显示已保存的活动信息。");
  expect(get).not.toHaveBeenCalled();
  expect(request).toHaveBeenCalledTimes(1);
  expect(cache.getSnapshot().resources.activities?.data?.items).toHaveLength(2);
  cache.dispose();
});

test("today reads the same account activity snapshot and does not start another list request", async () => {
  get.mockReset();
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  const request = vi.fn(async (_key: string) => ({ ...data, items: [{ ...data.items[0], start_time: `${today} 10:00:00` }, data.items[1]] }));
  const cache = new PersonalCache({ request, prefetchOnActivate: false });
  await cache.activate("https://api.example/v1", "SYNTHETIC_A", 1, false, true); await cache.refresh(false, ["activities"]);
  const page = render(<PersonalDataProvider store={cache}><TodayPopup open session={session} onClose={() => {}} /></PersonalDataProvider>);
  expect(screen.getByText(/合成讲座/)).toBeInTheDocument();
  expect(screen.queryByText(/合成志愿/)).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalled(); expect(request).toHaveBeenCalledTimes(1);
  page.rerender(<PersonalDataProvider store={cache}><TodayPopup open={false} session={session} onClose={() => {}} /></PersonalDataProvider>);
  page.rerender(<PersonalDataProvider store={cache}><TodayPopup open session={session} onClose={() => {}} /></PersonalDataProvider>);
  expect(get).not.toHaveBeenCalled(); expect(request).toHaveBeenCalledTimes(1);
  cache.dispose();
});
