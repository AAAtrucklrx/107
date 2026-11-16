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
