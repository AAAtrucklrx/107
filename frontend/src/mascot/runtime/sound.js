import { pickLine } from '../lines';

const crawl = ['audio/naiwa-send-crawl.mp3'];
const pop = ['audio/frog-dupu.mp3'];
const greeting = ['audio/frog-hello.mp3', 'audio/kakatte.mp3'];

export const soundPools = {
  blink: pop,
  poke: ['audio/frog-andi.mp3', 'audio/andy-v3.mp3', 'audio/frog-dupu.mp3'],
  headpress: ['audio/frog-gajiaosai.mp3', 'audio/kakatte.mp3', 'audio/clip-05.mp3'],
  laugh: ['audio/frog-original-laugh.wav'],
  celebrate: ['audio/naiwa-complete-laugh.mp3', 'audio/desktop-laugh.wav', 'audio/frog-gagadilashui.mp3',
    'audio/clip-02.mp3', 'audio/clip-03.mp3'],
  look: greeting,
  wake: [...greeting],
  hop: ['audio/clip-04.mp3'],
  sway: ['audio/clip-13.mp3', 'audio/frog-gagadilashui.mp3'],
  drag: crawl,
  dock: crawl,
  undock: pop,
  land: pop,
  recall: pop,
  skin: pop,
  eat: ['audio/frog-gagadilashui.mp3'],
  confused: ['audio/frog-gajiaosai.mp3'],
  think: ['audio/clip-05.mp3'],
  sleep: ['audio/clip-03.mp3'],
  egg: ['audio/frog-andi.mp3', 'audio/andy-v3.mp3'],
  mouse: ['audio/mouse.ogg'],
};

const quietManualPools = new Set([soundPools.confused, soundPools.think, soundPools.sleep]);
const uninterruptedPools = new Set([soundPools.laugh, soundPools.egg, soundPools.mouse]);

/** Audio is unlocked only by a deliberate foreground gesture, never by a network reply. */
export function createPetSound({ asset, available }) {
  let enabled = false, disposed = false, context = null, unlocked = false, legacyUnlocked = false;
  let epoch = 0, active = null, pendingUnlock = null;
  let lastCrawlAt = -Infinity;
  const buffers = new Map();
  const previousClips = new Map();
  const usable = () => enabled && !disposed && available();
  const contextType = () => globalThis.AudioContext || globalThis.webkitAudioContext;

  function release(record = active) {
    if (!record || active !== record) return;
    active = null;
    record.stop?.();
    record.onStartSettled?.();
  }
  function stop() {
    epoch += 1; unlocked = legacyUnlocked = false; pendingUnlock = null;
    release();
  }
  function unlock() {
    if (!usable() || navigator.userActivation?.isActive === false) return Promise.resolve(false);
    const token = epoch;
    const Type = contextType();
    if (!Type) { legacyUnlocked = true; return Promise.resolve(true); }
    try {
      if (!context || context.state === 'closed') context = new Type();
      if (context.state === 'running') { unlocked = true; return Promise.resolve(true); }
      if (pendingUnlock) return pendingUnlock;
      unlocked = false;
      const attempt = Promise.resolve(context.resume()).then(() => {
        if (token !== epoch || !usable() || context.state !== 'running') return false;
        unlocked = true; return true;
      }).catch(() => false).finally(() => { if (pendingUnlock === attempt) pendingUnlock = null; });
      pendingUnlock = attempt;
      return attempt;
    } catch { return Promise.resolve(false); }
  }

  async function playMedia(source, record) {
    try {
      const audio = new Audio(asset(source));
      audio.volume = record.volume; audio.preload = 'none';
      record.stop = () => { audio.onended = audio.onerror = null; audio.pause(); audio.removeAttribute('src'); audio.load(); };
      audio.onended = audio.onerror = () => release(record);
      await audio.play();
    } catch { release(record); }
  }

  async function playDecoded(source, record, ready) {
    try {
      if (!await ready || !current(record) || !context || context.state !== 'running') { release(record); return; }
      const url = asset(source);
      let buffer = buffers.get(url);
      if (!buffer) {
        const response = await fetch(url, { credentials: 'omit', cache: 'force-cache' });
        if (!response.ok) throw new Error('Local sound unavailable');
        const bytes = await response.arrayBuffer();
        if (!current(record)) { release(record); return; }
        buffer = await context.decodeAudioData(bytes);
        if (!current(record)) { release(record); return; }
        buffers.set(url, buffer);
      }
      if (!current(record) || context.state !== 'running') { release(record); return; }
      const sourceNode = context.createBufferSource();
      const gain = context.createGain();
      record.stop = () => { sourceNode.onended = null; try { sourceNode.stop(); } catch {} sourceNode.disconnect(); gain.disconnect(); };
      sourceNode.connect(gain); gain.connect(context.destination);
      const now = context.currentTime;
      sourceNode.buffer = buffer;
      gain.gain.setValueAtTime(record.volume, now);
      sourceNode.onended = () => release(record);
      sourceNode.start(now);
    } catch { release(record); }
  }
  function current(record) { return active === record && record.epoch === epoch && usable(); }
  function play(pool, { automatic = false, replaceAutomatic = false } = {}) {
    if (!usable() || !pool?.length || (automatic && quietManualPools.has(pool))) return;
    // A release, the first decoded frame or the end of inertia may arrive after
    // transient activation has expired. Those cues can use an earlier trusted unlock.
    const needsUnlock = automatic || navigator.userActivation?.isActive === false;
    if (needsUnlock && !pendingUnlock && !(unlocked && context?.state === 'running') && !legacyUnlocked) return;
    const now = performance.now();
    if (pool === crawl && now - lastCrawlAt < 1200) return;
    if (active) {
      if (automatic) {
        if (uninterruptedPools.has(active.pool)) return;
        const replacesCue = active.automatic && (replaceAutomatic || pool === soundPools.celebrate);
        if (!replacesCue && pool !== soundPools.mouse) return;
      }
      if (active.pool === soundPools.egg && (pool === soundPools.poke || pool === soundPools.headpress)) return;
      release();
    }
    if (pool === crawl) lastCrawlAt = now;
    const source = Array.isArray(pool) ? pickLine(pool, previousClips.get(pool)) : pool;
    if (Array.isArray(pool)) previousClips.set(pool, source);
    const ready = needsUnlock ? (pendingUnlock || Promise.resolve(true)) : unlock();
    const record = { epoch, stop: null, automatic, pool, volume: quietManualPools.has(pool) ? .3 : .55 };
    active = record;
    const starting = needsUnlock && context ? playDecoded(source, record, ready) : playMedia(source, record);
    if (pool === soundPools.laugh) {
      // Hold frame zero while the original track buffers. A broken local load
      // falls back to the silent sequence and cannot start late over another action.
      return new Promise(resolve => {
        const timeout = setTimeout(() => release(record), 5000);
        record.onStartSettled = () => {
          clearTimeout(timeout);
          record.onStartSettled = null;
          resolve();
        };
        starting.then(record.onStartSettled);
      });
    }
  }
  return {
    unlock, play, stop,
    interrupt() { release(); },
    setEnabled(value) { enabled = Boolean(value); if (!enabled) stop(); },
    destroy() {
      if (disposed) return;
      stop(); disposed = true; buffers.clear();
      try { if (context) Promise.resolve(context.close()).catch(() => {}); } catch {}
      context = null;
    },
  };
}
