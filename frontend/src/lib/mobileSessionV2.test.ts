import { describe, expect, test, vi } from 'vitest';
import { webcrypto } from 'node:crypto';
import { MobileTokenStore, type CredentialRecord, type SecureTokenBridge } from '../../../mobile/src/login/token';
import { MobileLoginController } from '../../../mobile/src/login/controller';
import type { SessionPayload } from '../types';
vi.stubGlobal('crypto', webcrypto);
const BASE='https://service.example/api/v1';
const A='a'.repeat(43), R='r'.repeat(43), B='b'.repeat(43), S='s'.repeat(43);
const session:SessionPayload={session_version:2,principal:{id:'SYNTHETIC_A',auth_mode:'cas',authenticated:true,profile:{id:'SYNTHETIC_A',name:'测试同学',major:'测试',grade:'2026'},is_admin:false,review_namespace:null},capabilities:{public_chat:true,server_history:true,personal_academic:true,knowledge_review:false,production_publish:false},csrf_token:'',jw_session:true,jw_identity:{student_id:'SYNTHETIC_A',name:'测试同学'},connections:{jw:{status:'connected',checked_at:1},young:{status:'unknown',checked_at:null}}};
const bundle=()=>({session_version:2 as const,access_token:A,refresh_token:R,expires_at:Date.now()/1000+100,expires_in:100,refresh_expires_at:Date.now()/1000+90*86400,refresh_idle_expires_at:Date.now()/1000+30*86400,offline_expires_at:Date.now()/1000+30*86400,session});
function nativeStore(){let stored:string|null=null;const native:SecureTokenBridge={get:async()=>({value:stored?.startsWith('{')?JSON.parse(stored).access_token:stored,record:stored?.startsWith('{')?stored:undefined}),set:async({value,record})=>{stored=record??value??null;},remove:async()=>{stored=null;}};return {native,read:()=>stored};}
function harness(){const native=nativeStore();const tokens=new MobileTokenStore(native.native);const request=vi.fn(async(_path:string,_init?:RequestInit,_token?:string|null)=>session as unknown);const school={open:vi.fn(async()=>{}),close:vi.fn(async()=>{}),cleanup:vi.fn(async()=>{}),showStatus:vi.fn(async()=>{})};const controller=new MobileLoginController({tokens,school,cookies:{getCookies:async()=>({})},request:request as never,apiBase:BASE});return {tokens,controller,request,school,...native};}

