import { AnimatePresence, motion } from "framer-motion";
import {
  PanelLeftClose,
  Settings,
  SquarePen,
  Trash2,
} from "lucide-react";
import type { ChatSession } from "../types";

interface SidebarProps {
  open: boolean;
  mobileOpen: boolean;
  sessions: ChatSession[];
  activeSessionId: string;
  onCloseMobile: () => void;
  onToggleCollapse: () => void;
  onNewSession: () => void;
  onSelectSession: (id: string) => void;
  onDeleteSession: (id: string) => void;
  onOpenSettings: () => void;
}

function groupSessions(sessions: ChatSession[]): { label: string; items: ChatSession[] }[] {
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const sevenDaysAgo = startOfToday - 7 * 24 * 60 * 60 * 1000;

  const today: ChatSession[] = [];
  const prev7: ChatSession[] = [];
  const older: ChatSession[] = [];

  for (const s of sessions) {
    if (s.updatedAt >= startOfToday) {
      today.push(s);
    } else if (s.updatedAt >= sevenDaysAgo) {
      prev7.push(s);
    } else {
      older.push(s);
    }
  }

  const groups: { label: string; items: ChatSession[] }[] = [];
  if (today.length) groups.push({ label: "Today", items: today });
  if (prev7.length) groups.push({ label: "Previous 7 Days", items: prev7 });
  if (older.length) groups.push({ label: "Older", items: older });
  return groups;
}

function SidebarContent({
  sessions,
  activeSessionId,
  onCloseMobile,
  onToggleCollapse,
  onNewSession,
  onSelectSession,
  onDeleteSession,
  onOpenSettings,
  isMobile,
}: Omit<SidebarProps, "open" | "mobileOpen"> & { isMobile: boolean }) {
  const groups = groupSessions(sessions);

  return (
    <div className="flex h-full w-[260px] flex-col bg-sidebar text-ink border-r border-border">
      {/* Minimal top row: Collapse + New Chat */}
      <div className="flex h-[52px] shrink-0 items-center justify-between px-3">
        <button
          type="button"
          onClick={isMobile ? onCloseMobile : onToggleCollapse}
          title={isMobile ? "Close sidebar" : "Close sidebar"}
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-muted hover:bg-hover hover:text-ink transition-colors"
        >
          <PanelLeftClose className="h-[18px] w-[18px]" strokeWidth={1.75} />
        </button>
        <button
          type="button"
          onClick={() => {
            onNewSession();
            if (isMobile) onCloseMobile();
          }}
          title="New chat"
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-muted hover:bg-hover hover:text-ink transition-colors"
        >
          <SquarePen className="h-[18px] w-[18px]" strokeWidth={1.75} />
        </button>
      </div>

      {/* Grouped Session History */}
      <div className="flex-1 overflow-y-auto px-2 py-2 space-y-4">
        {groups.map((group) => (
          <div key={group.label}>
            <div className="px-2.5 pb-1.5 text-[11px] font-medium text-ink-subtle">
              {group.label}
            </div>
            <div className="space-y-0.5">
              {group.items.map((session) => {
                const active = session.id === activeSessionId;
                return (
                  <div
                    key={session.id}
                    className={`group flex items-center rounded-lg px-2.5 py-2 transition-colors ${
                      active ? "bg-hover text-ink" : "text-ink/85 hover:bg-hover"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        onSelectSession(session.id);
                        if (isMobile) onCloseMobile();
                      }}
                      className="min-w-0 flex-1 truncate text-left text-[13.5px] font-normal"
                    >
                      {session.title}
                    </button>
                    {sessions.length > 1 && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDeleteSession(session.id);
                        }}
                        title="Delete chat"
                        className="ml-1 opacity-0 group-hover:opacity-100 rounded p-1 text-ink-subtle hover:text-ink transition-opacity"
                      >
                        <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Minimal Bottom Profile / Settings Trigger */}
      <div className="shrink-0 p-2 border-t border-border">
        <button
          type="button"
          onClick={() => {
            onOpenSettings();
            if (isMobile) onCloseMobile();
          }}
          className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13.5px] font-medium text-ink hover:bg-hover transition-colors"
        >
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-composer border border-border text-[11px] font-semibold text-ink">
            Z
          </span>
          <span className="flex-1 truncate">Settings</span>
          <Settings className="h-4 w-4 text-ink-muted" strokeWidth={1.75} />
        </button>
      </div>
    </div>
  );
}

export function Sidebar(props: SidebarProps) {
  return (
    <>
      <motion.aside
        initial={false}
        animate={{ width: props.open ? 260 : 0 }}
        transition={{ duration: 0.18, ease: "easeOut" }}
        className="hidden lg:block h-full shrink-0 overflow-hidden"
      >
        <SidebarContent {...props} isMobile={false} />
      </motion.aside>

      <AnimatePresence>
        {props.mobileOpen && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.15 }}
              onClick={props.onCloseMobile}
              className="absolute inset-0 bg-black/45"
            />
            <motion.div
              initial={{ x: -264 }}
              animate={{ x: 0 }}
              exit={{ x: -264 }}
              transition={{ duration: 0.2, ease: "easeOut" }}
              className="relative z-10 h-full w-[260px]"
            >
              <SidebarContent {...props} isMobile />
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </>
  );
}
