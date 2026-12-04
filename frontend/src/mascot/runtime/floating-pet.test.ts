import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { petLines } from '../lines';
import { createActor, type ActorHandle } from './actor.js';
import { createFloatingPet, type FloatingPetHandle } from './floating-pet.js';

vi.mock('./actor.js', () => ({ createActor: vi.fn() }));

let container: HTMLDivElement;
let actorButton: HTMLButtonElement;
let actor: ActorHandle;
let pet: FloatingPetHandle | undefined;
let resizePet: () => void;
let width = 390, height = 844;
const captures = new Set<number>();

const island = () => container.querySelector<HTMLElement>('.pet-island')!;
const bubble = () => container.querySelector<HTMLElement>('.pet-bubble')!;
const position = () => ({ x: parseFloat(island().style.getPropertyValue('--pet-x')), y: parseFloat(island().style.getPropertyValue('--pet-y')) });
const clearActorCalls = () => { for (const method of Object.values(actor)) if (vi.isMockFunction(method)) method.mockClear(); };

function pointer(type: string, x: number, y: number, id = 1) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y });
  Object.defineProperties(event, { pointerId: { value: id }, pointerType: { value: 'touch' } });
  actorButton.dispatchEvent(event);
}

function bodyPoint(head = false) {
  const rect = actorButton.getBoundingClientRect();
  return { x: rect.left + rect.width * .5, y: rect.top + rect.height * (head ? .2 : .6) };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(1000);
  vi.spyOn(performance, 'now').mockImplementation(() => Date.now());
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => setTimeout(() => callback(performance.now()), 16));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => clearTimeout(id));
  vi.stubGlobal('ResizeObserver', class { constructor(callback: () => void) { resizePet = callback; } observe() {} unobserve() {} disconnect() {} });
  localStorage.clear();
  captures.clear();
  width = 390;
  height = 844;
  container = document.createElement('div');
  Object.defineProperties(container, { clientWidth: { get: () => width }, clientHeight: { get: () => height } });
  container.getBoundingClientRect = () => new DOMRect(0, 0, width, height);
  document.body.append(container);
  vi.mocked(createActor).mockImplementation((host, options = {}) => {
    actorButton = document.createElement('button');
    actorButton.className = 'pocket-actor';
    actorButton.dataset.action = 'idle';
    actorButton.getBoundingClientRect = () => {
      const { x, y } = position();
      const size = parseFloat(island().style.getPropertyValue('--pet-size')) || 126;
      return new DOMRect(x, y, size, size * 368 / 288);
    };
    actorButton.setPointerCapture = id => { captures.add(id); };
    actorButton.hasPointerCapture = id => captures.has(id);
    actorButton.releasePointerCapture = id => { captures.delete(id); };
    host.append(actorButton);
    const quiet = () => { if (!['sleep', 'lying'].includes(actorButton.dataset.action || '')) actorButton.dataset.action = 'idle'; };
    actor = {
      setCharacter: vi.fn(), setSkin: vi.fn(), playSound: vi.fn(), playCameoSound: vi.fn(),
      play: vi.fn((action, _options) => { actorButton.dataset.action = action; options.onAction?.(action); }),
      wake: vi.fn(() => { actorButton.dataset.action = 'idle'; }),
      hold: vi.fn(quiet), stop: vi.fn(quiet), resume: vi.fn(quiet), destroy: vi.fn(),
      setBusy: vi.fn((value, busyOptions) => { if (!busyOptions?.preserveAction) actorButton.dataset.action = value ? 'think' : 'idle'; }),
      setSound: vi.fn(), setReducedMotion: vi.fn(), lookAt: vi.fn(), releaseGaze: vi.fn(),
      unlockAudio: vi.fn(),
      pressHead: vi.fn(() => { actorButton.dataset.action = 'headpress'; }), releaseHead: vi.fn(),
    };
    return actor;
  });
});

