import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { webcrypto } from "node:crypto";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { MobileLoginController, SchoolRecoveryResult } from "../../../mobile/src/login/controller";
import type { SessionPayload } from "../types";
const native = vi.hoisted(() => ({ stored: "a".repeat(43) as string | null, snapshot: null as string|null, online:true, controller: null as MobileLoginController | null,
  recover: undefined as (() => Promise<SchoolRecoveryResult>) | undefined }));
vi.mock("../lib/mobile", async () => {
  const { MobileTokenStore } = await import("../../../mobile/src/login/token");
  return {
    PersonalData: { open: async () => ({ lease: "test", snapshot: native.snapshot }), replace: async () => {}, clear: async () => {} },
    isNativeMobile: () => true, isMobileOnline: () => native.online, mobileApiBase: () => "http://127.0.0.1:8000/api/v1",
    attachMobileLifecycle: async (controller: MobileLoginController) => { native.controller = controller; return () => {}; },
    SchoolLogin: { cleanup: async () => {}, open: async () => {}, close: async () => {}, showStatus: async () => {},
      savedAccount: async () => ({ enabled: true }),
      recover: () => native.recover?.() ?? Promise.resolve({ outcome: 'interaction_required', passwordSubmitted: false }) },
    schoolCookies: { getCookies: async ({ url }: { url: string }) => url.includes("id.ustc.edu.cn") ? { SOURCEID_TGC: "synthetic-sso" } : { SESSION: "synthetic-jw" } },
    mobileTokens: new MobileTokenStore({ get: async () => ({ value: native.stored?.startsWith("{") ? JSON.parse(native.stored).access_token : native.stored, record: native.stored?.startsWith("{") ? native.stored : undefined }), set: async ({ value,record }) => { if(record||value) native.stored = record??value!; }, remove: async () => { native.stored = null; } }),
  };
});
import {usePersonalData} from "../data/PersonalDataProvider";
import {mobileTokens} from "../lib/mobile";
import { authEpoch } from "../lib/authEpoch";
import { SessionProvider, useSession } from "./SessionProvider";
function account(id = "SYNTHETIC_A"): SessionPayload {
  return { principal: { id, auth_mode: "cas", authenticated: true, profile: { id, name: id, major: "测试", grade: "2026" }, is_admin: false, review_namespace: null }, capabilities: { public_chat: true, personal_academic: true, server_history: true, knowledge_review: false, production_publish: false }, csrf_token: "", jw_session: true, jw_identity: { student_id: id, name: id } };
}
function Consumer() {
  const { session, config, error, mobileState, reload, offline } = useSession();
  const {state,refresh}=usePersonalData();
  return <><output data-testid="offline">{String(offline)}</output><output data-testid="young-allowed">{String(state.youngRefreshAllowed)}</output><button onClick={()=>void refresh()}>手动刷新个人数据</button><output data-testid="cached-gpa">{state.resources.overview?.data?.metrics.gpa??"none"}</output><output data-testid="identity">{session?.principal.id ?? "none"}</output><output data-testid="config">{config?.version ?? "none"}</output><output data-testid="error">{error ?? "none"}</output><output data-testid="phase">{mobileState?.phase}</output><button onClick={() => void reload()}>重新检查连接</button></>;
}
const navigate = () => {};
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const config = { environment: "development", auth_mode: "anonymous", version: "test", features: {}, time_budget_seconds: { total: 150 } };
const deferred = <T,>() => { let resolve!: (value: T) => void; const promise = new Promise<T>((yes) => { resolve = yes; }); return { promise, resolve }; };
beforeEach(() => { native.stored = "a".repeat(43); native.controller = null; native.snapshot=null;native.online=true; native.recover=undefined; vi.stubGlobal("crypto", webcrypto); });
afterEach(() => vi.unstubAllGlobals());

function installFetch(options: { config?: () => Response | Promise<Response>; session?: () => Response | Promise<Response> } = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.endsWith("/upgrade")) return new Response("{}", { status: 404 });
    const path = new URL(url).pathname.replace("/api/v1", ""); calls.push(path);
    if (path === "/auth/session") return options.session?.() ?? json(account());
    if (path === "/config/public") return options.config?.() ?? json(config);
    if (path === "/auth/mobile/authorize") return json({ code: "synthetic-code" });
    if (path === "/auth/mobile/exchange") return json({ access_token: "b".repeat(43) });
    if (path.startsWith("/academic/")) return json({ error: { code: "UNAVAILABLE", message: "unavailable" } }, 503);
    return json({});
  });
  return calls;
}

