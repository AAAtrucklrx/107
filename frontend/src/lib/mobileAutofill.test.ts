import { afterEach, describe, expect, test, vi } from 'vitest';
import { webcrypto } from 'node:crypto';
import { MobileLoginController } from '../../../mobile/src/login/controller';
import { MobileTokenStore, type TokenBundle } from '../../../mobile/src/login/token';
import type { SessionPayload } from '../types';

vi.stubGlobal('crypto', webcrypto);
afterEach(() => vi.useRealTimers());
const BASE = 'https://service.example/api/v1';
const session = (id = 'SYNTHETIC_A', connected = false): SessionPayload => ({
  session_version: 2,
  principal: { id, auth_mode: 'cas', authenticated: true, profile: { id, name: '合成同学', major: '', grade: '' }, is_admin: false, review_namespace: null },
  capabilities: { public_chat: true, server_history: true, personal_academic: true, knowledge_review: false, production_publish: false },
  csrf_token: '', jw_session: connected, jw_identity: { student_id: id, name: '合成同学' },
  connections: { jw: { status: connected ? 'connected' : 'reconnect_required', checked_at: 1 }, young: { status: 'unknown', checked_at: null } },
});
const bundle = (id = 'SYNTHETIC_A', renewed = false): TokenBundle => ({
  session_version: 2, session: session(id, true), access_token: (renewed ? 'b' : 'a').repeat(43), refresh_token: (renewed ? 's' : 'r').repeat(43),
  expires_at: Date.now() / 1000 + 3600, expires_in: 3600,
  refresh_expires_at: Date.now() / 1000 + 90 * 86400, refresh_idle_expires_at: Date.now() / 1000 + 30 * 86400, offline_expires_at: Date.now() / 1000 + 30 * 86400,
});
function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { resolve, promise };
}
async function harness() {
  let record: string | null = null;
  const storage = { get: async () => ({ value: null, record }), set: async (v: { record?: string; value?: string }) => { record = v.record ?? null; }, remove: async () => { record = null; } };
  const tokens = new MobileTokenStore(storage);
  await tokens.authenticateBundle(bundle(), BASE);
  const school = {
    recover: vi.fn(async (_options: { expectedStudentId: string }) => ({ outcome: 'landed' as 'landed' | 'interaction_required' | 'unavailable' | 'not_started', passwordSubmitted: false })),
    open: vi.fn(async (_options?: { automatic?: boolean; expectedStudentId?: string }) => {}),
    forgetSavedAccount: vi.fn(async () => {}), close: vi.fn(async () => {}), cleanup: vi.fn(async () => {}),
    savedAccount: vi.fn(async () => ({ enabled: true })),
    showStatus: vi.fn(async (_options: { state: 'loading' | 'success' | 'error'; message: string; verifiedStudentId?: string }) => {}),
  };
  const request = vi.fn(async (path: string, _init?: RequestInit, _token?: string | null): Promise<unknown> => {
    if (path.endsWith('/authorize')) return { code: 'synthetic-code' };
    if (path.endsWith('/exchange')) return bundle('SYNTHETIC_A', true);
    return session();
  });
  const delay = vi.fn(async (_ms: number) => {});
  const controller = new MobileLoginController({ tokens, school, request: request as never, apiBase: BASE,
    cookies: { getCookies: async () => ({ SOURCEID_TGC: 'synthetic-cookie' }) },
    pkce: async () => ({ verifier: 'v'.repeat(43), challenge: 'synthetic-challenge' }), delay,
  });
  return { controller, tokens, school, request, delay, storage, persisted: () => record };
}

