import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test } from "vitest";
import { AppearanceProvider } from "./AppearanceProvider";
import { FamilyPicker, FamilyShortcut } from "./FamilyPicker";
import { StylePicker } from "./StylePicker";
import { PET_COMMAND, readPetPreferences } from "../mascot/preferences";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); delete document.documentElement.dataset.style; });

test("the keyboard shortcut recalls a hidden frog and requests its interaction menu", async () => {
  const user = userEvent.setup();
  const commands: string[] = [];
  const receive = (event: Event) => commands.push((event as CustomEvent<string>).detail);
  window.addEventListener(PET_COMMAND, receive);
  try {
    render(<AppearanceProvider><FamilyShortcut /><FamilyPicker /></AppearanceProvider>);
    await user.click(screen.getByRole("button", { name: "收起奶蛙" }));
    expect(readPetPreferences().hidden).toBe(true);
    expect(screen.getByRole("button", { name: "显示奶蛙" })).toBeInTheDocument();
    screen.getByRole("button", { name: "奶蛙互动菜单" }).focus();
    await user.keyboard("{Enter}");
    expect(readPetPreferences().hidden).toBe(false);
    expect(commands).toEqual(["hide", "menu"]);
    expect(screen.getByRole("button", { name: "收起奶蛙" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "奶蛋" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "奶鼠" })).not.toBeInTheDocument();
  } finally {
    window.removeEventListener(PET_COMMAND, receive);
  }
});

test("pet preferences and recall keep the selected campus visual style", async () => {
  const user = userEvent.setup();
  render(<AppearanceProvider><FamilyPicker /><StylePicker /></AppearanceProvider>);
  await user.click(screen.getByRole("button", { name: "科大蓝" }));
  await user.click(screen.getByRole("switch", { name: /^互动声效/ }));
  await user.click(screen.getByRole("switch", { name: /^减少动画/ }));
  await user.click(screen.getByRole("button", { name: "收起奶蛙" }));
  await user.click(screen.getByRole("button", { name: /^召回奶蛙/ }));
  expect(screen.getByRole("switch", { name: /^互动声效/ })).toHaveAttribute("aria-checked", "true");
  expect(screen.getByRole("switch", { name: /^减少动画/ })).toHaveAttribute("aria-checked", "true");
  expect(readPetPreferences()).toEqual({ sound: true, reducedMotion: true, hidden: false, gradeReaction: true, skin: "classic" });
  expect(document.documentElement.dataset.style).toBe("ustc");
  expect(localStorage.getItem("xiaowa-family-character")).toBe("frog");
});
