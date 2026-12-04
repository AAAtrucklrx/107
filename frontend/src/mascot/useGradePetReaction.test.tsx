import { StrictMode } from "react";
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { petLines } from "./lines";
import { PET_FEEDBACK_EVENT } from "./events";
import { defaultPreferences, savePetPreferences } from "./preferences";
import { useGradePetReaction, type GradePetReactionInput } from "./useGradePetReaction";
import type { PetFeedback } from "./runtime/floating-pet.js";

let received: PetFeedback[] = [];
const receive = (event: Event) => received.push((event as CustomEvent<PetFeedback>).detail);
const valid: GradePetReactionInput = { active: true, studentId: "student-a", eligible: true, gpa: 3.699, gradeCount: 4 };
const flush = () => act(() => vi.runOnlyPendingTimers());

beforeEach(() => {
  vi.useFakeTimers(); received = []; localStorage.clear(); savePetPreferences(defaultPreferences);
  window.addEventListener(PET_FEEDBACK_EVENT, receive);
});
afterEach(() => { cleanup(); window.removeEventListener(PET_FEEDBACK_EVENT, receive); vi.useRealTimers(); });

test("a current user's valid low GPA triggers the exact presentation once without leaking academic data", () => {
  const view = renderHook(useGradePetReaction, { initialProps: valid }); flush();
  expect(received).toEqual([{ kind: "grade", id: expect.any(String), action: "laugh", message: expect.any(String) }]);
  expect(petLines.grade).toContain(received[0].message);
  expect(JSON.stringify(received)).not.toContain("student-a");
  expect(JSON.stringify(received)).not.toContain("3.699");
  view.rerender({ ...valid, gpa: 3.2 }); flush();
  view.rerender({ ...valid, eligible: false, gpa: undefined }); flush();
  view.rerender(valid); flush();
  expect(received).toHaveLength(1);
  expect(JSON.stringify(localStorage)).not.toMatch(/student-a|3\.699/);
});

test.each([3.7, 4, undefined, null, "", "  ", NaN, Infinity, -1, "oops", true, [], [3.2], {}, "0x3", "3e0"])("invalid or out-of-range GPA %j does not trigger", gpa => {
  renderHook(useGradePetReaction, { initialProps: { ...valid, gpa } }); flush();
  expect(received).toHaveLength(0);
});

test.each([0, "0", " 3.699 "])("valid decimal GPA %j may trigger", gpa => {
  renderHook(useGradePetReaction, { initialProps: { ...valid, gpa } }); flush();
  expect(received).toHaveLength(1);
});

test.each([
  { active: false }, { eligible: false }, { studentId: null }, { studentId: undefined },
  { studentId: "" }, { studentId: "anonymous" }, { studentId: "demo" }, { studentId: "demo-1" },
  { gradeCount: 0 }, { gradeCount: -1 }, { gradeCount: NaN },
])("requires an active grades visit with verified real identity and rows: %j", patch => {
  renderHook(useGradePetReaction, { initialProps: { ...valid, ...patch } }); flush();
  expect(received).toHaveLength(0);
});

test("waits for asynchronous current-account results and the first eligible low value", () => {
  const view = renderHook(useGradePetReaction, { initialProps: { ...valid, eligible: false, gpa: undefined as unknown } }); flush();
  expect(received).toHaveLength(0);
  view.rerender({ ...valid, gpa: 3.7 }); flush();
  expect(received).toHaveLength(0);
  view.rerender(valid); flush();
  expect(received).toHaveLength(1);
});

test("leaving and re-entering grades creates one fresh presentation", () => {
  const view = renderHook(useGradePetReaction, { initialProps: valid }); flush();
  view.rerender({ ...valid, active: false }); flush();
  view.rerender(valid); flush();
  expect(received).toHaveLength(2);
  expect(received[0].id).not.toBe(received[1].id);
  expect(received[0].message).not.toBe(received[1].message);
});

test("account changes cancel pending feedback and wait for verified account-owned results", () => {
  const view = renderHook(useGradePetReaction, { initialProps: valid });
  view.rerender({ ...valid, studentId: "student-b", eligible: false }); flush();
  expect(received).toHaveLength(0);
  view.rerender({ ...valid, studentId: "student-b", gpa: 3.8 }); flush();
  expect(received).toHaveLength(0);
  view.rerender({ ...valid, studentId: "student-b" }); flush();
  expect(received).toHaveLength(1);
});

test("the grade preference disables feedback and can enable it during an unreacted visit", () => {
  savePetPreferences({ gradeReaction: false });
  renderHook(useGradePetReaction, { initialProps: valid }); flush();
  expect(received).toHaveLength(0);
  act(() => savePetPreferences({ gradeReaction: true })); flush();
  expect(received).toHaveLength(1);
  act(() => savePetPreferences({ gradeReaction: false }));
  act(() => savePetPreferences({ gradeReaction: true })); flush();
  expect(received).toHaveLength(1);
});

test("StrictMode and an unmounted visit cannot duplicate or dispatch stale reactions", () => {
  const view = renderHook(useGradePetReaction, { initialProps: valid, wrapper: StrictMode }); flush();
  expect(received).toHaveLength(1);
  view.unmount();
  const next = renderHook(useGradePetReaction, { initialProps: valid }); next.unmount(); flush();
  expect(received).toHaveLength(1);
});
