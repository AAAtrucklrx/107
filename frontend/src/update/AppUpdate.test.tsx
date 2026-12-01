// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AppFilingLink, AppUpdateNotice, ProfileAppUpdate, useAppUpdate } from "./AppUpdate";

const { bridge, platform } = vi.hoisted(() => ({
  platform: { android: true },
  bridge: { getAppInfo: vi.fn(), checkUpdate: vi.fn(), addListener: vi.fn(), downloadAndInstall: vi.fn(),
    openInstallSettings: vi.fn(), openExternalUrl: vi.fn() },
}));
vi.mock("@capacitor/core", () => ({
  Capacitor: { isNativePlatform: () => platform.android, getPlatform: () => "android" },
  registerPlugin: () => bridge,
}));

const current = { versionName: "1.3.16", versionCode: 25 };
const latest = { versionName: "1.3.17", versionCode: 26, fileName: "xiaowa-1.3.17-release.apk",
  apkUrl: "https://xn--fiqy8y78zk5k.com/downloads/xiaowa-1.3.17-release.apk", sha256: "a".repeat(64),
  size: 48_000_000, publishedAt: "2026-11-29T21:00:00+08:00", releaseNotes: ["增加应用内更新"] };

function Page({ ready = true, profile = false }) {
  const update = useAppUpdate(ready);
  return <>{profile ? <ProfileAppUpdate update={update} /> : <AppUpdateNotice update={update} />}
    <AppFilingLink /></>;
}

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  platform.android = true;
  bridge.getAppInfo.mockResolvedValue(current);
  bridge.checkUpdate.mockResolvedValue({ current, latest, updateAvailable: true });
  bridge.addListener.mockResolvedValue({ remove: vi.fn().mockResolvedValue(undefined) });
  bridge.openInstallSettings.mockResolvedValue(undefined);
  bridge.openExternalUrl.mockResolvedValue(undefined);
});
afterEach(cleanup);

test("checks after startup and suppresses a dismissed version on the next startup", async () => {
  const page = render(<Page ready={false} />);
  expect(bridge.checkUpdate).not.toHaveBeenCalled();
  page.rerender(<Page />);
  expect(await screen.findByText("发现新版本 v1.3.17")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "暂不更新" }));
  expect(screen.queryByText("发现新版本 v1.3.17")).not.toBeInTheDocument();
  page.unmount();
  render(<Page />);
  await act(async () => {});
  expect(bridge.checkUpdate).toHaveBeenCalledTimes(2);
  expect(screen.queryByText("发现新版本 v1.3.17")).not.toBeInTheDocument();
});

test("ignores a startup failure and reports the latest version after a manual retry", async () => {
  bridge.checkUpdate.mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue({ current: latest, latest, updateAvailable: false });
  render(<Page profile />);
  expect(await screen.findByText("当前版本 v1.3.16")).toBeInTheDocument();
  expect(screen.queryByText(/检查更新失败/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "检查更新" }));
  expect(await screen.findByText("当前已是最新版本。")).toBeInTheDocument();
  expect(screen.getByText("当前版本 v1.3.17")).toBeInTheDocument();
});

test("shows native progress, opens permission settings and resumes the verified install", async () => {
  let finish!: (result: { status: string }) => void;
  bridge.downloadAndInstall.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }))
    .mockResolvedValueOnce({ status: "installerLaunched" });
  render(<Page profile />);
  expect(await screen.findByText("增加应用内更新")).toBeInTheDocument();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "立即更新" })); });
  expect(bridge.downloadAndInstall).toHaveBeenCalledWith({ apkUrl: latest.apkUrl,
    sha256: latest.sha256, versionCode: 26 });
  act(() => { bridge.addListener.mock.calls[0][1]({ versionCode: 26, percent: 54 }); });
  expect(screen.getByRole("progressbar")).toHaveAttribute("value", "54");
  await act(async () => { finish({ status: "permissionRequired" }); });
  fireEvent.click(screen.getByRole("button", { name: "打开安装权限设置" }));
  expect(bridge.openInstallSettings).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "继续安装" }));
  expect(await screen.findByText("安装包已校验，请在系统安装器中确认更新。")).toBeInTheDocument();
});

test("keeps the update available for manual checks and opens the browser fallback", async () => {
  render(<Page />);
  fireEvent.click(await screen.findByRole("button", { name: "暂不更新" }));
  cleanup();
  render(<Page profile />);
  await screen.findByText("增加应用内更新");
  fireEvent.click(screen.getByRole("button", { name: "检查更新" }));
  fireEvent.click(await screen.findByRole("button", { name: "浏览器下载" }));
  expect(bridge.openExternalUrl).toHaveBeenCalledWith({ url: latest.apkUrl });
});

test("uses Android's browser for the filing link and a new tab on the web", async () => {
  const page = render(<Page ready={false} />);
  const filing = screen.getByRole("link", { name: "湘ICP备2026051478号-2A" });
  fireEvent.click(filing);
  expect(bridge.openExternalUrl).toHaveBeenCalledWith({ url: "https://beian.miit.gov.cn/" });
  platform.android = false;
  page.rerender(<Page ready={false} />);
  expect(filing).toHaveAttribute("target", "_blank");
  expect(filing).toHaveAttribute("rel", "noopener noreferrer");
  expect(bridge.checkUpdate).not.toHaveBeenCalled();
});
