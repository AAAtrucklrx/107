import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ActorHandle, ActorState } from './actor.js';
import type { FloatingPetHandle, PetContext } from './floating-pet.js';

const requestedFrames: string[] = [];
let failingFrame = '';
let hidden = false;
let activeGesture = false;
let actor: ActorHandle | undefined;
let floating: FloatingPetHandle | undefined;
let host: HTMLDivElement;
const audioInstances: TestAudio[] = [];
const context = {
  clearRect: vi.fn(), drawImage: vi.fn((_image: unknown, _x: number, _y: number) => {}), putImageData: vi.fn(),
  getImageData: vi.fn(() => ({ data: new Uint8ClampedArray(288 * 368 * 4) })),
};

class TestFrame {
  decoding = '';
  private source = '';
  get src() { return this.source; }
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  set src(value: string) {
    this.source = value;
    requestedFrames.push(value);
    setTimeout(() => {
      if (failingFrame && value.includes(failingFrame)) this.onerror?.();
      else this.onload?.();
    }, 0);
  }
}

class TestAudio {
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  volume = 1;
  preload = '';
  play = vi.fn(async () => {});
  pause = vi.fn();
  load = vi.fn();
  removeAttribute = vi.fn();
  constructor(readonly src: string) { audioInstances.push(this); }
}

beforeEach(() => {
  vi.resetModules();
  vi.useFakeTimers();
  vi.setSystemTime(0);
  vi.stubEnv('BASE_URL', '/campus/');
  vi.spyOn(performance, 'now').mockImplementation(() => Date.now());
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(context as unknown as CanvasRenderingContext2D);
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => setTimeout(() => callback(performance.now()), 16));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => clearTimeout(id));
  vi.stubGlobal('Image', TestFrame);
  vi.stubGlobal('Audio', TestAudio);
  vi.stubGlobal('navigator', { userActivation: { get isActive() { return activeGesture; } } });
  vi.stubGlobal('ImageData', class { constructor(readonly data: Uint8ClampedArray, readonly width: number, readonly height: number) {} });
  hidden = false;
  activeGesture = false;
  failingFrame = '';
  requestedFrames.length = 0;
  context.drawImage.mockClear();
  audioInstances.length = 0;
  host = document.createElement('div');
  document.body.append(host);
});