describe('silent school recovery', () => {
  test('a late startup storage read cannot replace a newer manual login screen', async () => {
    const h = await harness(); const reading = deferred<void>(); const release = deferred<void>();
    const get = h.storage.get;
    h.storage.get = async () => { reading.resolve(); await release.promise; return get(); };
    const initializing = h.controller.initialize();
    await reading.promise;
    await h.controller.start();
    expect(h.controller.snapshot.phase).toBe('opening');
    release.resolve(); await initializing;
    expect(h.controller.snapshot.phase).toBe('opening');
    expect(h.request).not.toHaveBeenCalled();
  });
  test('metadata service failure keeps cached identity without misreporting the phone as offline', async () => {
    const h = await harness();
    h.request.mockRejectedValue({ status: 503, code: 'SERVICE_UNAVAILABLE' });
    await h.controller.initialize();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', offline: false, schoolSyncUnavailable: true });
    expect(h.controller.snapshot.session?.principal.id).toBe('SYNTHETIC_A');
    expect(h.school.recover).not.toHaveBeenCalled();
  });
  test('enabled recovery reuses school cookies before credentials without leaving the main screen', async () => {
    const h = await harness();
    const phases: string[] = [];
    h.controller.subscribe(() => { if (h.controller.snapshot.phase !== 'booting') phases.push(h.controller.snapshot.phase); });
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.school.recover).toHaveBeenCalledExactlyOnceWith({ expectedStudentId: 'SYNTHETIC_A' });
    expect(h.school.savedAccount).not.toHaveBeenCalled();
    expect(h.school.open).not.toHaveBeenCalled();
    expect(new Set(phases)).toEqual(new Set(['ready']));
    expect(h.delay).not.toHaveBeenCalled();
  });
  test('chat finishes waiting for the server while one native recovery remains pending', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'interaction_required'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValue(native.promise);
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    await h.controller.waitForConnectionCheck();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', verifying: true });
    await h.controller.checkConnections({ force: true });
    expect(h.school.recover).toHaveBeenCalledOnce();
    native.resolve({ outcome: 'interaction_required', passwordSubmitted: false });
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.controller.snapshot.session?.jw_session).toBe(false);
    expect(h.school.open).not.toHaveBeenCalled();
  });
  test.each(['not_started', 'unavailable'] as const)('%s before submission can recover after a thirty-second cooldown', async outcome => {
    const h = await harness(); const now = Date.now(); const clock = vi.spyOn(Date, 'now').mockReturnValue(now);
    try {
      h.school.recover.mockResolvedValueOnce({ outcome, passwordSubmitted: false });
      await h.controller.initialize();
      await vi.waitFor(() => expect(h.controller.snapshot).toMatchObject({ schoolSyncUnavailable: true, verifying: false }));
      clock.mockReturnValue(now + 29999);
      h.controller.setAppActive(true); await h.controller.checkConnections();
      expect(h.school.recover).toHaveBeenCalledOnce();
      clock.mockReturnValue(now + 30000); await h.controller.checkConnections();
      await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
      expect(h.school.recover).toHaveBeenCalledTimes(2);
    } finally { clock.mockRestore(); }
  });
  test('network failure after a submitted password retries after the cooldown', async () => {
    vi.useFakeTimers();
    const h = await harness();
    h.school.recover.mockResolvedValueOnce({ outcome: 'unavailable', passwordSubmitted: true });
    await h.controller.initialize(); await vi.advanceTimersByTimeAsync(0);
    expect(h.controller.snapshot).toMatchObject({ schoolSyncUnavailable: true, verifying: false, schoolRecoveryStopped: false });
    await h.controller.checkConnections({ force: true });
    expect(h.school.recover).toHaveBeenCalledOnce();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(h.school.recover).toHaveBeenCalledTimes(2);
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  });
  test('a submitted unavailable result survives reinitializing the same account without turning into a password prompt', async () => {
    const h = await harness(); h.school.recover.mockResolvedValue({ outcome: 'unavailable', passwordSubmitted: true });
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot).toMatchObject({ schoolSyncUnavailable: true, verifying: false }));
    await h.controller.initialize();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', schoolSyncUnavailable: true });
    expect(h.school.recover).toHaveBeenCalledOnce();
  });
  test('a temporary server outage cannot replace an earlier native challenge with an unavailable terminal reason', async () => {
    const h = await harness(); h.school.recover.mockResolvedValue({ outcome: 'interaction_required', passwordSubmitted: false });
    await h.controller.initialize(); await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    const original = h.request.getMockImplementation()!;
    h.request.mockImplementation((path, init, token) => path.endsWith('/connections/check') ? Promise.reject({ status: 503 }) : original(path, init, token));
    await h.controller.checkConnections({ force: true });
    expect(h.controller.snapshot.schoolSyncUnavailable).toBe(true);
    h.request.mockImplementation(original); await h.controller.checkConnections({ force: true });
    expect(h.controller.snapshot.schoolSyncUnavailable).not.toBe(true);
    expect(h.school.recover).toHaveBeenCalledOnce();
  });
  test.each(['background', 'cancel', 'manual takeover', 'logout'] as const)('a verified atomic credential write interrupted by %s preserves exactly the authorized identity', async interruption => {
    const h = await harness(); const written = deferred<void>(); const finishWrite = deferred<void>();
    const originalSet = h.storage.set;
    h.storage.set = async value => {
      await originalSet(value);
      if (value.record && JSON.parse(value.record).access_token === 'b'.repeat(43)) { written.resolve(); await finishWrite.promise; }
    };
    h.school.recover.mockResolvedValue({ outcome: 'landed', passwordSubmitted: true });
    await h.controller.initialize(); await written.promise;
    let interruptionDone: Promise<void> | undefined;
    if (interruption === 'background') h.controller.setAppActive(false);
    else if (interruption === 'cancel') interruptionDone = h.controller.cancel();
    else if (interruption === 'manual takeover') interruptionDone = h.controller.start();
    else interruptionDone = h.controller.logout();
    finishWrite.resolve(); await interruptionDone;
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    if (interruption !== 'logout') {
      await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
      expect(h.persisted()).not.toBeNull();
      expect(JSON.parse(h.persisted()!).access_token).toBe('b'.repeat(43));
      if (interruption === 'background') expect(h.controller.snapshot.session?.jw_session).toBe(true);
      expect(h.controller.snapshot.phase).toBe(interruption === 'manual takeover' ? 'opening' : 'ready');
      expect(h.request.mock.calls.some(([path, , token]) => path === '/auth/logout' && token === 'b'.repeat(43))).toBe(false);
    } else {
      expect(h.persisted()).toBeNull(); expect(h.tokens.record).toBeNull();
      expect(h.controller.snapshot.phase).toBe('login');
    }
  });
  test('unknown native failure consumes the attempt and does not leave recovery blocking server checks', async () => {
    const h = await harness(); h.school.recover.mockRejectedValue(new Error('native process lost'));
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot).toMatchObject({ schoolSyncUnavailable: true, verifying: false }));
    await h.controller.checkConnections({ force: true });
    expect(h.school.recover).toHaveBeenCalledOnce();
    expect(h.request.mock.calls.filter(([path]) => path.endsWith('/connections/check'))).toHaveLength(2);
  });
  test('an authorization rate limit is temporary unavailability, not a request to re-enter school credentials', async () => {
    const h = await harness(); const original = h.request.getMockImplementation()!;
    h.request.mockImplementation((path, init, token) => path.endsWith('/authorize')
      ? Promise.reject({ status: 429, code: 'AUTH_RATE_LIMITED' }) : original(path, init, token));
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.controller.snapshot.schoolSyncUnavailable).toBe(true);
    expect(h.tokens.value).toBe('a'.repeat(43));
  });
  test('a different landed identity is refused, its token revoked and the hidden window closed', async () => {
    const h = await harness(); const original = h.request.getMockImplementation()!;
    h.request.mockImplementation((path, init, token) => path.endsWith('/exchange') ? Promise.resolve(bundle('SYNTHETIC_B', true)) : original(path, init, token));
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.error).toContain('账号不一致'));
    await h.controller.checkConnections({ force: true });
    expect(h.tokens.value).toBe('a'.repeat(43));
    expect(h.school.recover).toHaveBeenCalledOnce();
    expect(h.school.close.mock.calls.length).toBeGreaterThan(1);
    expect(h.request).toHaveBeenCalledWith('/auth/logout', expect.anything(), 'b'.repeat(43));
  });
  test('logout during native recovery rejects a late landed result without reviving the old account', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'landed'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValue(native.promise);
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    await h.controller.logout();
    native.resolve({ outcome: 'landed', passwordSubmitted: false });
    await Promise.resolve(); await Promise.resolve();
    expect(h.controller.snapshot.phase).toBe('login');
    expect(h.tokens.record).toBeNull();
    expect(h.request.mock.calls.some(([path]) => path.endsWith('/authorize'))).toBe(false);
  });
});

