export type ActorAction =
  | 'blink' | 'look' | 'poke' | 'laugh' | 'headpress'
  | 'hop' | 'sway' | 'think' | 'sleep' | 'celebrate' | 'confused';

export type ActorState = ActorAction | 'idle' | 'lying';

export interface ActorCharacter {
  readonly id: 'frog';
  readonly name: string;
  readonly subtitle: string;
  readonly poster: string;
  readonly actions: ReadonlyArray<{ readonly id: ActorAction; readonly label: string }>;
}

export interface ActorOptions {
  /** Compatibility option: this runtime contains only the original frog. */
  character?: 'frog';
  reducedMotion?: boolean;
  /** When provided, the parent owns click/double-click/drag arbitration. */
  onTap?: (event: MouseEvent) => void;
  /** Notifies requested actions and transitions to idle/lying, never every frame. */
  onAction?: (state: ActorState) => void;
  /** Natural completion (including a missing-frame fallback), never cancellation. */
  onActionEnd?: (action: ActorAction, finalState: 'idle' | 'lying') => void;
}

export interface ActorPlayOptions {
  /** Blocks new audio even during an active browser user gesture. */
  silent?: boolean;
  /** One-shot business cue: plays only after a prior foreground audio unlock. */
  automatic?: boolean;
  /** Replace a lower-priority automatic cue, preserving deliberate user playback. */
  replaceAutomatic?: boolean;
}

export interface ActorBusyOptions {
  /** Update busy metadata without cancelling the current visual or voice clip. */
  preserveAction?: boolean;
}

export interface ActorHandle {
  setCharacter(id?: 'frog'): void;
  /** Call only from a trusted foreground user gesture; never from a network response. */
  unlockAudio(): void;
  play(action: ActorAction, options?: ActorPlayOptions): void;
  /** Gaze coordinates are clamped to -1…1. */
  lookAt(x: number, y: number): void;
  releaseGaze(): void;
  /** Press amount is clamped to 0…1. */
  pressHead(amount: number): void;
  releaseHead(options?: ActorPlayOptions): void;
  /** Return from a held sleep or lying pose to the original standing still. */
  wake(options?: ActorPlayOptions): void;
  /** Busy thinking and ambient actions never start audio. */
  setBusy(value: boolean, options?: ActorBusyOptions): void;
  setReducedMotion(value: boolean): void;
  setSound(value: boolean): void;
  /** Explicitly pause motion/ambient activity and stop current audio. */
  stop(): void;
  /** Resume quiet activity without replaying interrupted audio. */
  resume(): void;
  destroy(): void;
}

export const characters: ReadonlyArray<ActorCharacter>;
export function createActor(host: HTMLElement, options?: ActorOptions): ActorHandle;
