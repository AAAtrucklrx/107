import { Worker } from 'node:worker_threads';
import { FetchError, throwIfAborted } from './fetch-error.js';

// Untrusted DOM parsing and robots wildcard matching must not block the HTTP event loop.
export async function runContentTask(task, {signal, timeoutMs=task.kind === 'markdown' ? 6000 : 1500} = {}) {
  throwIfAborted(signal);
  const worker = new Worker(new URL('./content-worker.js', import.meta.url), {
    workerData:task, execArgv:[], resourceLimits:{maxOldGenerationSizeMb:task.kind === 'markdown' ? 128 : 64, maxYoungGenerationSizeMb:16, stackSizeMb:2},
  });
  let timer, abort;
  try {
    return await new Promise((resolve, reject) => {
      abort = () => reject(signal.reason instanceof FetchError ? signal.reason : new FetchError('WEB_ABORTED'));
      timer = setTimeout(() => reject(new FetchError('WEB_CONVERSION_FAILED')), timeoutMs);
      signal?.addEventListener('abort', abort, {once:true});
      worker.once('message', message => message?.ok ? resolve(message.result) : reject(new FetchError('WEB_CONVERSION_FAILED')));
      worker.once('error', () => reject(new FetchError('WEB_CONVERSION_FAILED')));
      worker.once('exit', code => { if (code !== 0) reject(new FetchError('WEB_CONVERSION_FAILED')); });
      if (signal?.aborted) abort();
    });
  } finally {
    clearTimeout(timer); signal?.removeEventListener('abort', abort);
    await worker.terminate();
  }
}
