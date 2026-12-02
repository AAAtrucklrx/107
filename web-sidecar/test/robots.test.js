import test from 'node:test';
import assert from 'node:assert/strict';
import { createFetcher } from '../src/fetch.js';

function fixture(body, status=200, type='text/plain') {
  let pages=0;
  const fetchPage=createFetcher({request:async url=>({
    response: url.pathname==='/robots.txt' ? new Response(body,{status,headers:{'content-type':type}}) : (pages++,new Response('Public',{headers:{'content-type':'text/plain'}})),
    close:async()=>{},peerIpVerified:true,
  })});
  return {fetchPage,pages:()=>pages};
}

test('robots errors, invalid text and oversize never grant permission', async () => {
  for (const [body,status,type] of [['',503,'text/plain'],['',401,'text/plain'],['<html>login</html>',200,'text/html'],['<html>login</html>',200,'text/plain'],['x'.repeat(65537),200,'text/plain'],[new Uint8Array([255]),200,'text/plain']]) {
    const item=fixture(body,status,type);
    await assert.rejects(item.fetchPage({url:'https://example.com/page'}),{code:'ROBOTS_DISALLOWED'});
    assert.equal(item.pages(),0);
  }
});

test('robots wildcard, encoded paths, longest allow and product group are enforced', async () => {
  const rules='User-agent: *\nDisallow: /\n\nUser-agent: Xiaowa\nDisallow: /private\nAllow: /private/public\nDisallow: /*.pdf$\n';
  for (const [path,allowed] of [['/index',true],['/%70rivate',false],['/private/public',true],['/a.pdf',false],['/a.pdf.txt',true]]) {
    const item=fixture(rules);
    if(allowed)assert.equal((await item.fetchPage({url:'https://example.com'+path})).status,200);
    else await assert.rejects(item.fetchPage({url:'https://example.com'+path}),{code:'ROBOTS_DISALLOWED'});
  }
});

test('equal length allow wins and robots missing is permitted', async () => {
  assert.equal((await fixture('User-agent: *\nDisallow: /page\nAllow: /page').fetchPage({url:'https://example.com/page'})).status,200);
  for(const status of [404,410])assert.equal((await fixture('',status).fetchPage({url:'https://example.com/page'})).status,200);
});

test('robots redirects obey same origin and three-hop cap without a page request', async () => {
  for(const location of ['http://127.0.0.1/','https://another.example/robots.txt','/loop']){
    const seen=[];
    const fetchPage=createFetcher({request:async url=>{
      seen.push(url.pathname);
      return{response:new Response('',{status:302,headers:{location}}),peerIpVerified:true,close:async()=>{}};
    }});
    await assert.rejects(fetchPage({url:'https://example.com/page'}),error=>['ROBOTS_DISALLOWED','WEB_BLOCKED_URL'].includes(error.code));
    assert.equal(seen.includes('/page'),false);
    assert.equal(seen.length,location==='/loop'?4:1);
  }
});

test('rules are request scoped and cannot remain allowed after a policy change', async () => {
  let policy='';
  const fetchPage=createFetcher({request:async url=>({response:new Response(url.pathname==='/robots.txt'?policy:'Page',{headers:{'content-type':'text/plain'}}),peerIpVerified:true,close:async()=>{}})});
  assert.equal((await fetchPage({url:'https://example.com/page'})).status,200);
  policy='User-agent: *\nDisallow: /';
  await assert.rejects(fetchPage({url:'https://example.com/page'}),{code:'ROBOTS_DISALLOWED'});
});

test('rules for unrelated robots alone do not prohibit this product', async () => {
  const item=fixture('User-agent: OtherBot\nDisallow: /');
  assert.equal((await item.fetchPage({url:'https://example.com/page'})).status,200);
});

const httpOrigin = 'http://example.com';
const httpsOrigin = 'https://example.com';
const redirect = (location, status = 302) => new Response(null, {status, headers:{location}});
const missingRobots = () => new Response(null, {status:404});

async function checkRedirects(exchanges, errorCode) {
  const requested = [];
  const fetchPage = createFetcher({request: async url => {
    const index = requested.push(url.href) - 1;
    return {response:exchanges[index][1], peerIpVerified:true, close:async () => {}};
  }});
  const result = fetchPage({url:httpOrigin + '/start'});
  if (errorCode) await assert.rejects(result, {code:errorCode});
  else assert.equal((await result).finalUrl, exchanges.at(-1)[0]);
  assert.deepEqual(requested, exchanges.map(([url]) => url));
}

test('page and robots redirects may upgrade the same hostname and continue over HTTPS', async () => {
  await checkRedirects([
    [httpOrigin + '/robots.txt', redirect(httpsOrigin + '/robots.txt', 301)],
    [httpsOrigin + '/robots.txt', redirect('/policy.txt')],
    [httpsOrigin + '/policy.txt', missingRobots()],
    [httpOrigin + '/start', redirect(httpsOrigin + '/next')],
    [httpsOrigin + '/robots.txt', missingRobots()],
    [httpsOrigin + '/next', redirect('/final', 308)],
    [httpsOrigin + '/final', new Response('Public page')],
  ]);
});

test('an upgraded robots policy governs the original page and an upgraded page checks its own policy', async () => {
  const deny = () => new Response('User-agent: *\nDisallow: /private\nDisallow: /start');
  await checkRedirects([
    [httpOrigin + '/robots.txt', redirect(httpsOrigin + '/policy')],
    [httpsOrigin + '/policy', deny()],
  ], 'ROBOTS_DISALLOWED');
  await checkRedirects([
    [httpOrigin + '/robots.txt', missingRobots()],
    [httpOrigin + '/start', redirect(httpsOrigin + '/private')],
    [httpsOrigin + '/robots.txt', deny()],
  ], 'ROBOTS_DISALLOWED');
});

test('page and robots redirects reject a different hostname, subdomain or nonstandard HTTPS port', async () => {
  for (const target of ['https://other.example/path', 'https://sub.example.com/path', 'https://example.com:8443/path']) {
    await checkRedirects([
      [httpOrigin + '/robots.txt', missingRobots()],
      [httpOrigin + '/start', redirect(target)],
    ], 'WEB_REDIRECT_BLOCKED');
    await checkRedirects([
      [httpOrigin + '/robots.txt', redirect(target)],
    ], 'ROBOTS_DISALLOWED');
  }
});

test('page and robots redirects reject a downgrade even back to their original HTTP origin', async () => {
  await checkRedirects([
    [httpOrigin + '/robots.txt', missingRobots()],
    [httpOrigin + '/start', redirect(httpsOrigin + '/next')],
    [httpsOrigin + '/robots.txt', missingRobots()],
    [httpsOrigin + '/next', redirect(httpOrigin + '/back')],
  ], 'WEB_REDIRECT_BLOCKED');
  await checkRedirects([
    [httpOrigin + '/robots.txt', redirect(httpsOrigin + '/policy')],
    [httpsOrigin + '/policy', redirect(httpOrigin + '/back')],
  ], 'ROBOTS_DISALLOWED');
});