describe('silent recovery boundaries', () => {
  test.each(['offline', 'generic 503', 'unknown', 'healthy'])('%s does not enter native recovery', async kind => {
    const h = await harness();
    h.request.mockImplementation(async path => {
      if (!path.endsWith('/connections/check')) return session();
      if (kind === 'offline') throw { code: 'NETWORK_ERROR' };
      if (kind === 'generic 503') throw { status: 503, code: 'SERVICE_UNAVAILABLE' };
      if (kind === 'unknown') return { ...session(), connections: { jw: { status: 'unknown', checked_at: 1 } } };
      return session('SYNTHETIC_A', true);
    });
    await h.controller.initialize();
    expect(h.school.recover).not.toHaveBeenCalled();
    expect(h.tokens.value).toBe('a'.repeat(43));
  });
  test('school-specific 503 falls back to the local school WebView', async () => {
    const h = await harness();
    const original = h.request.getMockImplementation()!;
    h.request.mockImplementation((path, init, token) => path.endsWith('/connections/check')
      ? Promise.reject({ status: 503, code: 'SCHOOL_UNAVAILABLE' }) : original(path, init, token));
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
    expect(h.school.recover).toHaveBeenCalledOnce();
  });
  test('startup waits for its preserving close before attempting recovery', async () => {
    const h = await harness(); const preparation = deferred<void>();
    h.school.close.mockReturnValueOnce(preparation.promise);
    const startup = h.controller.initialize();
    await vi.waitFor(() => expect(h.request.mock.calls.some(([p]) => p.endsWith('/connections/check'))).toBe(true));
    expect(h.school.recover).not.toHaveBeenCalled();
    preparation.resolve(); await startup;
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  });
  test('a challenge suppresses more automatic attempts until a healthy school check ends this episode', async () => {
    const h = await harness();
    h.school.recover.mockResolvedValue({ outcome: 'interaction_required', passwordSubmitted: false });
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    await h.controller.checkConnections({ force: true });
    expect(h.school.recover).toHaveBeenCalledOnce();
    h.request.mockResolvedValue(session('SYNTHETIC_A', true)); await h.controller.checkConnections({ force: true });
    h.request.mockResolvedValue(session()); await h.controller.checkConnections({ force: true });
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledTimes(2));
  });
  test('the native success confirmation follows backend verification; a saving/status error retains the login', async () => {
    const h = await harness(); const exchange = deferred<TokenBundle>(); const original = h.request.getMockImplementation()!;
    h.request.mockImplementation((path, init, token) => path.endsWith('/exchange') ? exchange.promise : original(path, init, token));
    h.school.showStatus.mockImplementation(async value => { if (value.state === 'success') throw new Error('native unavailable'); });
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.request.mock.calls.some(([p]) => p.endsWith('/exchange'))).toBe(true));
    expect(h.school.showStatus.mock.calls.some(([v]) => v.verifiedStudentId)).toBe(false);
    exchange.resolve(bundle('SYNTHETIC_A', true));
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.tokens.value).toBe('b'.repeat(43));
    expect(h.school.showStatus).toHaveBeenCalledWith({ state: 'success', message: '✅ 欢迎，合成同学', verifiedStudentId: 'SYNTHETIC_A' });
  });
  test('native close failure after committing the verified token does not erase it', async () => {
    const h = await harness();
    h.school.close.mockResolvedValueOnce().mockRejectedValue(new Error('close unavailable'));
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.tokens.value).toBe('b'.repeat(43));
    expect(h.controller.snapshot.phase).toBe('ready');
    expect(h.request.mock.calls.some(([p]) => p === '/auth/logout')).toBe(false);
  });
  test.each([false, true])('background close preserves the known password-submission flag %s', async submitted => {
    const h = await harness(); const native = deferred<{ outcome: 'not_started' | 'unavailable'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValueOnce(native.promise);
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    h.school.close.mockImplementationOnce(async () => { native.resolve({ outcome: submitted ? 'unavailable' : 'not_started', passwordSubmitted: submitted }); });
    h.controller.setAppActive(false);
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    h.controller.setAppActive(true); await h.controller.checkConnections(); await h.controller.checkConnections({ force: true });
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.school.recover).toHaveBeenCalledTimes(submitted ? 1 : 2);
    expect(h.tokens.value).toBe((submitted ? 'a' : 'b').repeat(43));
  });
  test('manual takeover waits for close and ignores a late automatic result', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'landed'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValue(native.promise);
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    const closing = deferred<void>(); h.school.close.mockReturnValueOnce(closing.promise);
    const manual = h.controller.start();
    expect(h.school.open).not.toHaveBeenCalled();
    closing.resolve(); await manual;
    native.resolve({ outcome: 'landed', passwordSubmitted: false }); await Promise.resolve(); await Promise.resolve();
    expect(h.controller.snapshot.phase).toBe('opening');
    expect(h.school.open).toHaveBeenCalledExactlyOnceWith({ automatic: false, allowAutoSubmit: false, expectedStudentId: 'SYNTHETIC_A' });
    expect(h.request.mock.calls.some(([p]) => p.endsWith('/authorize'))).toBe(false);
    await h.controller.handleLanded({ url: 'https://jw.ustc.edu.cn/home' });
    expect(h.tokens.value).toBe('b'.repeat(43));
  });
  test('manual takeover is single-flight even before the old native recovery closes', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'not_started'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValue(native.promise);
    await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    const closed = deferred<void>(); h.school.close.mockReturnValueOnce(closed.promise);
    const first = h.controller.start(); const repeated = h.controller.start();
    expect(h.school.close).toHaveBeenCalledTimes(2); // startup + one takeover close
    closed.resolve(); native.resolve({ outcome: 'not_started', passwordSubmitted: false });
    await Promise.all([first, repeated]);
    expect(h.school.open).toHaveBeenCalledOnce();
    expect(h.controller.snapshot.phase).toBe('opening');
  });
  test('cancelling a manual takeover cannot retry the old automatic password submission', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'unavailable'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValueOnce(native.promise);
    await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    await h.controller.start();
    native.resolve({ outcome: 'unavailable', passwordSubmitted: true });
    await h.controller.cancel(); await h.controller.checkConnections({ force: true });
    expect(h.school.recover).toHaveBeenCalledOnce();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', schoolSyncUnavailable: true });
  });
  test('a failed preserving close during manual takeover keeps the existing main screen and allows server checks', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'not_started'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValue(native.promise);
    await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    h.school.close.mockRejectedValueOnce(new Error('native close failed'));
    await h.controller.start();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', session: { principal: { id: 'SYNTHETIC_A' } } });
    expect(h.controller.snapshot.schoolLoginError).toBeTruthy();
    expect(h.school.open).not.toHaveBeenCalled();
    await h.controller.checkConnections({ force: true });
    expect(h.request.mock.calls.filter(([path]) => path.endsWith('/connections/check'))).toHaveLength(2);
    native.resolve({ outcome: 'not_started', passwordSubmitted: false });
  });
  test('a fresh initialization rejects late recovery results and does not retry an unknown submission', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'not_started'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValueOnce(native.promise);
    await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    h.school.close.mockResolvedValueOnce(); // close ACK can precede the old Promise callback on the JS bridge
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.tokens.value).toBe('a'.repeat(43));
    expect(h.school.recover).toHaveBeenCalledOnce();
    expect(h.request.mock.calls.filter(([p]) => p.endsWith('/connections/check'))).toHaveLength(2);
    native.resolve({ outcome: 'not_started', passwordSubmitted: false });
  });
  test('manual landing events cannot authorize while the automatic Promise has not completed', async () => {
    const h = await harness(); const native = deferred<{ outcome: 'interaction_required'; passwordSubmitted: boolean }>();
    h.school.recover.mockReturnValue(native.promise);
    await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
    await h.controller.handleLanded({ url: 'https://jw.ustc.edu.cn/home' });
    expect(h.request.mock.calls.some(([p]) => p.endsWith('/authorize'))).toBe(false);
    native.resolve({ outcome: 'interaction_required', passwordSubmitted: false });
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
  });
});