test("native cold start reuses its verified session, fetches public config without prefetching unopened personal resources", async () => {
  const calls = installFetch(); render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
  await waitFor(() => expect(screen.getByTestId("config")).toHaveTextContent("test"));
  await waitFor(() => expect(calls.filter((path) => path.startsWith("/academic/"))).toHaveLength(0));
  expect(screen.getByTestId("identity")).toHaveTextContent("SYNTHETIC_A");
  expect(calls.filter((path) => path === "/auth/session")).toHaveLength(1);
  expect(calls.filter((path) => path === "/config/public")).toHaveLength(1);
  await userEvent.click(screen.getByText("重新检查连接"));
  await waitFor(() => expect(calls.filter((path) => path === "/auth/session")).toHaveLength(2));
  expect(calls.filter((path) => path.startsWith("/academic/"))).toHaveLength(0);
});

test("school exchange performs one session verification, then ready loads public config only", async () => {
  native.stored = null; const calls = installFetch(); render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
  await waitFor(() => expect(screen.getByTestId("phase")).toHaveTextContent("login"));
  await act(async () => { await native.controller!.start(); await native.controller!.handleLanded({ url: "https://jw.ustc.edu.cn/home" }); });
  await waitFor(() => expect(screen.getByTestId("config")).toHaveTextContent("test"));
  await waitFor(() => expect(calls.filter((path) => path.startsWith("/academic/"))).toHaveLength(0));
  expect(screen.getByTestId("identity")).toHaveTextContent("SYNTHETIC_A");
  expect(calls.filter((path) => path === "/auth/session")).toHaveLength(1);
});

test("public config failure keeps the verified identity and explicit retry still verifies the session", async () => {
  let fail = true; const calls = installFetch({ config: () => fail ? json({ error: { code: "UNAVAILABLE", message: "服务暂不可用" } }, 503) : json(config) });
  render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
  await waitFor(() => expect(screen.getByTestId("error")).toHaveTextContent("服务暂不可用"));
  expect(screen.getByTestId("identity")).toHaveTextContent("SYNTHETIC_A"); expect(calls.filter((path) => path === "/auth/session")).toHaveLength(1);
  fail = false; await userEvent.click(screen.getByText("重新检查连接"));
  await waitFor(() => expect(screen.getByTestId("config")).toHaveTextContent("test")); expect(calls.filter((path) => path === "/auth/session")).toHaveLength(2);
});

test.each([200, 401, 503])("late public config status %s from an old account cannot overwrite the new account", async (status) => {
  const old = deferred<Response>(); let configCalls = 0; let id = "SYNTHETIC_A";
  installFetch({ session: () => json(account(id)), config: () => ++configCalls === 1 ? old.promise : json({ ...config, version: "account-b-config" }) });
  render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
  await waitFor(() => expect(configCalls).toBe(1));
  await act(async () => { await native.controller!.logout(); });
  id = "SYNTHETIC_B"; native.stored = "b".repeat(43);
  await act(async () => { await native.controller!.initialize(); });
  await waitFor(() => expect(screen.getByTestId("config")).toHaveTextContent("account-b-config"));
  await act(async () => { old.resolve(status === 200 ? json({ ...config, version: "old-config" }) : json({ error: { code: "OLD_ERROR", message: "old-account-error" } }, status)); });
  expect(screen.getByTestId("identity")).toHaveTextContent("SYNTHETIC_B"); expect(screen.getByTestId("error")).toHaveTextContent("none"); expect(screen.getByTestId("config")).toHaveTextContent("account-b-config");
});

test("401 during config loading expires the active identity and late config cannot restore it", async () => {
  const old = deferred<Response>(); installFetch({ config: () => old.promise });
  render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
  await waitFor(() => expect(screen.getByTestId("identity")).toHaveTextContent("SYNTHETIC_A"));
  await act(async () => { window.dispatchEvent(new CustomEvent("xiaowo:mobile-auth-expired", { detail: { message: "expired" } })); });
  await waitFor(() => expect(screen.getByTestId("phase")).toHaveTextContent("login"));
  await act(async () => { old.resolve(json(config)); });
  expect(screen.getByTestId("identity")).toHaveTextContent("none"); expect(screen.getByTestId("config")).toHaveTextContent("none");
});

