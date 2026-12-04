import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MascotLayer } from "./MascotLayer";
import { emitMascot, emitPetFeedback } from "./events";
import { readPetPreferences, petCommand, savePetPreferences, defaultPreferences } from "./preferences";
import { publishAppActivity } from "../lib/appActivity";
import { PetSettings } from "./PetControls";

const runtime = vi.hoisted(() => ({ setContext:vi.fn(),feedback:vi.fn(),unlockAudio:vi.fn(),setSound:vi.fn(),setSkin:vi.fn(),setReducedMotion:vi.fn(),setPaused:vi.fn(),setBusy:vi.fn(),show:vi.fn(),hide:vi.fn(),summon:vi.fn(),openMenu:vi.fn(),closeMenu:vi.fn(),play:vi.fn(),greet:vi.fn(),say:vi.fn(),destroy:vi.fn() }));
const create = vi.hoisted(() => vi.fn());
vi.mock("./runtime/floating-pet.js", () => ({ createFloatingPet: create }));
beforeEach(() => { publishAppActivity(true); vi.clearAllMocks(); localStorage.clear(); savePetPreferences(defaultPreferences); create.mockReturnValue(runtime); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function systemMotion(initial: boolean) {
  let matches = initial;
  const listeners = new Set<() => void>();
  vi.stubGlobal("matchMedia", vi.fn(() => ({
    get matches() { return matches; },
    addEventListener: (_type: string, callback: () => void) => listeners.add(callback),
    removeEventListener: (_type: string, callback: () => void) => listeners.delete(callback),
  })));
  return (value: boolean) => act(() => { matches = value; listeners.forEach(listener => listener()); });
}

test("an explicit full-animation preference overrides system reduction on mount and changes", () => {
  const changeSystem = systemMotion(true);
  savePetPreferences({ reducedMotion: false });
  render(<MascotLayer />);
  expect(create).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ reducedMotion: false }));
  changeSystem(false);
  changeSystem(true);
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(false);
});

test("an explicit reduced-animation preference survives system changes and removes media listeners on unmount", () => {
  const changeSystem = systemMotion(false);
  savePetPreferences({ reducedMotion: true });
  const view = render(<><PetSettings /><MascotLayer /></>);
  expect(create).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ reducedMotion: true }));
  changeSystem(true);
  changeSystem(false);
  expect(screen.getByRole("switch", { name: /^减少动画/ })).toHaveAttribute("aria-checked", "true");
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(true);
  view.unmount();
  runtime.setReducedMotion.mockClear();
  changeSystem(true);
  expect(runtime.setReducedMotion).not.toHaveBeenCalled();
});

test("the real motion settings show the effective system state and can override or follow it", async () => {
  const user = userEvent.setup();
  const changeSystem = systemMotion(true);
  render(<><PetSettings /><MascotLayer /></>);
  const motion = screen.getByRole("switch", { name: /^减少动画/ });
  expect(motion).toHaveAttribute("aria-checked", "true");
  expect(motion).toHaveTextContent("跟随系统");
  expect(create).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ reducedMotion: true }));
  await user.click(motion);
  expect(motion).toHaveAttribute("aria-checked", "false");
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(false);
  changeSystem(false);
  changeSystem(true);
  expect(motion).toHaveAttribute("aria-checked", "false");
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(false);
  await user.click(screen.getByRole("button", { name: /^跟随系统/ }));
  expect(motion).toHaveAttribute("aria-checked", "true");
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(true);
  changeSystem(false);
  expect(motion).toHaveAttribute("aria-checked", "false");
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(false);
});

test("enabling sound requests one greeting after sound is enabled, without autoplay on mount", async () => {
  const user = userEvent.setup();
  render(<><PetSettings /><MascotLayer /></>);
  expect(runtime.greet).not.toHaveBeenCalled();
  await user.click(screen.getByRole("switch", { name: /^互动声效/ }));
  expect(runtime.setSound).toHaveBeenLastCalledWith(true);
  expect(runtime.greet).toHaveBeenCalledOnce();
  await user.click(screen.getByRole("switch", { name: /^互动声效/ }));
  expect(runtime.setSound).toHaveBeenLastCalledWith(false);
  expect(runtime.greet).toHaveBeenCalledOnce();
});

