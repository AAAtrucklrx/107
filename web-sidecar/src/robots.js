import { FetchError, throwIfAborted } from './fetch-error.js';
import { parsePublicUrl } from './network.js';
import { readBounded } from './bounded-body.js';
import { runContentTask } from './content-task.js';

const REDIRECTS = new Set([301,302,303,307,308]);

export function createRobotsPolicy(request, signal) {
  const policies = new Map();
  async function load(origin) {
    let current = new URL('/robots.txt', origin);
    for (let redirects = 0; redirects <= 3; redirects++) {
      const exchange = await request(current, {signal});
      try {
        const {response} = exchange;
        if (!exchange.peerIpVerified) throw new FetchError('ROBOTS_DISALLOWED');
        if (REDIRECTS.has(response.status)) {
          const location = response.headers.get('location');
          if (redirects === 3 || !location) throw new FetchError('ROBOTS_DISALLOWED');
          const next = parsePublicUrl(new URL(location, current).href);
          if (next.origin !== origin) throw new FetchError('ROBOTS_DISALLOWED');
          current = next; continue;
        }
        if ([404,410].includes(response.status)) return '';
        if (response.status !== 200) throw new FetchError('ROBOTS_DISALLOWED');
        const mime = (response.headers.get('content-type') ?? '').split(';')[0].trim().toLowerCase();
        if (mime && mime !== 'text/plain') throw new FetchError('ROBOTS_DISALLOWED');
        const result = await readBounded(response, 65536, signal);
        if (result.truncated) throw new FetchError('ROBOTS_DISALLOWED');
        const body = new TextDecoder('utf-8', {fatal:true}).decode(result.body);
        if (/<(?:!doctype\s+html|html|head|body)\b/i.test(body) || body.includes('\0')) throw new FetchError('ROBOTS_DISALLOWED');
        return body;
      } finally { await exchange.response.body?.cancel().catch(() => {}); await exchange.close(); }
    }
    throw new FetchError('ROBOTS_DISALLOWED');
  }
  return async url => {
    try {
      if (!policies.has(url.origin)) policies.set(url.origin, load(url.origin));
      const contents = await policies.get(url.origin);
      const allowed = contents === '' || await runContentTask({kind:'robots', contents, url:url.href}, {signal});
      if (!allowed) throw new FetchError('ROBOTS_DISALLOWED');
    } catch (error) {
      throwIfAborted(signal);
      // A destination policy rejection remains observable; robots failures never imply permission.
      if (error instanceof FetchError && error.code === 'WEB_BLOCKED_URL') throw error;
      throw new FetchError('ROBOTS_DISALLOWED');
    }
  };
}
