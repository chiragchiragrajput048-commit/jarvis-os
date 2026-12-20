import { motion } from "framer-motion";
import type { ConfirmationRequest } from "../types";

interface ConfirmDialogProps {
  confirmation: ConfirmationRequest;
  onRespond: (id: string, approved: boolean) => void;
}

export function ConfirmDialog({ confirmation, onRespond }: ConfirmDialogProps) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 4 }}
      transition={{ duration: 0.16, ease: "easeOut" }}
      className="rounded-2xl border border-border bg-composer px-4 py-3.5"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13.5px] font-medium text-ink">
          Confirmation required
        </span>
        <span className="text-[11.5px] text-ink-subtle capitalize">
          {confirmation.risk} risk
        </span>
      </div>
      <p className="mt-1 text-[13px] text-ink-muted leading-relaxed">
        {confirmation.reason}
      </p>
      <pre className="mt-2.5 overflow-x-auto rounded-xl border border-border bg-bg px-3 py-2 font-mono text-[12px] text-ink">
        {confirmation.tool_name === "run_shell_command"
          ? String(confirmation.args.command ?? "")
          : confirmation.summary}
      </pre>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11.5px] text-ink-subtle">
          Say &ldquo;Approve&rdquo; or &ldquo;Cancel&rdquo; anytime
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onRespond(confirmation.id, false)}
            className="rounded-full border border-border bg-bg px-4 py-1.5 text-[12.5px] font-medium text-ink hover:bg-hover transition-colors"
          >
            Deny
          </button>
          <button
            type="button"
            onClick={() => onRespond(confirmation.id, true)}
            className="rounded-full bg-btn-inv-bg px-4 py-1.5 text-[12.5px] font-medium text-btn-inv-fg hover:opacity-90 transition-opacity"
          >
            Approve
          </button>
        </div>
      </div>
    </motion.div>
  );
}