test("one persistent instance receives real query states without remounting", () => {
  const view=render(<MascotLayer />);
  act(()=>emitMascot("think",{message:"正在查看青春科大。",action:"look"}));
  expect(runtime.setContext).toHaveBeenLastCalledWith(expect.objectContaining({phase:"working",message:"正在查看青春科大。",action:"look"}));
  view.rerender(<MascotLayer />);
  act(()=>emitMascot("success"));
  expect(create).toHaveBeenCalledTimes(1);
  expect(runtime.setContext).toHaveBeenLastCalledWith(expect.objectContaining({phase:"done"}));
  act(()=>emitMascot("error",{message:"还没查到完整结果。"}));
  expect(runtime.setContext).toHaveBeenLastCalledWith(expect.objectContaining({phase:"error",message:"还没查到完整结果。"}));
  act(()=>emitMascot("idle"));
  expect(runtime.setContext).toHaveBeenLastCalledWith(expect.objectContaining({phase:"idle"}));
});

test("one-shot feedback has a separate channel and is removed with the runtime", () => {
  const view = render(<MascotLayer />);
  act(() => emitPetFeedback("complete", "answer-1"));
  expect(runtime.feedback).toHaveBeenLastCalledWith({ kind: "complete", id: "answer-1" });
  const count = runtime.feedback.mock.calls.length;
  act(() => emitMascot("think", { message: "阶段信息" }));
  expect(runtime.feedback).toHaveBeenCalledTimes(count);
  view.unmount();
  act(() => emitPetFeedback("complete", "answer-2"));
  expect(runtime.feedback).toHaveBeenCalledTimes(count);
});

test("grade reactions are enabled in settings and can be disabled without changing sound or motion", async () => {
  const user = userEvent.setup();
  savePetPreferences({ sound: false, reducedMotion: true });
  render(<><PetSettings /><MascotLayer /></>);
  const toggle = screen.getByRole("switch", { name: /^成绩页互动/ });
  expect(toggle).toHaveAttribute("aria-checked", "true");
  act(() => emitPetFeedback("grade", "grade-enabled", { action: "laugh", message: "少废话你GPA多少" }));
  expect(runtime.feedback).toHaveBeenLastCalledWith({ kind: "grade", id: "grade-enabled", action: "laugh", message: "少废话你GPA多少" });
  await user.click(toggle);
  expect(toggle).toHaveAttribute("aria-checked", "false");
  const count = runtime.feedback.mock.calls.length;
  act(() => emitPetFeedback("grade", "grade-disabled", { action: "laugh" }));
  expect(runtime.feedback).toHaveBeenCalledTimes(count);
  expect(runtime.setSound).toHaveBeenLastCalledWith(false);
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(true);
});

test("touch click can unlock audio before React feedback, with trusted and foreground gates", () => {
  savePetPreferences({ sound: true });
  const listen = vi.spyOn(document, "addEventListener");
  render(<MascotLayer />);
  const registered = listen.mock.calls.find(([type, , options]) => type === "click" && options === true);
  expect(registered).toBeDefined();
  const handler = registered![1] as EventListener;
  handler({ isTrusted: true } as Event);
  expect(runtime.unlockAudio).toHaveBeenCalledOnce();
  handler({ isTrusted: false } as Event);
  act(() => publishAppActivity(false));
  handler({ isTrusted: true } as Event);
  expect(runtime.unlockAudio).toHaveBeenCalledOnce();
});

test("preferences, hiding and recalling do not store the query or account",()=>{
  render(<MascotLayer />);
  act(()=>emitMascot("think",{message:"仅存在内存的状态"}));
  act(()=>petCommand("hide")); expect(runtime.hide).toHaveBeenCalled();
  act(()=>petCommand("recall")); expect(runtime.summon).toHaveBeenCalled();
  act(()=>petCommand("menu")); expect(runtime.openMenu).toHaveBeenCalled();
  act(()=>savePetPreferences({sound:true,reducedMotion:true}));
  expect(runtime.setSound).toHaveBeenLastCalledWith(true);
  expect(runtime.setReducedMotion).toHaveBeenLastCalledWith(true);
  expect(JSON.stringify(localStorage)).not.toContain("仅存在内存的状态");
});

test("unmount destroys the actor and removes the event listener",()=>{
  const view=render(<MascotLayer />);view.unmount();
  expect(runtime.destroy).toHaveBeenCalledTimes(1);
  runtime.setContext.mockClear();
  act(()=>emitMascot("think"));expect(runtime.setContext).not.toHaveBeenCalled();
});

