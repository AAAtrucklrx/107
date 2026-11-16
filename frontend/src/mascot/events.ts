import type { PetFeedback } from "./runtime/floating-pet.js";

export type MascotEventType = "think" | "success" | "error" | "idle" | "eat";
export type MascotEvent = { type: MascotEventType; message?: string; action?: "look" | "think" };
export const MASCOT_EVENT = "xiaowo:mascot";
export function emitMascot(type: MascotEventType, options: Omit<MascotEvent, "type"> = {}) {
  window.dispatchEvent(new CustomEvent<MascotEvent>(MASCOT_EVENT, { detail: { type, ...options } }));
}

export const PET_FEEDBACK_EVENT = "xiaowa:pet-feedback";
export function emitPetFeedback(kind: PetFeedback["kind"], id: string, options: Pick<PetFeedback, "action" | "message"> = {}) {
  window.dispatchEvent(new CustomEvent<PetFeedback>(PET_FEEDBACK_EVENT, { detail: { kind, id, ...options } }));
}
