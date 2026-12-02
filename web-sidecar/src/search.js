// Adapted from DeepSeek Harness's MIT-licensed Messages search provider.
// Provenance and complete copyright notice: ../THIRD_PARTY_NOTICES.md.

import { fetch as undiciFetch } from 'undici';

const ENDPOINT = 'https://api.deepseek.com/anthropic/v1/messages';
const RESPONSE_LIMIT = 2 * 1024 * 1024;
const MESSAGES = {
  INVALID_REQUEST: 'Invalid search request.',
  WEB_PROVIDER_CREDENTIAL_MISSING: 'Web search is not configured.',
  WEB_PROVIDER_ERROR: 'Web search provider could not return verified search results.',
  WEB_RESPONSE_TOO_LARGE: 'Web search provider response exceeds the allowed size.',
  WEB_TIMEOUT: 'Web search timed out.',
  WEB_ABORTED: 'Web search was cancelled.',
};

class SearchError extends Error {
  constructor(code, statusCode) {
    super(MESSAGES[code]);
    this.name = 'WebSearchError';
    this.code = code;
    this.statusCode = statusCode;
  }
}

const fail = () => new SearchError('WEB_PROVIDER_ERROR', 502);
const isRecord = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);

function cancelBody(body) {
  try { void body?.cancel().catch(() => {}); } catch { /* Cleanup never exposes upstream data. */ }
}

function validateRequest(input) {
  if (!isRecord(input) || typeof input.query !== 'string') throw new SearchError('INVALID_REQUEST', 400);
  const query = input.query.trim();
  const maxResults = input.maxResults ?? 5;
  if (!query || query.length > 2000 || !Number.isInteger(maxResults) || maxResults < 1 || maxResults > 20) {
    throw new SearchError('INVALID_REQUEST', 400);
  }
  return { query, maxResults };
}

