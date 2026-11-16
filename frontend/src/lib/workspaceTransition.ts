import { flushSync } from "react-dom";

interface NavigationOptions {
  prepare?: () => Promise<unknown>;
  animate?: boolean;
  current?: () => boolean;
  scope?: object;
}

/** Only one navigation may commit, even when imports or snapshot callbacks arrive late. */
export function createWorkspaceTransition() {
  let sequence = 0;
  let running: ViewTransition | undefined;
  let pending: { request: number; scope?: object } | undefined;
  const cancel = () => {
    sequence += 1;
    pending = undefined;
    const previous = running;
    running = undefined;
    try { previous?.skipTransition(); } catch { /* A disposed native animation cannot block navigation. */ }
  };
  const run = async (update: () => void, options: NavigationOptions = {}) => {
    cancel();
    const request = sequence;
    pending = { request, scope: options.scope };
    const current = () => sequence === request && (options.current?.() ?? true);
    if (options.prepare) {
      // A failed preload may retry through the existing lazy-loading boundary.
      try { await options.prepare(); } catch { /* Keep navigation available. */ }
    }
    if (!current()) return;
    let committed = false;
    const commit = (synchronous = false) => {
      if (committed || !current()) return;
      committed = true;
      pending = undefined;
      if (synchronous) flushSync(update);
      else update();
    };
    if (options.animate === false || typeof document.startViewTransition !== "function"
      || document.visibilityState === "hidden"
      || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      commit();
      return;
    }
    try {
      const transition = document.startViewTransition(() => commit(true));
      running = transition;
      // Browsers can skip snapshots (for example when the tab becomes hidden).
      // The DOM update still happens once, without retrying an obsolete request.
      void transition.ready.catch(() => commit());
      void transition.finished.then(
        () => { if (running === transition) running = undefined; },
        () => { if (running === transition) running = undefined; },
      );
    } catch {
      commit();
    }
  };
  // Reselecting a controlled tab must cancel its own delayed value change, but
  // must not interrupt an already committed animation or another navigation.
  const isPending = (scope: object) => pending?.scope === scope && pending.request === sequence;
  const cancelPending = (scope: object) => { if (isPending(scope)) cancel(); };
  return { run, cancel, cancelPending, isPending };
}

export const workspaceTransition = createWorkspaceTransition();

/** Download code only; the workspace's data effects still begin on its first visit. */
export function preloadableModule<T>(load: () => Promise<T>) {
  let pending: Promise<T> | undefined;
  let value: T | undefined;
  return {
    peek: () => value,
    load: () => pending ??= load().then((module) => { value = module; return module; }, (error) => {
      pending = undefined;
      throw error;
    }),
  };
}

export function preloadWhenIdle(load: () => Promise<unknown>) {
  const prepare = () => { void load().catch(() => {}); };
  if (typeof window.requestIdleCallback === "function") {
    const id = window.requestIdleCallback(prepare, { timeout: 2500 });
    return () => window.cancelIdleCallback(id);
  }
  const id = window.setTimeout(prepare, 350);
  return () => window.clearTimeout(id);
}
