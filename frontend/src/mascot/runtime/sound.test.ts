import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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
