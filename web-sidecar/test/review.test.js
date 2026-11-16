import assert from 'node:assert/strict';
import test from 'node:test';
import { createApp } from '../src/app.js';
import { createSearch } from '../src/search.js';

const results = { results: [], provider: 'deepseek', truncated: false, tookMs: 1 };
const page = { url: 'https://www.teach.ustc.edu.cn/', finalUrl: 'https://www.teach.ustc.edu.cn/', status: 200,
  contentType: 'text/html', markdown: '教务处公开公告', bytes: 200, untrusted: true, truncated: false,
  robots_allowed: true, peer_ip_verified: true, tookMs: 1 };

async function serve(t, options = {}) {
  const app = createApp({ search: async () => results, fetchPage: async () => page, ...options });
  await new Promise((resolve) => app.server.listen(0, '127.0.0.1', resolve));
  t.after(() => {
    app.abort(); app.server.closeAllConnections();
    return new Promise((resolve) => app.server.close(resolve));
  });
  return { ...app, url: `http://127.0.0.1:${app.server.address().port}` };
}

function post(url, path, data) {
  return fetch(url + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
}

test('the real search credential error becomes a sanitized unavailable response', async (t) => {
  const app = await serve(t, { search: createSearch({ apiKey: '' }) });
  const response = await post(app.url, '/v1/search', { query: '教务公开公告' });
  assert.equal(response.status, 503);
  const payload = await response.json();
  assert.equal(payload.error.code, 'WEB_PROVIDER_CREDENTIAL_MISSING');
  assert.equal(app.health().search.lastError, 'WEB_PROVIDER_CREDENTIAL_MISSING');
});

test('a transient startup fetch failure can recover without paying for another search', async (t) => {
  let searches = 0;
  let fetches = 0;
  const app = await serve(t, {
    search: async () => { searches++; return results; },
    fetchPage: async () => {
      fetches++;
      if (fetches === 1) throw Object.assign(new Error('transient transport'), { code: 'FETCH_FAILED' });
      return page;
    },
  });
  assert.equal((await app.warmup()).fetch.ready, false);
  assert.equal((await app.warmup()).fetch.ready, true);
  assert.equal(searches, 1);
  assert.equal(fetches, 2);
});

test('operational fetch failures remain observable without declaring every target unavailable', async (t) => {
  let failing = false;
  const app = await serve(t, { fetchPage: async () => {
    if (failing) throw Object.assign(new Error('must not leak upstream details'), { code: 'WEB_CONVERSION_FAILED' });
    return page;
  } });
  await app.warmup();
  failing = true;
  const response = await post(app.url, '/v1/fetch', { url: 'https://www.teach.ustc.edu.cn/' });
  assert.equal(response.status, 502);
  const health = app.health();
  assert.equal(health.fetch.ready, true);
  assert.equal(health.fetch.lastError, 'WEB_CONVERSION_FAILED');
  assert.equal(typeof health.fetch.lastFailureAt, 'string');
  assert.ok(Number.isFinite(Date.parse(health.fetch.lastFailureAt)));
  assert.doesNotMatch(JSON.stringify(health), /upstream details/);
});
