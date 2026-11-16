import { beforeEach, expect, test } from "vitest";
import { defaultPreferences, petCommand, readPetPreferences, savePetPreferences } from "./preferences";

const key = "xiaowa.pet.preferences.v1";
beforeEach(() => { localStorage.clear(); savePetPreferences(defaultPreferences); localStorage.clear(); });

test("new installs and missing motion settings follow the system", () => {
  expect(readPetPreferences().reducedMotion).toBeNull();
  localStorage.setItem(key, JSON.stringify({ sound: true }));
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: null, hidden: false, gradeReaction: true });
});

test("stored legacy false and true remain explicit motion choices", () => {
  for (const reducedMotion of [false, true]) {
    localStorage.setItem(key, JSON.stringify({ reducedMotion }));
    expect(readPetPreferences().reducedMotion).toBe(reducedMotion);
  }
});

test("invalid motion settings follow the system without changing valid sound and visibility", () => {
  localStorage.setItem(key, JSON.stringify({ sound: true, reducedMotion: "false", hidden: true }));
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: null, hidden: true, gradeReaction: true });
});

test("restoring system motion is persisted while other preference edits preserve that choice", () => {
  savePetPreferences({ reducedMotion: false, hidden: true });
  savePetPreferences({ reducedMotion: null });
  savePetPreferences({ sound: true });
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: null, hidden: true, gradeReaction: true });
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual({ sound: true, reducedMotion: null, hidden: true, gradeReaction: true });
});

test("a greeting never recalls a pet the user has hidden", () => {
  savePetPreferences({ hidden: true });
  petCommand("greet");
  expect(readPetPreferences().hidden).toBe(true);
});

test("legacy preferences enable grade reactions by default and preserve an explicit opt-out", () => {
  localStorage.setItem(key, JSON.stringify({ sound: false, reducedMotion: true }));
  expect(readPetPreferences().gradeReaction).toBe(true);
  savePetPreferences({ gradeReaction: false });
  savePetPreferences({ hidden: true });
  expect(readPetPreferences()).toEqual({ sound: false, reducedMotion: true, hidden: true, gradeReaction: false });
});