afterEach(() => {
  pet?.destroy();
  pet = undefined;
  container.remove();
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function mount(options: Parameters<typeof createFloatingPet>[1] = {}) {
  pet = createFloatingPet(container, { reducedMotion: true, ...options });
  clearActorCalls();
  return pet;
}

describe('floating pet state and gestures', () => {
  it('plays grade laughter once despite navigation throttling and protects its exact bubble', () => {
    mount({ reducedMotion: false });
    pet!.feedback({ id: 'nav-before', kind: 'navigate', action: 'sway' });
    clearActorCalls();
    pet!.feedback({ id: 'grade-1', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    pet!.feedback({ id: 'grade-1', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    expect(actor.play).toHaveBeenCalledTimes(1);
    expect(actor.play).toHaveBeenCalledWith('laugh', { silent: false, automatic: true, replaceAutomatic: true });
    vi.advanceTimersByTime(2000);
    pet!.feedback({ id: 'nav-after', kind: 'navigate', action: 'look' });
    pet!.setContext({ view: 'academic' });
    expect(actorButton.dataset.action).toBe('laugh');
    expect(bubble()).toHaveTextContent(/^少废话你GPA多少$/);
    expect(bubble().hidden).toBe(false);
    expect(actor.play).toHaveBeenCalledTimes(1);
  });

  it('drops grade feedback during a query and lets a new query interrupt automatic laughter', () => {
    mount({ reducedMotion: false });
    pet!.setContext({ phase: 'working', message: '正在查询' }); clearActorCalls();
    pet!.feedback({ id: 'grade-busy', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    expect(actor.play).not.toHaveBeenCalled();
    expect(bubble()).toHaveTextContent('正在查询');
    pet!.setContext({ phase: 'idle', message: '' });
    pet!.feedback({ id: 'grade-idle', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    expect(actorButton.dataset.action).toBe('laugh');
    pet!.setContext({ phase: 'working', message: '在整理答案' });
    expect(actorButton.dataset.action).toBe('think');
    expect(bubble()).toHaveTextContent('在整理答案');
  });

  it('returns to normal interaction after a manual recall replaces grade laughter', () => {
    mount({ reducedMotion: false });
    pet!.feedback({ id: 'grade-recall', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    pet!.summon();
    expect(actor.play).toHaveBeenLastCalledWith('hop', { sound: 'recall' });
    vi.mocked(createActor).mock.calls.at(-1)![1]!.onActionEnd!('hop', 'idle');
    clearActorCalls();
    pet!.feedback({ id: 'nav-after-recall', kind: 'navigate', action: 'look' });
    expect(actor.play).toHaveBeenCalledWith('look', { silent: false, automatic: true });
  });

  it.each(['hidden', 'paused', 'background', 'busy'] as const)('does not play or replay grade laughter while %s', state => {
    mount({ reducedMotion: false });
    if (state === 'hidden') pet!.hide();
    if (state === 'paused') pet!.setPaused(true);
    if (state === 'background') vi.mocked(Object.getOwnPropertyDescriptor(document, 'hidden')!.get!).mockReturnValue(true);
    if (state === 'busy') pet!.setBusy(true);
    clearActorCalls();
    pet!.feedback({ id: 'grade-blocked', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    expect(actor.play).not.toHaveBeenCalled();
    if (state === 'hidden') pet!.show();
    if (state === 'paused') pet!.setPaused(false);
    if (state === 'background') vi.mocked(Object.getOwnPropertyDescriptor(document, 'hidden')!.get!).mockReturnValue(false);
    if (state === 'busy') pet!.setBusy(false);
    clearActorCalls();
    pet!.feedback({ id: 'grade-blocked', kind: 'grade', action: 'laugh', message: '少废话你GPA多少' });
    expect(actor.play).not.toHaveBeenCalled();
  });

  it('plays each question and completion cue once, without replay on resume or token updates', () => {
    mount({ sound: true });
    pet!.setContext({ phase: 'working', message: '正在查询' });
    clearActorCalls();
    pet!.feedback({ id: 'request-1', kind: 'question', action: 'look' });
    pet!.feedback({ id: 'request-1', kind: 'question', action: 'look' });
    expect(actor.play).toHaveBeenCalledTimes(1);
    expect(actor.play).toHaveBeenLastCalledWith('look', { silent: false, automatic: true });
    pet!.setContext({ phase: 'working', message: '正在整理' });
    expect(actor.play).toHaveBeenCalledTimes(1);
    pet!.setContext({ phase: 'done' });
    clearActorCalls();
    pet!.feedback({ id: 'request-1', kind: 'complete' });
    pet!.feedback({ id: 'request-1', kind: 'complete' });
    expect(actor.play).toHaveBeenCalledTimes(1);
    expect(actor.play).toHaveBeenLastCalledWith('celebrate', { silent: false, automatic: true });
    pet!.setPaused(true); pet!.setPaused(false);
    expect(vi.mocked(actor.play).mock.calls.filter(([,options]) => options?.automatic)).toHaveLength(1);
  });

  it('uses the celebration voice for every completed answer as the visual action rotates', () => {
    mount({ sound: true });
    for (const id of ['first', 'second', 'third']) pet!.feedback({ id, kind: 'complete' });
    expect(vi.mocked(actor.play).mock.calls.map(([action, options]) => options?.sound ?? action))
      .toEqual(['celebrate', 'celebrate', 'celebrate']);
  });

  it('does not replay cues received while hidden or paused', () => {
    mount({ sound: true });
    pet!.hide(); pet!.feedback({ id: 'hidden', kind: 'complete' }); pet!.show();
    pet!.setPaused(true); pet!.feedback({ id: 'paused', kind: 'complete' }); pet!.setPaused(false);
    pet!.feedback({ id: 'hidden', kind: 'complete' }); pet!.feedback({ id: 'paused', kind: 'complete' });
    expect(vi.mocked(actor.play).mock.calls.filter(([,options]) => options?.automatic)).toHaveLength(0);
  });

  it('keeps a manual laugh intact and defers only the newest business feedback', () => {
    mount({ sound: true }); pet!.play('laugh'); clearActorCalls();
    pet!.feedback({ id: 'request-1', kind: 'question' });
    pet!.setContext({ phase: 'done' });
    pet!.feedback({ id: 'request-1', kind: 'complete' });
    expect(actor.play).not.toHaveBeenCalled();
    vi.mocked(createActor).mock.calls.at(-1)![1]!.onActionEnd!('laugh', 'lying');
    const cues = vi.mocked(actor.play).mock.calls.filter(([,options]) => options?.automatic);
    expect(cues).toEqual([['celebrate', { silent: false, automatic: true }]]);
  });

  it('limits quick navigation cues and does not interrupt a running query', () => {
    mount({ sound: true });
    pet!.feedback({ id: 'nav-1', kind: 'navigate', action: 'sway' });
    pet!.feedback({ id: 'nav-2', kind: 'navigate', action: 'look' });
    expect(actor.play).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(2000);
    pet!.feedback({ id: 'nav-3', kind: 'navigate', action: 'look' });
    expect(actor.play).toHaveBeenCalledTimes(2);
    pet!.setContext({ phase: 'working' }); clearActorCalls();
    vi.advanceTimersByTime(2000);
    pet!.feedback({ id: 'nav-4', kind: 'navigate', action: 'sway' });
    expect(actor.play).not.toHaveBeenCalled();
  });

  it.each(['wake', 'motion'] as const)('discards deferred feedback on %s rather than replaying it after the next interaction', (method) => {
    mount({ sound: true, reducedMotion: false });
    pet!.play('sleep');
    pet!.feedback({ id: 'old-answer', kind: 'complete' });
    if (method === 'wake') {
      const point = bodyPoint(); pointer('pointerdown', point.x, point.y); pointer('pointerup', point.x, point.y);
      vi.advanceTimersByTime(251);
    } else pet!.setReducedMotion(true);
    pet!.play('poke'); clearActorCalls();
    vi.mocked(createActor).mock.calls.at(-1)![1]!.onActionEnd!('poke', 'idle');
    expect(vi.mocked(actor.play).mock.calls.filter(([,options]) => options?.automatic)).toHaveLength(0);
  });

  it('shows the effective static mode and lets the user restore animation from the menu', () => {
    const onReducedMotion = vi.fn();
    mount({ reducedMotion: true, onReducedMotion }); pet!.openMenu();
    expect(actor.hold).toHaveBeenCalledExactlyOnceWith({ stopSound: true });
    const restore = container.querySelector<HTMLButtonElement>('[data-pet="motion"]')!;
    expect(restore).not.toHaveAttribute('hidden');
    restore.click();
    expect(onReducedMotion).toHaveBeenCalledWith(false);
    expect(actor.setReducedMotion).toHaveBeenLastCalledWith(false);
    expect(restore).toHaveAttribute('hidden');
  });

  it('offers voiced greetings and extra explicit interactions without reviving a hidden pet', () => {
    mount(); pet!.openMenu();
    const greeting = container.querySelector<HTMLButtonElement>('[data-pet-action="look"]')!;
    expect(greeting.textContent).toBe('打个招呼');
    greeting.click();
    expect(actor.play).toHaveBeenLastCalledWith('look', { silent: false });
    pet!.hide(); clearActorCalls(); pet!.greet();
    expect(actor.play).not.toHaveBeenCalled();
    expect(island().hidden).toBe(true);
  });

  it.each(['eat', 'think', 'sleep', 'confused', 'hop', 'sway', 'blink', 'celebrate', 'headpress'] as const)(
    'requests the %s voice from the interaction menu', action => {
      mount({ sound: true });
      pet!.openMenu();
      container.querySelector<HTMLButtonElement>(`[data-pet-action="${action}"]`)!.click();
      expect(actor.play).toHaveBeenLastCalledWith(action, { silent: false });
    },
  );

  it('previews the greeting when sound is enabled in the menu', () => {
    mount(); pet!.openMenu();
    container.querySelector<HTMLButtonElement>('[data-pet="sound"]')!.click();
    expect(actor.setSound).toHaveBeenLastCalledWith(true);
    expect(actor.play).toHaveBeenLastCalledWith('look', { silent: false });
  });

  it('does not interrupt a running action when the same paused value is applied again', () => {
    mount();
    pet!.play('laugh');
    clearActorCalls();
    pet!.setPaused(false);
    pet!.setPaused(false);
    expect(actorButton.dataset.action).toBe('laugh');
    expect(actor.resume).not.toHaveBeenCalled();
    expect(actor.stop).not.toHaveBeenCalled();
    pet!.setPaused(true);
    pet!.setPaused(true);
    expect(actor.stop).toHaveBeenCalledOnce();
  });

  it('updates a working message while preserving an in-progress interaction', () => {
    mount();
    pet!.setContext({ view: 'chat', phase: 'working', question: '今天有什么课', message: '正在读取课表' });
    pet!.play('laugh');
    clearActorCalls();
    pet!.setContext({ phase: 'working', message: '正在整理教室和时间' });
    expect(bubble()).toHaveTextContent('正在整理教室和时间');
    expect(actorButton.dataset.action).toBe('laugh');
    expect(actor.play).not.toHaveBeenCalled();
    expect(actor.setBusy).not.toHaveBeenCalled();
    expect(actor.stop).not.toHaveBeenCalled();
    expect(actor.resume).not.toHaveBeenCalled();
  });

  it('stores idle and working updates while paused and applies only the latest context on resume', () => {
    mount();
    pet!.setPaused(true);
    clearActorCalls();
    pet!.setContext({ phase: 'idle', message: '已暂停查询' });
    pet!.setContext({ phase: 'working', question: '我的成绩', message: '正在读取成绩' });
    expect(actor.wake).not.toHaveBeenCalled();
    expect(actor.play).not.toHaveBeenCalled();
    expect(actor.setBusy).not.toHaveBeenCalled();
    pet!.setPaused(false);
    expect(actor.setBusy).toHaveBeenLastCalledWith(true);
    expect(actor.play).toHaveBeenLastCalledWith('think', { silent: true });
    expect(bubble()).toHaveTextContent('正在读取成绩');
  });

  it('keeps a hidden pet quiet while preserving the newest context for recall', () => {
    const onVisibility = vi.fn();
    mount({ onVisibility });
    pet!.hide();
    clearActorCalls();
    pet!.setContext({ phase: 'working', question: '今天的活动', message: '继续找活动' });
    expect(island()).toHaveAttribute('hidden');
    expect(actor.play).not.toHaveBeenCalled();
    expect(actor.setBusy).not.toHaveBeenCalled();
    expect(actor.resume).not.toHaveBeenCalled();
    pet!.show();
    expect(island()).not.toHaveAttribute('hidden');
    expect(actor.setBusy).toHaveBeenLastCalledWith(true);
    expect(actor.play).toHaveBeenLastCalledWith('look', { silent: true });
    expect(bubble()).toHaveTextContent('继续找活动');
    expect(onVisibility.mock.calls.map(([visible]) => visible)).toEqual([false, true]);
  });

  it('does not wake or animate when recalled while the application remains paused', () => {
    mount();
    pet!.hide();
    pet!.setPaused(true);
    clearActorCalls();
    pet!.summon();
    expect(actor.play).not.toHaveBeenCalled();
    expect(actor.resume).not.toHaveBeenCalled();
    expect(actor.wake).not.toHaveBeenCalled();
  });

  it('treats an early first tap as one interaction and cancels it when a real second tap arrives', () => {
    vi.setSystemTime(100);
    mount();
    let point = bodyPoint();
    pointer('pointerdown', point.x, point.y);
    pointer('pointerup', point.x, point.y);
    vi.advanceTimersByTime(251);
    expect(actor.play).toHaveBeenLastCalledWith('poke', { silent: false });
    expect(actor.play).not.toHaveBeenCalledWith('laugh', expect.anything());
    vi.advanceTimersByTime(500);
    clearActorCalls();
    point = bodyPoint();
    pointer('pointerdown', point.x, point.y);
    pointer('pointerup', point.x, point.y);
    vi.advanceTimersByTime(100);
    pointer('pointerdown', point.x, point.y);
    pointer('pointerup', point.x, point.y);
    vi.advanceTimersByTime(300);
    expect(actor.play).toHaveBeenCalledOnce();
    expect(actor.play).toHaveBeenCalledWith('laugh', { silent: false });
  });

  it('presses and releases the head without moving the pet or also triggering a click', () => {
    mount();
    const point = bodyPoint(true), before = position();
    pointer('pointerdown', point.x, point.y);
    pointer('pointermove', point.x + 2, point.y + 35);
    expect(actor.pressHead).toHaveBeenCalledWith(.5);
    expect(actor.releaseHead).not.toHaveBeenCalled();
    expect(actor.playSound).not.toHaveBeenCalled();
    expect(position()).toEqual(before);
    pointer('pointerup', point.x + 2, point.y + 35);
    vi.advanceTimersByTime(300);
    expect(actor.releaseHead).toHaveBeenCalledExactlyOnceWith({ silent: false });
    expect(actor.play).not.toHaveBeenCalled();
    expect(captures.size).toBe(0);
  });

  it('treats sideways motion from the head as dragging and docks the pet in its vertical safe area', () => {
    mount();
    const point = bodyPoint(true);
    pointer('pointerdown', point.x, point.y);
    expect(actor.playSound).not.toHaveBeenCalled();
    pointer('pointermove', point.x - 40, point.y + 4);
    expect(actor.playSound).toHaveBeenCalledExactlyOnceWith('drag');
    expect(actor.hold).toHaveBeenCalledExactlyOnceWith();
    pointer('pointermove', point.x - 1000, point.y + 4);
    expect(actor.playSound).toHaveBeenCalledTimes(1);
    pointer('pointerup', point.x - 1000, point.y + 4);
    vi.advanceTimersByTime(300);
    expect(actor.pressHead).not.toHaveBeenCalled();
    expect(actor.play).toHaveBeenCalledOnce();
    expect(actor.play).toHaveBeenCalledWith('hop', { sound: 'dock' });
    expect(island().dataset.dock).toBe('docked-left');
    expect(position().x + 126).toBeCloseTo(.43 * 126);
    expect(position().y + 126 * 368 / 288).toBeLessThanOrEqual(height - 24);
    const saved = JSON.parse(localStorage.getItem('xiaowa.pet.position.v1')!) as { rx: number; ry: number };
    expect(saved).toMatchObject({ rx: 0, dock: 'left' });
    expect(saved.ry).toBeGreaterThanOrEqual(0);
    expect(saved.ry).toBeLessThanOrEqual(1);
  });

  it('plays the landing cue only when a free throw finishes settling', () => {
    localStorage.setItem('xiaowa.pet.position.v1', JSON.stringify({ rx: .4, ry: .5 }));
    mount({ sound: true, reducedMotion: false });
    const { x, y } = bodyPoint();
    pointer('pointerdown', x, y);
    pointer('pointermove', x + 24, y - 12);
    pointer('pointerup', x + 24, y - 12);
    expect(actor.playSound).toHaveBeenCalledExactlyOnceWith('drag');
    expect(actor.play).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1000);
    expect(island().dataset.dock).toBe('free');
    expect(actor.play).toHaveBeenCalledExactlyOnceWith('hop', { sound: 'land' });
  });

  it('releases a captured gesture on pause so a late pointerup cannot start an action', () => {
    mount();
    const point = bodyPoint();
    pointer('pointerdown', point.x, point.y);
    pointer('pointermove', point.x - 30, point.y - 20);
    expect(captures.has(1)).toBe(true);
    pet!.setPaused(true);
    expect(captures.size).toBe(0);
    clearActorCalls();
    pointer('pointerup', point.x - 30, point.y - 20);
    vi.advanceTimersByTime(300);
    expect(actor.play).not.toHaveBeenCalled();
    expect(actor.wake).not.toHaveBeenCalled();
    expect(actor.resume).not.toHaveBeenCalled();
  });

  it('closes the menu and follows pointer movement from a sibling outside the overlay container', () => {
    mount();
    const sibling = document.createElement('button');
    document.body.append(sibling);
    try {
      pet!.openMenu();
      expect(container.querySelector('.pet-menu')).not.toHaveAttribute('hidden');
      sibling.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, clientX: 0, clientY: 0 }));
      expect(container.querySelector('.pet-menu')).toHaveAttribute('hidden');
      clearActorCalls();
      sibling.dispatchEvent(new MouseEvent('pointermove', { bubbles: true, clientX: 0, clientY: 0 }));
      expect(actor.lookAt).toHaveBeenCalledWith(-1, -1);
      pet!.destroy();
      clearActorCalls();
      sibling.dispatchEvent(new MouseEvent('pointermove', { bubbles: true, clientX: 0, clientY: 0 }));
      expect(actor.lookAt).not.toHaveBeenCalled();
    } finally { sibling.remove(); }
  });

  it('restores a saved fractional position instead of carrying phone pixels onto a tablet', () => {
    localStorage.setItem('xiaowa.pet.position.v1', JSON.stringify({ rx: .25, ry: .75, size: 126 }));
    mount();
    const phonePosition = position();
    pet!.destroy();
    pet = undefined;
    width = 1024;
    height = 768;
    mount();
    const tabletPosition = position();
    expect(tabletPosition.x).not.toBe(phonePosition.x);
    const minX = 7, maxX = width - 126 - 7;
    const minY = 72, maxY = height - 24 - 126 * 368 / 288;
    expect((tabletPosition.x - minX) / (maxX - minX)).toBeCloseTo(.25, 12);
    expect((tabletPosition.y - minY) / (maxY - minY)).toBeCloseTo(.75, 12);
  });

  it('restores the dock on resize and reload, then immediately undocks on one tap', () => {
    localStorage.setItem('xiaowa.pet.position.v1', JSON.stringify({ dock: 'right', size: 154, ry: .35 }));
    mount();
    expect(width - position().x).toBeCloseTo(154 * .43);
    width = 844; height = 390;
    resizePet();
    vi.advanceTimersByTime(20);
    expect(width - position().x).toBeCloseTo(154 * .43);
    expect(position().y).toBeCloseTo(72 + .35 * (390 - 24 - 154 * 368 / 288 - 72));
    const point = bodyPoint();
    pointer('pointerdown', width - 12, point.y); pointer('pointerup', width - 12, point.y);
    expect(island().dataset.dock).toBe('free');
    expect(position().x + 154).toBeLessThan(width);
    expect(actor.play).toHaveBeenLastCalledWith('hop', { silent: false, sound: 'undock' });
    expect(petLines.undock).toContain(bubble().textContent);
    pet!.destroy();
    mount();
    expect(island().dataset.dock).toBe('free');
  });

  it('allows drag-out and keyboard docking, vertical movement and accessible activation', () => {
    localStorage.setItem('xiaowa.pet.position.v1', JSON.stringify({ dock: 'left', ry: .5 }));
    mount();
    const y = bodyPoint().y;
    pointer('pointerdown', 16, y); pointer('pointermove', 198, y); pointer('pointerup', 198, y);
    expect(island().dataset.dock).toBe('free');
    expect(position().x).toBeGreaterThan(24);
    const key = (value: string) => actorButton.dispatchEvent(new KeyboardEvent('keydown', { key: value, bubbles: true }));
    for (let i = 0; i < 25; i++) key('ArrowRight');
    expect(island().dataset.dock).toBe('docked-right');
    expect(vi.mocked(actor.playSound).mock.calls).toEqual([['drag'], ['dock']]);
    const before = position();
    key('ArrowUp');
    expect(position()).toEqual({ x: before.x, y: before.y - 12 });
    key('Enter');
    expect(island().dataset.dock).toBe('free');
    expect(petLines.undock).toContain(bubble().textContent);
    expect(container.querySelector('.floating-pet-layer')).toHaveAttribute('data-reduced', 'true');
  });

  it('counts rapid pointer releases despite double-tap arbitration and removes the egg at 2.5 seconds', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0);
    mount({ sound: true });
    const point = bodyPoint();
    const tap = () => { pointer('pointerdown', point.x, point.y); pointer('pointerup', point.x, point.y); };
    for (let i = 0; i < 4; i++) { tap(); vi.advanceTimersByTime(100); }
    expect(container.querySelector('.pet-cameo')).toBeNull();
    tap();
    const egg = container.querySelector<HTMLImageElement>('[data-cameo="egg"]')!;
    expect(egg).toHaveAttribute('aria-hidden', 'true');
    expect(egg.src).toMatch(/naiwa\/cameos\/egg\.webp$/);
    expect(bubble()).toHaveTextContent(petLines.comboEgg[0]);
    expect(actor.playCameoSound).toHaveBeenLastCalledWith('egg', { automatic: false });
    tap(); vi.advanceTimersByTime(250);
    expect(actor.play).toHaveBeenLastCalledWith('poke', { silent: false });
    vi.advanceTimersByTime(2249);
    expect(egg.isConnected).toBe(true);
    vi.advanceTimersByTime(1);
    expect(egg.isConnected).toBe(false);
    for (let i = 0; i < 4; i++) { tap(); vi.advanceTimersByTime(50); }
    expect(petLines.combo).toContain(bubble().textContent);
    expect(actor.playCameoSound).toHaveBeenCalledTimes(1);
  });

  it('gives the fifth tap to the egg without scheduling another ordinary poke', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0);
    mount({ sound: true });
    const { x, y } = bodyPoint();
    const tap = () => { pointer('pointerdown', x, y); pointer('pointerup', x, y); };
    for (let i = 0; i < 4; i++) { tap(); vi.advanceTimersByTime(300); }
    expect(vi.mocked(actor.play).mock.calls.map(([action]) => action)).toEqual(Array(4).fill('poke'));
    clearActorCalls();
    tap();
    expect(actor.playCameoSound).toHaveBeenCalledExactlyOnceWith('egg', { automatic: false });
    vi.advanceTimersByTime(300);
    expect(actor.play).toHaveBeenCalledExactlyOnceWith('look', { silent: true });
  });

  it('counts head pulls once per release, drops expired taps, and can award laughter instead', () => {
    vi.spyOn(Math, 'random').mockReturnValue(.8);
    mount();
    const point = bodyPoint(true);
    const pull = () => {
      pointer('pointerdown', point.x, point.y);
      pointer('pointermove', point.x, point.y + 25); pointer('pointermove', point.x, point.y + 35);
      pointer('pointerup', point.x, point.y + 35);
    };
    for (let i = 0; i < 4; i++) pull();
    vi.advanceTimersByTime(4001);
    pull();
    expect(actor.play).not.toHaveBeenCalled();
    for (let i = 0; i < 4; i++) pull();
    expect(actor.play).toHaveBeenLastCalledWith('laugh', { silent: false });
    expect(petLines.combo).toContain(bubble().textContent);
    expect(container.querySelector('.pet-cameo')).toBeNull();
  });

  it('rolls the mouse once on room-tool entry, removes it after two seconds, and never replays it on resume', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0);
    mount({ sound: true });
    pet!.setContext({ phase: 'working', action: 'look', message: '正在扫楼，稍等', cameo: 'mouse' });
    expect(container.querySelector('[data-cameo="mouse"]')).toBeInTheDocument();
    expect(actor.playCameoSound).toHaveBeenCalledWith('mouse', { automatic: true });
    vi.advanceTimersByTime(1000);
    pet!.setContext({ message: '同一工具的进度' });
    vi.advanceTimersByTime(999);
    expect(container.querySelector('.pet-cameo')).toBeInTheDocument();
    vi.advanceTimersByTime(1);
    expect(container.querySelector('.pet-cameo')).toBeNull();
    pet!.setPaused(true); pet!.setPaused(false);
    expect(actor.playCameoSound).toHaveBeenCalledTimes(1);
  });

  it('keeps manual skin preferences separate from temporary tool looks and synchronizes the menu', () => {
    const onSkin = vi.fn();
    mount({ skin: 'coder', onSkin, sound: true });
    pet!.openMenu();
    const select = container.querySelector<HTMLSelectElement>('[data-pet-skin]')!;
    expect(select.value).toBe('coder');
    select.value = 'masterpiece'; select.dispatchEvent(new Event('change', { bubbles: true }));
    expect(actor.setSkin).toHaveBeenCalledWith('masterpiece');
    expect(actor.playSound).toHaveBeenCalledExactlyOnceWith('skin');
    pet!.setSkin('masterpiece', { manual: true });
    expect(onSkin).toHaveBeenCalledWith('masterpiece');
    pet!.closeMenu();
    pet!.setContext({ phase: 'working', action: 'think', skin: 'scholar', message: '正在查导师' });
    expect(actor.play).toHaveBeenLastCalledWith('think', { silent: true, skin: 'scholar' });
    expect(onSkin).toHaveBeenCalledTimes(1);
    pet!.setSkin('classic');
    expect(select.value).toBe('classic');
    expect(actor.playSound).toHaveBeenCalledTimes(1);
    pet!.setSkin('scholar', { manual: true });
    expect(actor.playSound).toHaveBeenCalledTimes(2);
    pet!.hide();
    pet!.setSkin('coder', { manual: true });
    expect(actor.playSound).toHaveBeenCalledTimes(2);
  });

  it('keeps ordinary idle sleep silent at 60 seconds and wakes with a greeting on tap', () => {
    vi.setSystemTime(new Date(2026, 4, 6, 10));
    mount({ sound: true });
    vi.advanceTimersByTime(59_999);
    expect(actor.play).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(actor.play).toHaveBeenCalledExactlyOnceWith('sleep', { silent: true });
    const { x, y } = bodyPoint();
    pointer('pointerdown', x, y); pointer('pointerup', x, y);
    expect(actor.wake).toHaveBeenCalledExactlyOnceWith({ silent: false });
  });

  it('plays one silent meal scene after inactivity and keeps the timed guest silent even with sound enabled', () => {
    vi.setSystemTime(new Date(2026, 4, 6, 12));
    vi.spyOn(Math, 'random').mockReturnValue(0);
    mount({ sound: true });
    vi.advanceTimersByTime(59_999);
    expect(actor.play).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(actor.play).toHaveBeenCalledWith('eat', { silent: true, automatic: true, skin: 'slacker' });
    expect(container.querySelector('[data-cameo="egg"]')).toBeInTheDocument();
    expect(actor.playCameoSound).not.toHaveBeenCalled();
    vi.advanceTimersByTime(14 * 60_000);
    expect(actor.play).toHaveBeenCalledTimes(1);
    pet!.setContext({ phase: 'working', message: '查课表' });
    clearActorCalls();
    vi.advanceTimersByTime(30 * 60_000);
    expect(actor.play).not.toHaveBeenCalled();
  });

  it('holds the Easter line briefly through stage updates and lets the newest tool stage take over', () => {
    mount();
    pet!.setContext({ phase: 'working', action: 'think', message: '量子力学也救不了明天早八', feedbackPending: true });
    expect(actor.play).not.toHaveBeenCalled();
    pet!.feedback({ id: 'egg-cue', kind: 'question', action: 'confused', message: '量子力学也救不了明天早八' });
    pet!.setContext({ phase: 'working', action: 'think', message: '翻下课表', feedbackPending: false });
    expect(actor.play).toHaveBeenCalledOnce();
    vi.advanceTimersByTime(1799);
    expect(bubble()).toHaveTextContent('量子力学也救不了明天早八');
    vi.advanceTimersByTime(1);
    expect(actor.play).toHaveBeenLastCalledWith('think', { silent: true });
    expect(bubble()).toHaveTextContent('翻下课表');
  });


  it.each(['complete', 'error'] as const)('preserves the Easter line across an immediate %s and then displays the result once', kind => {
    mount();
    const egg = '量子力学也救不了明天早八';
    pet!.setContext({ phase: 'working', action: 'think', message: egg, feedbackPending: true });
    pet!.feedback({ id: 'cached', kind: 'question', action: 'confused', message: egg });
    const phase = kind === 'complete' ? 'done' : 'error';
    const result = kind === 'complete' ? '都在这了' : '没连上，再试一次';
    pet!.setContext({ phase, feedbackPending: true, message: result });
    pet!.feedback({ id: 'cached', kind, message: result });
    expect(actorButton.dataset.action).toBe('confused');
    expect(bubble()).toHaveTextContent(egg);
    vi.advanceTimersByTime(1800);
    expect(actor.play).toHaveBeenCalledTimes(2);
    expect(bubble()).toHaveTextContent(result);
    pet!.feedback({ id: 'cached', kind, message: result });
    expect(actor.play).toHaveBeenCalledTimes(2);
  });

  it('shows an approved lying caption after manual laughter and wakes on a single tap', () => {
    mount();
    pet!.play('laugh');
    actorButton.dataset.action = 'lying';
    vi.mocked(createActor).mock.calls.at(-1)![1]!.onActionEnd!('laugh', 'lying');
    expect(petLines.lying).toContain(bubble().textContent);
    const point = bodyPoint();
    pointer('pointerdown', point.x, point.y); pointer('pointerup', point.x, point.y);
    expect(actor.wake).toHaveBeenCalledOnce();
    expect(petLines.wake).toContain(bubble().textContent);
  });

});
