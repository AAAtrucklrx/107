// Actual App UI rendered locally; only the API data is synthetic.
// No persistent profile, phone access, real account, or remote API is used.
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const website = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const frontend = resolve(website, "../frontend");
const output = resolve(website, "public/assets");
// Tailwind resolves the existing App content paths relative to its own directory.
process.chdir(frontend);
const requireFrontend = createRequire(resolve(frontend, "package.json"));
const { chromium, expect } = requireFrontend("@playwright/test");
const { createServer } = await import(pathToFileURL(requireFrontend.resolve("vite")));
const executablePath = process.argv.find(value => value.startsWith("--browser-path="))?.slice("--browser-path=".length);
const origin = "http://127.0.0.1:5197";
const source = { kind: "website_demo", label: "演示数据", demo: true, stale: false };
const identity = { id: "WEBSITE-DEMO", name: "小蛙同学", major: "人工智能", grade: "2025级", profile_source: "website_demo" };
const session = {
  jw_session: false,
  principal: { id: identity.id, auth_mode: "demo", authenticated: true, profile: identity, is_admin: false, review_namespace: null },
  capabilities: { public_chat: true, server_history: false, personal_academic: true, knowledge_review: false, production_publish: false },
  csrf_token: "not-a-secret-local-demo-only",
};
const config = {
  environment: "production", auth_mode: "demo", version: "website-capture",
  features: { chat: true, web_search: false, personal_workspace: true, review_workspace: false, ingestion_worker: false, demo_reset_enabled: false },
  time_budget_seconds: { search: 4, evidence: 12, generation: 18, total: 20 },
};
const grades = [
  { course_name: "数学分析（演示）", credits: 5, score_display: "92", score: 92, grade_point: 4.0 },
  { course_name: "程序设计基础（演示）", credits: 4, score_display: "95", score: 95, grade_point: 4.3 },
  { course_name: "大学英语（演示）", credits: 2, score_display: "优秀", score: null, grade_point: null },
].map(grade => ({ ...grade, semester: "2026年秋季学期", can_see: true }));
const courses = [
  ["DEMO-101", "数学分析", 1, "07:50", "09:25", "示例教学楼 A101", 5],
  ["DEMO-102", "程序设计基础", 2, "09:45", "11:20", "示例教学楼 B202", 4],
  ["DEMO-103", "大学英语", 3, "14:00", "15:35", "示例教学楼 C303", 2],
  ["DEMO-104", "线性代数", 4, "07:50", "09:25", "示例教学楼 A101", 4],
  ["DEMO-105", "人工智能导论", 5, "09:45", "11:20", "示例教学楼 B202", 3],
].map(([course_code, course_name, weekday, start_time, end_time, location, credits]) => ({
  course_code, course_name, teacher: "示例教师", credits, semester: "2026年秋季学期", location,
  meetings: [{ meeting_id: `${course_code}-meeting`, weekday, day: ["", "周一", "周二", "周三", "周四", "周五"][weekday],
    week_numbers: Array.from({ length: 18 }, (_, i) => i + 1), weeks: "第1–18周", periods: [1, 2], period_label: "第1–2节", start_time, end_time, location, teachers: ["示例教师"], raw: "合成演示排课" }],
}));
const schedule = {
  semester: "2026年秋季学期", semester_code: "2026-2027-1", semester_start: "2026-08-31", semester_end: "2027-01-10",
  total_weeks: 18, current_week: 12, week_start_day: 1, courses, unparsed_courses: [], source,
  limitations: ["课表、教师与地点均为虚拟示例。"],
};
const chatQuestion = "校园服务入口在哪里？";
const chatAnswer = "打开底部「服务」，可以查看教务、课程目录、图书馆等入口；实际办理要求以相应服务页面为准。";
const chatEvents = [
  { type: "answer.segment", data: { markdown: chatAnswer } },
  { type: "answer.completed", data: { answer_id: "website-demo-answer", claims: [], sources: [], limitations: [], terminal_reason: "completed" } },
].map((event, index) => `data: ${JSON.stringify({ id: index + 1, run_id: "website-demo-run", at: "2026-11-18T02:00:00.000Z", ...event })}\n\n`).join("");
const api = {
  "/config/public": config,
  "/auth/session": session,
  "/conversations": { items: [] },
  "/academic/overview": {
    identity, metrics: { gpa: "3.80", completed_credits: "48.0", current_credits: 18, grade_count: 3, weighted_score: 92.5, arithmetic_score: 93.5, failed_credits: 0 },
    grades, recent_grades: grades, source, limitations: ["姓名、课程与成绩均为虚拟示例。"],
  },
  "/academic/courses": { courses, grades, source, limitations: ["课程与成绩均为虚拟示例。"] },
  "/academic/schedule": schedule,
  "/academic/program": {
    program: { name: "人工智能培养方案（演示）", grade: "2025级", totalCredits: 160, modules: [], courses: [] },
    source, limitations: ["仅用于界面展示。"], banner: "演示数据",
  },
  "/campus/activities": { items: [], source, limitations: [] },
  "/chat/runs": { run_id: "website-demo-run", conversation_id: null, requested_mode: "auto", effective_mode: "auto", events_url: "/chat/runs/website-demo-run/events" },
};
const report = {
  capturedOn: "2026-11-18", renderer: "Unmodified current frontend/ source, isolated Playwright context",
  viewport: { width: 390, height: 844 }, deviceScaleFactor: 2,
  syntheticDataOnly: true, remoteRequests: [], unknownApiRequests: [], errors: [], screenshots: [],
};

