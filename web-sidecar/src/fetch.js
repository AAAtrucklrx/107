import { FetchError, throwIfAborted } from './fetch-error.js';
import { requestPublic, parsePublicUrl } from './network.js';
import { createRobotsPolicy } from './robots.js';
import { readBounded, decodeBody } from './bounded-body.js';
import { runContentTask } from './content-task.js';

const REDIRECTS = new Set([301,302,303,307,308]);

export function createFetcher({request = requestPublic} = {}) {
  return async function fetchPage(input, {signal} = {}) {
    const start = performance.now();
    const maxBytes = input?.maxBytes ?? 2_000_000;
    const timeoutMs = input?.timeoutMs ?? 20_000;
    if (!Number.isInteger(maxBytes) || maxBytes < 1 || maxBytes > 2_000_000 ||
        !Number.isInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 20_000) throw new FetchError('WEB_INVALID_ARGUMENT');
    const initial = parsePublicUrl(input?.url);
    throwIfAborted(signal);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(new FetchError('WEB_FETCH_TIMEOUT')), timeoutMs);
    const abort = () => controller.abort(new FetchError('WEB_ABORTED'));
    signal?.addEventListener('abort', abort, {once:true});
    if (signal?.aborted) abort();
    const totalSignal = controller.signal;
    const robots = createRobotsPolicy(request, totalSignal);
    let current = initial;
    try {
      for (let redirects = 0; redirects <= 3; redirects++) {
        await robots(current);
        const exchange = await request(current, {signal:totalSignal});
        try {
          const {response} = exchange;
          if (!exchange.peerIpVerified) throw new FetchError('WEB_BLOCKED_URL');
          if (REDIRECTS.has(response.status)) {
            const location = response.headers.get('location');
            if (redirects === 3 || !location) throw new FetchError('WEB_REDIRECT_BLOCKED');
            let next;
            try { next = parsePublicUrl(new URL(location, current).href); }
            catch { throw new FetchError('WEB_REDIRECT_BLOCKED'); }
            if (next.origin !== initial.origin) throw new FetchError('WEB_REDIRECT_BLOCKED');
            current = next; continue;
          }
          const contentType = response.headers.get('content-type') ?? '';
          const mime = contentType.split(';')[0].trim().toLowerCase();
          if (!['text/html','text/plain'].includes(mime)) throw new FetchError('WEB_UNSUPPORTED_CONTENT_TYPE');
          const body = await readBounded(response, maxBytes, totalSignal);
          const decoded = decodeBody(body.body, contentType);
          const converted = mime === 'text/html'
            ? await runContentTask({kind:'markdown', html:decoded, maxChars:maxBytes, url:current.href}, {signal:totalSignal})
            : {markdown:decoded, title:'', truncated:false};
          throwIfAborted(totalSignal);
          return {
            url:input.url, finalUrl:current.href, status:response.status, contentType, title:converted.title,
            markdown:converted.markdown, bytes:body.bytes, truncated:body.truncated || converted.truncated,
            robots_allowed:true, peer_ip_verified:true, untrusted:true, tookMs:Math.round(performance.now()-start),
          };
        } finally { await exchange.response.body?.cancel().catch(() => {}); await exchange.close(); }
      }
      throw new FetchError('WEB_REDIRECT_BLOCKED');
    } catch (error) {
      throwIfAborted(totalSignal);
      throw error instanceof FetchError ? error : new FetchError('WEB_PROVIDER_ERROR');
    } finally { clearTimeout(timer); signal?.removeEventListener('abort', abort); }
  };
}

export const fetchPage = createFetcher();
