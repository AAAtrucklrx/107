// Synthetic native-bridge integration: no real identity, credentials, or external traffic.
import { chromium, expect } from '@playwright/test';
import { createHash } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
const origin = 'http://127.0.0.1:5225', apiBase = 'https://150.158.32.37/api/v1';
const output = resolve('docs/campus-reliability-2026-11-05'); await mkdir(output, { recursive: true });
const now = Date.now() / 1000, at = new Date().toISOString(), id = 'SYNTHETIC_RESTORE';
const session = { session_version: 2, jw_session: true, principal: { id, auth_mode: 'cas', authenticated: true, is_admin: false, review_namespace: null, profile: { id, name: '验收同学', major: '测试专业', grade: '2026' } }, jw_identity: { student_id: id, name: '验收同学' }, capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false }, csrf_token: '', connections: { jw: { status: 'connected', checked_at: now }, young: { status: 'unknown', checked_at: null } } };
const record = { schema_version: 2, session_version: 2, revision: 'synthetic-revision', api_base: apiBase, owner: createHash('sha256').update(`${apiBase}:cas:${id}`).digest('hex'), access_token: 'a'.repeat(43), refresh_token: 'r'.repeat(43), expires_at: now + 3600, expires_in: 3600, refresh_expires_at: now + 90 * 86400, refresh_idle_expires_at: now + 30 * 86400, offline_expires_at: now + 30 * 86400, session };
const config = { environment: 'production', auth_mode: 'anonymous', version: 'synthetic', features: { chat: true, web_search: true, personal_workspace: true, review_workspace: false, ingestion_worker: false }, time_budget_seconds: { total: 150 } };
const report = { syntheticOnly: true, counts: {}, errors: [] };
const browser = await chromium.launch({ headless: true });
const storage = { saved: JSON.stringify(record), snapshot: null, connected: true, nativeCalls: [] };
let failActivities = false;
try {
 const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', reducedMotion: 'reduce', serviceWorkers: 'block' });
 await context.exposeBinding('__mockNative', (_, plugin, method, options) => {
  storage.nativeCalls.push(`${plugin}:${method}`);
  if (plugin === 'SecureToken') { if (method === 'get') return { value: null, record: storage.saved }; if (method === 'set') storage.saved = options.record; if (method === 'remove') storage.saved = null; }
  if (plugin === 'PersonalData') { if (method === 'open') return { lease: 'synthetic-lease', snapshot: storage.snapshot }; if (method === 'replace') storage.snapshot = options.snapshot; if (method === 'clear') storage.snapshot = null; }
  if (plugin === 'Network') return { connected: storage.connected, connectionType: storage.connected ? 'wifi' : 'none' };
  if (plugin === 'App' && method === 'getState') return { isActive: true };
  return {};
 });
 await context.addInitScript(() => {
  window.__schoolListeners = {}; window.androidBridge = {};
  const methods = { SecureToken: ['get','set','remove'], PersonalData: ['open','replace','clear'], SchoolLogin: ['cleanup','open','close','showStatus'], App: ['getState','getLaunchUrl','minimizeApp'], Network: ['getStatus'] };
  window.Capacitor = {
   PluginHeaders: Object.entries(methods).map(([name, names]) => ({ name, methods: [...names.map(name => ({ name, rtype: 'promise' })), { name: 'addListener', rtype: 'callback' }, { name: 'removeListener', rtype: 'promise' }] })),
   nativeCallback(plugin, method, options, callback) { window.__schoolListeners[`${plugin}:${options.eventName}`] = callback; return `${plugin}:${options.eventName}`; },
   nativePromise(plugin, method, options) { return window.__mockNative(plugin,method,options); },
  };
 });
 const list = { schema_version: 1, scope: 'account', owner: { student_id: id }, complete: true, total: 2, fetched_at: at, source: { kind: 'young_live', label: '合成账号活动', stale: false }, limitations: [], items: [
  { id: 'synth1', title: '合成志愿活动甲', name: '合成志愿活动甲', category: '志愿', description: '列表摘要甲', start_time: '2099-11-06 14:00', end_time: '2099-11-06 16:00', deadline: '2099-11-05 18:00' },
  { id: 'synth2', title: '合成文化讲座乙', name: '合成文化讲座乙', category: '文化', description: '列表摘要乙', start_time: '2099-11-07 14:00', end_time: '2099-11-07 16:00', deadline: '2099-11-06 18:00' },
 ] };
 await context.route('**/*', async route => {
  const url = new URL(route.request().url());
  if (url.href.startsWith(apiBase)) {
   const path = url.pathname.slice('/api/v1'.length); report.counts[path] = (report.counts[path] || 0) + 1;
   if (!storage.connected) return route.abort('internetdisconnected');
   if (path === '/auth/mobile/session' || path === '/auth/mobile/connections/check') return route.fulfill({ json: session });
   if (path === '/config/public') return route.fulfill({ json: config });
   if (path === '/campus/activities') return route.fulfill(failActivities ? { status: 503, json: { error: { code: 'YOUNG_UNAVAILABLE', message: '合成更新失败' } } } : { json: list });
   if (path === '/campus/activities/synth1') return route.fulfill({ json: { owner: { student_id: id }, item: { id: 'synth1', description: '按点击获取的完整合成详情', location: '合成报告厅' }, fetched_at: at, stale: false } });
   if (path === '/campus/services') return route.fulfill({ json: { items: [], categories: [], source: { kind: 'static', label: '合成目录' } } });
   return route.fulfill({ json: { items: [] } });
  }
  if (url.origin === origin) return route.continue();
  report.errors.push(`unexpected external origin ${url.origin}`); return route.abort();
 });
 const page = await context.newPage(); page.on('pageerror', e => report.errors.push(e.message));
 await page.goto(origin, { waitUntil: 'networkidle' });
 await expect(page.getByRole('textbox', { name: '向小蛙助手提问' })).toBeVisible();
 expect(report.counts['/campus/activities']).toBeUndefined();
 expect(storage.nativeCalls.filter(x => x === 'SchoolLogin:cleanup')).toHaveLength(0);
 await page.getByRole('button', { name: '活动', exact: true }).click();
 await expect(page.getByText('合成志愿活动甲', { exact: true })).toBeVisible();
 await expect.poll(() => report.counts['/campus/activities']).toBe(1);
 expect(report.counts['/academic/schedule']).toBeUndefined(); expect(report.counts['/campus/activities/synth1']).toBeUndefined();
 await page.getByRole('button', { name: '问答', exact: true }).click();
 await page.getByRole('button', { name: '活动', exact: true }).click();
 await expect(page.getByText('合成志愿活动甲', { exact: true })).toBeVisible();
 expect(report.counts['/campus/activities']).toBe(1);
 await page.getByRole('combobox').selectOption('文化');
 await expect(page.getByText('合成文化讲座乙', { exact: true })).toBeVisible();
 await expect(page.getByText('合成志愿活动甲', { exact: true })).toHaveCount(0);
 expect(report.counts['/campus/activities']).toBe(1);
 await page.getByRole('combobox').selectOption('');
 await page.getByText('合成志愿活动甲', { exact: true }).click();
 await expect(page.getByText('按点击获取的完整合成详情', { exact: true })).toBeVisible();
 expect(report.counts['/campus/activities/synth1']).toBe(1);
 await page.keyboard.press('Escape');
 failActivities = true;
 await page.getByRole('button', { name: '刷新活动' }).click();
 await expect.poll(() => report.counts['/campus/activities']).toBe(2);
 await expect(page.getByText('合成志愿活动甲', { exact: true })).toBeVisible();
 await expect.poll(() => storage.snapshot !== null).toBe(true);
 await page.screenshot({ path: resolve(output,'activity-cache-refresh-failure.png') });
 storage.connected = false;
 await page.reload({ waitUntil: 'networkidle' });
 await page.getByRole('button', { name: '活动', exact: true }).click();
 await expect(page.getByText('合成志愿活动甲', { exact: true })).toBeVisible();
 await expect(page.getByRole('button', { name: '刷新活动' })).toBeDisabled();
 expect(report.counts['/campus/activities']).toBe(2);
 expect(storage.nativeCalls.filter(x => x === 'SchoolLogin:cleanup')).toHaveLength(0);
 expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
 await page.screenshot({ path: resolve(output,'activity-cache-offline-reopen.png') });
 report.passed = ['cold startup does not fetch activities','reenter uses snapshot','local category filter','detail only on click','failed refresh keeps data','offline process reload restores snapshot','normal reopen retains school profile','390px no horizontal overflow'];
 await context.close();
} catch(e) { report.errors.push(e.stack || String(e)); }
finally { await browser.close(); await writeFile(resolve(output,'browser-report.json'),JSON.stringify(report,null,2)); console.log(JSON.stringify(report)); if(report.errors.length) process.exitCode=1; }
