/** null follows the device; a saved boolean is an explicit choice in this app. */
export type PetPreferences = { sound: boolean; reducedMotion: boolean | null; hidden: boolean; gradeReaction: boolean };
export const PET_PREFERENCES = "xiaowa:pet-preferences";
export const PET_COMMAND = "xiaowa:pet-command";
const key = "xiaowa.pet.preferences.v1";
let memoryFallback: PetPreferences | null = null;
export const defaultPreferences: PetPreferences = { sound: false, reducedMotion: null, hidden: false, gradeReaction: true };
export const resolveReducedMotion = (preference: PetPreferences["reducedMotion"], systemReduced: boolean): boolean => preference ?? systemReduced;
export function readPetPreferences(): PetPreferences {
  if (memoryFallback) return { ...memoryFallback };
  try {
    const value = JSON.parse(localStorage.getItem(key) || "null");
    // Preserve old false values as “full animation”, matching what the old UI displayed.
    return { sound: value?.sound === true, reducedMotion: typeof value?.reducedMotion === "boolean" ? value.reducedMotion : null, hidden: value?.hidden === true, gradeReaction: value?.gradeReaction !== false };
  } catch { return { ...defaultPreferences }; }
}
export function savePetPreferences(patch: Partial<PetPreferences>): PetPreferences {
  const value = { ...readPetPreferences(), ...patch };
  try { localStorage.setItem(key, JSON.stringify(value)); memoryFallback = null; } catch { memoryFallback = value; }
  window.dispatchEvent(new CustomEvent<PetPreferences>(PET_PREFERENCES, { detail: value }));
  return value;
}
export function petCommand(command: "menu" | "recall" | "hide" | "greet") {
  if (command === "menu" || command === "recall") savePetPreferences({ hidden: false });
  else if (command === "hide") savePetPreferences({ hidden: true });
  window.dispatchEvent(new CustomEvent(PET_COMMAND, { detail: command }));
}
