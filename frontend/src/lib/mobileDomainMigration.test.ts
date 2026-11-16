import { afterEach, expect, test, vi } from 'vitest';
import { webcrypto } from 'node:crypto';
import { MobileTokenStore, type CredentialRecord, type SecureTokenBridge, type TokenBundle } from '../../../mobile/src/login/token';
import { MobileLoginController } from '../../../mobile/src/login/controller';
import { PersonalCache, personalOwner } from '../data/personalCache';
import type { SessionPayload } from '../types';

const OLD = 'https://150.158.32.37/api/v1';
const DOMAIN = 'https://xn--fiqy8y78zk5k.com/api/v1';
const OWNER = '46b63d7ea5d4b54b09d60a86d384dd02c6dba4de4a946fa1012acd2eab065a0f';
const session: SessionPayload = { session_version: 2, principal: { id: 'SYNTHETIC_A', auth_mode: 'cas', authenticated: true, profile: { id: 'SYNTHETIC_A', name: '合成同学', major: '测试', grade: '2026' }, is_admin: false, review_namespace: null }, capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false }, csrf_token: '', jw_session: true, jw_identity: { student_id: 'SYNTHETIC_A', name: '合成同学' } };
const bundle = (): TokenBundle => ({ session_version: 2, access_token: 'a'.repeat(43), refresh_token: 'r'.repeat(43), expires_at: Date.now() / 1000 + 3600, expires_in: 3600, refresh_expires_at: Date.now() / 1000 + 90 * 86400, refresh_idle_expires_at: Date.now() / 1000 + 30 * 86400, offline_expires_at: Date.now() / 1000 + 30 * 86400, session });
const fixture = (): CredentialRecord => ({ ...bundle(), schema_version: 2, revision: 'revision-00000001', api_base: OLD, owner: OWNER, pending_request: { kind: 'refresh', request_id: 'request-00000001' } });
function storage(row = fixture()) {
  let saved: string | null = JSON.stringify(row);
  const native: SecureTokenBridge = {
    get: async () => ({ value: saved ? JSON.parse(saved).access_token : null, record: saved }),
    set: async ({ record, expectedRevision }) => { if (expectedRevision !== (saved ? JSON.parse(saved).revision : null)) throw new Error('STALE_CREDENTIALS'); saved = record ?? null; },
    remove: async () => { saved = null; },
  };
  return { native, read: () => saved, tokens: new MobileTokenStore(native) };
}
function deferred() { let resolve!: () => void; const promise = new Promise<void>(done => { resolve = done; }); return { promise, resolve }; }
function controller(tokens: MobileTokenStore, request: (path: string, init?: RequestInit, token?: string | null) => Promise<unknown> = async () => session) {
  const school = { open: vi.fn(async () => {}), close: vi.fn(async () => {}), cleanup: vi.fn(async () => {}), showStatus: vi.fn(async () => {}) };
  return { login: new MobileLoginController({ tokens, apiBase: DOMAIN, school, request: request as never, cookies: { getCookies: async () => ({}) } }), request, school };
}
vi.stubGlobal('crypto', webcrypto);
afterEach(() => vi.restoreAllMocks());

test('IP to official domain atomically preserves tokens, deadlines, cache owner and pending rotation across restart', async () => {
  const h = storage(), before = JSON.parse(h.read()!);
  expect(await h.tokens.restore(DOMAIN)).toBe(before.access_token);
  const after = JSON.parse(h.read()!);
  expect(after).toMatchObject({ ...before, api_base: DOMAIN, revision: expect.any(String) });
  expect(after.revision).not.toBe(before.revision);
  const restart = new MobileTokenStore(h.native);
  await restart.restore(DOMAIN);
  expect(restart.record).toMatchObject({ api_base: DOMAIN, owner: OWNER, pending_request: before.pending_request });
});

test.each(['https://other.example/api/v1', 'https://xn--fiqy8y78zk5k.com.evil.invalid/api/v1', 'http://xn--fiqy8y78zk5k.com/api/v1', 'https://xn--fiqy8y78zk5k.com:8443/api/v1', `${DOMAIN}/`, 'https://150.158.32.37:443/api/v1'])('does not move IP credentials to an unapproved target %s', async target => {
  const h = storage(); await expect(h.tokens.restore(target)).rejects.toThrow(); expect(h.tokens.value).toBeNull();
});

test('domain credentials cannot migrate back to IP or accept a forged owner', async () => {
  const reverse = storage({ ...fixture(), api_base: DOMAIN });
  await expect(reverse.tokens.restore(OLD)).rejects.toThrow();
  const forged = storage({ ...fixture(), owner: 'b'.repeat(64) });
  await expect(forged.tokens.restore(DOMAIN)).rejects.toThrow();
});

test('unrelated origins and different accounts do not share the migration cache namespace', async () => {
  expect(await personalOwner(DOMAIN, 'SYNTHETIC_A')).toBe(OWNER);
  expect(await personalOwner(OLD, 'SYNTHETIC_A')).toBe(OWNER);
  expect(await personalOwner(DOMAIN, 'SYNTHETIC_B')).not.toBe(OWNER);
  expect(await personalOwner('https://other.example/api/v1', 'SYNTHETIC_A')).not.toBe(OWNER);
  expect(await personalOwner(`${DOMAIN}/`, 'SYNTHETIC_A')).not.toBe(OWNER);
});

