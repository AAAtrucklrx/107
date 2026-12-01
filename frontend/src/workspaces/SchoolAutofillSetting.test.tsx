import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const native = vi.hoisted(() => ({
  android: true,
  enabled: false,
  saveResult: undefined as undefined | "not_requested" | "no_candidate" | "saved" | "storage_failed",
  savedAccount: vi.fn(async (): Promise<{ enabled: boolean; saveResult?: "not_requested" | "no_candidate" | "saved" | "storage_failed" }> => ({ enabled: false })),
  forgetSavedAccount: vi.fn(async () => {}),
}));
const session = vi.hoisted(() => ({
  mobile: true,
  disableAutomaticLogin: () => native.forgetSavedAccount(),
  mobileState: { phase: "ready" },
  session: { principal: { id: "owner-a", auth_mode: "cas" } },
}));
vi.mock("../lib/mobile", () => ({ isAndroidMobile: () => native.android, SchoolLogin: native }));
vi.mock("../session/SessionProvider", () => ({ useSession: () => session }));
import { SchoolAutofillSetting } from "./SchoolAutofillSetting";
import { WorkspacePanel } from "./WorkspaceActivity";

beforeEach(() => {
  native.android = true;
  native.enabled = false;
  native.saveResult = undefined;
  native.savedAccount.mockReset().mockImplementation(async () => ({ enabled: native.enabled, saveResult: native.saveResult }));
  native.forgetSavedAccount.mockReset().mockImplementation(async () => { native.enabled = false; native.saveResult = undefined; });
  session.mobile = true;
  session.mobileState = { phase: "ready" };
  session.session.principal.id = "owner-a";
});
afterEach(cleanup);

test.each([[false, false], [true, false]])("non-Android clients have no credential controls (mobile=%s, android=%s)", async (mobile, android) => {
  session.mobile = mobile; native.android = android;
  const { container } = render(<SchoolAutofillSetting />);
  await act(async () => {});
  expect(container).toBeEmptyDOMElement();
  expect(native.savedAccount).not.toHaveBeenCalled();
});

test("opt-in instructions are shown without collecting passwords or enabling storage from the main app", async () => {
  render(<SchoolAutofillSetting />);
  expect(await screen.findByText("未开启")).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: '本机密码自动填充' })).toBeInTheDocument();
  expect(screen.getByText(/未保存密码时仍会尝试复用学校会话/)).toBeInTheDocument();
  expect(screen.getByText(/在学校登录页勾选/)).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /关闭并删除/ })).not.toBeInTheDocument();
});

test("disabling deletes the saved account and confirms that the normal login remains", async () => {
  native.enabled = true;
  render(<SchoolAutofillSetting />);
  const button = await screen.findByRole("button", { name: "关闭并删除已保存账号" });
  await userEvent.click(button);
  expect(await screen.findByText("未开启")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("已关闭密码自动填充并删除本机保存的账号密码，当前 App 登录保持不变。");
  expect(native.enabled).toBe(false);
  expect(native.forgetSavedAccount).toHaveBeenCalledOnce();
});

test.each([
  ["no_candidate", "本次登录成功，但没有取得可保存的密码，自动填充仍未开启。请在学校密码登录时勾选保存并完成登录。"],
  ["storage_failed", "本次登录成功，但密码未能保存在本机，自动填充仍未开启。请在下次学校登录时重试保存。"],
] as const)("a successful login explains an unsaved password (%s)", async (saveResult, message) => {
  native.saveResult = saveResult;
  render(<SchoolAutofillSetting />);
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(screen.getByText("未开启")).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});

test("saved result alone cannot claim autofill is enabled", async () => {
  native.saveResult = "saved";
  render(<SchoolAutofillSetting />);
  expect(await screen.findByText("未开启")).toBeInTheDocument();
  expect(screen.queryByText("已开启")).not.toBeInTheDocument();
});

test("an existing saved account is not described as disabled after a later capture fails", async () => {
  native.enabled = true; native.saveResult = "no_candidate";
  render(<SchoolAutofillSetting />);
  expect(await screen.findByText("已开启")).toBeInTheDocument();
  expect(screen.queryByText(/自动填充仍未开启/)).not.toBeInTheDocument();
});

test("starting another login clears an old failure explanation", async () => {
  native.saveResult = "storage_failed";
  const { rerender } = render(<SchoolAutofillSetting />);
  await screen.findByText(/密码未能保存在本机/);
  native.saveResult = undefined;
  session.mobileState = { phase: "opening" };
  rerender(<SchoolAutofillSetting />);
  await waitFor(() => expect(screen.queryByText(/密码未能保存在本机/)).not.toBeInTheDocument());
});

test("a failed deletion keeps the enabled state and offers a retry without exposing native error details", async () => {
  native.enabled = true;
  native.forgetSavedAccount.mockRejectedValueOnce(new Error("private native detail"));
  render(<SchoolAutofillSetting />);
  await userEvent.click(await screen.findByRole("button", { name: "关闭并删除已保存账号" }));
  expect(await screen.findByText("删除未完成，请重试。")).toBeInTheDocument();
  expect(screen.queryByText(/private native detail/)).not.toBeInTheDocument();
  expect(screen.getByText("已开启")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "关闭并删除已保存账号" }));
  expect(await screen.findByText("未开启")).toBeInTheDocument();
});

test("unavailable native state is unknown rather than falsely disabled, and can be retried", async () => {
  native.enabled = true;
  native.savedAccount.mockRejectedValueOnce(new Error("unavailable"));
  render(<SchoolAutofillSetting />);
  expect(await screen.findByText("暂时无法读取")).toBeInTheDocument();
  expect(screen.queryByText("未开启")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "重试读取自动登录状态" }));
  expect(await screen.findByText("已开启")).toBeInTheDocument();
});

test("returning to the retained profile refreshes storage state and ignores an older pending read", async () => {
  let finishOld!: (value: { enabled: boolean }) => void;
  native.savedAccount.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve; }));
  const content = <SchoolAutofillSetting />;
  const { rerender } = render(<WorkspacePanel active>{content}</WorkspacePanel>);
  await waitFor(() => expect(native.savedAccount).toHaveBeenCalledOnce());
  rerender(<WorkspacePanel active={false}>{content}</WorkspacePanel>);
  native.enabled = true;
  rerender(<WorkspacePanel active>{content}</WorkspacePanel>);
  expect(await screen.findByText("已开启")).toBeInTheDocument();
  await act(async () => finishOld({ enabled: false }));
  expect(screen.getByText("已开启")).toBeInTheDocument();
});

test("a read finishing after deletion cannot restore the enabled display", async () => {
  native.enabled = true;
  const { rerender } = render(<SchoolAutofillSetting />);
  await screen.findByText("已开启");
  let finishRead!: (value: { enabled: boolean }) => void;
  native.savedAccount.mockImplementationOnce(() => new Promise(resolve => { finishRead = resolve; }));
  session.mobileState = { phase: "opening" };
  rerender(<SchoolAutofillSetting />);
  await waitFor(() => expect(native.savedAccount).toHaveBeenCalledTimes(2));
  await userEvent.click(screen.getByRole("button", { name: "关闭并删除已保存账号" }));
  expect(await screen.findByText("未开启")).toBeInTheDocument();
  await act(async () => finishRead({ enabled: true }));
  expect(screen.getByText("未开启")).toBeInTheDocument();
});
