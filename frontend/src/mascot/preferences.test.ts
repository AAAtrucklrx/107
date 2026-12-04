import { beforeEach, expect, test } from "vitest";
import { defaultPreferences, petCommand, readPetPreferences, savePetPreferences } from "./preferences";

const key = "xiaowa.pet.preferences";
const legacyKey = "xiaowa.pet.preferences.v1";
beforeEach(() => { localStorage.clear(); savePetPreferences(defaultPreferences); localStorage.clear(); });

test("new installs and missing motion settings follow the system", () => {
  expect(readPetPreferences().reducedMotion).toBeNull();
  localStorage.setItem(key, JSON.stringify({ sound: true }));
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: null, hidden: false, gradeReaction: true, skin: "classic" });
});

test("stored legacy false and true remain explicit motion choices", () => {
  for (const reducedMotion of [false, true]) {
    localStorage.setItem(legacyKey, JSON.stringify({ reducedMotion }));
    expect(readPetPreferences().reducedMotion).toBe(reducedMotion);
  }
});

test("invalid motion settings follow the system without changing valid sound and visibility", () => {
  localStorage.setItem(key, JSON.stringify({ sound: true, reducedMotion: "false", hidden: true }));
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: null, hidden: true, gradeReaction: true, skin: "classic" });
});

test("restoring system motion is persisted while other preference edits preserve that choice", () => {
  savePetPreferences({ reducedMotion: false, hidden: true });
  savePetPreferences({ reducedMotion: null });
  savePetPreferences({ sound: true });
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: null, hidden: true, gradeReaction: true, skin: "classic" });
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual({ sound: true, reducedMotion: null, hidden: true, gradeReaction: true, skin: "classic" });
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
  expect(readPetPreferences()).toEqual({ sound: false, reducedMotion: true, hidden: true, gradeReaction: false, skin: "classic" });
});

test("changing outfit migrates old settings and preserves the choice on later edits", () => {
  localStorage.setItem(legacyKey, JSON.stringify({ sound: true, hidden: true, gradeReaction: false }));
  expect(readPetPreferences().skin).toBe("classic");
  for (const skin of ["scholar", "coder", "slacker", "masterpiece", "classic"] as const) {
    savePetPreferences({ skin });
    expect(JSON.parse(localStorage.getItem(key)!)).toMatchObject({ skin, sound: true, hidden: true, gradeReaction: false });
    savePetPreferences({ reducedMotion: true });
    expect(readPetPreferences().skin).toBe(skin);
  }
});

test("an unknown stored skin uses the classic poster", () => {
  localStorage.setItem(key, JSON.stringify({ skin: "../invalid", sound: false }));
  expect(readPetPreferences()).toEqual(defaultPreferences);
});
