// Synthetic native-bridge integration: no real identity, credentials, or external traffic.
import { chromium, expect } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
const origin = 'http://127.0.0.1:5222', apiBase = 'https://150.158.32.37/api/v1';
const output = resolve('docs/school-restore-release-2026-11-02'); await mkdir(output, { recursive: true });
const now = Date.now() / 1000, at = new Date().toISOString(), id = 'SYNTHETIC_RESTORE';
const session = { session_version: 2, jw_session: true, principal: { id, auth_mode: 'cas', authenticated: true, is_admin: false, review_namespace: null, profile: { id, name: '验收同学', major: '测试专业', grade: '2026' } }, jw_identity: { student_id: id, name: '验收同学' }, capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false }, csrf_token: '', connections: { jw: { status: 'connected', checked_at: now }, young: { status: 'unknown', checked_at: null } } };
const record = { schema_version: 2, session_version: 2, revision: 'synthetic-revision', api_base: apiBase, owner: createHash('sha256').update(`${apiBase}:cas:${id}`).digest('hex'), access_token: 'a'.repeat(43), refresh_token: 'r'.repeat(43), expires_at: now + 3600, expires_in: 3600, refresh_expires_at: now + 90 * 86400, refresh_idle_expires_at: now + 30 * 86400, offline_expires_at: now + 30 * 86400, session };
const config = { environment: 'production', auth_mode: 'anonymous', version: 'synthetic', features: { chat: true, web_search: true, personal_workspace: true, review_workspace: false, ingestion_worker: false }, time_budget_seconds: { total: 150 } };
const report = { syntheticOnly: true, scenarios: [], errors: [] };
const browser = await chromium.launch({ headless: true });
try {
 for (const schoolFailure of [false, true]) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', reducedMotion: 'reduce', serviceWorkers: 'block' });
  await context.addInitScript(({ record }) => {
   let saved = JSON.stringify(record), snapshot = null;
   window.__schoolListeners = {};
   window.androidBridge = {};
   const methods = { SecureToken: ['get','set','remove'], PersonalData: ['open','replace','clear'], SchoolLogin: ['cleanup','open','close','showStatus'], App: ['getState','getLaunchUrl','minimizeApp'], Network: ['getStatus'] };
   window.Capacitor = {
    PluginHeaders: Object.entries(methods).map(([name, names]) => ({ name, methods: [...names.map(name => ({ name, rtype: 'promise' })), { name: 'addListener', rtype: 'callback' }, { name: 'removeListener', rtype: 'promise' }] })),
    nativeCallback(plugin, method, options, callback) { window.__schoolListeners[`${plugin}:${options.eventName}`] = callback; return `${plugin}:${options.eventName}`; },
    async nativePromise(plugin, method, options) {
     if (plugin === 'SecureToken') { if (method === 'get') return { value: null, record: saved }; if (method === 'set') saved = options.record; if (method === 'remove') saved = null; }
     if (plugin === 'PersonalData') { if (method === 'open') return { lease: 'synthetic-lease', snapshot }; if (method === 'replace') snapshot = options.snapshot; if (method === 'clear') snapshot = null; }
     if (plugin === 'Network') return { connected: true, connectionType: 'wifi' };
     if (plugin === 'App' && method === 'getState') return { isActive: true };
     return {};
    },
   };
  }, { record });
  const counts = {};
  await context.route('**/*', async route => {
   const url = new URL(route.request().url());
   if (url.href.startsWith(apiBase)) {
    const path = url.pathname.slice('/api/v1'.length); counts[path] = (counts[path] || 0) + 1;
    if (path === '/auth/mobile/session') return route.fulfill({ json: session });
    if (path === '/auth/mobile/connections/check') return route.fulfill(schoolFailure ? { status: 503, json: { error: { code: 'SCHOOL_UNAVAILABLE', message: '合成学校暂不可用' } } } : { json: session });
    if (path === '/config/public') return route.fulfill({ json: config });
    if (path === '/academic/overview') return route.fulfill({ json: { schema_version: 1, grade_contract_version: 2, scope: 'account', owner: { student_id: id }, fetched_at: at, identity: session.principal.profile, metrics: { gpa: 3.8, completed_credits: 20, current_credits: 12, grade_count: 0 }, recent_grades: [], source: { kind: 'real', label: '合成验收数据', stale: false }, limitations: [] } });
    if (path === '/academic/schedule') return route.fulfill({ status: 503, json: { error: { code: 'SCHOOL_UNAVAILABLE', message: '合成课表暂不可用' } } });
    if (path === '/academic/young') return route.fulfill({ json: { schema_version: 1, owner: { student_id: id }, fetched_at: at, source: { kind: 'young_live', label: '合成验收', stale: false }, profile: { total_hours: 12, modules: [] }, labels: [], pending_activities: [], sections: Object.fromEntries(['profile','labels','pending_activities'].map(k => [k, { status: 'ok', complete: true, fetched_at: at }])), limitations: [] } });
    if (path === '/campus/activities') return route.fulfill({ json: { items: [], source: { kind: 'young_live', label: '合成活动', stale: false }, limitations: [] } });
    if (path === '/campus/services') return route.fulfill({ json: { items: [], categories: [], source: { kind: 'static', label: '合成目录' } } });
    return route.fulfill({ json: { items: [] } });
   }
   if (url.origin === origin) return route.continue();
   report.errors.push(`unexpected external origin ${url.origin}`); return route.abort();
  });
  const page = await context.newPage(); page.on('pageerror', e => report.errors.push(e.message));
  await page.goto(origin, { waitUntil: 'networkidle' });
  await expect(page.getByRole('textbox', { name: '向小蛙助手提问' })).toBeVisible();
  await expect.poll(() => counts['/auth/mobile/connections/check']).toBe(1);
  expect(counts['/auth/mobile/session']).toBe(1); expect(counts['/config/public']).toBe(1);
  expect(Object.keys(counts).filter(k => k.startsWith('/academic/'))).toEqual([]);
  await page.evaluate(() => { for (let i=0;i<3;i++) { window.__schoolListeners['App:appStateChange']({ isActive: false }); window.__schoolListeners['App:appStateChange']({ isActive: true }); } });
  expect(counts['/auth/mobile/connections/check']).toBe(1);
  if (schoolFailure) {
   await page.getByRole('textbox', { name: '向小蛙助手提问' }).fill('连接失败也要保留的草稿');
   await page.getByRole('button', { name: '重试连接', exact: true }).click();
   await expect.poll(() => counts['/auth/mobile/connections/check']).toBe(2);
   await expect(page.getByRole('textbox', { name: '向小蛙助手提问' })).toHaveValue('连接失败也要保留的草稿');
  } else {
   await page.getByRole('button', { name: '学业', exact: true }).click();
   await expect(page.getByRole('tab', { name: '成绩', exact: true })).toBeVisible();
   await expect.poll(() => counts['/academic/schedule']).toBe(1);
   await page.getByRole('tab', { name: '成绩', exact: true }).click();
   await expect.poll(() => counts['/academic/overview']).toBe(1);
   await expect(page.getByText('3.8', { exact: true })).toBeVisible();
   await page.getByRole('button', { name: '刷新', exact: true }).click();
   await expect.poll(() => counts['/academic/overview']).toBe(2);
   expect(counts['/academic/schedule']).toBe(1);
  }
  await page.getByRole('button', { name: '服务', exact: true }).click();
  expect(counts['/campus/activities']).toBeUndefined();
  await page.getByRole('button', { name: '活动', exact: true }).click();
  await page.getByText('青春科大 · 本人概览', { exact: true }).click();
  await expect.poll(() => counts['/academic/young']).toBe(1);
  await expect(page.getByText('12 学时', { exact: true })).toBeVisible();
  expect(counts['/campus/activities']).toBe(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await page.screenshot({ path: resolve(output, schoolFailure ? 'school-unavailable.png' : 'scoped-young.png') });
  report.scenarios.push({ schoolFailure, counts }); await context.close();
 }
} catch(e) { report.errors.push(e.stack || String(e)); }
finally { await browser.close(); await writeFile(resolve(output,'browser-report.json'),JSON.stringify(report,null,2)); console.log(JSON.stringify(report)); if(report.errors.length) process.exitCode=1; }
