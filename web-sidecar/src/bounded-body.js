import { FetchError, withSignal } from './fetch-error.js';

export async function readBounded(response, maxBytes, signal) {
  if (!response.body) return {body:Buffer.alloc(0), bytes:0, truncated:false};
  const reader = response.body.getReader();
  const chunks = []; let bytes = 0, truncated = false;
  try {
    for (;;) {
      const {done, value} = await withSignal(reader.read(), signal);
      if (done) break;
      const remaining = maxBytes - bytes;
      if (value.byteLength > remaining) {
        chunks.push(Buffer.from(value.subarray(0, remaining))); bytes += remaining; truncated = true; break;
      }
      chunks.push(Buffer.from(value)); bytes += value.byteLength;
    }
    return {body:Buffer.concat(chunks, bytes), bytes, truncated};
  } finally { await reader.cancel().catch(() => {}); }
}

export function decodeBody(bytes, contentType, {fatal=false, truncated=false} = {}) {
  const charset = /;\s*charset\s*=\s*["']?([^;"'\s]+)/i.exec(contentType)?.[1] ?? 'utf-8';
  try { return new TextDecoder(charset, {fatal}).decode(bytes, {stream:truncated}); }
  catch { throw new FetchError('WEB_UNSUPPORTED_CONTENT_TYPE'); }
}

export function boundUtf8(text, maxBytes) {
  if (Buffer.byteLength(text) <= maxBytes) return {markdown:text, truncated:false};
  const bytes = Buffer.from(text).subarray(0, maxBytes);
  // Streaming decoding drops a partial final code point.
  return {markdown:new TextDecoder('utf-8', {ignoreBOM:true}).decode(bytes, {stream:true}), truncated:true};
}
