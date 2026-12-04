import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import manifest from '../../../public/naiwa/asset-manifest.json';
let gesture = false, visible = true;
const nodes: TestNode[] = [], contexts: TestContext[] = [], html: TestAudio[] = [];
class TestNode {
  buffer: unknown; type = ''; onended: (() => void) | null = null;
  frequency = { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() };
  gain = { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() };
  connect = vi.fn(); disconnect = vi.fn(); start = vi.fn(); stop = vi.fn();
  constructor() { nodes.push(this); }
}
class TestContext {
  state = 'suspended'; currentTime = 10; destination = {};
  resume = vi.fn(async () => { this.state = 'running'; }); close = vi.fn(async () => { this.state = 'closed'; });
  decodeAudioData = vi.fn(async (_buffer: ArrayBuffer): Promise<unknown> => ({ duration: 1.2 }));
  createBufferSource = () => new TestNode(); createGain = () => new TestNode(); createOscillator = () => new TestNode();
  constructor() { contexts.push(this); }
}
class TestAudio {
  onended: (() => void) | null = null; onerror: (() => void) | null = null;
  volume = 1; preload = ''; play = vi.fn(async () => {}); pause = vi.fn(); removeAttribute = vi.fn(); load = vi.fn();
  constructor(readonly src: string) { html.push(this); }
}
let sound: ReturnType<typeof import('./sound.js')['createPetSound']>;
const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
beforeEach(async () => {
  gesture = false; visible = true; nodes.length = contexts.length = html.length = 0;
  vi.stubGlobal('navigator', { userActivation: { get isActive() { return gesture; } } });
  vi.stubGlobal('AudioContext', TestContext); vi.stubGlobal('webkitAudioContext', undefined); vi.stubGlobal('Audio', TestAudio);
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(4) })));
  const { createPetSound } = await import('./sound.js');
  sound = createPetSound({ asset: (path: string) => `https://localhost/naiwa/${path}`, available: () => visible });
});
afterEach(() => { sound?.destroy(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
describe('pet sound consent and lifecycle', () => {
  it('does not create audio on load or enable without a current gesture', async () => {
    sound.setEnabled(true); sound.unlock(); sound.play('audio/hello.mp3', { automatic: true }); await flush();
    expect(contexts).toHaveLength(0); expect(html).toHaveLength(0); expect(nodes).toHaveLength(0);
  });
  it('unlocks in a gesture and plays asynchronous completion after that gesture ends', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush(); gesture = false;
    sound.play('audio/hello.mp3', { automatic: true }); await flush();
    expect(contexts[0].resume).toHaveBeenCalledOnce(); expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
    expect(html).toHaveLength(0); expect(fetch).toHaveBeenCalledWith('https://localhost/naiwa/audio/hello.mp3', expect.anything());
  });
  it('waits for the trusted unlock when the first question cue arrives in the same click', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock();
    sound.play('audio/hello.mp3', { automatic: true }); gesture = false; await flush();
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
  });
  it('reuses a decoded local clip without another fetch', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush(); gesture = false;
    sound.play('audio/hello.mp3', { automatic: true }); await flush();
    nodes.find(n => n.start.mock.calls.length)!.onended?.();
    sound.play('audio/hello.mp3', { automatic: true }); await flush();
    expect(fetch).toHaveBeenCalledOnce(); expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(2);
  });
  it('releases a rejected HTML clip so later deliberate playback remains possible', async () => {
    sound.setEnabled(true); gesture = true;
    const constructor = TestAudio;
    vi.stubGlobal('Audio', class extends constructor {
      constructor(src: string) { super(src); this.play.mockRejectedValueOnce(new Error('Autoplay denied')); }
    });
    sound.play('audio/hello.mp3'); await flush();
    expect(html[0].pause).toHaveBeenCalledOnce();
    vi.stubGlobal('Audio', TestAudio); sound.play('audio/laugh.wav');
    expect(html).toHaveLength(2);
  });
  it('plays the requested Andi original as normal media without creating an oscillator', async () => {
    sound.setEnabled(true); gesture = true; sound.play('audio/frog-andi.mp3'); await flush();
    expect(html).toHaveLength(1); expect(html[0].src).toContain('/audio/frog-andi.mp3');
    expect(html[0].play).toHaveBeenCalledOnce(); expect(nodes).toHaveLength(0); expect(fetch).not.toHaveBeenCalled();
  });
  it('preserves the full explicit laugh and rejects overlapping completion cues', async () => {
    sound.setEnabled(true); gesture = true; sound.play('audio/frog-original-laugh.wav'); await flush(); gesture = false;
    sound.play('audio/hello.mp3', { automatic: true }); await flush();
    expect(html[0].src).toContain('frog-original-laugh.wav'); expect(html[0].pause).not.toHaveBeenCalled(); expect(fetch).not.toHaveBeenCalled();
    html[0].onended?.(); sound.play('audio/hello.mp3', { automatic: true }); await flush();
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
  });
  it('lets grade laughter replace a playing navigation cue without losing the audio unlock', async () => {
    sound.setEnabled(true); gesture = true; await sound.unlock(); gesture = false;
    sound.play('audio/frog-hello.mp3', { automatic: true }); await flush();
    const navigation = nodes.find(n => n.start.mock.calls.length)!;
    sound.play('audio/frog-original-laugh.wav', { automatic: true, replaceAutomatic: true }); await flush();
    expect(navigation.stop).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenLastCalledWith('https://localhost/naiwa/audio/frog-original-laugh.wav', expect.anything());
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(2);
    expect(contexts[0].resume).toHaveBeenCalledOnce();
  });
  it('discards a late navigation decode after grade laughter has taken over', async () => {
    sound.setEnabled(true); gesture = true; await sound.unlock(); gesture = false;
    let resolve!: (value: unknown) => void;
    contexts[0].decodeAudioData.mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    sound.play('audio/frog-hello.mp3', { automatic: true }); await flush();
    sound.play('audio/frog-original-laugh.wav', { automatic: true, replaceAutomatic: true }); await flush();
    expect(fetch).toHaveBeenLastCalledWith('https://localhost/naiwa/audio/frog-original-laugh.wav', expect.anything());
    const laugh = nodes.find(n => n.start.mock.calls.length)!;
    expect(laugh).toBeDefined();
    resolve({ duration: 1 }); await flush();
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
    expect(laugh.stop).not.toHaveBeenCalled();
  });
  it('replaces the navigation cue while the first gesture is still unlocking audio', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock();
    sound.play('audio/frog-hello.mp3', { automatic: true });
    sound.play('audio/frog-original-laugh.wav', { automatic: true, replaceAutomatic: true });
    gesture = false; await flush();
    expect(fetch).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenCalledWith('https://localhost/naiwa/audio/frog-original-laugh.wav', expect.anything());
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
  });
  it('does not start a superseded navigation clip when its download finishes late', async () => {
    sound.setEnabled(true); gesture = true; await sound.unlock(); gesture = false;
    let resolve!: (value: Response) => void;
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    sound.play('audio/frog-hello.mp3', { automatic: true }); await flush();
    sound.play('audio/frog-original-laugh.wav', { automatic: true, replaceAutomatic: true }); await flush();
    const laugh = nodes.find(n => n.start.mock.calls.length)!;
    expect(laugh).toBeDefined();
    resolve({ ok: true, arrayBuffer: async () => new ArrayBuffer(4) } as Response); await flush();
    expect(contexts[0].decodeAudioData).toHaveBeenCalledOnce();
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
    expect(laugh.stop).not.toHaveBeenCalled();
  });
  it('never replaces deliberate media with an automatic grade reaction', async () => {
    sound.setEnabled(true); gesture = true; sound.play('audio/frog-andi.mp3'); await flush(); gesture = false;
    sound.play('audio/frog-original-laugh.wav', { automatic: true, replaceAutomatic: true }); await flush();
    expect(html[0].pause).not.toHaveBeenCalled(); expect(fetch).not.toHaveBeenCalled();
  });
  it.each(['mute', 'stop', 'destroy'] as const)('does not play after a late decode following %s', async reason => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush(); gesture = false;
    let resolve!: (value: unknown) => void;
    contexts[0].decodeAudioData.mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    sound.play('audio/hello.mp3', { automatic: true }); await flush();
    if (reason === 'mute') sound.setEnabled(false); else sound[reason]();
    resolve({ duration: 1 }); await flush(); expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(0);
  });
  it('does not play late automatic speech after suspension during audio unlock', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush();
    contexts[0].state = 'suspended'; let resolve!: () => void;
    contexts[0].resume.mockImplementationOnce(() => new Promise<void>(r => { resolve = () => { contexts[0].state = 'running'; r(); }; }));
    sound.unlock(); sound.play('audio/frog-andi.mp3', { automatic: true }); sound.stop(); visible = false; resolve(); await flush();
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(0);
  });
  it('stops decoded speech on mute and does not replay when unmuted', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush(); gesture = false;
    sound.play('audio/hello.mp3', { automatic: true }); await flush();
    const source = nodes.find(n => n.start.mock.calls.length)!;
    sound.setEnabled(false); expect(source.stop).toHaveBeenCalledOnce();
    sound.setEnabled(true); await flush(); expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(1);
  });
  it('handles rejected resume, fetch and decode without queued sound', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush();
    contexts[0].state = 'suspended'; contexts[0].resume.mockRejectedValueOnce(new Error('blocked'));
    sound.unlock(); sound.play('audio/frog-andi.mp3', { automatic: true }); await flush(); expect(nodes).toHaveLength(0);
    sound.unlock(); await flush(); gesture = false;
    vi.mocked(fetch).mockRejectedValueOnce(new Error('missing')); sound.play('audio/one.mp3', { automatic: true }); await flush();
    contexts[0].decodeAudioData.mockRejectedValueOnce(new Error('decode')); sound.play('audio/two.mp3', { automatic: true }); await flush();
    expect(nodes.filter(n => n.start.mock.calls.length)).toHaveLength(0);
  });
  it('lets old WebViews use normal media policy only after deliberate unlock', async () => {
    vi.stubGlobal('AudioContext', undefined); sound.setEnabled(true);
    sound.play('audio/hello.mp3', { automatic: true }); expect(html).toHaveLength(0);
    gesture = true; sound.unlock(); gesture = false; sound.play('audio/hello.mp3', { automatic: true }); await flush();
    expect(html).toHaveLength(1); sound.stop(); expect(html[0].pause).toHaveBeenCalledOnce();
  });
  it('drops automatic requests when the app is unavailable', async () => {
    sound.setEnabled(true); gesture = true; sound.unlock(); await flush(); gesture = false; visible = false;
    sound.play('audio/hello.mp3', { automatic: true }); await flush(); expect(nodes).toHaveLength(0); expect(html).toHaveLength(0);
  });
});

