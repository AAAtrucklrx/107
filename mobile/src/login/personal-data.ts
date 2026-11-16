/** A bounded data snapshot; authentication material never belongs in this bridge. */
export const MAX_PERSONAL_SNAPSHOT_BYTES = 1_048_576;

export interface PersonalDataBridge {
  open(options: { owner: string }): Promise<{ lease: string; snapshot: string | null }>;
  replace(options: { owner: string; lease: string; snapshot: string }): Promise<void>;
  clear(): Promise<void>;
}
