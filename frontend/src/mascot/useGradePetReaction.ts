import { useEffect, useRef, useState } from "react";
import { petLine } from "./lines";
import { emitPetFeedback } from "./events";
import { PET_PREFERENCES, readPetPreferences } from "./preferences";

export type GradePetReactionInput = {
  active: boolean;
  studentId: string | null | undefined;
  /** The caller verified real login and that these rows belong to studentId. */
  eligible: boolean;
  gpa: unknown;
  gradeCount: number;
};

let presentationSequence = 0;

function isLowGpa(value: unknown): boolean {
  const numeric = typeof value === "number" ? value
    : typeof value === "string" && /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value.trim()) ? Number(value.trim()) : NaN;
  return Number.isFinite(numeric) && numeric >= 0 && numeric < 3.7;
}

/** Visit state stays in memory; no academic values or identity enter pet events/storage. */
export function useGradePetReaction({ active, studentId, eligible, gpa, gradeCount }: GradePetReactionInput) {
  const [enabled, setEnabled] = useState(() => readPetPreferences().gradeReaction);
  const visit = useRef({ active: false, studentId, reacted: false });
  useEffect(() => {
    const update = () => setEnabled(readPetPreferences().gradeReaction);
    window.addEventListener(PET_PREFERENCES, update);
    window.addEventListener("storage", update);
    return () => { window.removeEventListener(PET_PREFERENCES, update); window.removeEventListener("storage", update); };
  }, []);

  useEffect(() => {
    if (!active || !visit.current.active || visit.current.studentId !== studentId) {
      visit.current = { active, studentId, reacted: false };
    }
    if (!active || !enabled || !eligible || !studentId?.trim() || /^(?:anonymous|demo)(?:$|[-_:])/i.test(studentId)
      || visit.current.reacted || !Number.isFinite(gradeCount) || gradeCount <= 0 || !isLowGpa(gpa)) return;
    // Dispatch after sibling effects have installed the persistent pet listener.
    // Cleanup cancels stale identity/visit deliveries and StrictMode's first pass.
    const timer = window.setTimeout(() => {
      visit.current.reacted = true;
      emitPetFeedback("grade", `grade-visit-${++presentationSequence}`, { action: "laugh", message: petLine("grade") });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [active, studentId, eligible, gpa, gradeCount, enabled]);
}
