import { isPetSkin } from '../preferences';
import { createPetSound, soundPools } from './sound.js';
import { HeadPressMotion, bellyAmount, clamp, easeGaze, warpPixels } from './motion-math.js';

const asset = path => new URL(`${import.meta.env.BASE_URL}naiwa/${path}`, document.baseURI).href;
const idleSource = asset('frog/idle.png');
const hoverSource = asset('frog/hover.png');
const stateSources = Object.fromEntries(
  ['think', 'celebrate', 'confused', 'sleep', 'eat'].map(action => [action, asset(`states/${action}.webp`)])
);
const closedEyes = asset('frog/blink/0/03.png');
const lyingSource = asset('frog/laugh/0421.png');

export const characters = [{
  id: 'frog', name: '奶蛙', subtitle: '黄身绿眼 · 原版奶蛙', poster: idleSource,
  actions: [
    { id: 'blink', label: '眨眨眼' }, { id: 'look', label: '看看你' },
    { id: 'poke', label: '戳肚子' }, { id: 'headpress', label: '按头回弹' },
    { id: 'hop', label: '轻轻跳' }, { id: 'sway', label: '晃一晃' },
    { id: 'think', label: '想一想' }, { id: 'sleep', label: '打个盹' },
    { id: 'celebrate', label: '开心一下' }, { id: 'confused', label: '歪头看看' },
    { id: 'laugh', label: '开怀大笑' }, { id: 'eat', label: '干饭' },
  ],
}];

const actionNames = new Set(characters[0].actions.map(item => item.id));
const durations = { poke: 1.1, hop: .85, sway: 1.8, think: 2.5, celebrate: 1.9, confused: 1.8, eat: 2.5 };

