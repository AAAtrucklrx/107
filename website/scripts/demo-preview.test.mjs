import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer, request } from 'node:http';
import { demoMiddleware } from './demo-server.mjs';

async function withServer(run) {
  const handler = demoMiddleware();
  const server = createServer((req,res) => handler(req,res,() => { res.statusCode=418;res.end('fallthrough'); }));
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  try { await run(`http://127.0.0.1:${server.address().port}`); }
  finally { server.closeAllConnections(); await new Promise(resolve=>server.close(resolve)); }
}
test('unknown API is closed rather than forwarded',async()=>withServer(async origin=>{
  const response=await fetch(`${origin}/api/v1/auth/school-secret`);
  assert.equal(response.status,404);assert.equal((await response.json()).error.code,'DEMO_ONLY');
}));
test('Host outside loopback cannot reach demo APIs',async()=>withServer(async origin=>{
  const status=await new Promise((resolve,reject)=>{const req=request(`${origin}/api/v1/auth/session`,{headers:{host:'example.com'}},res=>{res.resume();resolve(res.statusCode);});req.on('error',reject);req.end();});
  assert.equal(status,403);
}));
test('synthetic identity and fixed sources are served; no credential required',async()=>withServer(async origin=>{
  const response=await fetch(`${origin}/api/v1/auth/session`);assert.equal(response.status,200);
  const data=await response.json(); assert.equal(data.principal.id,'DEMO-2026-0001');assert.equal(data.principal.auth_mode,'demo');
  const academic=await (await fetch(`${origin}/api/v1/academic/overview`)).json();
  assert.equal(academic.source.demo,true);assert.equal(academic.identity.name,'小蛙同学（演示）');
}));
test('chat streams a synthetic fixture; arbitrary mutation remains blocked',async()=>withServer(async origin=>{
  const run=await (await fetch(`${origin}/api/v1/chat/runs?demoView=chat-table`,{method:'POST',body:'{}'})).json();
  const stream=await fetch(`${origin}/api/v1${run.events_url}`);const text=await stream.text();
  assert.match(text,/answer.completed/);assert.match(text,/演示数据/);assert.match(text,/structured/);
  const response=await fetch(`${origin}/api/v1/auth/logout`,{method:'POST'});assert.equal(response.status,405);
}));
test('catalog provides 25 views and browser policy blocks remote destinations',async()=>withServer(async origin=>{
  const response=await fetch(`${origin}/__demo/catalog`);const data=await response.json();assert.equal(data.views.length,25);
  assert.match(response.headers.get('content-security-policy'),/connect-src 'self'/);
  const blocked=await fetch(`${origin}/__demo/blocked`);assert.equal(blocked.status,403);
}));
test('chat-continue streams truncated metadata for continue-generation UI',async()=>withServer(async origin=>{
  const run=await (await fetch(`${origin}/api/v1/chat/runs?demoView=chat-continue`,{method:'POST',body:'{}'})).json();
  const text=await (await fetch(`${origin}/api/v1${run.events_url}`)).text();
  assert.match(text,/"truncated":true/);assert.match(text,/"terminal_reason":"MAX_TOKENS"/);
}));
test('activity module codes match the App five-education filter contract',async()=>withServer(async origin=>{
  const data=await (await fetch(`${origin}/api/v1/campus/activities`)).json();
  assert.deepEqual(data.items.map(item=>item.module),['z','z','d','t','m','l']);
}));
test('academic fixture metrics and program totals agree with displayed records',async()=>withServer(async origin=>{
  const overview=await (await fetch(`${origin}/api/v1/academic/overview`)).json();
  assert.equal(overview.metrics.gpa,3.92);assert.equal(overview.metrics.weighted_score,90.42);
  const program=await (await fetch(`${origin}/api/v1/academic/program`)).json();
  assert.equal(program.progress.credits_taken,19);
  assert.equal(program.program.courses.reduce((sum,c)=>sum+c.credit,0),108);
  assert.ok(program.program.courses.every(c=>typeof c.name==='string'&&c.name.length>0&&typeof c.credit==='number'));
  assert.deepEqual(program.program.modules.map(m=>program.program.courses.filter(c=>c.category===m.category).length),[12,16,8]);
}));
