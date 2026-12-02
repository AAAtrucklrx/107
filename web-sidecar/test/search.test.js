import assert from 'node:assert/strict';
import test from 'node:test';
import { createSearch } from '../src/search.js';

function search(options = {}) {
  return createSearch({ apiKey: 'test-only-api-key', ...options });
}

const resultBlock = (items) => ({ type: 'web_search_tool_result', tool_use_id: 'fixture', content: items });
const source = (url, title = '教务通知') => ({ type: 'web_search_result', url, title, encrypted_content: 'not-a-snippet' });
const envelope = (content) => ({ id: 'fixture', type: 'message', role: 'assistant', model: 'deepseek-v4-flash', content, stop_reason: 'end_turn', usage: { input_tokens: 10, output_tokens: 20 } });
const fixtureFetch = (payload) => async () => Response.json(payload);

test('sends a forced-search prompt and native server tool to the fixed official endpoint', async () => {
  let request;
  const run = search({ fetchImpl: async (url, options) => {
    request = { url, ...options, body: JSON.parse(options.body) };
    return Response.json(envelope([resultBlock([])]));
  } });
  const output = await run({ query: '  科大选课退课规则  ', maxResults: 5 });
  assert.equal(request.url, 'https://api.deepseek.com/anthropic/v1/messages');
  assert.equal(request.redirect, 'error');
  assert.equal(request.method, 'POST');
  assert.equal(request.headers['x-api-key'], 'test-only-api-key');
  assert.equal(request.headers.authorization, 'Bearer test-only-api-key');
  assert.equal(request.headers['anthropic-version'], '2023-06-01');
  assert.equal(request.headers['content-type'], 'application/json');
  assert.equal(request.headers.accept, 'application/json');
  assert.match(request.headers['user-agent'], /^Xiaowa/);
  assert.deepEqual(request.body, {
    model: 'deepseek-v4-flash', max_tokens: 8192,
    messages: [{ role: 'user', content: [{ type: 'text', text: 'Perform a web search for the query: 科大选课退课规则' }] }],
    tools: [{ type: 'web_search_20250305', name: 'web_search', max_uses: 3 }],
    thinking: { type: 'disabled' },
  });
  assert.equal(output.provider, 'deepseek');
  assert.deepEqual(output.results, []);
  assert.equal(output.truncated, false);
  assert.ok(Number.isFinite(output.tookMs) && output.tookMs >= 0);
});

test('joins cited_text by URL, keeps first citation, and never returns encrypted_content or prose', async () => {
  const run = search({ fetchImpl: fixtureFetch(envelope([
    resultBlock([source('https://teach.ustc.edu.cn/a', '公告 A'), source('https://teach.ustc.edu.cn/b', '公告 B')]),
    { type: 'text', text: 'Do not use this model prose as evidence', citations: [
      { type: 'web_search_result_location', url: 'https://teach.ustc.edu.cn/a', cited_text: '退课办理规则' },
      { url: 'https://teach.ustc.edu.cn/a', cited_text: 'Later citation ignored' },
    ] },
  ])) });
  assert.deepEqual((await run({ query: '退课' })).results, [
    { title: '公告 A', url: 'https://teach.ustc.edu.cn/a', snippet: '退课办理规则' },
    { title: '公告 B', url: 'https://teach.ustc.edu.cn/b', snippet: '' },
  ]);
});

test('deduplicates structured sources before applying maxResults, preserving page age', async () => {
  const run = search({ fetchImpl: fixtureFetch(envelope([
    resultBlock([{ ...source('https://teach.ustc.edu.cn/a'), page_age: '2026-10-27' }, source('https://teach.ustc.edu.cn/a')]),
    resultBlock([source('https://teach.ustc.edu.cn/b'), source('https://teach.ustc.edu.cn/c')]),
  ])) });
  const output = await run({ query: '退课', maxResults: 2 });
  assert.deepEqual(output.results.map(({ url }) => url), ['https://teach.ustc.edu.cn/a', 'https://teach.ustc.edu.cn/b']);
  assert.equal(output.results[0].publishedAt, '2026-10-27');
  assert.equal(output.truncated, true);
});

