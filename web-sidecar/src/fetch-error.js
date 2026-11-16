const MESSAGES = {
  WEB_INVALID_URL: [400, 'The page URL is invalid.'],
  WEB_BLOCKED_URL: [403, 'The page destination is not permitted.'],
  WEB_REDIRECT_BLOCKED: [403, 'The page redirect is not permitted.'],
  ROBOTS_DISALLOWED: [403, 'The site does not grant permission to fetch this page.'],
  WEB_UNSUPPORTED_CONTENT_TYPE: [415, 'The page content type or encoding is not supported.'],
  WEB_FETCH_TOO_LARGE: [413, 'The response exceeds the permitted size.'],
  WEB_FETCH_TIMEOUT: [504, 'The page request timed out.'],
  WEB_ABORTED: [499, 'The page request was cancelled.'],
  WEB_PROVIDER_ERROR: [502, 'The page could not be retrieved.'],
  WEB_CONVERSION_FAILED: [502, 'The page could not be converted safely.'],
  WEB_INVALID_ARGUMENT: [400, 'The page request limits are invalid.'],
};

export class FetchError extends Error {
  constructor(code) {
    const [statusCode, message] = MESSAGES[code] ?? MESSAGES.WEB_PROVIDER_ERROR;
    super(message);
    this.name = 'FetchError'; this.code = code; this.statusCode = statusCode;
  }
}

export function throwIfAborted(signal) {
  if (signal?.aborted) throw signal.reason instanceof FetchError ? signal.reason : new FetchError('WEB_ABORTED');
}

// DNS promises and work owned by other libraries do not necessarily support AbortSignal.
export async function withSignal(promise, signal) {
  throwIfAborted(signal);
  if (!signal) return promise;
  let abort;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      abort = () => reject(signal.reason instanceof FetchError ? signal.reason : new FetchError('WEB_ABORTED'));
      signal.addEventListener('abort', abort, {once: true});
    })]);
  } finally { signal.removeEventListener('abort', abort); }
}