test('offline cold start renders protected identity and personal snapshot before any successful request',async()=>{
 const session={...account(),session_version:2 as const,connections:{jw:{status:'connected' as const,checked_at:1},young:{status:'unknown' as const,checked_at:null}}};
 const now=Date.now()/1000;
 await mobileTokens.authenticateBundle({session_version:2,access_token:'a'.repeat(43),refresh_token:'r'.repeat(43),expires_at:now+100,expires_in:100,refresh_expires_at:now+90*86400,refresh_idle_expires_at:now+30*86400,offline_expires_at:now+30*86400,session},'http://127.0.0.1:8000/api/v1');
 const time=new Date().toISOString();native.snapshot=JSON.stringify({schema_version:1,resources:{overview:{fetchedAt:time,data:{schema_version:1,grade_contract_version:2,scope:'account',owner:{student_id:'SYNTHETIC_A'},fetched_at:time,identity:{id:'SYNTHETIC_A',name:'合成同学',major:'测试',grade:'2026'},metrics:{gpa:3.75,completed_credits:20,current_credits:10,grade_count:5},recent_grades:[],source:{kind:'real',label:'教务系统'},limitations:[]}}}});
 native.online=false;const fetcher=vi.fn(async()=>{throw new Error('offline');});vi.stubGlobal('fetch',fetcher);
 render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
 await waitFor(()=>expect(screen.getByTestId('cached-gpa')).toHaveTextContent('3.75'));
 expect(screen.getByTestId('identity')).toHaveTextContent('SYNTHETIC_A');expect(screen.getByTestId('phase')).toHaveTextContent('ready');
 expect(screen.getByTestId('config')).not.toHaveTextContent('none');expect(fetcher).not.toHaveBeenCalled();expect(native.stored).not.toBeNull();
});

test('manual refresh recovers a temporary school-check503 without OS network or foreground events',async()=>{
 native.recover=async()=>({outcome:'unavailable',passwordSubmitted:false});
 const session={...account(),session_version:2 as const,connections:{jw:{status:'connected' as const,checked_at:1},young:{status:'unknown' as const,checked_at:null}}};const now=Date.now()/1000;
 await mobileTokens.authenticateBundle({session_version:2,access_token:'a'.repeat(43),refresh_token:'r'.repeat(43),expires_at:now+100,expires_in:100,refresh_expires_at:now+90*86400,refresh_idle_expires_at:now+30*86400,offline_expires_at:now+30*86400,session},'http://127.0.0.1:8000/api/v1');
 let checks=0,academic=0;
 vi.stubGlobal('fetch',async(url:string)=>{if(url.endsWith('/connections/check'))return ++checks===1?json({error:{code:'SCHOOL_UNAVAILABLE',message:'temporary'}},503):json(session);if(url.endsWith('/mobile/session'))return json(session);if(url.endsWith('/config/public'))return json(config);if(url.includes('/academic/')){academic++;return json({error:{code:'SYNTHETIC',message:'synthetic'}},503);}return json({});});
 render(<SessionProvider onNavigate={navigate}><Consumer/></SessionProvider>);
 await waitFor(()=>expect(screen.getByTestId('error')).toHaveTextContent('暂时无法同步'));
 expect(academic).toBe(0);await userEvent.click(screen.getByRole('button',{name:'手动刷新个人数据'}));
 await waitFor(()=>expect(checks).toBe(2));await waitFor(()=>expect(academic).toBe(5));expect(native.controller!.snapshot.offline).not.toBe(true);
});

async function rememberV2() {
 const session={...account(),session_version:2 as const,connections:{jw:{status:'connected' as const,checked_at:1},young:{status:'unknown' as const,checked_at:null}}};const now=Date.now()/1000;
 await mobileTokens.authenticateBundle({session_version:2,access_token:'a'.repeat(43),refresh_token:'r'.repeat(43),expires_at:now+3600,expires_in:3600,refresh_expires_at:now+90*86400,refresh_idle_expires_at:now+30*86400,offline_expires_at:now+30*86400,session},'http://127.0.0.1:8000/api/v1');return session;
}

