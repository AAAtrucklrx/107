import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { gzipSync } from 'node:zlib';
import { fetch } from 'undici';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { createFetcher } from '../src/fetch.js';

const response = (body = '', status = 200, headers = {}) => new Response(body, {status, headers:{'content-type':'text/plain; charset=utf-8', ...headers}});
function fixture(responder) {
  const seen = [];
  const fetchPage = createFetcher({ request: async (url, options) => {
    seen.push(url.pathname);
    return {response: await responder(url, options), close:async () => {}, peerIpVerified:true};
  }});
  return {fetchPage, seen};
}

test('HTML becomes bounded GFM with inactive and hidden content removed', async () => {
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('',404) : response('<title>Public page</title><h1>Visible</h1><script>bad_script()</script><style>bad_style</style><div hidden>bad_hidden</div><div aria-hidden="true">bad_aria</div><div style="display:none!important">bad_display</div><p>Keep this</p><table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>',200,{'content-type':'text/html'}));
  const result = await fetchPage({url:'https://example.com/page'});
  assert.match(result.markdown, /# Visible/);
  assert.match(result.markdown, /\| A\s*\| B/);
  assert.doesNotMatch(result.markdown,/bad_/);
  assert.equal(result.title,'Public page');
  assert.equal(result.untrusted,true); assert.equal(result.robots_allowed,true); assert.equal(result.peer_ip_verified,true);
});

test('article text precedes site navigation and similarly named article sections survive', async () => {
  const article = '课程介绍与本学期报名要求。'.repeat(12);
  const html = `<header>站点标识</header><nav>${'全站导航'.repeat(300)}</nav>
    <div class="layout site-nav">栏目菜单</div><ol id="breadcrumbs"><li>首页路径</li></ol>
    <main><h1>选课通知</h1><section class="navigation-guide">${article}</section></main>
    <aside>边栏推荐</aside><div class="site-footer">网站备案</div><footer>联系方式</footer>`;
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('',404)
    : response(html,200,{'content-type':'text/html'}));
  const {markdown} = await fetchPage({url:'https://example.com/article'});
  assert.equal(markdown, `# 选课通知\n\n${article}`);
});

test('short articles keep their text without restoring minor navigation', async () => {
  const html = '<nav>首页</nav><p>本周三下午开始办理补选手续。</p>';
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('',404)
    : response(html,200,{'content-type':'text/html'}));
  const {markdown} = await fetchPage({url:'https://example.com/notice'});
  assert.equal(markdown, '本周三下午开始办理补选手续。');
});

test('a substantial article inside a header is recovered with the same safety rules', async () => {
  const article = '报名材料须包含已签字的申请表。'.repeat(10);
  const html = `<header><h1>办事指南</h1><p>${article}</p>
    <a href="/forms">表格</a><a href="javascript:bad_link()">帮助</a>
    <span hidden>bad_hidden</span><script>bad_script()</script></header>
    <pre>更新${' '.repeat(150)}完毕</pre>`;
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('',404)
    : response(html,200,{'content-type':'text/html'}));
  const {markdown} = await fetchPage({url:'https://example.com/guide'});
  assert.ok(markdown.includes(article));
  assert.ok(markdown.includes('[表格](<https://example.com/forms>)'));
  assert.doesNotMatch(markdown, /bad_|javascript:/);
});

test('a notice entirely inside a nav still has a body', async () => {
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('',404)
    : response('<nav>考试时间调整至周三。</nav>',200,{'content-type':'text/html'}));
  const {markdown} = await fetchPage({url:'https://example.com/notice'});
  assert.equal(markdown, '考试时间调整至周三。');
});

test('redirect destination path must pass robots before being requested', async () => {
  const {fetchPage, seen} = fixture(url => url.pathname === '/robots.txt' ? response('User-agent: *\nDisallow: /private') : response('',302,{location:'/private'}));
  await assert.rejects(fetchPage({url:'https://example.com/start'}), {code:'ROBOTS_DISALLOWED'});
  assert.deepEqual(seen,['/robots.txt','/start']);
});

test('cross origin and fourth redirect never reach their targets', async () => {
  const cross = fixture(url => url.pathname === '/robots.txt' ? response('',404) : response('',302,{location:'https://elsewhere.example/'}));
  await assert.rejects(cross.fetchPage({url:'https://example.com/start'}), {code:'WEB_REDIRECT_BLOCKED'});
  assert.deepEqual(cross.seen,['/robots.txt','/start']);
  const loop = fixture(url => url.pathname === '/robots.txt' ? response('',404) : response('',302,{location:url.pathname+'x'}));
  await assert.rejects(loop.fetchPage({url:'https://example.com/a'}),{code:'WEB_REDIRECT_BLOCKED'});
  assert.deepEqual(loop.seen,['/robots.txt','/a','/ax','/axx','/axxx']);
});

test('decoded bytes are capped, exact cap stays complete, binary is refused', async () => {
  for (const [body,truncated] of [['123456',true],['12345',false]]) {
    const {fetchPage}=fixture(url => url.pathname==='/robots.txt'?response('',404):response(body));
    const result=await fetchPage({url:'https://example.com/page',maxBytes:5});
    assert.equal(result.bytes,5); assert.equal(result.markdown,'12345'); assert.equal(result.truncated,truncated);
  }
  const binary=fixture(url => url.pathname==='/robots.txt'?response('',404):response('binary',200,{'content-type':'application/pdf'}));
  await assert.rejects(binary.fetchPage({url:'https://example.com/page'}),{code:'WEB_UNSUPPORTED_CONTENT_TYPE'});
});