test('uses a bounded, trimmed source snippet when citations are empty', async () => {
  const text = '摘'.repeat(4000);
  const run = search({ fetchImpl: fixtureFetch(envelope([
    resultBlock([
      { ...source('https://example.com/a'), snippet: '  办理时间  ' },
      { ...source('https://example.com/b'), snippet: `  ${text}额外内容` },
      { ...source('https://example.com/c'), snippet: '   ' },
    ]),
    { type: 'text', text: 'Model summary', citations: [] },
  ])) });
  const { results } = await run({ query: '退课' });
  assert.deepEqual(results.map(item => item.snippet), ['办理时间', text, '']);
});

test('deduplicates position fragments and joins the first matching citation before using a source snippet', async () => {
  const url = 'https://example.com/notice?id=1';
  const run = search({ fetchImpl: fixtureFetch(envelope([
    resultBlock([{ ...source(url + '#1'), snippet: '来源摘要' }, source(url + '#1#1#1'), source(url)]),
    { type: 'text', text: 'Model summary', citations: [
      { url: url + '#2', cited_text: '原文引用' },
      { url, cited_text: '后续引用' },
    ] },
  ])) });
  const { results, truncated } = await run({ query: '退课', maxResults: 1 });
  assert.deepEqual(results, [{ title: '教务通知', url, snippet: '原文引用' }]);
  assert.equal(truncated, false);
});

test('requires structured source blocks rather than treating plausible prose links as search success', async () => {
  const run = search({ fetchImpl: fixtureFetch(envelope([{ type: 'text', text: 'See https://teach.ustc.edu.cn/' }])) });
  await assert.rejects(run({ query: '退课' }), { code: 'WEB_PROVIDER_ERROR', statusCode: 502 });
});

test('rejects malformed tool results, error blocks and unsafe source URL protocols', async () => {
  for (const payload of [
    { content: {} },
    envelope([resultBlock({ type: 'web_search_tool_result_error', error_code: 'unavailable' })]),
    envelope([resultBlock([source('javascript:alert(1)')])]),
    envelope([resultBlock([source('https://user:password@example.com/')])]),
    envelope([resultBlock([source('https://example.com/#1\n')])]),
    envelope([resultBlock([{ ...source('https://example.com/'), snippet: {} }])]),
    envelope([resultBlock([{ type: 'web_search_result', url: 10 }])]),
  ]) {
    await assert.rejects(search({ fetchImpl: fixtureFetch(payload) })({ query: '退课' }), { code: 'WEB_PROVIDER_ERROR', statusCode: 502 });
  }
});

test('rejects invalid input before any provider request and allows the Python limit of 20', async () => {
  let calls = 0;
  const run = search({ fetchImpl: async () => { calls++; return Response.json(envelope([resultBlock([])])); } });
  for (const input of [null, {}, { query: '' }, { query: 'x'.repeat(2001) }, { query: 'x', maxResults: 0 }, { query: 'x', maxResults: 21 }, { query: 'x', maxResults: 1.5 }]) {
    await assert.rejects(run(input), { code: 'INVALID_REQUEST', statusCode: 400 });
  }
  assert.equal(calls, 0);
  await run({ query: '课表', maxResults: 20 });
  assert.equal(calls, 1);
});

test('missing key fails before dispatch without exposing caller input', async () => {
  const run = search({ apiKey: '', fetchImpl: () => assert.fail('should not dispatch') });
  await assert.rejects(run({ query: 'private-query-placeholder' }), (error) => {
    assert.equal(error.code, 'WEB_PROVIDER_CREDENTIAL_MISSING');
    assert.equal(error.statusCode, 503);
    assert.doesNotMatch(String(error), /private-query-placeholder/);
    return true;
  });
});