describe('automatic recovery triggers and limits', () => {
  test('missing saved credentials still permits school Cookie reuse and verified recovery', async () => {
    const h = await harness(); h.school.savedAccount.mockResolvedValue({ enabled: false });
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    expect(h.school.recover).toHaveBeenCalledOnce();
    expect(h.tokens.value).toBe('b'.repeat(43));
    expect(h.controller.snapshot.session?.jw_session).toBe(true);
  });
  test('no saved password and no school session asks for interaction without a retry loop', async () => {
    const h = await harness(); h.school.savedAccount.mockResolvedValue({ enabled: false });
    h.school.recover.mockResolvedValue({ outcome: 'interaction_required', passwordSubmitted: false });
    await h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
    await h.controller.schoolDisconnected();
    expect(h.school.recover).toHaveBeenCalledOnce();
    expect(h.controller.snapshot.schoolRecoveryStopped).toBe(true);
    expect(h.tokens.value).toBe('a'.repeat(43));
  });
  test('turning off saved passwords still allows a later Cookie-only recovery', async () => {
    const h = await harness(); const original = h.request.getMockImplementation()!;
    h.request.mockResolvedValue(session('SYNTHETIC_A', true)); await h.controller.initialize();
    await h.controller.disableAutomaticLogin();
    h.school.savedAccount.mockResolvedValue({ enabled: false }); h.request.mockImplementation(original);
    await h.controller.schoolDisconnected();
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
    expect(h.school.recover).toHaveBeenCalledOnce();
  });
  test('manual entry permits saved-password submission once, even after cancelling and reopening', async () => {
    const h = await harness();
    await h.controller.start();
    expect(h.school.open).toHaveBeenLastCalledWith({ automatic: false, allowAutoSubmit: true, expectedStudentId: 'SYNTHETIC_A' });
    await h.controller.cancel(); await h.controller.start();
    expect(h.school.open).toHaveBeenLastCalledWith({ automatic: false, allowAutoSubmit: false, expectedStudentId: 'SYNTHETIC_A' });
  });
  test('offline startup waits, then immediately recovers on network restoration', async () => {
    const h = await harness(); h.controller.setNetworkOnline(false);
    await h.controller.initialize();
    expect(h.school.recover).not.toHaveBeenCalled(); expect(h.request).not.toHaveBeenCalled();
    expect(h.controller.snapshot).toMatchObject({ phase: 'ready', offline: true, verifying: false });
    h.controller.setNetworkOnline(true);
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  });
  test('runtime disconnect bypasses the healthy cache and deduplicates concurrent observers', async () => {
    const h = await harness(); const original = h.request.getMockImplementation()!;
    h.request.mockResolvedValue(session('SYNTHETIC_A', true)); await h.controller.initialize();
    h.request.mockImplementation(original);
    await Promise.all(Array.from({ length: 5 }, () => h.controller.schoolDisconnected()));
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
    expect(h.school.recover).toHaveBeenCalledOnce();
  });
  test('unsubmitted failures back off and can recover after the third failure', async () => {
    vi.useFakeTimers(); const h = await harness();
    for (let i = 0; i < 3; i++) h.school.recover.mockResolvedValueOnce({ outcome: 'unavailable', passwordSubmitted: false });
    await h.controller.initialize(); await vi.advanceTimersByTimeAsync(0);
    expect(h.school.recover).toHaveBeenCalledTimes(1);
    await h.controller.checkConnections({ force: true }); await vi.advanceTimersByTimeAsync(29999);
    expect(h.school.recover).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1); expect(h.school.recover).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(60000); expect(h.school.recover).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(120000);
    expect(h.school.recover).toHaveBeenCalledTimes(4);
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  });
  test('losing network while the school browser is preparing cannot start a native login', async () => {
    const h = await harness(); const preparing = deferred<void>();
    h.school.close.mockReturnValueOnce(preparing.promise);
    const initializing = h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).toBe(true));
    h.controller.setNetworkOnline(false); preparing.resolve(); await initializing;
    expect(h.school.recover).not.toHaveBeenCalled();
    h.controller.setNetworkOnline(true); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
  });
  test('disabling automatic login cancels pending startup before later Cookie-only recovery', async () => {
    const h = await harness(); const preparing = deferred<void>();
    h.school.close.mockReturnValueOnce(preparing.promise);
    const initializing = h.controller.initialize();
    await vi.waitFor(() => expect(h.controller.snapshot.verifying).toBe(true));
    await h.controller.disableAutomaticLogin(); preparing.resolve(); await initializing;
    expect(h.school.forgetSavedAccount).toHaveBeenCalledOnce(); expect(h.school.recover).not.toHaveBeenCalled();
    expect(h.controller.snapshot.phase).toBe('ready'); expect(h.tokens.record).not.toBeNull();
    await h.controller.checkConnections({ force: true });
    await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
    expect(h.school.recover).toHaveBeenCalledOnce();
  });
  test('logout cancels a scheduled retry and late connection events cannot sign in again', async () => {
    vi.useFakeTimers(); const h = await harness(); h.school.recover.mockResolvedValue({ outcome: 'unavailable', passwordSubmitted: false });
    await h.controller.initialize(); await vi.advanceTimersByTimeAsync(0); await h.controller.logout();
    await vi.advanceTimersByTimeAsync(300000); h.controller.setNetworkOnline(false); h.controller.setNetworkOnline(true);
    await h.controller.schoolDisconnected();
    expect(h.school.recover).toHaveBeenCalledOnce(); expect(h.controller.snapshot.phase).toBe('login');
  });
});


