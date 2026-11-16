export interface PetSound {
  unlock(): Promise<boolean>;
  play(source?: string | null, options?: { automatic?: boolean; replaceAutomatic?: boolean }): void;
  stop(): void;
  setEnabled(value: boolean): void;
  destroy(): void;
}
export function createPetSound(options: { asset: (path: string) => string; available: () => boolean }): PetSound;
