import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight } from "lucide-react";
import type { ActionItem } from "../types";

interface ActionGroupPillProps {
  actions: ActionItem[];
}

export function ActionGroupPill({ actions }: ActionGroupPillProps) {
  const [expanded, setExpanded] = useState(false);

  const count = actions.length;
  const anyRunning = actions.some((a) => a.status === "running");
  const anyBlocked = actions.some((a) => a.status === "blocked");
  const anyFailed = actions.some((a) => a.status === "error" || a.status === "denied");

  const label = anyRunning
    ? `Controlling desktop · ${count === 1 ? actions[0].summary : `${count} actions`}`
    : anyBlocked
      ? `Waiting for approval · ${count} ${count === 1 ? "action" : "actions"}`
      : anyFailed
        ? `Desktop actions · ${count} (${actions.filter((a) => a.status === "error" || a.status === "denied").length} stopped)`
        : `Controlled desktop · ${count} ${count === 1 ? "action" : "actions"}`;

  return (
    <div className="mb-2">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="inline-flex items-center gap-1.5 rounded-full bg-hover px-3 py-1 text-[12.5px] font-medium text-ink-muted hover:text-ink transition-colors"
      >
        <ChevronRight
          className={`h-3.5 w-3.5 shrink-0 transition-transform duration-150 ${
            expanded ? "rotate-90" : ""
          }`}
          strokeWidth={2}
        />
        <span className="truncate max-w-[460px]">{label}</span>
      </button>

      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.16, ease: "easeOut" }}
            className="overflow-hidden"
          >
            <div className="mt-2 ml-2 space-y-1.5 border-l border-border pl-3.5 py-0.5">
              {actions.map((action) => (
                <div key={action.id} className="text-[12.5px] leading-snug">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-ink/90">{action.summary}</span>
                    <span className="text-[11px] text-ink-subtle capitalize">
                      {action.status}
                    </span>
                    {typeof action.duration_ms === "number" && (
                      <span className="font-mono text-[11px] text-ink-subtle">
                        {action.duration_ms}ms
                      </span>
                    )}
                  </div>
                  {action.reason && action.status === "blocked" && (
                    <div className="mt-0.5 text-[11.5px] text-ink-muted">
                      {action.reason}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
