import type { ActorAction, ActorState } from "./actor.js";
import type { PetSkin } from "../preferences";

export type PetFeedback = {
  id: string;
  kind: "question" | "complete" | "error" | "navigate" | "grade";
  action?: ActorAction;
  skin?: PetSkin;
  message?: string;
};
export type PetContext = {
  view?: string;
  phase?: "idle" | "working" | "error" | "done" | "cancelled";
  question?: string;
  message?: string;
  action?: ActorAction;
  skin?: PetSkin;
  cameo?: "egg" | "mouse";
  /** A paired one-shot feedback owns the action and sound for this context. */
  feedbackPending?: boolean;
  login?: "intro" | "opening" | "school" | "sync" | "welcome" | "error" | null;
};
export type FloatingPetHandle = {
  setContext(context: PetContext): void;
  /** One-shot UI/request feedback; repeated IDs and hidden/background delivery are dropped. */
  feedback(feedback: PetFeedback): void;
  unlockAudio(): void;
  setSound(value: boolean): void;
  /** Only an explicit selection in this window plays a confirmation. */
  setSkin(value: PetSkin, options?: { manual?: boolean }): void;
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
  skin?: PetSkin;
  onSkin?: (value: PetSkin) => void;
  reducedMotion?: boolean;
  onSound?: (value: boolean) => void;
  onReducedMotion?: (value: boolean) => void;
  onVisibility?: (visible: boolean) => void;
  onAction?: (action: ActorState | "hidden") => void;
}): FloatingPetHandle;
