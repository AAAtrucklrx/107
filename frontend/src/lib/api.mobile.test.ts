import { afterEach, beforeEach, expect, test, vi } from "vitest";
const mobile = vi.hoisted(() => ({ native: true, online: true, token: "a".repeat(43), record: null as {owner:string}|null, refresh: vi.fn(async()=>false), clear: vi.fn(async () => {}) }));
vi.mock("./mobile", () => ({
  isNativeMobile: () => mobile.native,
  mobileApiBase: () => "http://127.0.0.1:8000/api/v1",
  isMobileOnline: () => mobile.online,
  mobileTokens: { get value() { return mobile.token; }, get record() { return mobile.record; }, refreshAccess: mobile.refresh, clear: mobile.clear },
}));
import { apiGet, apiMutation, mobileAuthRequest, streamRunEvents } from "./api";

beforeEach(() => { mobile.native = true; mobile.online = true; mobile.record=null;mobile.refresh.mockReset(); mobile.token = "a".repeat(43); mobile.clear.mockReset(); mobile.clear.mockResolvedValue(undefined); });
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

test("mobile GET and mutation use bearer, omit cookies and never put credentials in URL", async () => {
  const requests: Array<{ url: string; init: RequestInit }> = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => { requests.push({ url, init }); return new Response("{}", { status: 200 }); });
  await apiGet("/auth/session");
  await apiMutation("/chat/runs", "browser-csrf", { method: "POST", body: "{}" });
  expect(requests.map((r) => r.url)).toEqual(["http://127.0.0.1:8000/api/v1/auth/session", "http://127.0.0.1:8000/api/v1/chat/runs"]);
  for (const { init } of requests) {
    expect(new Headers(init.headers).get("Authorization")).toBe(`Bearer ${mobile.token}`);
    expect(new Headers(init.headers).has("X-CSRF-Token")).toBe(false);
    expect(init.credentials).toBe("omit");
  }
});
test("mobile SSE stays streaming with bearer and Last-Event-ID", async () => {
  const received: unknown[] = [];
  let headers = new Headers();
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    headers = new Headers(init.headers);
    return new Response(new ReadableStream({ start(controller) { controller.enqueue(new TextEncoder().encode('data: {"id":8,"type":"answer.delta","data":{"delta":"好"}}\n\n')); controller.close(); } }));
  });
  await streamRunEvents("/chat/runs/test/events", { signal: new AbortController().signal, afterEventId: 7, onEvent: (event) => received.push(event) });
  expect(headers.get("Authorization")).toBe(`Bearer ${mobile.token}`);
  expect(headers.get("Last-Event-ID")).toBe("7");
  expect(received).toEqual([{ id: 8, type: "answer.delta", data: { delta: "好" } }]);
});
test("web requests keep relative URLs and cookie/CSRF behavior", async () => {
  mobile.native = false;
  const fetcher = vi.fn(async (_url: string, _init: RequestInit) => new Response("{}"));
  vi.stubGlobal("fetch", fetcher);
  await apiMutation("/auth/logout", "csrf", { method: "POST", body: "{}" });
  expect(fetcher).toHaveBeenCalledWith("/api/v1/auth/logout", expect.objectContaining({ credentials: "include" }));
  const init = fetcher.mock.calls[0][1] as RequestInit;
  expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("csrf");
  expect(new Headers(init.headers).has("Authorization")).toBe(false);
});
test("offline errors are friendly and preserve credentials", async () => {
  mobile.online = false;
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  await expect(apiGet("/auth/session")).rejects.toMatchObject({ code: "OFFLINE", message: expect.stringMatching(/离线/) });
  expect(fetcher).not.toHaveBeenCalled();
  expect(mobile.clear).not.toHaveBeenCalled();
});
test("401 clears the active bearer and emits reauthentication without fallback cookies", async () => {
  const expired = vi.fn(); window.addEventListener("xiaowo:mobile-auth-expired", expired);
  vi.stubGlobal("fetch", async () => new Response('{"error":{"code":"AUTH_REQUIRED","message":"登录凭据已失效，请重新登录。"}}', { status: 401 }));
  await expect(apiGet("/auth/session")).rejects.toMatchObject({ status: 401, message: expect.stringMatching(/重新登录/) });
  expect(mobile.clear).toHaveBeenCalledOnce();
  expect(expired).toHaveBeenCalledOnce();
  window.removeEventListener("xiaowo:mobile-auth-expired", expired);
});
test("a personal-data 401 preserves the server login explanation", async () => {
  const received: string[] = [];
  const expired = (event: Event) => { received.push((event as CustomEvent<{ message: string }>).detail?.message); };
  window.addEventListener("xiaowo:mobile-auth-expired", expired);
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ error: { code: "AUTH_REQUIRED", message: "个人学业问题需要先登录。" } }), { status: 401 }));
  await expect(apiMutation("/chat/runs", "", { method: "POST", body: "{}" })).rejects.toMatchObject({ message: "个人学业问题需要先登录。" });
  expect(received).toEqual(["个人学业问题需要先登录。"]);
  window.removeEventListener("xiaowo:mobile-auth-expired", expired);
});
test("401 invalidation is announced before a slow secure clear can race a new login", async () => {
  let finish!: () => void;
  const cleared = new Promise<void>((resolve) => { finish = resolve; });
  mobile.clear.mockImplementation(() => cleared);
  const observed: string[] = [];
  const expired = () => { observed.push(mobile.token); };
  window.addEventListener("xiaowo:mobile-auth-expired", expired);
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 401 }));
  const result = expect(apiGet("/auth/session")).rejects.toMatchObject({ status: 401 });
  await vi.waitFor(() => expect(mobile.clear).toHaveBeenCalledOnce());
  mobile.token = "new-session";
  finish();
  await result;
  expect(observed).toEqual(["a".repeat(43)]);
  window.removeEventListener("xiaowo:mobile-auth-expired", expired);
});
test("network failure and request timeout do not discard the saved login", async () => {
  vi.stubGlobal("fetch", async () => { throw new TypeError("Failed to fetch"); });
  await expect(apiGet("/auth/session")).rejects.toMatchObject({ code: "NETWORK_ERROR", message: expect.stringMatching(/网络|连接/) });
  vi.useFakeTimers();
  vi.stubGlobal("fetch", (_url: string, init: RequestInit) => new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))));
  const request = expect(apiGet("/auth/session")).rejects.toMatchObject({ code: "REQUEST_TIMEOUT", message: expect.stringMatching(/超时/) });
  await vi.advanceTimersByTimeAsync(30001);
  await request;
  expect(mobile.clear).not.toHaveBeenCalled();
});