test('foreground wake checks immediately even while the healthy cache is still fresh', async () => {
  const h = await harness(); const original = h.request.getMockImplementation()!;
  h.request.mockResolvedValue(session('SYNTHETIC_A', true)); await h.controller.initialize();
  h.controller.setAppActive(false); h.request.mockImplementation(original); h.controller.setAppActive(true);
  await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
});
test('network wake arriving during an old check waits for its single flight then immediately retries', async () => {
  const h = await harness(); const pending = deferred<SessionPayload>(); const original = h.request.getMockImplementation()!;
  h.request.mockImplementationOnce(() => pending.promise);
  const init = h.controller.initialize(); await vi.waitFor(() => expect(h.request).toHaveBeenCalledOnce());
  h.controller.setNetworkOnline(false); h.controller.setNetworkOnline(true); pending.resolve(session()); await init;
  h.request.mockImplementation(original);
  await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  expect(h.school.recover).toHaveBeenCalledOnce();
});
test('a failed startup close can be repaired by the next preserving close', async () => {
  const h = await harness(); h.school.close.mockRejectedValueOnce(new Error('native unavailable'));
  await h.controller.initialize();
  await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  expect(h.school.recover).toHaveBeenCalledOnce();
  expect(h.controller.snapshot.schoolLoginError).toBeUndefined();
});
test('switching between online transports bypasses the recent health check', async () => {
  const h = await harness(); const original = h.request.getMockImplementation()!;
  h.controller.setNetworkOnline(true, 'wifi');
  h.request.mockResolvedValue(session('SYNTHETIC_A', true)); await h.controller.initialize();
  h.request.mockImplementation(original);
  h.controller.setNetworkOnline(true, 'cellular');
  await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
  expect(h.school.recover).toHaveBeenCalledOnce();
});
test('disabling during an exchange rejects late credentials and retains cached identity', async () => {
  const h = await harness(); const response = deferred<TokenBundle>(); const original = h.request.getMockImplementation()!;
  h.request.mockImplementation((path, init, token) => path.endsWith('/exchange') ? response.promise : original(path, init, token));
  await h.controller.initialize(); await vi.waitFor(() => expect(h.request.mock.calls.some(([p]) => p.endsWith('/exchange'))).toBe(true));
  await h.controller.disableAutomaticLogin(); response.resolve(bundle('SYNTHETIC_A', true));
  await vi.waitFor(() => expect(h.request).toHaveBeenCalledWith('/auth/logout', expect.anything(), 'b'.repeat(43)));
  expect(h.tokens.value).toBe('a'.repeat(43)); expect(h.controller.snapshot.phase).toBe('ready');
  h.request.mockImplementation(original);
  await h.controller.checkConnections({ force: true });
  await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledTimes(2));
});
test('offline after an automatic submission wakes server checks without repeating the password', async () => {
  const h = await harness(); const result = deferred<{ outcome: 'unavailable'; passwordSubmitted: boolean }>();
  h.school.recover.mockReturnValue(result.promise);
  await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
  h.controller.setNetworkOnline(false); result.resolve({ outcome: 'unavailable', passwordSubmitted: true });
  await Promise.resolve(); await Promise.resolve(); h.controller.setNetworkOnline(true);
  await vi.waitFor(() => expect(h.request.mock.calls.filter(([p]) => p.endsWith('/connections/check')).length).toBe(2));
  expect(h.school.recover).toHaveBeenCalledOnce(); expect(h.tokens.value).toBe('a'.repeat(43));
});


