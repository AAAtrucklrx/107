/** Audio is unlocked only by a deliberate foreground gesture, never by a network reply. */
export function createPetSound({ asset, available }) {
  let enabled = false, disposed = false, context = null, unlocked = false, legacyUnlocked = false;
  let epoch = 0, active = null, pendingUnlock = null;
  const buffers = new Map();
  const usable = () => enabled && !disposed && available();
  const contextType = () => globalThis.AudioContext || globalThis.webkitAudioContext;

  function release(record = active) {
    if (!record) return;
    if (active === record) active = null;
    record.stop?.();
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

  function playMedia(source, record) {
    try {
      const audio = new Audio(asset(source));
      audio.volume = .55; audio.preload = 'none';
      record.stop = () => { audio.onended = audio.onerror = null; audio.pause(); audio.removeAttribute('src'); audio.load(); };
      audio.onended = audio.onerror = () => release(record);
      Promise.resolve(audio.play()).catch(() => release(record));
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
      gain.gain.setValueAtTime(.55, now);
      sourceNode.onended = () => release(record);
      sourceNode.start(now);
    } catch { release(record); }
  }
  function current(record) { return active === record && record.epoch === epoch && usable(); }
  function play(source, { automatic = false, replaceAutomatic = false } = {}) {
    if (!usable() || !source) return;
    if (automatic) {
      if (!(unlocked && context?.state === 'running') && !pendingUnlock && !(legacyUnlocked && !contextType())) return;
    } else if (navigator.userActivation?.isActive === false) return;
    if (active) {
      if (!replaceAutomatic || !active.automatic) return;
      // Replace a navigation cue without clearing the trusted audio unlock.
      // Late fetch/decode completions retain their old record and cannot replay.
      release();
    }
    const ready = automatic ? (pendingUnlock || Promise.resolve(true)) : unlock();
    const record = { epoch, stop: null, automatic }; active = record;
    if (automatic && context) void playDecoded(source, record, ready);
    else playMedia(source, record);
  }
  return {
    unlock, play, stop,
    setEnabled(value) { enabled = Boolean(value); if (!enabled) stop(); },
    destroy() {
      if (disposed) return;
      stop(); disposed = true; buffers.clear();
      try { if (context) Promise.resolve(context.close()).catch(() => {}); } catch {}
      context = null;
    },
  };
}