test("web 401 invalidates the verified session once, including chat requests", async () => {
  mobile.native = false;
  const expired = vi.fn(); window.addEventListener("xiaowo:session-expired", expired);
  vi.stubGlobal("fetch", async () => new Response("{}", { status: 401 }));
  await expect(apiGet("/conversations")).rejects.toMatchObject({ status: 401 });
  expect(expired).toHaveBeenCalledOnce(); window.removeEventListener("xiaowo:session-expired", expired);
});

test("late web 401 cannot clear an identity validated after dispatch", async () => {
  mobile.native = false;
  const { advanceAuthEpoch } = await import("./authEpoch");
  const expired = vi.fn(); window.addEventListener("xiaowo:session-expired", expired);
  let finish!: (value: Response) => void;
  vi.stubGlobal("fetch", () => new Promise<Response>((resolve) => { finish = resolve; }));
  const pending = expect(apiGet("/conversations")).rejects.toMatchObject({ status: 401 });
  advanceAuthEpoch(); finish(new Response("{}", { status: 401 })); await pending;
  expect(expired).not.toHaveBeenCalled(); window.removeEventListener("xiaowo:session-expired", expired);
});

test('an expired v2 access token rotates and retries the API with its new bearer',async()=>{
 mobile.record={owner:'owner-a'};mobile.refresh.mockImplementation(async()=>{mobile.token='b'.repeat(43);return true;});
 const calls:string[]=[];vi.stubGlobal('fetch',async(_url:string,init:RequestInit)=>{const token=new Headers(init.headers).get('Authorization')!;calls.push(token);return token===`Bearer ${'a'.repeat(43)}`?new Response('{}',{status:401}):new Response('{"ok":true}');});
 expect(await apiGet('/academic/overview')).toEqual({ok:true});expect(calls).toEqual([`Bearer ${'a'.repeat(43)}`,`Bearer ${'b'.repeat(43)}`]);expect(mobile.clear).not.toHaveBeenCalled();
});
test('late 401 from another account does not refresh or erase the new account',async()=>{
 mobile.record={owner:'owner-a'};let finish!:(r:Response)=>void;vi.stubGlobal('fetch',()=>new Promise<Response>(resolve=>finish=resolve));
 const pending=expect(apiGet('/academic/overview')).rejects.toMatchObject({status:401});mobile.record={owner:'owner-b'};mobile.token='b'.repeat(43);finish(new Response('{}',{status:401}));await pending;
 expect(mobile.refresh).not.toHaveBeenCalled();expect(mobile.clear).not.toHaveBeenCalled();
});
test('a school reconnect response leaves the App token intact',async()=>{
 mobile.record={owner:'owner-a'};vi.stubGlobal('fetch',async()=>new Response('{"error":{"code":"YOUNG_AUTH_REQUIRED","message":"请重新连接学校账号"}}',{status:409}));
 await expect(apiGet('/academic/young')).rejects.toMatchObject({status:409});expect(mobile.refresh).not.toHaveBeenCalled();expect(mobile.clear).not.toHaveBeenCalled();
});


