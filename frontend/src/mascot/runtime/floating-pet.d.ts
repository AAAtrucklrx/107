import type { ActorAction, ActorState } from "./actor.js";
export type PetFeedback = {
  id: string;
  kind: "question" | "complete" | "error" | "navigate" | "grade";
  action?: "look" | "hop" | "sway" | "celebrate" | "confused" | "blink" | "laugh";
  message?: string;
};
export type PetContext = {
  view?: string;
  phase?: "idle" | "working" | "error" | "done" | "cancelled";
  question?: string;
  message?: string;
  action?: "look" | "think";
  login?: "intro" | "opening" | "school" | "sync" | "welcome" | "error" | null;
};
export type FloatingPetHandle = {
  setContext(context: PetContext): void;
  /** One-shot UI/request feedback; repeated IDs and hidden/background delivery are dropped. */
  feedback(feedback: PetFeedback): void;
  unlockAudio(): void;
  setSound(value: boolean): void;
  setReducedMotion(value: boolean): void;
  setPaused(value: boolean): void;
  setBusy(value: boolean): void;
  show(): void;
  hide(): void;
  summon(): void;
  greet(): void;
  openMenu(): void;
  closeMenu(): void;
  play(action: ActorAction, explicit?: boolean): void;
  say(message: string, duration?: number, sticky?: boolean): void;
  destroy(): void;
};
export function createFloatingPet(container: HTMLElement, options?: {
  sound?: boolean;
  reducedMotion?: boolean;
  onSound?: (value: boolean) => void;
  onReducedMotion?: (value: boolean) => void;
  onVisibility?: (visible: boolean) => void;
  onAction?: (action: ActorState | "hidden") => void;
}): FloatingPetHandle;