function sourceUrl(value) {
  if (typeof value !== 'string' || !value || value !== value.trim() || /[\u0000-\u0020\u007f]/u.test(value)) return null;
  const parsed = URL.parse(value);
  if (!parsed || !['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) return null;
  return /^(?:#\d+)+$/u.test(parsed.hash) ? value.slice(0, value.indexOf('#')) : value;
}

function optionalText(value) {
  if (value === undefined || value === null) return '';
  if (typeof value !== 'string') throw fail();
  return value;
}

function mapResults(payload, maxResults) {
  if (!isRecord(payload) || !Array.isArray(payload.content)) throw fail();
  const blocks = payload.content;
  const resultBlocks = blocks.filter((block) => isRecord(block) && block.type === 'web_search_tool_result');
  if (!resultBlocks.length) throw fail();

  // Prefer the first matching citation to the source item's own snippet.
  const snippets = new Map();
  for (const block of blocks) {
    if (!isRecord(block) || block.type !== 'text' || !Array.isArray(block.citations)) continue;
    for (const cite of block.citations) {
      if (!isRecord(cite) || typeof cite.cited_text !== 'string' || !cite.cited_text.trim()) continue;
      const url = sourceUrl(cite.url);
      if (url && !snippets.has(url)) snippets.set(url, cite.cited_text);
    }
  }
  const results = [];
  const seen = new Set();
  for (const block of resultBlocks) {
    // Native tool errors use an object here, not a source list. Fail closed.
    if (!Array.isArray(block.content)) throw fail();
    for (const item of block.content) {
      if (!isRecord(item)) throw fail();
      if (item.type === 'web_search_tool_result_error') throw fail();
      if (item.type !== 'web_search_result') continue;
      const url = sourceUrl(item.url);
      if (!url) throw fail();
      const title = optionalText(item.title);
      const publishedAt = optionalText(item.page_age);
      if (seen.has(url)) continue;
      seen.add(url);
      const snippet = snippets.get(url) ?? optionalText(item.snippet).trimStart().slice(0, 4000).trimEnd();
      results.push({ title, url, snippet, ...(publishedAt ? { publishedAt } : {}) });
    }
  }
  return {
    results: results.slice(0, maxResults),
    truncated: results.length > maxResults || payload.stop_reason === 'max_tokens',
  };
}

async function readJson(response, aborted, signal) {
  const type = (response.headers.get('content-type') ?? '').split(';', 1)[0].trim().toLowerCase();
  if (type !== 'application/json' && !/^application\/[a-z0-9.+-]+\+json$/u.test(type)) {
    cancelBody(response.body);
    throw fail();
  }
  const length = Number(response.headers.get('content-length'));
  if (length > RESPONSE_LIMIT) {
    cancelBody(response.body);
    throw new SearchError('WEB_RESPONSE_TOO_LARGE', 413);
  }
  if (!response.body) throw fail();
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  let complete = false;
  try {
    while (true) {
      if (signal.aborted) throw signal.reason;
      const { done, value } = await Promise.race([reader.read(), aborted]);
      if (done) { complete = true; break; }
      size += value.byteLength;
      if (size > RESPONSE_LIMIT) throw new SearchError('WEB_RESPONSE_TOO_LARGE', 413);
      chunks.push(value);
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
    return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
  } finally {
    if (!complete) {
      try { void reader.cancel().catch(() => {}); } catch { /* Bounded best-effort cleanup. */ }
    }
    try { reader.releaseLock(); } catch { /* A cancelled pending read may still settle. */ }
  }
}

/** Create the fixed-endpoint search operation; fetch injection is for isolated tests. */
export function createSearch({ apiKey, model = 'deepseek-v4-flash', fetchImpl = undiciFetch, timeoutMs = 45000 } = {}) {
  if (typeof model !== 'string' || !model.trim() || model.length > 128
      || /[\u0000-\u001f\u007f]/u.test(model)
      || !Number.isFinite(timeoutMs) || timeoutMs <= 0 || timeoutMs > 120000
      || typeof fetchImpl !== 'function') throw new SearchError('INVALID_REQUEST', 400);

  return async function searchWeb(input, { signal } = {}) {
    const started = performance.now();
    const { query, maxResults } = validateRequest(input);
    if (signal?.aborted) throw new SearchError('WEB_ABORTED', 499);
    if (typeof apiKey !== 'string' || !apiKey.trim() || /[\r\n]/u.test(apiKey)) {
      throw new SearchError('WEB_PROVIDER_CREDENTIAL_MISSING', 503);
    }
    const controller = new AbortController();
    const abortCaller = () => controller.abort(new SearchError('WEB_ABORTED', 499));
    signal?.addEventListener('abort', abortCaller, { once: true });
    const timer = setTimeout(() => controller.abort(new SearchError('WEB_TIMEOUT', 504)), timeoutMs);
    let abortListener;
    const aborted = new Promise((_, reject) => {
      abortListener = () => reject(controller.signal.reason);
      controller.signal.addEventListener('abort', abortListener, { once: true });
    });
    try {
      const operation = Promise.resolve().then(() => {
        if (controller.signal.aborted) throw controller.signal.reason;
        return fetchImpl(ENDPOINT, {
          method: 'POST', redirect: 'error', signal: controller.signal,
          headers: {
            'x-api-key': apiKey, authorization: `Bearer ${apiKey}`,
            'anthropic-version': '2023-06-01', 'content-type': 'application/json',
            accept: 'application/json', 'user-agent': 'XiaowaWebSidecar/1.0',
          },
          body: JSON.stringify({
            model, max_tokens: 8192,
            messages: [{ role: 'user', content: [{ type: 'text', text: `Perform a web search for the query: ${query}` }] }],
            tools: [{ type: 'web_search_20250305', name: 'web_search', max_uses: 3 }],
            thinking: { type: 'disabled' },
          }),
        });
      }).then((response) => {
        if (controller.signal.aborted) { cancelBody(response?.body); throw controller.signal.reason; }
        return response;
      });
      const response = await Promise.race([operation, aborted]);
      if (!response.ok || response.redirected) { cancelBody(response.body); throw fail(); }
      const payload = await readJson(response, aborted, controller.signal);
      if (controller.signal.aborted) throw controller.signal.reason;
      return { ...mapResults(payload, maxResults), provider: 'deepseek', tookMs: Math.round(performance.now() - started) };
    } catch (error) {
      if (controller.signal.aborted) throw controller.signal.reason;
      if (error instanceof SearchError) throw error;
      throw fail();
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', abortCaller);
      controller.signal.removeEventListener('abort', abortListener);
    }
  };
}