test.each([401, 409])('school expiry %s notifies recovery without erasing app identity', async status => {
  mobile.record = { owner: 'owner-a' };
  const observed = vi.fn(); window.addEventListener('xiaowo:school-disconnected', observed);
  try {
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ error: { code: 'SCHOOL_SESSION_EXPIRED', message: '学校未连接' } }), { status }));
    await expect(apiGet('/academic/overview')).rejects.toMatchObject({ code: 'SCHOOL_SESSION_EXPIRED', status: 409 });
    expect(observed).toHaveBeenCalledOnce(); expect(mobile.clear).not.toHaveBeenCalled(); expect(mobile.refresh).not.toHaveBeenCalled();
  } finally { window.removeEventListener('xiaowo:school-disconnected', observed); }
});
test.each(['old-owner', 'network'])('%s response does not trigger school credential recovery', async kind => {
  mobile.record = { owner: 'owner-a' }; const observed = vi.fn(); window.addEventListener('xiaowo:school-disconnected', observed);
  let finish!: (r: Response) => void; vi.stubGlobal('fetch', () => new Promise<Response>(resolve => { finish = resolve; }));
  try {
    const pending = expect(apiGet('/academic/overview')).rejects.toBeDefined();
    if (kind === 'old-owner') { mobile.record = { owner: 'owner-b' }; mobile.token = 'b'.repeat(43); }
    finish(new Response(JSON.stringify({ error: { code: kind === 'network' ? 'SCHOOL_UNAVAILABLE' : 'SCHOOL_SESSION_EXPIRED' } }), { status: kind === 'network' ? 503 : 409 }));
    await pending; expect(observed).not.toHaveBeenCalled();
  } finally { window.removeEventListener('xiaowo:school-disconnected', observed); }
});


test('school-error normalization does not change the explicit authentication API contract', async () => {
  mobile.record = { owner: 'owner-a' };
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ error: { code: 'SCHOOL_SESSION_EXPIRED', message: 'expired' } }), { status: 401 }));
  await expect(mobileAuthRequest('/auth/mobile/session', {}, mobile.token)).rejects.toMatchObject({ status: 401 });
  expect(mobile.clear).not.toHaveBeenCalled();
});
test('legacy credentials still expire when school authentication expires', async () => {
  mobile.record = null;
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ error: { code: 'SCHOOL_SESSION_EXPIRED', message: 'expired' } }), { status: 401 }));
  await expect(apiGet('/academic/overview')).rejects.toMatchObject({ status: 401 });
  expect(mobile.clear).toHaveBeenCalledOnce();
});

test("SSE waits through a 60-second idle period before timing out at 65 seconds", async () => {
  vi.useFakeTimers();
  let signal!: AbortSignal;
  vi.stubGlobal("fetch", (_url: string, init: RequestInit) => {
    signal = init.signal!;
    return new Promise((_resolve, reject) => signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
  });
  const stream = expect(streamRunEvents("/chat/runs/test/events", {
    signal: new AbortController().signal, onEvent: () => {},
  })).rejects.toMatchObject({ code: "REQUEST_TIMEOUT" });
  await vi.advanceTimersByTimeAsync(60000);
  expect(signal.aborted).toBe(false);
  await vi.advanceTimersByTimeAsync(5001);
  await stream;
});
