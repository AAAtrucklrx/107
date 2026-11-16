// Browser-only acceptance. All identities/data are synthetic; external requests are blocked.
import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { apiFixture, session as initialSession } from './fixtures.mjs';

const origin = process.env.PERSONAL_UI_ORIGIN || 'http://127.0.0.1:5189';
if (!['127.0.0.1', 'localhost'].includes(new URL(origin).hostname)) throw new Error('Local synthetic UI only');
const output = resolve('../docs/production-readiness-verification');
await mkdir(output, { recursive: true });
const report = { syntheticOnly: true, checks: [], errors: [], screenshots: [] };
const at = '2026-10-28T01:00:00.000Z';
const young = {
  schema_version: 1, owner: { student_id: 'TEST-2026' }, fetched_at: at,
  source: { kind: 'young_live', label: '青春科大 · 本人数据', stale: false },
  profile: { total_hours: 32, modules: ['德', '智', '体', '美', '劳'].map((name, i) => ({ key: ['virtue', 'wisdom', 'body', 'pretty', 'work'][i], name, hours: i + 1, score: i / 10 })) },
  labels: Array.from({ length: 17 }, (_, i) => ({ id: `synthetic-label-${i}`, name: i ? `合成标签${i}` : '合成兴趣标签', chosen_at: at })),
  pending_activities: [{ id: 'synthetic-enrolment', item_id: 'synthetic-activity', name: '合成校园活动 · 待参与', start_time: '2026-11-01 14:00', end_time: '2026-11-01 16:00', state: '1' }],
  sections: Object.fromEntries(['profile', 'labels', 'pending_activities'].map(key => [key, { status: 'ok', fetched_at: at, complete: true }])),
  limitations: ['合成数据，仅用于前端验收。待参与不等于完整报名历史。'],
};
const browser = await chromium.launch({ headless: true });
try {
  for (const width of [375, 768, 1440]) for (const theme of ['light', 'dark']) {
    let failed = false, loggedOut = false;
    const counts = {};
    const context = await browser.newContext({ viewport: { width, height: 900 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', reducedMotion: 'reduce', serviceWorkers: 'block' });
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) { report.errors.push('Unexpected external request'); return route.abort(); }
      if (!url.pathname.startsWith('/api/')) return route.continue();
      const path = url.pathname.replace(/^\/api\/v1/, '');
      counts[path] = (counts[path] || 0) + 1;
      if (path === '/auth/logout') { loggedOut = true; return route.fulfill({ json: { ok: true } }); }
      if (path === '/auth/session' && loggedOut) return route.fulfill({ json: { ...initialSession, jw_session: false, jw_identity: null, principal: { ...initialSession.principal, id: null, authenticated: false, auth_mode: 'anonymous', profile: null }, capabilities: { ...initialSession.capabilities, personal_academic: false, server_history: false } } });
      if (failed && path.startsWith('/academic/')) return route.fulfill({ status: 503, json: { error: { code: 'SCHOOL_UNAVAILABLE', message: '合成网络失败' } } });
      if (path === '/academic/young') return route.fulfill({ json: young });
      if (path === '/campus/services') return route.fulfill({ json: { items: [], categories: [], source: { kind: 'static', label: '合成入口' }, limitations: [] } });
      if (path === '/campus/tools') return route.fulfill({ json: { items: [], categories: [] } });
      const value = structuredClone(apiFixture(path, route.request().method()));
      if (value === undefined) { report.errors.push(`Missing fixture ${path}`); return route.abort(); }
      if (path.startsWith('/academic/')) Object.assign(value, { schema_version: 1, scope: 'account', owner: { student_id: 'TEST-2026' }, fetched_at: at, source: { kind: path.endsWith('/program') ? 'personal' : 'real', label: '合成验收数据', stale: false } });
      return route.fulfill({ json: value });
    });
    const page = await context.newPage();
    page.on('pageerror', error => report.errors.push(error.message));
    await page.clock.install({ time: new Date(at) });
    await page.addInitScript(theme => localStorage.setItem('xiaowo-theme', theme), theme);
    await page.goto(`${origin}/campus`, { waitUntil: 'networkidle' });
    const summary = page.getByText('青春科大 · 本人概览', { exact: true });
    if (!await page.locator('details.young-card').evaluate(element => element.open)) await summary.click();
    await expect(page.getByText('合成兴趣标签', { exact: true })).toBeVisible();
    await expect(page.getByText('合成校园活动 · 待参与', { exact: true })).toBeVisible();
    expect(counts['/academic/young']).toBe(1);
    const screenshot = `young-${width}-${theme}.png`;
    await page.screenshot({ path: resolve(output, screenshot), animations: 'disabled' });
    report.screenshots.push(screenshot);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    failed = true;
    await page.getByRole('button', { name: '刷新青春科大', exact: true }).click();
    await expect(page.getByText('合成兴趣标签', { exact: true })).toBeVisible();
    await expect(page.getByText(/暂时无法刷新|上次成功|缓存|无法连接/).first()).toBeVisible();
    expect(counts['/academic/young']).toBe(2);
    await page.screenshot({ path: resolve(output, `cached-${width}-${theme}.png`), animations: 'disabled' });
    // Browser persistence must contain no personally identifying academic snapshot.
    const storage = await page.evaluate(() => ({ local: Object.values(localStorage).join('|'), session: Object.values(sessionStorage).join('|') }));
    expect(storage.local + storage.session).not.toContain('TEST-2026');
    expect(storage.local + storage.session).not.toContain('合成兴趣标签');
    const openProfile = async () => { await page.getByRole('button', { name: width === 375 ? '我的' : '我的，合成同学', exact: true }).click(); };
    await openProfile();
    await page.getByRole('button', { name: '我的学业', exact: true }).click();
    await page.getByRole('tab', { name: '培养方案', exact: true }).click();
    await expect(page.getByText('计算机科学与技术培养方案（合成）', { exact: true })).toBeVisible();
    expect(counts['/academic/young']).toBe(2);
    await page.screenshot({ path: resolve(output, `academic-${width}-${theme}.png`), animations: 'disabled' });
    await openProfile();
    await expect(page.getByRole('heading', { name: '数据与设备' })).toBeVisible();
    await page.getByRole('heading', { name: '数据与设备' }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: resolve(output, `data-settings-${width}-${theme}.png`), animations: 'disabled' });
    await context.setOffline(true);
    await expect(page.getByText(/当前离线/).first()).toBeVisible();
    await expect(page.getByRole('button', { name: '清除本机个人缓存' })).toBeEnabled();
    await expect(page.getByRole('button', { name: '删除服务器个人缓存' })).toBeDisabled();
    await page.screenshot({ path: resolve(output, `offline-${width}-${theme}.png`), animations: 'disabled' });
    await context.setOffline(false);
    await page.getByRole('button', { name: '退出登录', exact: true }).click();
    await expect(page.getByText('合成同学', { exact: true })).toHaveCount(0);
    expect(counts['/auth/logout']).toBe(1);
    report.checks.push({ width, theme, youngLoaded: true, noOverflow: true, failureRetainsCache: true, browserNoPrivatePersistence: true, navigationReusesCache: true, personalProgramRenders: true, logoutHidesIdentity: true, dataManagement: true, offlineControls: true });
    await context.close();
  }
} catch (error) { report.errors.push(error.stack || String(error)); }
finally {
  await browser.close();
  await writeFile(resolve(output, 'report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({ checks: report.checks.length, errors: report.errors.length }));
  if (report.errors.length) process.exitCode = 1;
}