test('only an explicit challenge stops automatic password recovery', async () => {
  const h = await harness(); h.school.recover.mockResolvedValue({ outcome: 'interaction_required', passwordSubmitted: true });
  await h.controller.initialize();
  await vi.waitFor(() => expect(h.controller.snapshot.verifying).not.toBe(true));
  expect(h.controller.snapshot.schoolRecoveryStopped).toBe(true);
});
test('offline initialization does not renew an expired protected identity', async () => {
  const h = await harness(); h.controller.setNetworkOnline(false);
  const now = Date.now(); const clock = vi.spyOn(Date, 'now').mockReturnValue(now + 31 * 86400_000);
  try {
    await h.controller.initialize();
    expect(h.controller.snapshot.phase).toBe('login'); expect(h.school.recover).not.toHaveBeenCalled();
  } finally { clock.mockRestore(); }
});


test('disabling during atomic token persistence restores the previous record and revokes the new token', async () => {
  const h = await harness(); const written = deferred<void>(); const finish = deferred<void>(); const original = h.storage.set;
  h.storage.set = async value => {
    await original(value);
    if (value.record && JSON.parse(value.record).access_token === 'b'.repeat(43)) { written.resolve(); await finish.promise; }
  };
  await h.controller.initialize(); await written.promise;
  await h.controller.disableAutomaticLogin(); finish.resolve();
  await vi.waitFor(() => expect(h.request).toHaveBeenCalledWith('/auth/logout', expect.anything(), 'b'.repeat(43)));
  expect(h.tokens.value).toBe('a'.repeat(43)); expect(JSON.parse(h.persisted()!).access_token).toBe('a'.repeat(43));
  expect(h.controller.snapshot).toMatchObject({ phase: 'ready', session: { jw_session: false } });
});
test('foreground during native close preserves the wake-up and does not spend an unsubmitted attempt', async () => {
  const h = await harness(); const native = deferred<{ outcome: 'not_started'; passwordSubmitted: boolean }>();
  const closed = deferred<void>(); h.school.recover.mockReturnValueOnce(native.promise);
  await h.controller.initialize(); await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledOnce());
  h.school.close.mockImplementationOnce(async () => { await closed.promise; native.resolve({ outcome: 'not_started', passwordSubmitted: false }); });
  h.controller.setAppActive(false); h.controller.setAppActive(true); closed.resolve();
  await vi.waitFor(() => expect(h.school.recover).toHaveBeenCalledTimes(2));
  await vi.waitFor(() => expect(h.tokens.value).toBe('b'.repeat(43)));
});
