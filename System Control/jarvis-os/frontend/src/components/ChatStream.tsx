import { Fragment, useEffect, useMemo, useRef } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { QUICK_ACTIONS } from "../lib/config";
import type {
  ActionItem,
  AgentStatus,
  ConfirmationRequest,
  MessageItem,
  QuickAction,
  TimelineItem,
} from "../types";
import { ActionGroupPill } from "./ActionCard";
import { ConfirmDialog } from "./ConfirmDialog";

interface ChatStreamProps {
  items: TimelineItem[];
  pendingConfirmation: ConfirmationRequest | null;
  status: AgentStatus;
  onSelectQuickAction: (action: QuickAction) => void;
  onRespondConfirm: (id: string, approved: boolean) => void;
}

type GroupedBlock =
  | { kind: "actions"; id: string; actions: ActionItem[] }
  | { kind: "message"; id: string; message: MessageItem };

function renderInlineMarkdown(line: string) {
  const tokens = line.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length >= 2) {
      return (
        <code
          key={i}
          className="rounded-md bg-composer px-1.5 py-0.5 font-mono text-[13.5px] text-ink"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length >= 4) {
      return (
        <strong key={i} className="font-semibold text-ink">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    return <Fragment key={i}>{tok}</Fragment>;
  });
}

function FormattedText({ text }: { text: string }) {
  const segments = text.split(/(```[\s\S]*?```)/g);
  return (
    <div className="space-y-2.5">
      {segments.map((seg, idx) => {
        if (seg.startsWith("```") && seg.endsWith("```")) {
          const inner = seg.slice(3, -3).replace(/^[a-zA-Z0-9_-]+\n/, "");
          return (
            <pre
              key={idx}
              className="overflow-x-auto rounded-xl border border-border bg-sidebar p-3.5 font-mono text-[13px] leading-relaxed text-ink"
            >
              <code>{inner}</code>
            </pre>
          );
        }
        const lines = seg.split("\n");
        return (
          <div key={idx} className="space-y-1.5">
            {lines.map((line, li) => {
              const trimmed = line.trim();
              if (!trimmed) return null;
              if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
                return (
                  <div key={li} className="flex items-start gap-2 pl-1">
                    <span className="mt-[10px] h-1 w-1 shrink-0 rounded-full bg-ink-muted" />
                    <span>{renderInlineMarkdown(trimmed.slice(2))}</span>
                  </div>
                );
              }
              return <p key={li}>{renderInlineMarkdown(line)}</p>;
            })}
          </div>
        );
      })}
    </div>
  );
}

export function ChatStream({
  items,
  pendingConfirmation,
  status,
  onSelectQuickAction,
  onRespondConfirm,
}: ChatStreamProps) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  // Group consecutive PC action calls into one sleek collapsible pill above the assistant reply
  const blocks = useMemo<GroupedBlock[]>(() => {
    const out: GroupedBlock[] = [];
    for (const item of items) {
      if (item.kind === "action") {
        const last = out[out.length - 1];
        if (last && last.kind === "actions") {
          last.actions.push(item);
        } else {
          out.push({ kind: "actions", id: `grp_${item.id}`, actions: [item] });
        }
      } else {
        out.push({ kind: "message", id: item.id, message: item });
      }
    }
    return out;
  }, [items]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [blocks, pendingConfirmation, status]);

  if (items.length === 0 && !pendingConfirmation) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center px-4 sm:px-6 overflow-y-auto">
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2, ease: "easeOut" }}
          className="flex w-full max-w-[768px] flex-col items-center text-center"
        >
          <h1 className="text-[26px] sm:text-[30px] font-semibold tracking-tight text-ink">
            What can I help you with?
          </h1>

          <div className="mt-6 flex flex-wrap items-center justify-center gap-2">
            {QUICK_ACTIONS.map((action) => (
              <button
                key={action.id}
                type="button"
                onClick={() => onSelectQuickAction(action)}
                className="rounded-full border border-border bg-transparent px-4 py-2 text-[13.5px] font-normal text-ink-muted hover:bg-hover hover:text-ink transition-colors"
              >
                {action.label}
              </button>
            ))}
          </div>
        </motion.div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6">
      <div className="mx-auto max-w-[768px] space-y-5">
        <AnimatePresence initial={false}>
          {blocks.map((block) => {
            if (block.kind === "actions") {
              return (
                <motion.div
                  key={block.id}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.15, ease: "easeOut" }}
                >
                  <ActionGroupPill actions={block.actions} />
                </motion.div>
              );
            }

            const msg = block.message;

            if (msg.role === "system") {
              return (
                <motion.div
                  key={msg.id}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ duration: 0.15 }}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-sidebar px-3.5 py-2.5 text-[13px] text-ink-muted"
                >
                  <span className="flex-1 leading-relaxed">{msg.text}</span>
                </motion.div>
              );
            }

            if (msg.role === "user") {
              return (
                <motion.div
                  key={msg.id}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.15, ease: "easeOut" }}
                  className="flex justify-end"
                >
                  <div className="max-w-[70%] rounded-3xl bg-composer px-4 py-2.5 text-[15.5px] leading-[1.6] text-ink whitespace-pre-wrap break-words">
                    {msg.text}
                  </div>
                </motion.div>
              );
            }

            return (
              <motion.div
                key={msg.id}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.15, ease: "easeOut" }}
                className="w-full text-[15.5px] leading-[1.65] font-normal text-ink"
              >
                <FormattedText text={msg.text} />
              </motion.div>
            );
          })}
        </AnimatePresence>

        {status === "thinking" && (
          <div className="flex items-center gap-1.5 py-1 text-[13px] text-ink-subtle">
            <span className="h-1.5 w-1.5 rounded-full bg-ink-muted animate-pulse" />
            <span>Thinking...</span>
          </div>
        )}

        <AnimatePresence>
          {pendingConfirmation && (
            <ConfirmDialog
              confirmation={pendingConfirmation}
              onRespond={onRespondConfirm}
            />
          )}
        </AnimatePresence>

        <div ref={bottomRef} className="h-2" />
      </div>
    </div>
  );
}