test("blocked storage still preserves multiple preferences in the current session",()=>{
  const blocked=vi.spyOn(Storage.prototype,"setItem").mockImplementation(()=>{throw new Error("blocked");});
  savePetPreferences({sound:true});
  expect(savePetPreferences({reducedMotion:true})).toEqual({sound:true,reducedMotion:true,hidden:false,gradeReaction:true,skin:"classic"});
  blocked.mockRestore();savePetPreferences(defaultPreferences);
});

test("native foregrounding keeps the pet paused until external dialogs close", async () => {
  const view = render(<MascotLayer />);
  expect(runtime.setPaused).toHaveBeenLastCalledWith(false);
  act(() => publishAppActivity(false));
  expect(runtime.setPaused).toHaveBeenLastCalledWith(true);
  const modal = document.createElement("section");
  modal.setAttribute("role", "dialog");
  try {
    await act(async () => { document.body.append(modal); });
    act(() => publishAppActivity(true));
    expect(runtime.setPaused).toHaveBeenLastCalledWith(true);
    await act(async () => { modal.remove(); });
    expect(runtime.setPaused).toHaveBeenLastCalledWith(false);
    view.unmount();
    runtime.setPaused.mockClear();
    act(() => publishAppActivity(false));
    expect(runtime.setPaused).not.toHaveBeenCalled();
  } finally { modal.remove(); }
});

test("document visibility and native activity are independent pause conditions", () => {
  let hidden = true;
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  render(<MascotLayer />);
  act(() => publishAppActivity(true));
  expect(runtime.setPaused).toHaveBeenLastCalledWith(true);
  act(() => publishAppActivity(false));
  hidden = false;
  act(() => document.dispatchEvent(new Event("visibilitychange")));
  expect(runtime.setPaused).toHaveBeenLastCalledWith(true);
  act(() => publishAppActivity(true));
  expect(runtime.setPaused).toHaveBeenLastCalledWith(false);
});

test("a layer mounted while the native app is inactive starts paused", () => {
  publishAppActivity(false);
  render(<MascotLayer />);
  expect(runtime.setPaused).toHaveBeenLastCalledWith(true);
  act(() => publishAppActivity(true));
  expect(runtime.setPaused).toHaveBeenLastCalledWith(false);
});

test("the floating menu and appearance preferences share one persistent skin", () => {
  savePetPreferences({ skin: "scholar" });
  render(<MascotLayer />);
  const options = create.mock.lastCall?.[1];
  expect(options.skin).toBe("scholar");
  act(() => options.onSkin("masterpiece"));
  expect(readPetPreferences().skin).toBe("masterpiece");
  expect(runtime.setSkin).toHaveBeenLastCalledWith("masterpiece", { manual: true });
  act(() => emitMascot("think", { message: "校园资料", action: "look", skin: "scholar" }));
  expect(runtime.setContext).toHaveBeenLastCalledWith(expect.objectContaining({ skin: "scholar" }));
  expect(readPetPreferences().skin).toBe("masterpiece");
});

test("choosing a skin in settings voices the change once, while cross-tab updates stay quiet", async () => {
  const user = userEvent.setup();
  savePetPreferences({ sound: true });
  render(<><PetSettings /><MascotLayer /></>);
  await user.selectOptions(screen.getByRole("combobox", { name: "常驻造型" }), "coder");
  expect(runtime.setSkin).toHaveBeenCalledExactlyOnceWith("coder", { manual: true });
  act(() => savePetPreferences({ gradeReaction: false }));
  expect(runtime.setSkin).toHaveBeenCalledTimes(1);

  localStorage.setItem("xiaowa.pet.preferences", JSON.stringify({ ...readPetPreferences(), skin: "scholar" }));
  act(() => window.dispatchEvent(new StorageEvent("storage")));
  expect(runtime.setSkin).toHaveBeenLastCalledWith("scholar", { manual: false });
});

test("an idle meal cue uses an eating pose and cannot replace a working request", () => {
  render(<MascotLayer />);
  act(() => emitMascot("eat"));
  expect(runtime.setContext).toHaveBeenLastCalledWith(expect.objectContaining({ phase: "idle", action: "eat" }));
  act(() => emitMascot("think", { action: "look", message: "正在查询" }));
  const calls = runtime.setContext.mock.calls.length;
  act(() => emitMascot("eat"));
  expect(runtime.setContext).toHaveBeenCalledTimes(calls);
});
