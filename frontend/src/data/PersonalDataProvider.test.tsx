import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { PersonalCache } from "./personalCache";
import { PersonalDataProvider } from "./PersonalDataProvider";
import { YoungCard } from "./YoungCard";
import { TodayPopup } from "../workspaces/ChatWorkspace";
import type { SessionPayload, YoungOverview } from "../types";

vi.mock("../lib/api", () => ({ apiGet: vi.fn(async () => { throw new Error("offline"); }), ApiClientError: class extends Error {} }));
const session: SessionPayload = { jw_session: true, principal: { id: "SYNTHETIC_A", auth_mode: "cas", authenticated: true, profile: null, is_admin: false, review_namespace: null }, capabilities: { personal_academic: true, public_chat: true, server_history: true, knowledge_review: false, production_publish: false }, csrf_token: "" };
const time = new Date().toISOString();
const fixture: YoungOverview = { schema_version: 1, owner: { student_id: "SYNTHETIC_A" }, fetched_at: time, source: { kind: "young_live", label: "青春科大 · 本人数据", stale: false }, profile: { total_hours: 20, modules: [{ key: "body", name: "体", hours: 6, score: 3 }] }, labels: [{ id: "1", name: "运动", chosen_at: time }], pending_activities: [], sections: { profile: { status: "ok", complete: true, fetched_at: time }, labels: { status: "ok", complete: true, fetched_at: time }, pending_activities: { status: "ok", complete: true, fetched_at: time } }, limitations: [] };
async function load(store: PersonalCache) { await act(async () => { await store.activate("https://example.test/api/v1", "SYNTHETIC_A", 1); }); }

test("Young keeps last successful section visible on partial failure and labels pending scope accurately", async () => {
  const user = userEvent.setup();
  const request = vi.fn(async (key: string) => { if (key === "young") return fixture; throw new Error("unavailable"); });
  const store = new PersonalCache({ request, prefetchOnActivate: false }); await load(store);
  render(<PersonalDataProvider store={store}><YoungCard session={session} /></PersonalDataProvider>);
  expect(request).not.toHaveBeenCalled();
  await user.click(screen.getByText("青春科大 · 本人概览"));
  expect(await screen.findByText("运动")).toBeVisible(); expect(screen.getByText("仅包含待参与活动，不是全部报名历史。")).toBeVisible();
  expect(request.mock.calls.map(([key]) => key)).toEqual(["young"]);
  request.mockResolvedValue({ ...fixture, labels: [], sections: { ...fixture.sections, labels: { status: "unavailable", complete: false, fetched_at: null } } });
  await user.click(screen.getByRole("button", { name: "刷新青春科大" }));
  expect(screen.getByText("运动")).toBeVisible(); expect(screen.queryByText("暂未选择兴趣标签。")).not.toBeInTheDocument(); expect(screen.getAllByText(/上次成功数据 · 待更新/)[0]).toBeVisible();
  expect(request.mock.calls.map(([key]) => key)).toEqual(["young", "young"]); store.dispose();
});

test("TodayPopup uses the shared cache and failure never claims there are no classes", async () => {
  const request = vi.fn(async (_key: string) => { throw new Error("offline"); }); const store = new PersonalCache({ request, prefetchOnActivate: false }); await load(store);
  const { rerender } = render(<PersonalDataProvider store={store}><TodayPopup open={false} onClose={() => {}} session={session} /></PersonalDataProvider>);
  expect(request).not.toHaveBeenCalled();
  rerender(<PersonalDataProvider store={store}><TodayPopup open onClose={() => {}} session={session} /></PersonalDataProvider>);
  expect(await screen.findByText("暂无法确认今日日程，请刷新课表。")).toBeInTheDocument(); expect(screen.queryByText("今日无课")).not.toBeInTheDocument();
  expect(request.mock.calls.map(([key]) => key)).toEqual(["schedule", "activities"]); store.dispose();
});

test("Young personal card never presents another account's data and is absent for anonymous", async () => {
  const store = new PersonalCache({ request: async () => fixture }); await load(store);
  const other = { ...session, principal: { ...session.principal, id: "SYNTHETIC_B" } };
  const { rerender } = render(<PersonalDataProvider store={store}><YoungCard session={other} /></PersonalDataProvider>);
  expect(screen.queryByText("运动")).not.toBeInTheDocument();
  rerender(<PersonalDataProvider store={store}><YoungCard session={{ ...other, principal: { ...other.principal, auth_mode: "anonymous", authenticated: false } }} /></PersonalDataProvider>);
  expect(screen.queryByText("青春科大 · 本人概览")).not.toBeInTheDocument(); store.dispose();
});
