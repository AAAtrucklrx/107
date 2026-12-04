export const petSkins = [
  { id: "classic", label: "经典原版" },
  { id: "scholar", label: "学霸校服" },
  { id: "coder", label: "熬夜程序员" },
  { id: "slacker", label: "摸鱼干饭" },
  { id: "masterpiece", label: "世界名画" },
] as const;
export type PetSkin = typeof petSkins[number]["id"];
export const isPetSkin = (value: unknown): value is PetSkin => petSkins.some(skin => skin.id === value);

/** null follows the device; a saved boolean is an explicit choice in this app. */
export type PetPreferences = {
  sound: boolean;
  reducedMotion: boolean | null;
  hidden: boolean;
  gradeReaction: boolean;
  skin: PetSkin;
};
export const PET_PREFERENCES = "xiaowa:pet-preferences";
export const PET_COMMAND = "xiaowa:pet-command";
const key = "xiaowa.pet.preferences";
const legacyKey = "xiaowa.pet.preferences.v1";
let memoryFallback: PetPreferences | null = null;
export const defaultPreferences: PetPreferences = { sound: false, reducedMotion: null, hidden: false, gradeReaction: true, skin: "classic" };
export const resolveReducedMotion = (preference: PetPreferences["reducedMotion"], systemReduced: boolean): boolean => preference ?? systemReduced;
export function readPetPreferences(): PetPreferences {
  if (memoryFallback) return { ...memoryFallback };
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? localStorage.getItem(legacyKey) ?? "null");
    // Preserve old false values as “full animation”, matching what the old UI displayed.
    return {
      sound: value?.sound === true,
      reducedMotion: typeof value?.reducedMotion === "boolean" ? value.reducedMotion : null,
      hidden: value?.hidden === true,
      gradeReaction: value?.gradeReaction !== false,
      skin: isPetSkin(value?.skin) ? value.skin : "classic",
    };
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