test('non-2xx pages remain factual status results and are not retried', async () => {
  const {fetchPage,seen}=fixture(url=>url.pathname==='/robots.txt'?response('',404):response('Slow down',429));
  const result=await fetchPage({url:'https://example.com/page'});
  assert.equal(result.status,429); assert.equal(result.markdown,'Slow down'); assert.equal(seen.length,2);
});

test('upstream body read and robots share the total timeout and caller cancellation', async () => {
  const {fetchPage}=fixture((url,{signal})=>new Promise((resolve,reject)=>signal.addEventListener('abort',()=>reject(signal.reason),{once:true})));
  await assert.rejects(fetchPage({url:'https://example.com/page',timeoutMs:20}),{code:'WEB_FETCH_TIMEOUT'});
  const controller=new AbortController(); controller.abort();
  await assert.rejects(fetchPage({url:'https://example.com/page'},{signal:controller.signal}),{code:'WEB_ABORTED'});
});

test('body decompression is bounded by decoded rather than compressed length', async () => {
  const compressed=gzipSync(Buffer.alloc(200_000,97));
  const server=http.createServer((_request,response)=>{response.writeHead(200,{'content-type':'text/plain','content-encoding':'gzip','content-length':compressed.length});response.end(compressed);});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const page=fixture(url=>url.pathname==='/robots.txt'?response('',404):fetch(`http://127.0.0.1:${server.address().port}/`));
  try{
    const result=await page.fetchPage({url:'https://example.com/page',maxBytes:32});
    assert.equal(result.bytes,32);assert.equal(result.markdown,'a'.repeat(32));assert.equal(result.truncated,true);
  }finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});

test('slow body streaming observes the same total deadline and closes transport', async () => {
  let closed=0;
  const fetchPage=createFetcher({request:async url=>({response:url.pathname==='/robots.txt'?response('',404):new Response(new ReadableStream({start(controller){controller.enqueue(new TextEncoder().encode('a'));}}),{headers:{'content-type':'text/plain'}}),peerIpVerified:true,close:async()=>{closed++;}})});
  await assert.rejects(fetchPage({url:'https://example.com/page',timeoutMs:30}),{code:'WEB_FETCH_TIMEOUT'});
  assert.equal(closed,2);
});

test('malicious nesting is refused and numeric table spans cannot amplify output', async () => {
  const deep=fixture(url=>url.pathname==='/robots.txt'?response('',404):response('<div/>'.repeat(300)+'data',200,{'content-type':'text/html'}));
  await assert.rejects(deep.fetchPage({url:'https://example.com/page'}),{code:'WEB_CONVERSION_FAILED'});
  const table=fixture(url=>url.pathname==='/robots.txt'?response('',404):response('<table><tr><th colspan="99999999999">A</th></tr><tr><td rowspan="9999999999">data</td></tr></table>',200,{'content-type':'text/html'}));
  const result=await table.fetchPage({url:'https://example.com/page'});
  assert.match(result.markdown,/data/);assert.ok(result.markdown.length<200);
});

test('worker does not inherit incompatible parent CLI flags', async () => {
  const moduleUrl=new URL('../src/content-task.js',import.meta.url).href;
  const script=`import {runContentTask} from ${JSON.stringify(moduleUrl)}; console.log(JSON.stringify(await runContentTask({kind:'markdown',html:'<h1>ok</h1>',maxChars:100,url:'https://example.com/'})));`;
  const {stdout}=await promisify(execFile)(process.execPath,['--input-type=module','-e',script]);
  assert.equal(JSON.parse(stdout).markdown,'# ok');
});

test('GB2312 content uses declared decoding and unknown charset fails safely', async () => {
  const gb=fixture(url=>url.pathname==='/robots.txt'?response('',404):response(new Uint8Array([0xd6,0xd0,0xce,0xc4]),200,{'content-type':'text/plain; charset=gb2312'}));
  assert.equal((await gb.fetchPage({url:'https://example.com/page'})).markdown,'中文');
  const bad=fixture(url=>url.pathname==='/robots.txt'?response('',404):response('data',200,{'content-type':'text/plain; charset=made-up-encoding'}));
  await assert.rejects(bad.fetchPage({url:'https://example.com/page'}),{code:'WEB_UNSUPPORTED_CONTENT_TYPE'});
});

test('response retains input URL separately from canonical final URL', async () => {
  const item=fixture(url=>url.pathname==='/robots.txt'?response('',404):response('Page'));
  const result=await item.fetchPage({url:'https://example.com'});
  assert.equal(result.url,'https://example.com');assert.equal(result.finalUrl,'https://example.com/');
});

test('large text retains a bounded, verified five-megabyte prefix', async () => {
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('', 404)
    : response('a'.repeat(4_999_999) + '中文'));
  const page = await fetchPage({url:'https://example.com/large'});
  assert.equal(page.bytes, 5_000_000);
  assert.equal(page.truncated, true);
  assert.equal(Buffer.byteLength(page.markdown), 4_999_999);
  assert.ok(page.peer_ip_verified && page.robots_allowed && page.untrusted);
  await assert.rejects(fetchPage({url:page.url, maxBytes:5_000_001}), {code:'WEB_INVALID_ARGUMENT'});
});

test('large HTML tables retain their last row within the conversion budget', async () => {
  const html = '<table><tr><th>项目</th><th>指导教师</th></tr>' +
    '<tr><td>项目说明</td><td>公开记录</td></tr>'.repeat(4200) +
    '<tr><td>末行记录</td><td>教师甲</td></tr></table>';
  const {fetchPage} = fixture(url => url.pathname === '/robots.txt' ? response('', 404)
    : response(html, 200, {'content-type':'text/html'}));
  const page = await fetchPage({url:'https://example.com/table'});
  assert.match(page.markdown, /末行记录.*教师甲/);
  assert.equal(page.truncated, false);
});