await mkdir(output, { recursive: true });
const cacheDir = await mkdtemp(resolve(output, ".capture-cache-"));
let server;
let browser;
try {
  server = await createServer({ root: frontend, configFile: resolve(frontend, "vite.config.ts"), cacheDir,
    server: { host: "127.0.0.1", port: 5197, strictPort: true }, logLevel: "warn" });
  await server.listen();
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const context = await browser.newContext({ viewport: report.viewport, deviceScaleFactor: 2, locale: "zh-CN", timezoneId: "Asia/Shanghai", serviceWorkers: "block", reducedMotion: "reduce" });
  await context.addInitScript(() => {
    localStorage.setItem("xiaowo-theme", "light");
    localStorage.setItem("xiaowa-visual-style", "frog");
    localStorage.setItem("xiaowa.pet.preferences.v1", JSON.stringify({ sound: false, reducedMotion: true, hidden: false, gradeReaction: false }));
  });
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) { report.remoteRequests.push(url.origin); return route.abort(); }
    if (!url.pathname.startsWith("/api/")) return route.continue();
    const path = url.pathname.replace(/^\/api\/v1/, "");
    if (path === "/chat/runs/website-demo-run/events") return route.fulfill({ status: 200, contentType: "text/event-stream", body: chatEvents });
    if (!(path in api)) {
      report.unknownApiRequests.push(path);
      return route.fulfill({ status: 404, json: { error: { code: "DEMO_ONLY", message: "未提供此演示接口。" } } });
    }
    return route.fulfill({ status: 200, json: api[path] });
  });
  const page = await context.newPage();
  page.on("pageerror", error => report.errors.push(error.message));
  await page.clock.install({ time: new Date("2026-11-18T10:00:00+08:00") });
  await page.goto(`${origin}/academic`, { waitUntil: "networkidle" });
  // Use the App's existing preference store, rather than overriding screenshot CSS.
  await page.evaluate(async () => {
    const { wallpaperStore } = await import("/src/appearance/wallpaperStore.ts");
    await wallpaperStore({ mode: "plain" });
  });
  await page.reload({ waitUntil: "networkidle" });
  await page.evaluate(() => document.fonts.ready);
  await expect(page.getByRole("heading", { name: "我的学业", exact: true })).toBeVisible();
  await expect(page.locator('.workspace-header .data-source')).toHaveText("演示数据");
  await expect(page.locator('.academic-workspace')).toContainText("人工智能 · 2025级");
  await page.getByRole("tab", { name: "成绩", exact: true }).click();
  await expect(page.getByRole("region", { name: "学业摘要" })).toContainText("3.80");
  await expect(page.getByRole("region", { name: "学业摘要" })).toContainText("48.0");
  await expect(page.locator('.academic-grade-list')).toContainText("数学分析（演示）");
  await page.clock.fastForward(5000); // Existing first-run pet hint lasts 4.5 seconds.
  await expect(page.locator('html')).toHaveAttribute('data-wallpaper', 'plain');
  await page.screenshot({ path: resolve(output, "app-academic-demo.png"), animations: "disabled" });
  report.screenshots.push("app-academic-demo.png");
  await page.getByRole("tab", { name: "课表", exact: true }).click();
  await expect(page.locator('.academic-workspace')).toContainText("数学分析");
  await expect(page.locator('.workspace-header .data-source')).toHaveText("演示数据");
  await page.screenshot({ path: resolve(output, "app-schedule-demo.png"), animations: "disabled" });
  report.screenshots.push("app-schedule-demo.png");
  report.documentOverflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
  // The App already has a demo-mode band; keep that real UI label visible in chat.
  config.environment = "development";
  await page.goto(`${origin}/`, { waitUntil: "networkidle" });
  await expect(page.locator('.scaffold-demo-band')).toContainText("演示数据");
  await page.getByRole("textbox", { name: "向小蛙助手提问" }).fill(chatQuestion);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect(page.getByText(chatAnswer, { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "停止生成", exact: true })).toHaveCount(0);
  await page.clock.fastForward(5000);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: resolve(output, "app-chat-demo.png"), animations: "disabled" });
  report.screenshots.push("app-chat-demo.png");
  report.documentOverflow ||= await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
  await context.close();
  if (report.errors.length || report.remoteRequests.length || report.unknownApiRequests.length || report.documentOverflow) throw new Error("Screenshot validation failed; see capture-report.json.");
} catch (error) {
  report.errors.push(error.stack || String(error));
  process.exitCode = 1;
} finally {
  await browser?.close();
  await server?.close();
  await rm(cacheDir, { recursive: true, force: true });
  await writeFile(resolve(output, "capture-report.json"), JSON.stringify(report, null, 2) + "\n");
  console.log(JSON.stringify(report, null, 2));
}
