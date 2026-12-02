import { ChevronDown, History, MessageSquarePlus, Search } from "lucide-react";
import { createContext, memo, useContext, useId, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import type { ConversationSummary } from "../types";

export const RecentChatSidebarHost = createContext<HTMLDivElement | null>(null);
const preferenceKey = "xiaowa-recent-chats-expanded";

interface RecentChatSidebarProps {
  conversations: ConversationSummary[];
  activeId: string | null;
  busy: boolean;
  onNew: () => void;
  onSelect: (id: string) => void;
  composerRef: RefObject<HTMLTextAreaElement | null>;
}

export const RecentChatSidebar = memo(function RecentChatSidebar(props: RecentChatSidebarProps) {
  const host = useContext(RecentChatSidebarHost);
  return host && createPortal(<RecentChatList {...props} />, host);
});

function RecentChatList({ conversations, activeId, busy, onNew, onSelect, composerRef }: RecentChatSidebarProps) {
  const panelId = useId();
  const [expanded, setExpanded] = useState(() => {
    try { return localStorage.getItem(preferenceKey) === "true"; }
    catch { return false; }
  });
  const [query, setQuery] = useState("");
  const search = query.trim().toLowerCase();
  const matches = expanded && search ? conversations.filter(({ title }) => title.toLowerCase().includes(search)) : conversations;

  function toggle() {
    setExpanded(!expanded);
    try { localStorage.setItem(preferenceKey, String(!expanded)); }
    catch { /* The disclosure works when browser storage is unavailable. */ }
  }

  return (
    <section className="recent-chat-sidebar" aria-label="最近会话" data-expanded={expanded}>
      <button className="recent-chat-sidebar__toggle" type="button" aria-controls={panelId} aria-expanded={expanded} onClick={toggle}>
        <History size={18} aria-hidden="true" /><span>最近会话</span><ChevronDown size={15} aria-hidden="true" />
      </button>
      <div id={panelId} className="recent-chat-sidebar__panel" hidden={!expanded}>
        {expanded && <>
          <button className="recent-chat-sidebar__new" type="button" disabled={busy} onClick={() => { onNew(); composerRef.current?.focus(); }}>
            <MessageSquarePlus size={16} aria-hidden="true" />新建对话
          </button>
          <label className="recent-chat-sidebar__search">
            <Search size={15} aria-hidden="true" />
            <input type="search" aria-label="搜索会话" placeholder="搜索会话" value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
          {matches.length > 0 ? (
            <ul className="recent-chat-sidebar__list">
              {matches.map(({ conversation_id, title }) => (
                <li key={conversation_id}>
                  <button type="button" disabled={busy} aria-current={conversation_id === activeId || undefined} title={title}
                    onClick={() => { onSelect(conversation_id); composerRef.current?.focus(); }}>
                    {title}
                  </button>
                </li>
              ))}
            </ul>
          ) : <p className="recent-chat-sidebar__empty" role="status">{search ? "没有匹配的会话" : "暂无历史记录"}</p>}
        </>}
      </div>
    </section>
  );
}
