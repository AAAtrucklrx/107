import { useEffect, useRef } from "react";
import { useOptionalSession } from "../session/SessionProvider";
import { APP_ACTIVITY_EVENT, readAppActive } from "../lib/appActivity";
import { createFloatingPet, type FloatingPetHandle, type PetContext, type PetFeedback } from "./runtime/floating-pet.js";
import { MASCOT_EVENT, PET_FEEDBACK_EVENT, type MascotEvent } from "./events";
import { PET_COMMAND, PET_PREFERENCES, readPetPreferences, resolveReducedMotion, savePetPreferences, type PetPreferences } from "./preferences";
import "./runtime/actor.css";
import "./runtime/floating-pet.css";
import "./pet.css";
export { emitMascot } from "./events";

export function eventContext(event: MascotEvent): PetContext {
  const phase = event.type === "think" ? "working" : event.type === "success" ? "done" : event.type === "error" ? "error" : "idle";
  return { phase, login: null, message: event.message, action: event.action, question: "" };
}

/** One instance outside workspace/login branches; it never receives credentials or tool rows. */
export function MascotLayer() {
  const session = useOptionalSession();
  const host = useRef<HTMLDivElement>(null);
  const pet = useRef<FloatingPetHandle | null>(null);
  const latestEvent = useRef<MascotEvent>({ type: "idle" });
  const override = useRef<PetContext | null>(null);
  const previousIdentity = useRef<string | null>(null);
  const phase = session?.mobileState?.phase;
  const loginOpen = !!session?.loginOpen;
  const offline = !!session?.offline;
  const hasLoginError = !!(session?.mobileState?.error || session?.mobileState?.schoolLoginError);
  const identity = session?.session?.principal.id ?? null;

  useEffect(() => {
    if (!host.current) return;
    let disposed = false;
    let nativeActive = readAppActive();
    let preferences = readPetPreferences();
    const media = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
    const instance = createFloatingPet(host.current, {
      sound: preferences.sound,
      reducedMotion: resolveReducedMotion(preferences.reducedMotion, !!media?.matches),
      onSound: sound => savePetPreferences({ sound }),
      onReducedMotion: reducedMotion => savePetPreferences({ reducedMotion }),
      onVisibility: visible => { if (readPetPreferences().hidden === visible) savePetPreferences({ hidden: !visible }); },
    });
    pet.current = instance;
    if (preferences.hidden) instance.hide();
    const apply = () => instance.setContext(override.current ?? eventContext(latestEvent.current));
    const onEvent = (event: Event) => {
      const detail = (event as CustomEvent<MascotEvent>).detail;
      if (!detail || !["think", "success", "error", "idle", "eat"].includes(detail.type)) return;
      latestEvent.current = { type: detail.type, message: typeof detail.message === "string" ? detail.message.slice(0, 80) : undefined, action: detail.action === "look" ? "look" : "think" };
      if (!override.current) apply();
    };
    const onPreferences = (event: Event) => {
      preferences = (event as CustomEvent<PetPreferences>).detail;
      instance.setSound(preferences.sound);
      instance.setReducedMotion(resolveReducedMotion(preferences.reducedMotion, !!media?.matches));
      if (preferences.hidden) instance.hide(); else instance.show();
    };
    const onCommand = (event: Event) => {
      const command = (event as CustomEvent<string>).detail;
      if (command === "menu") instance.openMenu();
      if (command === "recall") instance.summon();
      if (command === "hide") instance.hide();
      if (command === "greet") instance.greet();
    };
    const onFeedback = (event: Event) => {
      const feedback = (event as CustomEvent<PetFeedback>).detail;
      if (!override.current && (feedback?.kind !== "grade" || preferences.gradeReaction)) instance.feedback(feedback);
    };
    const onGesture = (event: Event) => {
      // Resume Web Audio synchronously in a real app gesture; no sound is played here.
      if (event.isTrusted && preferences.sound && nativeActive && !override.current) instance.unlockAudio();
    };
    const onMedia = () => instance.setReducedMotion(resolveReducedMotion(preferences.reducedMotion, !!media?.matches));
    const onStorage = () => onPreferences(new CustomEvent(PET_PREFERENCES, { detail: readPetPreferences() }));
    const pauseForDialog = () => {
      if (disposed || !host.current) return;
      const admin = !!document.querySelector(".admin-shell");
      const modal = [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')].some(node => !host.current!.contains(node) && !node.classList.contains("login-page") && !node.closest('[hidden]') && node.getAttribute("data-state") !== "closed");
      host.current.style.visibility = admin ? "hidden" : "";
      instance.setPaused(admin || modal || document.hidden || !nativeActive);
    };
    const onActivity = (event: Event) => {
      const active = (event as CustomEvent<unknown>).detail;
      if (typeof active !== "boolean") return;
      nativeActive = active;
      pauseForDialog();
    };
    const mutations = new MutationObserver(records => { if (records.some(record => !host.current?.contains(record.target))) pauseForDialog(); });
    mutations.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-state", "hidden"] });
    const visibility = () => pauseForDialog();
    window.addEventListener(MASCOT_EVENT, onEvent);
    window.addEventListener(PET_FEEDBACK_EVENT, onFeedback);
    document.addEventListener("pointerdown", onGesture, true);
    document.addEventListener("click", onGesture, true);
    document.addEventListener("keydown", onGesture, true);
    window.addEventListener(PET_PREFERENCES, onPreferences);
    window.addEventListener(PET_COMMAND, onCommand);
    window.addEventListener("storage", onStorage);
    window.addEventListener(APP_ACTIVITY_EVENT, onActivity);
    document.addEventListener("visibilitychange", visibility);
    media?.addEventListener?.("change", onMedia);
    apply(); pauseForDialog();
    return () => {
      disposed = true; mutations.disconnect();
      window.removeEventListener(MASCOT_EVENT, onEvent);
      window.removeEventListener(PET_FEEDBACK_EVENT, onFeedback);
      document.removeEventListener("pointerdown", onGesture, true);
      document.removeEventListener("click", onGesture, true);
      document.removeEventListener("keydown", onGesture, true);
      window.removeEventListener(PET_PREFERENCES, onPreferences);
      window.removeEventListener(PET_COMMAND, onCommand);
      window.removeEventListener("storage", onStorage);
      window.removeEventListener(APP_ACTIVITY_EVENT, onActivity);
      document.removeEventListener("visibilitychange", visibility);
      media?.removeEventListener?.("change", onMedia);
      instance.destroy(); pet.current = null;
    };
  }, []);

  useEffect(() => {
    if (identity !== previousIdentity.current) { previousIdentity.current = identity; latestEvent.current = { type: "idle" }; }
    if (offline) override.current = { phase: "error", login: null, message: "现在离线啦，联网后再一起查。" };
    else if (phase && (phase !== "ready" || loginOpen)) {
      const login: PetContext["login"] = hasLoginError ? "error" : phase === "welcome" ? "welcome" : phase === "opening" ? "opening" : phase === "authorizing" ? "sync" : phase === "booting" ? "sync" : "intro";
      override.current = { phase: "idle", login, message: undefined };
    } else if (loginOpen) override.current = { phase: "idle", login: "intro", message: undefined };
    else override.current = null;
    pet.current?.setContext(override.current ?? eventContext(latestEvent.current));
  }, [phase, loginOpen, offline, hasLoginError, identity]);

  return <aside className="app-pet-root" aria-label="应用内奶蛙陪伴" ref={host} />;
}