test('a new login at the domain uses the same native-bound account namespace', async () => {
  const h = storage(); await h.tokens.clear(); await h.tokens.authenticateBundle(bundle(), DOMAIN);
  expect(h.tokens.record).toMatchObject({ api_base: DOMAIN, owner: OWNER });
});

test('transient secure read failure leaves durable credentials available for retry', async () => {
  const h = storage(), before = h.read(), get = h.native.get;
  h.native.get = async () => { throw new Error('Keystore unavailable'); };
  await expect(h.tokens.restore(DOMAIN)).rejects.toThrow();
  expect(h.read()).toBe(before); expect(h.tokens.record).toBeNull();
  h.native.get = get; await h.tokens.restore(DOMAIN); expect(h.tokens.record?.owner).toBe(OWNER);
});

test('failed migration write leaves the original durable pending request for retry without publishing credentials', async () => {
  const h = storage(), before = h.read(), set = h.native.set;
  h.native.set = async () => { throw new Error('storage unavailable'); };
  await expect(h.tokens.restore(DOMAIN)).rejects.toThrow();
  expect(h.read()).toBe(before); expect(h.tokens.value).toBeNull(); expect(h.tokens.record).toBeNull();
  h.native.set = set; await h.tokens.restore(DOMAIN);
  expect(h.tokens.record?.pending_request?.request_id).toBe('request-00000001');
});

test('CAS rejection during migration cannot delete a newer native account record', async () => {
  const h = storage(), original = h.native.set;
  h.native.set = async value => { await original({ record: JSON.stringify({ ...fixture(), revision: 'revision-00000002' }), expectedRevision: 'revision-00000001' }); await original(value); };
  await expect(h.tokens.restore(DOMAIN)).rejects.toThrow();
  expect(JSON.parse(h.read()!).revision).toBe('revision-00000002'); expect(h.tokens.value).toBeNull();
});

test('logout during a pending migration write cannot restore identity or leave durable credentials', async () => {
  const h = storage(), held = deferred(), original = h.native.set;
  let writing = false;
  h.native.set = async value => { writing = true; await held.promise; await original(value); };
  const restore = h.tokens.restore(DOMAIN);
  void restore.catch(() => {});
  await vi.waitFor(() => expect(writing).toBe(true));
  const logout = h.tokens.clear(); held.resolve();
  expect(await restore).toBeNull(); await logout;
  expect(h.read()).toBeNull(); expect(h.tokens.record).toBeNull(); expect(h.tokens.value).toBeNull();
});

test('migration startup retries the same pending refresh at the new API and preserves the school profile', async () => {
  const h = storage();
  const request = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/refresh')) { expect(JSON.parse(String(init?.body)).request_id).toBe('request-00000001'); return { ...bundle(), access_token: 'b'.repeat(43), refresh_token: 's'.repeat(43) }; }
    return session;
  });
  const c = controller(h.tokens, request);
  await c.login.initialize();
  expect(c.login.snapshot.phase).toBe('ready'); expect(h.tokens.value).toBe('b'.repeat(43));
  expect(h.tokens.record?.api_base).toBe(DOMAIN); expect(h.tokens.record?.pending_request).toBeUndefined();
  expect(c.school.cleanup).not.toHaveBeenCalled();
});

test('domain startup can show the existing encrypted academic and activity snapshots without a network request', async () => {
  const time = new Date().toISOString();
  const overview = { schema_version: 1, grade_contract_version: 2, scope: 'account', owner: { student_id: 'SYNTHETIC_A' }, fetched_at: time, identity: { id: 'SYNTHETIC_A', name: '合成同学' }, metrics: { gpa: 3.75, completed_credits: 20, current_credits: 10, grade_count: 5 }, recent_grades: [], source: { kind: 'real', label: '教务系统' }, limitations: [] };
  const activities = { schema_version: 1, scope: 'account', owner: { student_id: 'SYNTHETIC_A' }, fetched_at: time, complete: true, total: 1, items: [{ id: '1', title: '合成讲座' }], source: { kind: 'young_live', label: '本人活动' }, limitations: [] };
  const snapshot = JSON.stringify({ schema_version: 1, resources: { overview: { data: overview, fetchedAt: time }, activities: { data: activities, fetchedAt: time } } });
  const request = vi.fn(async () => { throw new Error('offline'); });
  const cache = new PersonalCache({ request, prefetchOnActivate: false, persistence: { open: async ({ owner }) => { if (owner !== OWNER) throw new Error('unbound cache'); return { lease: 'lease', snapshot }; }, replace: async () => {}, clear: async () => {} } });
  try {
    await cache.activate(DOMAIN, 'SYNTHETIC_A', 1, false);
    expect(cache.getSnapshot().resources.overview?.data?.metrics.gpa).toBe(3.75);
    expect(cache.getSnapshot().resources.activities?.data?.items[0]?.title).toBe('合成讲座');
    expect(request).not.toHaveBeenCalled();
  } finally { cache.dispose(); }
});