test('a manual data refresh during silent recovery keeps the cached identity without a premature verification error', async () => {
  const saved = await rememberV2(); const disconnected = { ...saved, jw_session: false, connections: { ...saved.connections, jw: { status: 'reconnect_required', checked_at: 2 } } };
  const recovery = deferred<SchoolRecoveryResult>(); native.recover = () => recovery.promise;
  let academic = 0;
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.includes('/academic/')) { if (!url.includes('/academic/young')) academic++; return json({ error: { code: 'UNAVAILABLE', message: 'unavailable' } }, 503); }
    return json(url.endsWith('/config/public') ? config : disconnected);
  });
  render(<SessionProvider onNavigate={navigate}><Consumer /></SessionProvider>);
  await waitFor(() => expect(native.controller?.snapshot).toMatchObject({ phase: 'ready', verifying: true, session: { jw_session: false } }));
  await userEvent.click(screen.getByText('手动刷新个人数据'));
  expect(screen.getByTestId('error')).toHaveTextContent('none');
  expect(screen.getByTestId('identity')).toHaveTextContent('SYNTHETIC_A');
  expect(academic).toBe(0);
  await act(async () => recovery.resolve({ outcome: 'interaction_required', passwordSubmitted: false }));
  await waitFor(() => expect(native.controller?.snapshot.verifying).not.toBe(true));
});

test('public config joins pending work and a success survives same-account ready updates until explicit reload',async()=>{
 const session=await rememberV2();const pending=deferred<Response>();let configs=0,checks=0;
 vi.stubGlobal('fetch',async(url:string)=>{if(url.endsWith('/config/public')){configs++;return configs===1?pending.promise:json({...config,version:'reloaded'});}if(url.endsWith('/connections/check'))checks++;return json(session);});
 render(<SessionProvider onNavigate={navigate}><Consumer/></SessionProvider>);
 await waitFor(()=>expect(checks).toBe(1));await act(async()=>{await native.controller!.checkConnections({force:true});});
 expect(configs).toBe(1);await act(async()=>{pending.resolve(json(config));});await waitFor(()=>expect(screen.getByTestId('config')).toHaveTextContent('test'));
 const epoch=authEpoch();await act(async()=>{await native.controller!.checkConnections({force:true});});
 expect(configs).toBe(1);expect(authEpoch()).toBe(epoch);
 await userEvent.click(screen.getByText('重新检查连接'));await waitFor(()=>expect(screen.getByTestId('config')).toHaveTextContent('reloaded'));expect(configs).toBe(2);
});

test('school503 does not report the whole app offline or disable Young refresh',async()=>{
 native.recover=async()=>({outcome:'unavailable',passwordSubmitted:false});
 const session=await rememberV2();
 vi.stubGlobal('fetch',async(url:string)=>url.endsWith('/connections/check')?json({error:{code:'SCHOOL_UNAVAILABLE',message:'school temporarily unavailable'}},503):url.endsWith('/config/public')?json(config):json(session));
 render(<SessionProvider onNavigate={navigate}><Consumer/></SessionProvider>);
 await waitFor(()=>expect(screen.getByTestId('error')).toHaveTextContent('学校暂时无法同步'));
 expect(screen.getByTestId('offline')).toHaveTextContent('false');expect(screen.getByTestId('young-allowed')).toHaveTextContent('true');expect(screen.getByTestId('identity')).toHaveTextContent('SYNTHETIC_A');
});

test('a failed public config is not retried by each startup notification, but explicit reload can recover it',async()=>{
 const session=await rememberV2();const school=deferred<Response>();let configs=0,checks=0;
 vi.stubGlobal('fetch',async(url:string)=>{if(url.endsWith('/config/public'))return ++configs===1?json({error:{code:'CONFIG_UNAVAILABLE',message:'config failed'}},503):json(config);if(url.endsWith('/connections/check'))return ++checks===1?school.promise:json(session);return json(session);});
 render(<SessionProvider onNavigate={navigate}><Consumer/></SessionProvider>);
 await waitFor(()=>expect(native.controller!.snapshot.verifying).toBe(true));await waitFor(()=>expect(configs).toBeGreaterThan(0));
 await waitFor(()=>expect(screen.getByTestId('error')).toHaveTextContent('暂时无法连接服务'));
 await act(async()=>{school.resolve(json(session));});await waitFor(()=>expect(native.controller!.snapshot.verifying).not.toBe(true));
 expect(screen.getByTestId('error')).toHaveTextContent('暂时无法连接服务');
 expect(configs).toBe(1);await userEvent.click(screen.getByText('重新检查连接'));await waitFor(()=>expect(screen.getByTestId('config')).toHaveTextContent('test'));expect(configs).toBe(2);
 expect(screen.getByTestId('error')).toHaveTextContent('none');
});