describe('v2 protected account and rotation',()=>{
 test('persists access+refresh+owner+descriptor atomically and restores same account',async()=>{const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);const saved=JSON.parse(h.read()!) as CredentialRecord;expect(saved.access_token).toBe(A);expect(saved.refresh_token).toBe(R);expect(saved.owner).toMatch(/^[a-f0-9]{64}$/);const restored=new MobileTokenStore(h.native);await restored.restore(BASE);expect(restored.record?.session.principal.id).toBe('SYNTHETIC_A');expect(restored.value).toBe(A);});
 test('offline startup immediately publishes protected cached account and keeps credentials on network failure',async()=>{const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);h.request.mockRejectedValue(Object.assign(new Error('offline'), { code: 'NETWORK_ERROR', status: 0 }));await h.controller.initialize();expect(h.controller.snapshot.phase).toBe('ready');expect(h.controller.snapshot.session?.principal.id).toBe('SYNTHETIC_A');expect(h.controller.snapshot.offline).toBe(true);expect(h.tokens.record?.refresh_token).toBe(R);});
 test('school expiry does not erase app identity or credentials',async()=>{const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);h.request.mockResolvedValue({...session,jw_session:false,connections:{jw:{status:'reconnect_required',checked_at:2},young:{status:'reconnect_required',checked_at:2}}});await h.controller.initialize();expect(h.controller.snapshot.phase).toBe('ready');expect(h.controller.snapshot.session?.jw_session).toBe(false);expect(h.tokens.value).toBe(A);});
 test('rotation request is durably recorded before network, and lost response retries same request after restart',async()=>{const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);h.request.mockImplementation(async()=>{expect(JSON.parse(h.read()!).pending_request.request_id).toBeTruthy();throw new Error('response lost');});await expect(h.controller.refreshAccess()).rejects.toThrow();const pending=JSON.parse(h.read()!).pending_request.request_id;const restored=new MobileTokenStore(h.native);await restored.restore(BASE);const request=vi.fn(async(_path:string,_init?:RequestInit,_token?:string|null)=>({...bundle(),access_token:B,refresh_token:S}));const c=new MobileLoginController({tokens:restored,school:{open:async()=>{},close:async()=>{},cleanup:async()=>{},showStatus:async()=>{}},cookies:{getCookies:async()=>({})},apiBase:BASE,request:request as never});await c.refreshAccess();expect(JSON.parse(String(request.mock.calls[0][1]?.body)).request_id).toBe(pending);expect(restored.value).toBe(B);expect(restored.record?.pending_request).toBeUndefined();});
 test('logout while a refresh is in flight rejects late credential restoration',async()=>{const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);let finish!:(v:unknown)=>void;h.request.mockImplementation(async(path)=>path.endsWith('/refresh')?new Promise(resolve=>finish=resolve):{});const rotate=h.controller.refreshAccess();await vi.waitFor(()=>expect(finish).toBeTypeOf('function'));await h.controller.logout();finish({...bundle(),access_token:B,refresh_token:S});await rotate;expect(h.tokens.value).toBeNull();expect(h.read()).toBeNull();});
 test('another API origin cannot restore this protected cached account',async()=>{const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);await expect(h.tokens.restore('https://other.example/api/v1')).rejects.toThrow();expect(h.tokens.record).toBeNull();expect(h.read()).toBeNull();});
});

test('concurrent refresh callers join one durable rotation and publish only the new pair',async()=>{
 const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);let finish!:(v:unknown)=>void;
 h.request.mockImplementation(()=>new Promise(resolve=>finish=resolve));
 const first=h.controller.refreshAccess(),second=h.controller.refreshAccess();
 await vi.waitFor(()=>expect(finish).toBeTypeOf('function'));expect(h.request).toHaveBeenCalledTimes(1);
 finish({...bundle(),access_token:B,refresh_token:S});expect(await Promise.all([first,second])).toEqual([true,true]);
 expect(h.tokens.record).toMatchObject({access_token:B,refresh_token:S});
});
test('explicit refresh revocation erases local credentials and account, unlike a 503',async()=>{
 const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);h.request.mockRejectedValue({status:503});
 await expect(h.controller.refreshAccess()).rejects.toMatchObject({status:503});expect(h.tokens.record).not.toBeNull();
 h.request.mockRejectedValue({status:401});await expect(h.controller.refreshAccess()).rejects.toMatchObject({status:401});
 expect(h.tokens.record).toBeNull();expect(h.read()).toBeNull();expect(h.controller.snapshot.phase).toBe('login');
});
test('a failed atomic rotated-pair write keeps the durable old request for process recovery',async()=>{
 const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);const nativeSet=h.native.set;
 h.native.set=async value=>{if(value.record&&JSON.parse(value.record).access_token===B)throw new Error('disk unavailable');return nativeSet(value);};
 h.request.mockResolvedValue({...bundle(),access_token:B,refresh_token:S});
 await expect(h.controller.refreshAccess()).rejects.toThrow('disk unavailable');
 const pending=JSON.parse(h.read()!).pending_request.request_id;h.native.set=nativeSet;
 const recovered=new MobileTokenStore(h.native);await recovered.restore(BASE);
 expect(recovered.record?.pending_request?.request_id).toBe(pending);expect(recovered.value).toBe(A);
});
test('legacy upgrade lost response preserves its idempotency request across restart',async()=>{
 const h=harness();await h.tokens.authenticate(A);h.request.mockRejectedValue(new Error('lost'));
 await h.controller.initialize();const saved=JSON.parse(h.read()!);expect(saved.schema_version).toBe(1);
 const pending=saved.pending_request.request_id;h.request.mockResolvedValue(bundle());await h.controller.initialize();
 expect(JSON.parse(String(h.request.mock.calls.at(-1)?.[1]?.body)).request_id).toBe(pending);
 expect(h.tokens.record?.session_version).toBe(2);
});

