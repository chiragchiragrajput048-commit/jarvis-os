import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, ChevronUp, X } from "lucide-react";

interface ScreenPreviewProps {
  visible: boolean;
  frameUrl: string | null;
  resolution: { width: number; height: number } | null;
  onStopScreen: () => void;
}

export function ScreenPreview({
  visible,
  frameUrl,
  resolution,
  onStopScreen,
}: ScreenPreviewProps) {
  const [collapsed, setCollapsed] = useState(false);

  return (
    <AnimatePresence>
      {visible && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 8 }}
          transition={{ duration: 0.16, ease: "easeOut" }}
          className={`fixed right-4 bottom-28 z-30 overflow-hidden rounded-xl border border-border bg-sidebar ${
            collapsed ? "w-40" : "w-56 sm:w-64"
          }`}
        >
          <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 border-b border-border">
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
              <span className="truncate text-[11.5px] font-medium text-ink-muted">
                Screen view
              </span>
            </div>
            <div className="flex items-center gap-0.5 shrink-0">
              <button
                type="button"
                onClick={() => setCollapsed((p) => !p)}
                className="rounded p-1 text-ink-subtle hover:bg-hover hover:text-ink"
                title={collapsed ? "Expand" : "Collapse"}
              >
                {collapsed ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                onClick={onStopScreen}
                className="rounded p-1 text-ink-subtle hover:bg-hover hover:text-ink"
                title="Stop screen watch"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {!collapsed && (
            <div className="relative aspect-video bg-black/85 flex items-center justify-center">
              {frameUrl ? (
                <img
                  src={frameUrl}
                  alt="Desktop preview"
                  className="h-full w-full object-contain"
                />
              ) : (
                <span className="text-[11px] text-neutral-400">Starting capture...</span>
              )}
              {resolution && resolution.width > 0 && (
                <span className="absolute bottom-1 right-1.5 rounded bg-black/65 px-1.5 py-0.5 font-mono text-[10px] text-neutral-200">
                  {resolution.width}×{resolution.height}
                </span>
              )}
            </div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