test('provider HTTP errors retain no secret or upstream body and are not retried', async () => {
  let calls = 0;
  const run = search({ fetchImpl: async () => {
    calls++;
    return Response.json({ error: { message: 'test-only-api-key leaked by upstream' } }, { status: 429 });
  } });
  await assert.rejects(run({ query: '退课' }), (error) => {
    assert.equal(error.code, 'WEB_PROVIDER_ERROR');
    assert.equal(error.statusCode, 502);
    assert.doesNotMatch(String(error), /test-only-api-key|leaked/);
    return true;
  });
  assert.equal(calls, 1);
});

test('malformed JSON and transport failures use stable sanitized provider errors', async () => {
  for (const fetchImpl of [
    async () => new Response('test-only-api-key', { headers: { 'content-type': 'application/json' } }),
    async () => { throw new Error('test-only-api-key network details'); },
    async () => new Response('not json', { status: 302, headers: { location: 'https://attacker.invalid/' } }),
  ]) {
    await assert.rejects(search({ fetchImpl })({ query: '退课' }), (error) => {
      assert.equal(error.code, 'WEB_PROVIDER_ERROR');
      assert.equal(error.statusCode, 502);
      assert.doesNotMatch(String(error), /test-only-api-key|attacker/);
      return true;
    });
  }
});

test('rejects an oversized streamed JSON response and cancels unread upstream bytes', async () => {
  let cancelled = false;
  let reads = 0;
  const run = search({ fetchImpl: async () => new Response(new ReadableStream({
    pull(controller) { reads++; controller.enqueue(new Uint8Array(1024 * 1024)); },
    cancel() { cancelled = true; },
  }), { headers: { 'content-type': 'application/json' } }) });
  await assert.rejects(run({ query: '退课' }), { code: 'WEB_RESPONSE_TOO_LARGE', statusCode: 413 });
  assert.equal(cancelled, true);
  assert.ok(reads <= 4);
});

test('deadline covers a stalled response body and releases its reader', async () => {
  let cancelled = false;
  const run = search({ timeoutMs: 15, fetchImpl: async () => new Response(new ReadableStream({
    start(controller) { controller.enqueue(new TextEncoder().encode('{')); },
    cancel() { cancelled = true; },
  }), { headers: { 'content-type': 'application/json' } }) });
  const started = performance.now();
  await assert.rejects(run({ query: '退课' }), { code: 'WEB_TIMEOUT', statusCode: 504 });
  assert.ok(performance.now() - started < 1000);
  assert.equal(cancelled, true);
});

test('deadline covers dispatch even if a transport ignores its AbortSignal', async () => {
  const run = search({ timeoutMs: 15, fetchImpl: async () => new Promise(() => {}) });
  await assert.rejects(run({ query: '退课' }), { code: 'WEB_TIMEOUT', statusCode: 504 });
});

test('pre-aborted caller makes no request and cancellation during body reading propagates', async () => {
  const pre = new AbortController();
  pre.abort(new Error('do not print private caller reason'));
  await assert.rejects(search({ fetchImpl: () => assert.fail('should not dispatch') })({ query: '退课' }, { signal: pre.signal }), { code: 'WEB_ABORTED', statusCode: 499 });
  const controller = new AbortController();
  let cancelled = false;
  const run = search({ fetchImpl: async () => new Response(new ReadableStream({
    start() { setTimeout(() => controller.abort(new Error('do not print private caller reason')), 10); },
    cancel() { cancelled = true; },
  }), { headers: { 'content-type': 'application/json' } }) });
  await assert.rejects(run({ query: '退课' }, { signal: controller.signal }), (error) => {
    assert.equal(error.code, 'WEB_ABORTED');
    assert.doesNotMatch(String(error), /private caller reason/);
    return true;
  });
  assert.equal(cancelled, true);
});
