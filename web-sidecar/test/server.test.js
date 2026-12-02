import assert from 'node:assert/strict';
import test from 'node:test';
import http from 'node:http';
import { createApp } from '../src/app.js';

const result = { results: [{ title: 'USTC', url: 'https://www.ustc.edu.cn/', snippet: '' }], provider: 'deepseek', truncated: false, tookMs: 1 };
const page = { url: 'https://www.ustc.edu.cn/', finalUrl: 'https://www.ustc.edu.cn/', status: 200, markdown: 'USTC', robots_allowed: true, peer_ip_verified: true, untrusted: true, truncated: false };
async function serve(t, options={}) {
  const app = createApp({ search: async () => result, fetchPage: async () => page, ...options });
  await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
  t.after(() => { app.abort(); app.server.closeAllConnections(); return new Promise(resolve => app.server.close(resolve)); });
  return { ...app, url: `http://127.0.0.1:${app.server.address().port}` };
}
function post(url, path, body, headers={}) { return fetch(url+path, { method:'POST', headers:{'Content-Type':'application/json', ...headers}, body:JSON.stringify(body) }); }

test('health starts unready and never launches paid probes itself', async t => {
  let calls=0;
  const app=await serve(t,{ search:async()=>{ calls++; return result; } });
  for(let i=0;i<3;i++) { const h=await (await fetch(app.url+'/health')).json(); assert.equal(h.ready,false); assert.equal(h.fetch.allow_internal_urls,false); }
  assert.equal(calls,0);
  await app.warmup();
  const h=await (await fetch(app.url+'/health')).json();
  assert.equal(h.ready,true); assert.equal(h.search.provider,'deepseek'); assert.equal(calls,1);
  await app.warmup(); assert.equal(calls,1);
});
test('routes return exact safe contract and record successful verification', async t => {
  const app=await serve(t);
  assert.deepEqual(await (await post(app.url,'/v1/search',{query:'公开查询'})).json(),result);
  assert.deepEqual(await (await post(app.url,'/v1/fetch',{url:'https://www.ustc.edu.cn/'})).json(),page);
  assert.equal((await (await fetch(app.url+'/health')).json()).ready,true);
});
test('rejects browser requests, unknown paths, parameters, media type, malformed JSON and body cap', async t => {
  const app=await serve(t);
  assert.equal((await post(app.url,'/v1/search',{query:'x'},{Origin:'https://evil.example'})).status,403);
  const badHostStatus=await new Promise(resolve=>http.get(app.url+'/health',{headers:{Host:'evil.example'}},r=>{r.resume();resolve(r.statusCode);}));
  assert.equal(badHostStatus,403);
  assert.equal((await post(app.url,'/v1/search',{query:'x',apiKey:'untrusted'})).status,400);
  assert.equal((await post(app.url,'/v1/fetch',null)).status,400);
  assert.equal((await post(app.url,'/missing',{})).status,404);
  assert.equal((await post(app.url,'/v1/search',{query:'x'},{'Content-Type':'text/plain'})).status,415);
  assert.equal((await fetch(app.url+'/v1/search',{method:'POST',headers:{'Content-Type':'application/json'},body:'{'})).status,400);
  assert.equal((await post(app.url,'/v1/search',{query:'x'.repeat(9000)})).status,413);
});
test('errors cannot leak provider details or credentials', async t => {
  const app=await serve(t,{search:async()=>{throw Object.assign(new Error('secret-upstream-body'),{code:'WEB_PROVIDER_ERROR',statusCode:502});}});
  const r=await post(app.url,'/v1/search',{query:'x'}); assert.equal(r.status,502);
  const text=await r.text(); assert.ok(!text.includes('secret')); assert.equal(JSON.parse(text).error.code,'WEB_PROVIDER_ERROR');
});
test('concurrency is bounded and recovers after failure', async t => {
  let release; let started; const entered=new Promise(r=>{started=r;});
  const app=await serve(t,{maxConcurrentSearch:1,search:async()=>{started(); await new Promise(r=>{release=r;}); return result;}});
  const first=post(app.url,'/v1/search',{query:'x'}); await entered;
  assert.equal((await post(app.url,'/v1/search',{query:'y'})).status,429);
  release(); assert.equal((await first).status,200);
});

for (const [name, options, limit] of [['default', {}, 8], ['overridden', {maxConcurrentFetch: 2}, 2]]) {
  test(`the ${name} fetch limit admits ${limit} requests and returns BUSY for the extra request`, async t => {
    const batchSize = limit + 1;
    const release = Promise.withResolvers();
    let arrivals = 0;
    // Hold admitted requests until every request has either entered fetchPage or received a rejection.
    function arrived() {
      if (++arrivals === batchSize) release.resolve();
    }
    const app = await serve(t, {...options, fetchPage: async () => {
      arrived();
      await release.promise;
      return page;
    }});
    const responses = await Promise.all(Array.from({length: batchSize}, async () => {
      const response = await post(app.url, '/v1/fetch', {url: page.url});
      if (!response.ok) arrived();
      return response;
    }));
    assert.equal(responses.filter(response => response.status === 200).length, limit);
    const busy = responses.find(response => response.status === 429);
    assert.ok(busy);
    assert.equal((await busy.json()).error.code, 'BUSY');
  });
}

test('deadline aborts operation and yields sanitized timeout', async t => {
  let aborted=false;
  const app=await serve(t,{searchTimeoutMs:30,search:async(_,{signal})=>new Promise((_,reject)=>signal.addEventListener('abort',()=>{aborted=true;reject(signal.reason);},{once:true}))});
  const r=await post(app.url,'/v1/search',{query:'x'});
  assert.equal(r.status,504); assert.equal(aborted,true);
});
test('policy denials do not mark a verified fetch service down', async t => {
  let deny=false;
  const app=await serve(t,{fetchPage:async()=>{if(deny)throw Object.assign(new Error(),{code:'SSRF_BLOCKED',statusCode:403});return page;}});
  await app.warmup(); deny=true;
  assert.equal((await post(app.url,'/v1/fetch',{url:'http://127.0.0.1/'})).status,403);
  assert.equal((await (await fetch(app.url+'/health')).json()).ready,true);
});

test('a truncated page with complete safety proof verifies fetch health', async t => {
  const app = await serve(t, {fetchPage:async () => ({...page, truncated:true})});
  await app.warmup();
  assert.equal((await (await fetch(app.url+'/health')).json()).fetch.ready, true);
});
