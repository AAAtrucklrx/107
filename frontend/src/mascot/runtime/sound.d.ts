export interface PetSound {
  unlock(): Promise<boolean>;
  play(source?: string | readonly string[] | null, options?: { automatic?: boolean; replaceAutomatic?: boolean }): Promise<void> | void;
  /** Stop only the active or buffering track, retaining the foreground unlock. */
  interrupt(): void;
  stop(): void;
  setEnabled(value: boolean): void;
  destroy(): void;
}
export function createPetSound(options: { asset: (path: string) => string; available: () => boolean }): PetSound;

export type PetSoundCue =
  | 'blink' | 'poke' | 'headpress' | 'laugh' | 'celebrate' | 'look' | 'wake' | 'hop' | 'sway'
  | 'drag' | 'dock' | 'undock' | 'land' | 'recall' | 'skin' | 'eat' | 'confused' | 'think' | 'sleep'
  | 'egg' | 'mouse';

export const soundPools: Readonly<Record<PetSoundCue, readonly string[]>>;