describe('bounded school connection restoration', () => {
 test('check401 renews the device token once and replays with the replacement token',async()=>{
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  h.request.mockImplementation(async(path,_init,token)=>{
   if(path.endsWith('/refresh'))return {...bundle(),access_token:B,refresh_token:S};
   if(path.endsWith('/connections/check')&&token===A)throw {status:401,code:'AUTH_REQUIRED'};
   return session;
  });
  await h.controller.initialize();expect(h.controller.snapshot.phase).toBe('ready');expect(h.tokens.value).toBe(B);
  expect(h.request.mock.calls.map(([path,,token])=>[path,token])).toEqual([
   ['/auth/mobile/session',A],['/auth/mobile/connections/check',A],['/auth/mobile/refresh',null],['/auth/mobile/connections/check',B],
  ]);
 });
 test('check401 reuses an access token rotated concurrently without another renewal',async()=>{
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  h.request.mockImplementation(async(path,_init,token)=>{
   if(path.endsWith('/connections/check')&&token===A){await h.tokens.authenticateBundle({...bundle(),access_token:B,refresh_token:S},BASE);throw {status:401};}
   return session;
  });
  await h.controller.initialize();expect(h.controller.snapshot.phase).toBe('ready');expect(h.tokens.value).toBe(B);
  expect(h.request.mock.calls.filter(([path])=>path.endsWith('/refresh'))).toHaveLength(0);
  expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check')).map(([,,token])=>token)).toEqual([A,B]);
 });
 test.each([503,401])('check401 followed by refresh %s preserves identity unless renewal confirms revocation',async(status)=>{
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  h.request.mockImplementation(async path=>{if(path.endsWith('/refresh'))throw {status};if(path.endsWith('/connections/check'))throw {status:401};return session;});
  await h.controller.initialize();expect(h.request.mock.calls.filter(([path])=>path.endsWith('/refresh'))).toHaveLength(1);
  expect(h.controller.snapshot.phase).toBe(status===401?'login':'ready');expect(h.tokens.value).toBe(status===401?null:A);
  expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(1);
 });
 test('check401 after a successful renewal is not retried indefinitely and expires the device session',async()=>{
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  h.request.mockImplementation(async path=>{if(path.endsWith('/refresh'))return {...bundle(),access_token:B,refresh_token:S};if(path.endsWith('/connections/check'))throw {status:401};return session;});
  await h.controller.initialize();expect(h.controller.snapshot.phase).toBe('login');expect(h.tokens.value).toBeNull();
  expect(h.request.mock.calls.filter(([path])=>path.endsWith('/refresh'))).toHaveLength(1);expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(2);
 });
 test('metadata and school checking share a single device-renewal budget',async()=>{
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  h.request.mockImplementation(async(path,_init,token)=>{if(path.endsWith('/refresh'))return {...bundle(),access_token:B,refresh_token:S};if(token===A||path.endsWith('/connections/check'))throw {status:401};return session;});
  await h.controller.initialize();expect(h.controller.snapshot.phase).toBe('login');expect(h.tokens.value).toBeNull();
  expect(h.request.mock.calls.filter(([path])=>path.endsWith('/refresh'))).toHaveLength(1);
 });
 test('foreground events reuse successful checks for five minutes and manual checks bypass cooldown', async () => {
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  const now=Date.now();const clock=vi.spyOn(Date,'now').mockReturnValue(now);
  try {
   await h.controller.initialize();await h.controller.checkConnections();clock.mockReturnValue(now+299999);await h.controller.checkConnections();
   expect(h.request.mock.calls.map(([path])=>path)).toEqual(['/auth/mobile/session','/auth/mobile/connections/check']);
   await h.controller.checkConnections({force:true});expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(2);
   clock.mockReturnValue(now+600000);await h.controller.checkConnections();expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(3);
  } finally {clock.mockRestore();}
 });
 test('school503 retains online identity and suppresses event retries for thirty seconds',async()=>{
  const h=harness();await h.tokens.authenticateBundle({...bundle(),expires_at:Date.now()/1000+3600},BASE);
  h.request.mockImplementation(async path=>{if(path.endsWith('/connections/check'))throw {status:503,code:'SCHOOL_UNAVAILABLE'};return session;});
  const now=Date.now();const clock=vi.spyOn(Date,'now').mockReturnValue(now);
  try {
   await h.controller.initialize();expect(h.controller.snapshot).toMatchObject({phase:'ready',schoolSyncUnavailable:true});expect(h.controller.snapshot.offline).not.toBe(true);expect(h.tokens.value).toBe(A);
   clock.mockReturnValue(now+29999);await h.controller.checkConnections();expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(1);
   clock.mockReturnValue(now+30000);await h.controller.checkConnections();expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(2);
  } finally {clock.mockRestore();}
 });
 test('access renewal is allowed inside the school cooldown without another school request',async()=>{
  const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);const now=Date.now();const clock=vi.spyOn(Date,'now').mockReturnValue(now);
  try {
   await h.controller.initialize();h.request.mockImplementation(async path=>path.endsWith('/refresh')?{...bundle(),access_token:B,refresh_token:S,expires_at:Date.now()/1000+3600}:session);
   clock.mockReturnValue(now+80000);await h.controller.checkConnections();expect(h.tokens.value).toBe(B);
   expect(h.request.mock.calls.filter(([path])=>path.endsWith('/refresh'))).toHaveLength(1);expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(1);
  } finally {clock.mockRestore();}
 });
 test('chat waits only for an existing check, can cancel and joins a forced check',async()=>{
  const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);let finish!:(v:unknown)=>void;
  h.request.mockImplementation(async path=>path.endsWith('/connections/check')?new Promise(resolve=>finish=resolve):session);
  const startup=h.controller.initialize();await vi.waitFor(()=>expect(finish).toBeTypeOf('function'));
  const manual=h.controller.checkConnections({force:true});const abort=new AbortController();const cancelled=h.controller.waitForConnectionCheck(abort.signal);
  abort.abort();await expect(cancelled).rejects.toMatchObject({name:'AbortError'});
  let sent=false;const waiting=h.controller.waitForConnectionCheck().then(()=>{sent=true;});await Promise.resolve();expect(sent).toBe(false);
  finish(session);await Promise.all([startup,manual,waiting]);expect(sent).toBe(true);
  const before=h.request.mock.calls.length;await h.controller.waitForConnectionCheck();expect(h.request.mock.calls).toHaveLength(before);
  expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(1);
 });
 test('late WebView preparation failure becomes visible after ready without dropping identity',async()=>{
  const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);let fail!:(error:unknown)=>void;
  h.school.close.mockImplementation(()=>new Promise<void>((_,reject)=>{fail=reject;}));
  const observed:string[]=[];h.controller.subscribe(()=>{if(h.controller.snapshot.schoolLoginError)observed.push(h.controller.snapshot.schoolLoginError);});
  const startup=h.controller.initialize();await vi.waitFor(()=>expect(h.controller.snapshot).toMatchObject({phase:'ready'}));
  await vi.waitFor(()=>expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(1));
  await vi.waitFor(()=>expect(h.controller.snapshot.verifying).not.toBe(true));fail({code:'WEBVIEW_UPDATE_REQUIRED'});await startup;
  expect(observed.some(value=>value.includes('WebView'))).toBe(true);expect(h.controller.snapshot.phase).toBe('ready');expect(h.tokens.value).toBe(A);
 });
 test('a new login lifecycle clears the previous check cooldown',async()=>{
  const h=harness();await h.tokens.authenticateBundle(bundle(),BASE);await h.controller.initialize();await h.controller.logout();
  await h.tokens.authenticateBundle(bundle(),BASE);await h.controller.initialize();expect(h.request.mock.calls.filter(([path])=>path.endsWith('/connections/check'))).toHaveLength(2);
 });
});
