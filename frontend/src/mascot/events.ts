import { petLine } from "./lines";
import { isQuestionEasterAction } from "./reactions";
import type { PetContext, PetFeedback } from "./runtime/floating-pet.js";

export type MascotEventType = "think" | "success" | "error" | "idle" | "eat";
export type MascotEvent = { type: MascotEventType } & Pick<PetContext, "message" | "action" | "skin" | "cameo" | "feedbackPending">;
export const MASCOT_EVENT = "xiaowo:mascot";
export function emitMascot(type: MascotEventType, options: Omit<MascotEvent, "type"> = {}) {
  window.dispatchEvent(new CustomEvent<MascotEvent>(MASCOT_EVENT, { detail: { type, ...options } }));
}

export const PET_FEEDBACK_EVENT = "xiaowa:pet-feedback";
type FeedbackOptions = Pick<PetFeedback, "action" | "message" | "skin">;
export function emitPetFeedback(kind: PetFeedback["kind"], id: string, options: FeedbackOptions = {}) {
  window.dispatchEvent(new CustomEvent<PetFeedback>(PET_FEEDBACK_EVENT, { detail: { kind, id, ...options } }));
}

/** Keep a resumable business phase alongside the one-shot cue. */
export function emitRequestFeedback(kind: "question" | "complete" | "error", id: string, options: FeedbackOptions = {}) {
  const message = options.message ?? petLine(kind === "question" ? "think" : kind);
  const type = kind === "question" ? "think" : kind === "complete" ? "success" : "error";
  // An Easter egg action belongs only to this submission, including after pause/resume.
  const phaseMessage = kind === "question" && isQuestionEasterAction(options.action) ? petLine("think") : message;
  emitMascot(type, { message: phaseMessage, action: options.action === "look" ? "look" : "think", skin: options.skin, feedbackPending: true });
  emitPetFeedback(kind, id, { ...options, message });
}
