import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowUp, AudioLines, Mic, Plus, Square } from "lucide-react";
import type { AgentStatus } from "../types";

interface ComposerBarProps {
  status: AgentStatus;
  connected: boolean;
  voiceEnabled: boolean;
  screenEnabled: boolean;
  paused: boolean;
  onSendText: (text: string) => void;
  onToggleVoice: () => void;
  onToggleScreen: () => void;
  onStop: () => void;
  onResume: () => void;
}

export function ComposerBar({
  status,
  connected,
  voiceEnabled,
  screenEnabled,
  paused,
  onSendText,
  onToggleVoice,
  onToggleScreen,
  onStop,
  onResume,
}: ComposerBarProps) {
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  const submit = () => {
    const trimmed = text.trim();
    if (!trimmed || !connected) return;
    onSendText(trimmed);
    setText("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  const hasText = text.trim().length > 0;
  const isActive =
    voiceEnabled ||
    status === "listening" ||
    status === "thinking" ||
    status === "speaking" ||
    status === "executing" ||
    status === "connecting" ||
    status === "awaiting_approval";

  return (
    <div className="w-full shrink-0 px-3 sm:px-6 pb-4 pt-2">
      <div className="mx-auto max-w-[768px]">
        {paused && (
          <div className="mb-2 flex items-center justify-between rounded-2xl border border-border bg-composer px-4 py-2 text-[13px] text-ink-muted">
            <span>Paused. Actions, voice, and screen capture are stopped.</span>
            <button
              type="button"
              onClick={onResume}
              className="rounded-full bg-btn-inv-bg px-3 py-1 text-[12px] font-medium text-btn-inv-fg hover:opacity-90 transition-opacity"
            >
              Resume
            </button>
          </div>
        )}

        <div className="flex flex-col rounded-3xl bg-composer px-3.5 py-2.5 border border-border">
          <textarea
            ref={textareaRef}
            rows={1}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Message or speak to Zypher Code..."
            className="max-h-[180px] min-h-[26px] w-full resize-none bg-transparent px-1.5 py-1 text-[15.5px] leading-[1.55] text-ink placeholder:text-ink-subtle focus:outline-none"
          />

          <div className="mt-1.5 flex items-center justify-between">
            {/* Left: monochrome + / Screen-Watch toggle (tiny green dot only when active) */}
            <button
              type="button"
              onClick={onToggleScreen}
              disabled={!connected}
              title={screenEnabled ? "Stop sharing screen" : "Share screen"}
              className="relative inline-flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-hover hover:text-ink disabled:opacity-40 transition-colors"
            >
              <Plus
                className={`h-[19px] w-[19px] transition-transform duration-150 ${
                  screenEnabled ? "rotate-45 text-ink" : ""
                }`}
                strokeWidth={1.85}
              />
              {screenEnabled && (
                <span className="absolute top-1 right-1 h-1.5 w-1.5 rounded-full bg-emerald-500" />
              )}
            </button>

            {/* Right: monochrome mic + circular high-contrast Voice / Stop button */}
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onToggleVoice}
                disabled={!connected}
                title={voiceEnabled ? "Stop microphone" : "Start voice input"}
                className={`inline-flex h-8 w-8 items-center justify-center rounded-full transition-colors disabled:opacity-40 ${
                  voiceEnabled
                    ? "bg-hover text-ink"
                    : "text-ink-muted hover:bg-hover hover:text-ink"
                }`}
              >
                <Mic className="h-[18px] w-[18px]" strokeWidth={1.8} />
              </button>

              {hasText && !isActive ? (
                <button
                  type="button"
                  onClick={submit}
                  disabled={!connected}
                  title="Send message"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-btn-inv-bg text-btn-inv-fg hover:opacity-90 disabled:opacity-40 transition-opacity"
                >
                  <ArrowUp className="h-[17px] w-[17px]" strokeWidth={2.2} />
                </button>
              ) : isActive ? (
                <button
                  type="button"
                  onClick={onStop}
                  title="Stop (or press Esc twice)"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-btn-inv-bg text-btn-inv-fg hover:opacity-90 transition-opacity"
                >
                  <Square className="h-3 w-3 fill-current" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={onToggleVoice}
                  disabled={!connected}
                  title="Voice mode (Ctrl+Shift+Space)"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-btn-inv-bg text-btn-inv-fg hover:opacity-90 disabled:opacity-40 transition-opacity"
                >
                  <AudioLines className="h-[17px] w-[17px]" strokeWidth={2} />
                </button>
              )}
            </div>
          </div>
        </div>

        <p className="mt-2 text-center text-[11.5px] text-ink-subtle">
          Esc×2 stop · Ctrl+Shift+Space voice · Ctrl+Shift+X circle · Ctrl+Shift+R record
        </p>
      </div>
    </div>
  );
}