/** Local original-frame actor. Its parent owns drag/click arbitration and bubbles. */
export function createActor(host, { reducedMotion = false, skin = 'classic', onTap, onAction, onActionEnd } = {}) {
  let reduced = Boolean(reducedMotion), busy = false, disposed = false, pauseMode = null;
  let generation = 0, actionTimer = 0, ambientTimer = 0, frameTimer = 0, raf = 0;
  let resolveFrame = null, reboundSound = null, motion = null, previousTick = 0;
  let gazeX = 0, gazeY = 0, targetX = 0, targetY = 0, sequenceActive = false;
  let resting = ''; // Manual sleep and the final lying frame survive page suspension.
  let activeAction = null;
  let selectedSkin = isPetSkin(skin) ? skin : 'classic';
  let temporarySkin = null;
  const sounds = createPetSound({ asset, available: () => !disposed && pauseMode !== 'all' && !document.hidden });
  const head = new HeadPressMotion();
  const frames = new Map(); // At most eight decoded/in-flight sequence frames.
  const pixels = new Map(); // Only idle and hover are retained for local pixel warps.
  const failedStills = new Set();

  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'pocket-actor';
  button.dataset.character = 'frog';
  button.dataset.action = 'idle';
  button.setAttribute('aria-label', '和奶蛙互动');
  const body = document.createElement('span');
  body.className = 'pocket-actor__body';
  const still = document.createElement('img');
  still.className = 'pocket-actor__still';
  still.alt = '奶蛙';
  still.draggable = false;
  still.decoding = 'async';
  const canvas = document.createElement('canvas');
  canvas.className = 'pocket-actor__frames';
  canvas.width = 288;
  canvas.height = 368;
  canvas.hidden = true;
  canvas.setAttribute('aria-hidden', 'true');
  let context;
  try { context = canvas.getContext('2d'); } catch { context = null; }
  const fallback = document.createElement('span');
  fallback.className = 'pocket-actor__fallback';
  fallback.hidden = true;
  fallback.textContent = '奶蛙';
  body.append(still, canvas);
  button.append(body, fallback);
  host.append(button);

  function setAction(action, notify = false) {
    const changed = button.dataset.action !== action;
    button.dataset.action = action;
    button.dataset.busy = String(busy);
    if (busy) button.setAttribute('aria-busy', 'true');
    else button.removeAttribute('aria-busy');
    // State changes notify once, never once per animation frame.
    if ((notify || (changed && (action === 'idle' || action === 'lying'))) && typeof onAction === 'function') onAction(action);
  }

  function poseSource(action = 'idle') {
    const outfit = temporarySkin || selectedSkin;
    button.dataset.skin = outfit;
    if (action === 'lying') return lyingSource;
    if (temporarySkin || (outfit !== 'classic' && !stateSources[action])) return asset(`skins/${outfit}.webp`);
    return stateSources[action] || (action === 'poke' ? hoverSource : idleSource);
  }

  function showStill(source) {
    if (failedStills.has(source) && source !== idleSource) {
      source = source === stateSources.sleep && !failedStills.has(closedEyes) ? closedEyes : idleSource;
    }
    canvas.hidden = true;
    if (still.src !== source) still.src = source;
    const failed = failedStills.has(source);
    still.hidden = failed;
    fallback.hidden = !failed;
  }

  function showPoster() {
    showStill(poseSource());
    setAction('idle');
  }

  function showRest() {
    if (resting === 'sleep') { showStill(poseSource('sleep')); setAction('sleep'); }
    else if (resting === 'lying') { showStill(poseSource('lying')); setAction('lying'); }
    else showPoster();
  }

  function cancel({ audio = false } = {}) {
    generation += 1;
    clearTimeout(actionTimer);
    clearTimeout(ambientTimer);
    clearTimeout(frameTimer);
    cancelAnimationFrame(raf);
    raf = 0;
    if (resolveFrame) resolveFrame();
    resolveFrame = null;
    head.cancel();
    reboundSound = null;
    activeAction = null;
    temporarySkin = null;
    motion = null;
    sequenceActive = false;
    previousTick = 0;
    gazeX = gazeY = targetX = targetY = 0;
    body.style.transform = '';
    delete button.dataset.acknowledge;
    frames.clear();
    if (audio) sounds.stop();
  }

  function loadFrame(path) {
    const source = asset(path);
    if (!frames.has(source)) {
      const pending = new Promise((resolve, reject) => {
        const image = new Image();
        image.decoding = 'async';
        image.onload = () => resolve(image);
        image.onerror = () => reject(new Error(`Could not load actor frame: ${path}`));
        image.src = source;
      });
      pending.catch(() => {});
      frames.set(source, pending);
      while (frames.size > 8) frames.delete(frames.keys().next().value);
    }
    return frames.get(source);
  }

  function cachePixels(image, source) {
    if (!context || ![idleSource, hoverSource].includes(source) || pixels.has(source)) return;
    try {
      const buffer = document.createElement('canvas');
      buffer.width = canvas.width;
      buffer.height = canvas.height;
      const bufferContext = buffer.getContext('2d', { willReadFrequently: true });
      if (!bufferContext) return;
      bufferContext.drawImage(image, 0, 0);
      pixels.set(source, bufferContext.getImageData(0, 0, canvas.width, canvas.height));
    } catch {
      // Static original images remain usable if this browser cannot sample pixels.
    }
  }

  function renderWarp(belly = 0) {
    const source = still.src;
    const original = pixels.get(source);
    if (!context || !original) return;
    const output = warpPixels(original.data, canvas.width, canvas.height, { gazeX, gazeY, belly });
    context.putImageData(new ImageData(output, canvas.width, canvas.height), 0, 0);
    canvas.hidden = false;
    still.hidden = true;
    fallback.hidden = true;
  }

  function waitFrame(ms) {
    return new Promise(resolve => {
      resolveFrame = resolve;
      frameTimer = setTimeout(() => { resolveFrame = null; resolve(); }, ms);
    });
  }

  function scheduleAmbient() {
    clearTimeout(ambientTimer);
    if (disposed || pauseMode || reduced || resting || document.hidden) return;
    ambientTimer = setTimeout(() => perform(busy ? 'think' : 'blink', { silent: true, notify: false }), busy ? 6500 : 9000);
  }

  function finish(token, nextRest = '') {
    if (disposed || token !== generation) return;
    const completedAction = activeAction;
    activeAction = null;
    cancelAnimationFrame(raf);
    raf = 0;
    sequenceActive = false;
    motion = null;
    head.cancel();
    body.style.transform = '';
    frames.clear();
    resting = nextRest;
    temporarySkin = null;
    // Natural visual completion never truncates the original voice clip.
    showRest();
    scheduleAmbient();
    // Cancellation never reports completion. Notify after cleanup so the parent
    // may safely start the newest deferred business reaction from this callback.
    if (completedAction && typeof onActionEnd === 'function') onActionEnd(completedAction, nextRest || 'idle');
  }

  async function sequence(paths, token, fps = 30, nextRest = '', onFirstFrame) {
    sequenceActive = true;
    let started;
    try {
      for (let index = 0; index < paths.length; index += 1) {
        if (disposed || token !== generation || document.hidden) return;
        for (let next = index; next < Math.min(index + 5, paths.length); next += 1) loadFrame(paths[next]);
        const frame = await loadFrame(paths[index]);
        if (disposed || token !== generation || document.hidden) return;
        if (context) {
          try {
            context.clearRect(0, 0, canvas.width, canvas.height);
            context.drawImage(frame, 0, 0); // Native 288 × 368, without cropping or downsampling.
            canvas.hidden = false;
            still.hidden = true;
          } catch { context = null; }
        }
        // Some system WebViews cannot create/draw a Canvas. Keep the same
        // original frame sequence visible through a normal image instead.
        if (!context) showStill(frame.src);
        button.dataset.frame = String(index);
        fallback.hidden = true;
        if (index === 0) {
          await onFirstFrame?.();
          if (disposed || token !== generation || document.hidden) return;
          started = performance.now();
        }
        await waitFrame(Math.max(0, started + (index + 1) * 1000 / fps - performance.now()));
      }
      finish(token, nextRest);
    } catch {
      // An absent local frame safely returns to the unmodified original still.
      finish(token);
    }
  }

  function playAudio(action, silent, automatic = false, replaceAutomatic = false) {
    if (silent) return;
    return sounds.play(soundPools[action], { automatic, replaceAutomatic });
  }

  function startTick() {
    if (raf || disposed || pauseMode || document.hidden || reduced || sequenceActive || resting) return;
    previousTick = performance.now() / 1000;
    raf = requestAnimationFrame(tick);
  }

  function tick(time) {
    raf = 0;
    if (disposed || pauseMode || document.hidden || reduced || sequenceActive || resting) return;
    const now = time / 1000, dt = clamp(now - previousTick, 0, .08);
    previousTick = now;
    const wasHeld = head.held;
    head.advance(now);
    if (wasHeld && !head.held) { reboundSound?.(); reboundSound = null; }
    const elapsed = motion ? now - motion.started : 0;
    const progress = motion ? clamp(elapsed / motion.duration, 0, 1) : 0;
    const envelope = motion ? Math.sin(progress * Math.PI) : 0;
    let x = 0, y = 0, rotation = 0, scaleX = 1, scaleY = 1;
    let goalX = targetX, goalY = targetY, belly = 0;
    if (motion?.kind === 'poke') {
      belly = bellyAmount(elapsed);
      if (selectedSkin !== 'classic') {
        scaleX += belly * .025;
        scaleY -= belly * .02;
      }
    }
    if (motion?.kind === 'sway') { rotation = Math.sin(progress * Math.PI * 4) * 4 * envelope; x = Math.sin(progress * Math.PI * 4) * 3 * envelope; }
    if (motion?.kind === 'hop') { y = -Math.sin(progress * Math.PI) * 17; scaleX = 1 - envelope * .025; scaleY = 1 + envelope * .025; }
    if (motion?.kind === 'think') { rotation = -2.4 * envelope; goalX = -.65 * envelope; goalY = -.7 * envelope; scaleY = 1 + .006 * envelope; }
    if (motion?.kind === 'celebrate') { y = -Math.abs(Math.sin(progress * Math.PI * 3)) * 13 * envelope; rotation = Math.sin(progress * Math.PI * 4) * 3.5 * envelope; }
    if (motion?.kind === 'confused') { rotation = Math.sin(progress * Math.PI * 3) * 5 * envelope; goalX = Math.sin(progress * Math.PI * 3) * .85; goalY = -.25 * envelope; }
    if (head.active) {
      // Painter.cs uses the original feet as the anchor and preserves apparent volume.
      scaleY *= clamp(1 - head.amount, .70, 1.10);
      scaleX *= 1 / Math.sqrt(clamp(1 - head.amount, .70, 1.10));
    }
    gazeX = easeGaze(gazeX, goalX, dt);
    gazeY = easeGaze(gazeY, goalY, dt);
    body.style.transform = `translate(${x}px, ${y}px) rotate(${rotation}deg) scale(${scaleX}, ${scaleY})`;
    const needsPixels = Math.abs(gazeX) + Math.abs(gazeY) + Math.abs(belly) > .001;
    if (needsPixels) renderWarp(belly);
    else if (!canvas.hidden) showStill(poseSource(activeAction));
    if (motion && elapsed >= motion.duration) { finish(generation); return; }
    if (button.dataset.action === 'headpress' && !head.active) { finish(generation); return; }
    const unsettledGaze = Math.abs(gazeX - goalX) + Math.abs(gazeY - goalY) > .001;
    if (motion || head.active || unsettledGaze) raf = requestAnimationFrame(tick);
  }

  function perform(requested, { silent = false, notify = true, automatic = false, replaceAutomatic = false, skin: sceneSkin, sound } = {}) {
    if (disposed || document.hidden || (pauseMode && (silent || automatic))) return;
    pauseMode = null;
    const action = actionNames.has(requested) ? requested : 'poke';
    cancel();
    resting = '';
    temporarySkin = isPetSkin(sceneSkin) && sceneSkin !== 'classic' && sceneSkin !== 'masterpiece' ? sceneSkin : null;
    showStill(poseSource(action));
    const token = generation;
    activeAction = action;
    setAction(action, notify);
    const cue = () => playAudio(sound || action, silent, automatic, replaceAutomatic);
    const delayedCue = !reduced && (action === 'laugh' || action === 'headpress');
    if (!delayedCue) cue();
    else if (!silent && !automatic) void sounds.unlock();
    if (action === 'sleep') {
      if (temporarySkin) actionTimer = setTimeout(() => finish(token), 2500);
      else resting = 'sleep';
      return;
    }
    if (reduced) {
      button.dataset.acknowledge = 'true';
      actionTimer = setTimeout(() => { delete button.dataset.acknowledge; finish(token); }, 800);
      return;
    }
    if (action === 'laugh') {
      sequence(Array.from({ length: 422 }, (_, i) => `frog/laugh/${String(i).padStart(4, '0')}.png`), token, 30, 'lying', cue);
    } else if ((action === 'blink' || action === 'look') && (temporarySkin || selectedSkin !== 'classic')) {
      // Outfits use a single still, including during ambient glances.
      actionTimer = setTimeout(() => finish(token), 800);
    } else if (action === 'blink') {
      sequence(Array.from({ length: 7 }, (_, i) => `frog/blink/0/${String(i).padStart(2, '0')}.png`), token);
    } else if (action === 'look') {
      const order = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0];
      sequence(order.map(i => `frog/look/${String(i).padStart(2, '0')}.png`), token, 18);
    } else if (action === 'headpress') {
      reboundSound = cue;
      head.demo(performance.now() / 1000);
      startTick();
    } else {
      motion = { kind: action, started: performance.now() / 1000, duration: durations[action] };
      startTick();
    }
  }

  function wake({ silent = true } = {}) {
    if (disposed) return;
    cancel();
    pauseMode = null;
    resting = '';
    showPoster();
    scheduleAmbient();
    playAudio('wake', silent);
  }

  function pressHead(amount) {
    if (disposed || document.hidden) return;
    if (!head.held) {
      cancel();
      pauseMode = null;
      resting = '';
      showStill(poseSource());
      activeAction = 'headpress';
      setAction('headpress');
      head.begin(performance.now() / 1000);
    }
    if (reduced) { button.dataset.acknowledge = 'true'; return; }
    head.pull(clamp(amount, 0, 1) * 100, 300);
    startTick();
  }

  function releaseHead({ silent = true } = {}) {
    if (disposed || !head.held) return;
    head.release();
    playAudio('headpress', silent);
    delete button.dataset.acknowledge;
    if (reduced || pauseMode || document.hidden) { finish(generation); return; }
    startTick();
  }

  const click = event => {
    if (disposed) return;
    if (typeof onTap === 'function') onTap(event);
    else if (resting) wake({ silent: false });
    else perform('poke');
  };
  const suspendForPage = () => {
    if (disposed) return;
    cancel({ audio: true });
    showRest();
  };
  const hidden = () => { if (document.hidden) suspendForPage(); else if (!pauseMode) resume(); };
  const pageHide = () => suspendForPage();
  const pageShow = () => { if (!pauseMode) resume(); };

  function pause(mode) {
    if (disposed) return;
    pauseMode = mode;
    cancel({ audio: mode === 'all' });
    showRest();
  }
  function resume() {
    if (disposed) return;
    pauseMode = null;
    cancel();
    showRest();
    scheduleAmbient();
  }

  still.onerror = () => {
    const source = still.src;
    failedStills.add(source);
    if (source !== idleSource) { showStill(source); return; }
    still.hidden = true;
    if (canvas.hidden) fallback.hidden = false;
  };
  still.onload = () => {
    if (disposed) return;
    failedStills.delete(still.src);
    cachePixels(still, still.src);
    if (canvas.hidden) { fallback.hidden = true; still.hidden = false; }
    if (motion || head.active || Math.abs(targetX) + Math.abs(targetY) > .001) startTick();
  };
  button.addEventListener('click', click);
  document.addEventListener('visibilitychange', hidden);
  window.addEventListener('pagehide', pageHide);
  window.addEventListener('pageshow', pageShow);
  showPoster();
  scheduleAmbient();

  return {
    setCharacter() { busy = false; wake(); }, // Compatibility: this preview only offers frog.
    setSkin(value) {
      if (disposed || !isPetSkin(value) || value === selectedSkin) return;
      selectedSkin = value;
      if (temporarySkin || sequenceActive) return;
      showStill(poseSource(resting || activeAction || 'idle'));
    },
    play: perform,
    playSound(cue) { playAudio(cue, false); },
    playCameoSound(guest, { automatic = false } = {}) {
      if (guest !== 'egg' && guest !== 'mouse') return;
      sounds.play(soundPools[guest], { automatic, replaceAutomatic: true });
    },
    unlockAudio() { void sounds.unlock(); },
    lookAt(x, y) {
      if (disposed || pauseMode || reduced || document.hidden || resting || sequenceActive) return;
      targetX = clamp(x, -1, 1);
      targetY = clamp(y, -1, 1);
      startTick();
    },
    releaseGaze() {
      if (disposed) return;
      targetX = targetY = 0;
      startTick();
    },
    pressHead,
    releaseHead,
    wake,
    setBusy(value, { preserveAction = false } = {}) {
      if (disposed) return;
      busy = Boolean(value);
      if (preserveAction) {
        button.dataset.busy = String(busy);
        if (busy) button.setAttribute('aria-busy', 'true');
        else button.removeAttribute('aria-busy');
        return;
      }
      cancel();
      resting = '';
      showPoster();
      if (busy && !pauseMode && !reduced && !document.hidden) perform('think', { silent: true, notify: false });
      else scheduleAmbient();
    },
    setReducedMotion(value) {
      if (disposed) return;
      reduced = Boolean(value);
      cancel();
      showRest();
      scheduleAmbient();
    },
    setSound(value) { sounds.setEnabled(value); },
    hold({ stopSound = false } = {}) {
      pause('motion');
      if (stopSound) sounds.interrupt();
    },
    stop() { pause('all'); },
    resume,
    destroy() {
      if (disposed) return;
      cancel({ audio: true });
      disposed = true;
      sounds.destroy();
      pixels.clear();
      still.onload = still.onerror = null;
      button.removeEventListener('click', click);
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('pagehide', pageHide);
      window.removeEventListener('pageshow', pageShow);
      button.remove();
    },
  };
}