afterEach(() => {
  floating?.destroy();
  floating = undefined;
  actor?.destroy();
  actor = undefined;
  host.remove();
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const button = () => host.querySelector<HTMLButtonElement>('.pocket-actor')!;
const action = () => button().dataset.action;
const still = () => host.querySelector<HTMLImageElement>('.pocket-actor__still')!;

async function mount(onAction?: (state: ActorState) => void) {
  const module = await import('./actor.js');
  actor = module.createActor(host, { onAction });
  return module;
}

describe('original-frame actor runtime', () => {
  it('exposes a deliberate audio unlock for asynchronous business cues', async () => {
    await mount();
    expect(actor!.unlockAudio).toBeTypeOf('function');
  });
  it('plays the requested Andi original for a belly tap without a synthesized oscillator', async () => {
    const createOscillator = vi.fn();
    vi.stubGlobal('AudioContext', class {
      state = 'running';
      createOscillator = createOscillator;
      close = vi.fn(async () => {});
    });
    await mount(); actor!.setSound(true); activeGesture = true;
    actor!.play('poke');
    await vi.advanceTimersByTimeAsync(0);
    expect(audioInstances).toHaveLength(1);
    expect(audioInstances[0].src).toContain('/audio/frog-andi.mp3');
    expect(audioInstances[0].play).toHaveBeenCalledOnce();
    expect(createOscillator).not.toHaveBeenCalled();
  });
  it('does not let an automatic cue wake a paused actor', async () => {
    await mount(); actor!.setSound(true); activeGesture = true;
    actor!.stop(); actor!.play('celebrate', { automatic: true });
    expect(action()).toBe('idle');
    expect(audioInstances).toHaveLength(0);
  });

  it('animates original images when Canvas 2D is unavailable', async () => {
    vi.mocked(HTMLCanvasElement.prototype.getContext).mockReturnValue(null);
    await mount();
    actor!.play('laugh', { silent: true });
    await vi.advanceTimersByTimeAsync(1000);
    expect(action()).toBe('laugh');
    expect(still().src).toContain('/laugh/');
    const first = still().src;
    await vi.advanceTimersByTimeAsync(1000);
    expect(still().src).not.toBe(first);
    await vi.advanceTimersByTimeAsync(12500);
    expect(action()).toBe('lying');
    expect(new Set(requestedFrames.filter(source => source.includes('/laugh/'))).size).toBe(422);
  });

  it('falls back to original image frames if Canvas 2D initialization throws', async () => {
    vi.mocked(HTMLCanvasElement.prototype.getContext).mockImplementation(() => { throw new Error('Unsupported renderer'); });
    await mount();
    actor!.play('look', { silent: true });
    await vi.advanceTimersByTimeAsync(300);
    expect(action()).toBe('look');
    expect(still().src).toContain('/look/');
  });

  it('keeps a sequence moving if the first canvas draw fails', async () => {
    context.drawImage.mockImplementationOnce(() => { throw new Error('Canvas renderer lost'); });
    await mount(); actor!.play('look', { silent: true });
    await vi.advanceTimersByTimeAsync(300);
    expect(still()).not.toHaveAttribute('hidden');
    const first = still().src;
    await vi.advanceTimersByTimeAsync(300);
    expect(still().src).not.toBe(first);
  });

  it('lets the browser decide playback when userActivation is unavailable', async () => {
    vi.stubGlobal('navigator', {});
    await mount(); actor!.setSound(true);
    actor!.play('look', { silent: true });
    expect(audioInstances).toHaveLength(0);
    actor!.play('look');
    expect(audioInstances).toHaveLength(1);
    expect(audioInstances[0].play).toHaveBeenCalledOnce();
  });

  it.each([
    ['headpress', 'frog-gajiaosai.mp3'], ['confused', 'frog-gajiaosai.mp3'],
    ['hop', 'frog-gagadilashui.mp3'], ['sway', 'frog-gagadilashui.mp3'], ['celebrate', 'frog-gagadilashui.mp3'],
  ] as const)('gives explicit %s its original short voice, but keeps automatic actions quiet', async (name, source) => {
    await mount(); actor!.setSound(true); activeGesture = true;
    actor!.play(name, { silent: true });
    expect(audioInstances).toHaveLength(0);
    actor!.play(name);
    expect(audioInstances).toHaveLength(1);
    expect(audioInstances[0].src).toContain(source);
  });

  it('allows deliberate head release and waking to speak without enabling automatic speech', async () => {
    await mount(); actor!.setSound(true); activeGesture = true;
    actor!.pressHead(.7); actor!.releaseHead({ silent: false });
    expect(audioInstances[0]?.src).toContain('frog-gajiaosai.mp3');
    audioInstances[0].onended?.();
    actor!.play('sleep'); actor!.wake({ silent: false });
    expect(audioInstances[1]?.src).toContain('frog-hello.mp3');
  });

  it('uses the Vite base for original assets and lets the parent own click arbitration', async () => {
    const { createActor, characters } = await import('./actor.js');
    const onTap = vi.fn();
    actor = createActor(host, { onTap });
    expect(characters.map(character => character.id)).toEqual(['frog']);
    expect(new URL(characters[0].poster).pathname).toBe('/campus/naiwa/frog/idle.png');
    button().click();
    expect(onTap).toHaveBeenCalledOnce();
    expect(action()).toBe('idle');
    expect(requestedFrames).toEqual([]);
  });

  it('keeps the original closed-eye image asleep across suspension until wake', async () => {
    await mount();
    actor!.play('sleep');
    await vi.advanceTimersByTimeAsync(20000);
    expect(action()).toBe('sleep');
    expect(new URL(still().src).pathname).toBe('/campus/naiwa/frog/blink/0/03.png');
    hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    window.dispatchEvent(new Event('pageshow'));
    expect(action()).toBe('sleep');
    actor!.wake();
    expect(action()).toBe('idle');
  });

  it('plays every original laugh frame and holds the last lying frame', async () => {
    const onAction = vi.fn();
    await mount(onAction);
    actor!.play('laugh', { silent: true });
    await vi.advanceTimersByTimeAsync(14500);
    expect(action()).toBe('lying');
    const laughFrames = new Set(requestedFrames.filter(source => source.includes('/laugh/')));
    expect(laughFrames.size).toBe(422);
    expect(new URL(still().src).pathname).toBe('/campus/naiwa/frog/laugh/0421.png');
    expect(onAction.mock.calls.map(([state]) => state)).toEqual(['laugh', 'lying']);
    actor!.stop();
    actor!.resume();
    expect(action()).toBe('lying');
    actor!.wake();
    expect(action()).toBe('idle');
  });

  it('requires sound plus a user gesture and preserves a playing clip across visual completion', async () => {
    await mount();
    actor!.play('look');
    expect(audioInstances).toHaveLength(0);
    actor!.setSound(true);
    actor!.play('look');
    expect(audioInstances).toHaveLength(0);
    activeGesture = true;
    actor!.play('look', { silent: true });
    actor!.setBusy(true);
    await vi.advanceTimersByTimeAsync(3000);
    expect(audioInstances).toHaveLength(0);
    actor!.play('look');
    expect(audioInstances).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1200);
    expect(action()).toBe('idle');
    actor!.setBusy(true);
    actor!.play('look');
    expect(audioInstances).toHaveLength(1);
    expect(audioInstances[0].pause).not.toHaveBeenCalled();
    audioInstances[0].onended?.();
    expect(audioInstances[0].pause).toHaveBeenCalledOnce();
    actor!.play('look');
    expect(audioInstances).toHaveLength(2);
    hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    expect(audioInstances[1].pause).toHaveBeenCalledOnce();
  });

  it('falls back to the original poster on a missing sequence frame and remembers failed stills', async () => {
    await mount();
    failingFrame = '/laugh/0002.png';
    actor!.play('laugh', { silent: true });
    await vi.advanceTimersByTimeAsync(500);
    expect(action()).toBe('idle');
    expect(still()).not.toHaveAttribute('hidden');
    expect(new URL(still().src).pathname).toBe('/campus/naiwa/frog/idle.png');
    still().dispatchEvent(new Event('error'));
    actor!.wake();
    expect(still()).toHaveAttribute('hidden');
    expect(host.querySelector('.pocket-actor__fallback')).not.toHaveAttribute('hidden');
  });

  it('supports spring release and local gaze while reduced motion stays static', async () => {
    await mount();
    still().dispatchEvent(new Event('load'));
    actor!.lookAt(1, -.5);
    await vi.advanceTimersByTimeAsync(300);
    expect(context.putImageData).toHaveBeenCalled();
    actor!.releaseGaze();
    actor!.pressHead(.8);
    await vi.advanceTimersByTimeAsync(500);
    expect(action()).toBe('headpress');
    expect(host.querySelector<HTMLElement>('.pocket-actor__body')!.style.transform).not.toBe('');
    actor!.releaseHead();
    await vi.advanceTimersByTimeAsync(2000);
    expect(action()).toBe('idle');
    actor!.setReducedMotion(true);
    actor!.play('hop');
    expect(button().dataset.acknowledge).toBe('true');
    expect(host.querySelector<HTMLElement>('.pocket-actor__body')!.style.transform).toBe('');
    await vi.advanceTimersByTimeAsync(900);
    expect(action()).toBe('idle');
  });

  it('keeps an explicit pause through visibility changes and cancels work after destroy', async () => {
    const onAction = vi.fn();
    await mount(onAction);
    actor!.play('hop');
    actor!.stop();
    hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    window.dispatchEvent(new Event('pageshow'));
    await vi.advanceTimersByTimeAsync(15000);
    expect(action()).toBe('idle');
    expect(requestedFrames).toEqual([]);
    actor!.resume();
    actor!.play('confused');
    actor!.destroy();
    expect(host).toBeEmptyDOMElement();
    const calls = onAction.mock.calls.length;
    await vi.advanceTimersByTimeAsync(15000);
    window.dispatchEvent(new Event('pageshow'));
    expect(onAction.mock.calls).toHaveLength(calls);
    expect(vi.getTimerCount()).toBe(0);
  });
});


async function mountFloating() {
  const { createFloatingPet } = await import('./floating-pet.js');
  Object.defineProperties(host, { clientWidth: { value: 390 }, clientHeight: { value: 844 } });
  host.getBoundingClientRect = () => new DOMRect(0, 0, 390, 844);
  floating = createFloatingPet(host, { sound: true });
  return floating;
}

const drawnLaughFrames = () => context.drawImage.mock.calls
  .map(call => call[0] as TestFrame)
  .filter(frame => frame?.src?.includes('/laugh/'))
  .map(frame => frame.src.split('/').at(-1));

describe('real actor with business state updates', () => {
  it('plays grade laughter audio even when the preceding academic navigation is still speaking', async () => {
    const pet = await mountFloating();
    pet.setSound(true); activeGesture = true; pet.unlockAudio(); activeGesture = false;
    pet.feedback({ kind: 'navigate', id: 'academic-navigation', action: 'look' });
    await vi.advanceTimersByTimeAsync(0);
    expect(audioInstances[0].src).toContain('/audio/frog-hello.mp3');
    pet.feedback({ kind: 'grade', id: 'grade-audio', action: 'laugh', message: '少废话你GPA多少' });
    await vi.advanceTimersByTimeAsync(100);
    expect(action()).toBe('laugh');
    expect(audioInstances).toHaveLength(2);
    expect(audioInstances[0].pause).toHaveBeenCalledOnce();
    expect(audioInstances[1].src).toContain('/audio/frog-original-laugh.wav');
    expect(audioInstances[1].play).toHaveBeenCalledOnce();
    pet.feedback({ kind: 'grade', id: 'grade-audio', action: 'laugh' });
    expect(audioInstances).toHaveLength(2);
  });
  it('plays all 422 original frames for grade feedback while preserving the exact grade bubble against navigation', async () => {
    const pet = await mountFloating();
    pet.feedback({ kind: 'navigate', id: 'navigation-before', action: 'sway' });
    pet.feedback({ kind: 'grade', id: 'grade-visit', action: 'laugh', message: '少废话你GPA多少' });
    await vi.advanceTimersByTimeAsync(2000);
    pet.feedback({ kind: 'navigate', id: 'navigation-after', action: 'look' });
    pet.setContext({ view: 'academic' });
    expect(action()).toBe('laugh');
    expect(host.querySelector('.pet-bubble')).toHaveTextContent(/^少废话你GPA多少$/);
    await vi.advanceTimersByTimeAsync(12500);
    expect(drawnLaughFrames()).toEqual(Array.from({ length: 422 }, (_, index) => `${String(index).padStart(4, '0')}.png`));
    expect(action()).toBe('lying');
    expect(host.querySelector('.pet-bubble')).toHaveTextContent(/^少废话你GPA多少$/);
    pet.feedback({ kind: 'grade', id: 'grade-visit', action: 'laugh', message: '少废话你GPA多少' });
    await vi.advanceTimersByTimeAsync(2000);
    expect(drawnLaughFrames()).toHaveLength(422);
  });

  const updates: Array<{ name: string; update: PetContext; next: string; message: string }> = [
    { name: 'answer completion', update: { phase: 'done', message: '查询已完成' }, next: 'celebrate', message: '查询已完成' },
    { name: 'answer failure', update: { phase: 'error', message: '查询未完成' }, next: 'confused', message: '查询未完成' },
    { name: 'return to idle', update: { phase: 'idle', message: '等你下一句话' }, next: 'idle', message: '等你下一句话' },
    { name: 'login progress', update: { login: 'sync' }, next: 'think', message: '把你的校园数据带回来' },
  ];

  it.each(updates)('finishes all 422 laugh frames before reacting to $name', async ({ update, next, message }) => {
    const pet = await mountFloating();
    pet.setContext({ phase: 'working', question: '我的课表' });
    activeGesture = true;
    pet.play('laugh');
    await vi.advanceTimersByTimeAsync(2000);
    pet.setContext(update);
    expect(host.querySelector('.pet-bubble')).toHaveTextContent(message);
    expect(action()).toBe('laugh');
    expect(button().dataset.busy).toBe(String(Boolean(update.login)));
    await vi.advanceTimersByTimeAsync(12500);
    expect(drawnLaughFrames()).toEqual(Array.from({ length: 422 }, (_, index) => `${String(index).padStart(4, '0')}.png`));
    expect(action()).toBe(next);
    expect(audioInstances).toHaveLength(1);
    expect(audioInstances[0].pause).not.toHaveBeenCalled();
  });

  it('applies only the newest pending context after a user action ends', async () => {
    const pet = await mountFloating();
    pet.setContext({ phase: 'working', question: '我的成绩' });
    pet.play('laugh');
    await vi.advanceTimersByTimeAsync(1000);
    pet.setContext({ phase: 'done', message: '第一份结果' });
    pet.setContext({ login: 'sync' });
    pet.setContext({ login: null, phase: 'error', message: '最新请求失败' });
    expect(action()).toBe('laugh');
    await vi.advanceTimersByTimeAsync(13500);
    expect(drawnLaughFrames()).toHaveLength(422);
    expect(action()).toBe('confused');
    expect(host.querySelector('.pet-bubble')).toHaveTextContent('最新请求失败');
  });

  it('allows a new explicit action to replace laughter and then restores pending work', async () => {
    const pet = await mountFloating();
    pet.setContext({ phase: 'working', question: '我的课表' });
    pet.play('laugh');
    await vi.advanceTimersByTimeAsync(1000);
    pet.setContext({ phase: 'done', message: '查好了' });
    pet.play('hop');
    expect(action()).toBe('hop');
    await vi.advanceTimersByTimeAsync(1000);
    expect(drawnLaughFrames().length).toBeLessThan(422);
    expect(action()).toBe('celebrate');
  });

  it('keeps the original lying last frame when there is no pending business reaction', async () => {
    const pet = await mountFloating();
    pet.play('laugh');
    await vi.advanceTimersByTimeAsync(14500);
    expect(drawnLaughFrames()).toHaveLength(422);
    expect(action()).toBe('lying');
    expect(new URL(still().src).pathname).toBe('/campus/naiwa/frog/laugh/0421.png');
    await vi.advanceTimersByTimeAsync(10000);
    expect(action()).toBe('lying');
    expect(drawnLaughFrames()).toHaveLength(422);
  });

  it('holds a user-requested sleep through business updates until the user interacts', async () => {
    const pet = await mountFloating();
    pet.play('sleep');
    pet.setContext({ phase: 'working', question: '我的课表', message: '正在读取课表' });
    await vi.advanceTimersByTimeAsync(20000);
    expect(action()).toBe('sleep');
    expect(new URL(still().src).pathname).toBe('/campus/naiwa/frog/blink/0/03.png');
    expect(button().dataset.busy).toBe('true');
    button().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(action()).toBe('poke');
    await vi.advanceTimersByTimeAsync(1200);
    expect(action()).toBe('think');
    expect(host.querySelector('.pet-bubble')).toHaveTextContent('正在读取课表');
  });

  it.each(['hidden', 'background'] as const)('stops immediately when %s and restores the newest context on return', async mode => {
    const pet = await mountFloating();
    activeGesture = true;
    pet.play('laugh');
    await vi.advanceTimersByTimeAsync(1000);
    if (mode === 'hidden') pet.hide();
    else { hidden = true; document.dispatchEvent(new Event('visibilitychange')); }
    pet.setContext({ phase: 'error', message: '稍后重试' });
    const count = drawnLaughFrames().length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(drawnLaughFrames()).toHaveLength(count);
    expect(count).toBeLessThan(422);
    expect(audioInstances[0].pause).toHaveBeenCalledOnce();
    if (mode === 'hidden') pet.show();
    else { hidden = false; document.dispatchEvent(new Event('visibilitychange')); }
    expect(action()).toBe('confused');
    expect(audioInstances).toHaveLength(1);
  });

  it('stops a user action immediately on pause and resumes the latest context without replaying it', async () => {
    const pet = await mountFloating();
    activeGesture = true;
    pet.play('laugh');
    await vi.advanceTimersByTimeAsync(1000);
    pet.setContext({ phase: 'done', message: '完成' });
    pet.setPaused(true);
    const count = drawnLaughFrames().length;
    await vi.advanceTimersByTimeAsync(15000);
    expect(drawnLaughFrames()).toHaveLength(count);
    expect(action()).toBe('idle');
    expect(audioInstances[0].pause).toHaveBeenCalledOnce();
    pet.setPaused(false);
    expect(action()).toBe('celebrate');
    expect(audioInstances).toHaveLength(1);
  });
});


describe('actor completion contract', () => {
  it('reports only natural completion, so replacing or stopping an action cannot flush stale work', async () => {
    const { createActor } = await import('./actor.js');
    const onActionEnd = vi.fn();
    actor = createActor(host, { onActionEnd });
    actor.play('hop');
    await vi.advanceTimersByTimeAsync(200);
    actor.stop();
    await vi.advanceTimersByTimeAsync(1200);
    expect(onActionEnd).not.toHaveBeenCalled();
    actor.play('look');
    await vi.advanceTimersByTimeAsync(200);
    actor.play('blink');
    await vi.advanceTimersByTimeAsync(1000);
    expect(onActionEnd.mock.calls).toEqual([['blink', 'idle']]);
    actor.pressHead(.6);
    await vi.advanceTimersByTimeAsync(300);
    actor.releaseHead();
    await vi.advanceTimersByTimeAsync(2000);
    expect(onActionEnd.mock.calls).toEqual([['blink', 'idle'], ['headpress', 'idle']]);
  });
});
