import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { SessionProvider, useSession } from "./SessionProvider";
import { usePersonalData } from "../data/PersonalDataProvider";
import type { SessionPayload } from "../types";
const mocks = vi.hoisted(() => ({ bootstrap: vi.fn(), mutation: vi.fn(), get: vi.fn() }));
vi.mock("../lib/api", () => ({ bootstrap: mocks.bootstrap, apiMutation: mocks.mutation, apiGet: mocks.get, apiUrl: (path: string) => `/api/v1${path}` }));
const session: SessionPayload = { jw_session: true, principal: { id: "SYNTHETIC_A", auth_mode: "cas", authenticated: true, profile: null, is_admin: false, review_namespace: null }, capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false }, csrf_token: "test" };
function Consumer() { const { reload, logout } = useSession(); const { state, refresh } = usePersonalData(); return <><output>{state.resources.overview?.data?.identity.name || "无个人数据"}</output><button onClick={() => void refresh()}>刷新个人数据</button><button onClick={() => void reload()}>重新验证</button><button onClick={() => void logout()}>退出</button></>; }

test("verified CAS login prefetches academic resources; same-user validation refreshes; logout hides data immediately", async () => {
  mocks.bootstrap.mockResolvedValue({ config: {}, session });
  mocks.get.mockImplementation(async (path: string) => {
    if (path === "/academic/overview") return { schema_version: 1, owner: { student_id: "SYNTHETIC_A" }, scope: "account", fetched_at: new Date().toISOString(), identity: { id: "SYNTHETIC_A", name: "合成同学", major: "合成", grade: "2026" }, metrics: { gpa: 3, completed_credits: 20, current_credits: 10, grade_count: 2 }, recent_grades: [], source: { kind: "real", label: "教务实时数据" }, limitations: [] };
    throw new Error("unavailable");
  });
  let completeLogout!: () => void; mocks.mutation.mockImplementation(() => new Promise<void>((resolve) => { completeLogout = resolve; }));
  render(<SessionProvider onNavigate={() => {}}><Consumer /></SessionProvider>);
  await screen.findByText("合成同学"); expect(mocks.get).toHaveBeenCalledTimes(5);
  await userEvent.click(screen.getByText("重新验证")); await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(9));
  await userEvent.click(screen.getByText("退出")); expect(screen.getByText("无个人数据")).toBeInTheDocument();
  mocks.bootstrap.mockResolvedValue({ config: {}, session: { ...session, jw_session: false, principal: { ...session.principal, authenticated: false, auth_mode: "anonymous", id: null } } });
  await act(async () => completeLogout()); expect(mocks.get).toHaveBeenCalledTimes(9);
});

test("manual personal refresh uses the upstream refresh query without changing automatic bootstrap requests", async () => {
 mocks.get.mockReset(); mocks.bootstrap.mockResolvedValue({ config: {}, session }); mocks.get.mockRejectedValue(new Error("unavailable"));
 render(<SessionProvider onNavigate={() => {}}><Consumer /></SessionProvider>); await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(5));
 expect(mocks.get.mock.calls.map(([path]) => path).sort()).toEqual(["courses", "overview", "program", "schedule", "young"].map(key => `/academic/${key}`)); mocks.get.mockClear();
 await userEvent.click(screen.getByText("刷新个人数据")); await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(6));
 expect(mocks.get.mock.calls.map(([path]) => path).sort()).toEqual([...(["courses", "overview", "program", "schedule", "young"].map(key => `/academic/${key}?refresh=true`)), "/campus/activities?limit=0&refresh=true"]);
});
