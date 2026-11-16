import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { AppShell } from "./AppShell";
import { AppearanceProvider } from "../appearance/AppearanceProvider";
import type { PublicConfig, SessionPayload } from "../types";
test("account badge presents the current check status instead of stale connected metadata", () => {
  const session: SessionPayload = { jw_session: true, principal: { id: "SYNTHETIC", auth_mode: "cas", authenticated: true, profile: { id: "SYNTHETIC", name: "合成账号", major: "测试", grade: "2026" }, is_admin: false, review_namespace: null }, capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false }, csrf_token: "" };
  const config: PublicConfig = { environment: "production", auth_mode: "cas", version: "test", features: { chat: true, web_search: true, personal_workspace: true, review_workspace: false, ingestion_worker: false }, time_budget_seconds: { search: 4, evidence: 12, generation: 18, total: 20 } };
  const noop = vi.fn(async () => {});
  render(<AppearanceProvider><AppShell config={config} session={session} workspace="chat" onWorkspaceChange={noop} theme="light" onThemeToggle={noop} onDemoLogin={noop} onOpenLogin={noop} onLogout={noop} onDemoReset={noop} onOpenAdmin={noop} busy={false} schoolConnectionLabel="正在恢复学校连接">内容</AppShell></AppearanceProvider>);
  expect(screen.getByText("正在恢复学校连接")).toBeInTheDocument();
  expect(screen.queryByText("已连接教务")).not.toBeInTheDocument();
});
