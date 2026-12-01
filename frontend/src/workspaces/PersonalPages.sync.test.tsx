import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import { PersonalCache } from "../data/personalCache";
import { PersonalDataProvider } from "../data/PersonalDataProvider";
import { YoungCard } from "../data/YoungCard";
import { WorkspacePanel } from "./WorkspaceActivity";
import { AcademicWorkspace } from "./AcademicWorkspace";
import { TodayPopup } from "./ChatWorkspace";
import type { SessionPayload } from "../types";
vi.mock("../lib/api", () => ({ apiGet: vi.fn(async () => ({ items: [] })), ApiClientError: class extends Error {} }));
const session: SessionPayload = { session_version: 2, jw_session: true, principal: { id: "SYNTHETIC_SCOPE", auth_mode: "cas", authenticated: true, profile: null, is_admin: false, review_namespace: null }, capabilities: { personal_academic: true, public_chat: true, server_history: true, knowledge_review: false, production_publish: false }, csrf_token: "" };
beforeEach(() => Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 }));
async function setup(allow = true, allowYoung = allow) {
  const request = vi.fn(async (_key: string) => { throw new Error("upstream unavailable"); });
  const store = new PersonalCache({ request, prefetchOnActivate: false });
  await store.activate("https://example.test/api/v1", "SYNTHETIC_SCOPE", 1, allow, allowYoung);
  return { store, request };
}
test("failed initial timetable keeps academic tabs and retries only the selected resource", async () => {
  const user = userEvent.setup(); const { store, request } = await setup();
  render(<PersonalDataProvider store={store}><AcademicWorkspace session={session} onAsk={() => {}} /></PersonalDataProvider>);
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["schedule"]));
  expect(screen.getByRole("tab", { name: /成绩/ })).toBeInTheDocument();
  await user.click(screen.getByRole("tab", { name: /成绩/ }));
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["schedule", "overview"]));
  await user.click(within(screen.getByRole("tabpanel")).getByRole("button", { name: "刷新" }));
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["schedule", "overview", "overview"]));
  store.dispose();
});
test("a visible academic tab resumes its own request after the cold-start check enables JW", async () => {
  const { store, request } = await setup(false, true);
  render(<PersonalDataProvider store={store}><AcademicWorkspace session={session} onAsk={() => {}} /></PersonalDataProvider>);
  expect(request).not.toHaveBeenCalled();
  await act(async () => { await store.activate("https://example.test/api/v1", "SYNTHETIC_SCOPE", 1, true, true); });
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["schedule"]));
  store.dispose();
});
test("Young opens directly, refreshes only while visible, and works while JW is unavailable", async () => {
  const user = userEvent.setup(); const { store, request } = await setup(false, true);
  const content = <PersonalDataProvider store={store}><YoungCard session={{ ...session, jw_session: false }} /></PersonalDataProvider>;
  const view = render(<WorkspacePanel active={false}>{content}</WorkspacePanel>);
  expect(request).not.toHaveBeenCalled();
  view.rerender(<WorkspacePanel active>{content}</WorkspacePanel>);
  expect(screen.getByRole("heading", { name: "个人概览" })).toBeVisible();
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["young"]));
  await user.click(screen.getByRole("button", { name: "刷新青春科大" }));
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["young", "young"]));
  store.dispose();
});
test("today stays idle while closed and only asks for schedule and shared activities when opened", async () => {
  const { store, request } = await setup();
  const view = render(<PersonalDataProvider store={store}><TodayPopup open={false} onClose={() => {}} session={session} /></PersonalDataProvider>);
  expect(request).not.toHaveBeenCalled();
  view.rerender(<PersonalDataProvider store={store}><TodayPopup open onClose={() => {}} session={session} /></PersonalDataProvider>);
  await waitFor(() => expect(request.mock.calls.map((c) => c[0])).toEqual(["schedule", "activities"]));
  store.dispose();
});
