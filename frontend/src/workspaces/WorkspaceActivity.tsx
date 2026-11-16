import * as Tabs from "@radix-ui/react-tabs";
import { createContext, useContext, useLayoutEffect, useRef, useState, type ComponentProps, type ReactNode, type UIEvent } from "react";

const WorkspaceActivity = createContext(true);

/** Portal controls and refresh effects must respect the visible workspace/tab. */
export function useWorkspaceActive() { return useContext(WorkspaceActivity); }

export function useWorkspaceDialog() {
  const active = useWorkspaceActive();
  const [open, setOpen] = useState(false);
  useLayoutEffect(() => { if (!active) setOpen(false); }, [active]);
  return [active && open, setOpen] as const;
}

/** Mount on the first visit only; keep draft data and DOM scroll positions in memory. */
export function WorkspacePanel({ active, children, className = "" }: { active: boolean; children: ReactNode; className?: string }) {
  const [visited, setVisited] = useState(active);
  const root = useRef<HTMLDivElement>(null);
  const positions = useRef(new Map<HTMLElement, [number, number]>());
  if (active && !visited) setVisited(true);
  useLayoutEffect(() => {
    if (active) positions.current.forEach(([left, top], element) => {
      if (root.current?.contains(element) && !element.closest("[hidden]")) { element.scrollLeft = left; element.scrollTop = top; }
      else if (!root.current?.contains(element)) positions.current.delete(element);
    });
    else if (root.current?.contains(document.activeElement)) (document.activeElement as HTMLElement).blur();
  }, [active]);
  if (!visited && !active) return null;
  return <WorkspaceActivity.Provider value={active}>
    <div ref={root} className={`workspace-panel ${className}`.trim()} data-active={active} hidden={!active} inert={!active}
      onScrollCapture={(event) => {
        if (active && event.target instanceof HTMLElement && !event.target.hasAttribute("data-tab-scroll") && !event.target.closest("[hidden]")) positions.current.set(event.target, [event.target.scrollLeft, event.target.scrollTop]);
      }}>{children}</div>
  </WorkspaceActivity.Provider>;
}

export function RetainedTabContent({ activeValue, children, ...props }: ComponentProps<typeof Tabs.Content> & { activeValue: string }) {
  const workspaceActive = useWorkspaceActive();
  const selected = activeValue === props.value;
  const visible = workspaceActive && selected;
  const [visited, setVisited] = useState(visible);
  if (visible && !visited) setVisited(true);
  if (!visited && !visible) return null;
  return <WorkspaceActivity.Provider value={workspaceActive && selected}>
    <Tabs.Content {...props} forceMount hidden={!selected} inert={!workspaceActive || !selected}>{children}</Tabs.Content>
  </WorkspaceActivity.Provider>;
}

/** The tab views share one scroller, but each retains its own position. */
export function useTabScroll(activeTab: string) {
  const active = useWorkspaceActive();
  const ref = useRef<HTMLDivElement>(null);
  const positions = useRef(new Map<string, [number, number]>());
  useLayoutEffect(() => {
    if (!active || !ref.current) return;
    const [left, top] = positions.current.get(activeTab) ?? [0, 0];
    ref.current.scrollLeft = left;
    ref.current.scrollTop = top;
  }, [activeTab, active]);
  const onScroll = (event: UIEvent<HTMLDivElement>) => {
    if (active && event.target === event.currentTarget) positions.current.set(activeTab, [event.currentTarget.scrollLeft, event.currentTarget.scrollTop]);
  };
  return { ref, onScroll, "data-tab-scroll": activeTab };
}