describe('local per-action pools', () => {
  it('binds every cue to its packaged voice and reaches every manifest entry', async () => {
    const { soundPools } = await import('./sound.js');
    const clips = Object.fromEntries(Object.entries(soundPools).map(([cue, paths]) =>
      [cue, paths.map(path => path.replace('audio/', ''))]));
    expect(clips).toEqual({
      blink: ['frog-dupu.mp3'],
      poke: ['frog-andi.mp3', 'andy-v3.mp3', 'frog-dupu.mp3'],
      headpress: ['frog-gajiaosai.mp3', 'kakatte.mp3', 'clip-05.mp3'],
      laugh: ['frog-original-laugh.wav'],
      celebrate: ['naiwa-complete-laugh.mp3', 'desktop-laugh.wav', 'frog-gagadilashui.mp3', 'clip-02.mp3', 'clip-03.mp3'],
      look: ['frog-hello.mp3', 'kakatte.mp3'], wake: ['frog-hello.mp3', 'kakatte.mp3'],
      hop: ['clip-04.mp3'], sway: ['clip-13.mp3', 'frog-gagadilashui.mp3'],
      drag: ['naiwa-send-crawl.mp3'], dock: ['naiwa-send-crawl.mp3'],
      undock: ['frog-dupu.mp3'], land: ['frog-dupu.mp3'], recall: ['frog-dupu.mp3'], skin: ['frog-dupu.mp3'],
      eat: ['frog-gagadilashui.mp3'], confused: ['frog-gajiaosai.mp3'], think: ['clip-05.mp3'], sleep: ['clip-03.mp3'],
      egg: ['frog-andi.mp3', 'andy-v3.mp3'], mouse: ['mouse.ogg'],
    });
    expect([...new Set(Object.values(soundPools).flat())].sort()).toEqual(manifest.audio.map(record => record.output).sort());
  });

  it('excludes the last clip from every pool with alternatives', async () => {
    const { soundPools } = await import('./sound.js');
    vi.spyOn(Math, 'random').mockReturnValue(0);
    gesture = true;
    sound.play(soundPools.hop);
    expect(html).toHaveLength(0);
    sound.setEnabled(true);
    for (const pool of Object.values(soundPools).filter(paths => paths.length > 1)) {
      let previous = '';
      for (let i = 0; i < 4; i++) {
        sound.play(pool);
        const clip = html.at(-1)!;
        expect(pool.some(source => clip.src.endsWith(source))).toBe(true);
        expect(clip.src).not.toBe(previous);
        previous = clip.src;
        clip.onended?.();
      }
    }
  });

  it('shares a 1.2 second cooldown between drag and dock without interrupting the playing cue', async () => {
    const { soundPools } = await import('./sound.js');
    const clock = vi.spyOn(performance, 'now').mockReturnValue(0);
    gesture = true; sound.setEnabled(true);
    sound.play(soundPools.drag);
    clock.mockReturnValue(400); sound.play(soundPools.dock);
    clock.mockReturnValue(1199); sound.play(soundPools.drag);
    expect(html).toHaveLength(1);
    expect(html[0].pause).not.toHaveBeenCalled();
    clock.mockReturnValue(1200); sound.play(soundPools.dock);
    expect(html).toHaveLength(2);
    expect(html[0].pause).toHaveBeenCalledOnce();
    sound.play(soundPools.land);
    expect(html[2]?.src).toContain('/frog-dupu.mp3');
    expect(html[1].pause).toHaveBeenCalledOnce();
  });

  it.each(['think', 'sleep', 'confused'] as const)('only plays the quiet %s voice on a manual request', async cue => {
    const { soundPools } = await import('./sound.js');
    gesture = true; sound.setEnabled(true); await sound.unlock();
    sound.play(soundPools[cue], { automatic: true }); await flush();
    expect(nodes).toHaveLength(0); expect(html).toHaveLength(0);
    sound.play(soundPools[cue]);
    expect(html).toHaveLength(1);
    expect(html[0].volume).toBe(.3);
  });

  it('keeps a voiced egg on the single channel until a trailing poke can play again', async () => {
    const { soundPools } = await import('./sound.js');
    gesture = true; sound.setEnabled(true);
    sound.play(soundPools.poke); sound.play(soundPools.egg);
    expect(html[0].pause).toHaveBeenCalledOnce();
    sound.play(soundPools.poke); sound.play(soundPools.headpress);
    expect(html).toHaveLength(2);
    expect(html[1].pause).not.toHaveBeenCalled();
    html[1].onended?.(); sound.play(soundPools.poke);
    expect(html).toHaveLength(3);
  });

  it('lets a quick completion replace the pending question greeting', async () => {
    const { soundPools } = await import('./sound.js');
    gesture = true; sound.setEnabled(true); await sound.unlock(); gesture = false;
    sound.play(soundPools.look, { automatic: true }); await flush();
    const greeting = nodes.find(node => node.start.mock.calls.length)!;
    sound.play(soundPools.celebrate, { automatic: true }); await flush();
    expect(greeting.stop).toHaveBeenCalledOnce();
    const src = vi.mocked(fetch).mock.lastCall![0] as string;
    expect(soundPools.celebrate.some(path => src.endsWith(path))).toBe(true);
  });

  it('lets a classroom mouse enter over a leftover short voice, then guards it from completion', async () => {
    const { soundPools } = await import('./sound.js');
    gesture = true; sound.setEnabled(true); sound.play(soundPools.poke); await flush(); gesture = false;
    sound.play(soundPools.mouse, { automatic: true, replaceAutomatic: true }); await flush();
    expect(html[0].pause).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining('mouse.ogg'), expect.anything());
    const mouse = nodes.find(node => node.start.mock.calls.length)!;
    sound.play(soundPools.celebrate, { automatic: true }); await flush();
    expect(mouse.stop).not.toHaveBeenCalled();
  });

  it.each([false, true])('protects the original laugh from completion and cameos (automatic=%s)', async automatic => {
    const { soundPools } = await import('./sound.js');
    gesture = true; sound.setEnabled(true); await sound.unlock();
    await sound.play(soundPools.laugh, { automatic }); gesture = false;
    const count = vi.mocked(fetch).mock.calls.length;
    sound.play(soundPools.celebrate, { automatic: true });
    sound.play(soundPools.mouse, { automatic: true, replaceAutomatic: true }); await flush();
    expect(fetch).toHaveBeenCalledTimes(count);
    if (automatic) expect(nodes.find(node => node.start.mock.calls.length)?.stop).not.toHaveBeenCalled();
    else expect(html[0].pause).not.toHaveBeenCalled();
  });

  it.each(['interrupt', 'timeout'])('settles a buffering laugh on %s and discards its late decode', async reason => {
    const { soundPools } = await import('./sound.js');
    vi.useFakeTimers();
    try {
      gesture = true; sound.setEnabled(true); await sound.unlock(); gesture = false;
      let finishDecode!: (value: unknown) => void;
      contexts[0].decodeAudioData.mockImplementationOnce(() => new Promise(resolve => { finishDecode = resolve; }));
      const started = sound.play(soundPools.laugh, { automatic: true }); await flush();
      if (reason === 'interrupt') sound.interrupt();
      else await vi.advanceTimersByTimeAsync(5000);
      await started;
      sound.play(soundPools.skin); await flush();
      finishDecode({ duration: 14 }); await flush();
      expect(nodes.filter(node => node.start.mock.calls.length)).toHaveLength(1);
      expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining('frog-dupu.mp3'), expect.anything());
      expect(contexts[0].resume).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('plays an inertial landing after transient activation expires, then preempts it for a new gesture', async () => {
    const { soundPools } = await import('./sound.js');
    gesture = true; sound.setEnabled(true); await sound.unlock(); gesture = false;
    sound.play(soundPools.land); await flush();
    const landing = nodes.find(node => node.start.mock.calls.length)!;
    expect(landing).toBeDefined();
    gesture = true; sound.play(soundPools.undock);
    expect(landing.stop).toHaveBeenCalledOnce();
    expect(html[0]?.src).toContain('/frog-dupu.mp3');
  });
});
