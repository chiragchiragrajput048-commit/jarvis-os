import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Menu, Minimize2, Moon, PanelLeftOpen, Sun } from "lucide-react";
import { ChatStream } from "./components/ChatStream";
import { ComposerBar } from "./components/ComposerBar";
import { ScreenPreview } from "./components/ScreenPreview";
import { SettingsModal } from "./components/SettingsModal";
import { Sidebar } from "./components/Sidebar";
import { useAudioStream } from "./hooks/useAudioStream";
import { useTheme } from "./hooks/useTheme";
import { useWebSocket } from "./hooks/useWebSocket";
import { DEFAULT_OPTIONS, getApiBaseUrl } from "./lib/config";
import type {
  ActionItem,
  ActionStatus,
  AgentStatus,
  ChatSession,
  ConfirmationRequest,
  MacroSummary,
  MessageItem,
  PublicSettings,
  QuickAction,
  SettingsOptions,
  TimelineItem,
} from "./types";

const SESSIONS_KEY = "zypher-code-sessions-v1";

function uid(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 9)}_${Date.now().toString(36)}`;
}

function makeSession(title = "New chat"): ChatSession {
  const now = Date.now();
  return { id: uid("sess"), title, createdAt: now, updatedAt: now, items: [] };
}

function loadSessions(): ChatSession[] {
  try {
    const raw = window.localStorage.getItem(SESSIONS_KEY);
    if (!raw) return [makeSession()];
    const parsed = JSON.parse(raw) as ChatSession[];
    if (Array.isArray(parsed) && parsed.length > 0) {
      return parsed.slice(0, 40);
    }
  } catch {
    // ignore corrupt localStorage
  }
  return [makeSession()];
}

export default function App() {
  const { theme, toggleTheme } = useTheme();

  const [sessions, setSessions] = useState<ChatSession[]>(loadSessions);
  const [activeSessionId, setActiveSessionId] = useState<string>(() => sessions[0]?.id ?? "");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [minimizedToDot, setMinimizedToDot] = useState(false);

  const [status, setStatus] = useState<AgentStatus>("idle");
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [screenEnabled, setScreenEnabled] = useState(false);
  const [recording, setRecording] = useState(false);
  const [macros, setMacros] = useState<MacroSummary[]>([]);
  const [paused, setPaused] = useState(false);
  const [settings, setSettings] = useState<PublicSettings | null>(null);
  const [options, setOptions] = useState<SettingsOptions>(DEFAULT_OPTIONS);
  const [screenFrameUrl, setScreenFrameUrl] = useState<string | null>(null);
  const [screenMeta, setScreenMeta] = useState<{ width: number; height: number } | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<ConfirmationRequest | null>(null);

  const activeSessionIdRef = useRef(activeSessionId);
  activeSessionIdRef.current = activeSessionId;

  const voiceEnabledRef = useRef(voiceEnabled);
  voiceEnabledRef.current = voiceEnabled;

  const streamingMsgRef = useRef<{ user: string | null; assistant: string | null }>({
    user: null,
    assistant: null,
  });

  const audio = useAudioStream();

  useEffect(() => {
    try {
      const compact = sessions.slice(0, 40).map((s) => ({
        ...s,
        items: s.items.slice(-150).map((item) =>
          item.kind === "message" ? { ...item, streaming: false } : item
        ),
      }));
      window.localStorage.setItem(SESSIONS_KEY, JSON.stringify(compact));
    } catch {
      // ignore storage quota errors
    }
  }, [sessions]);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) ?? sessions[0],
    [sessions, activeSessionId]
  );

  const appendItem = useCallback((item: TimelineItem, titleHint?: string) => {
    const sid = activeSessionIdRef.current;
    setSessions((prev) =>
      prev.map((s) => {
        if (s.id !== sid) return s;
        const shouldRetitle = s.title === "New chat" && titleHint && titleHint.trim().length > 0;
        return {
          ...s,
          title: shouldRetitle ? titleHint!.trim().slice(0, 44) : s.title,
          updatedAt: Date.now(),
          items: [...s.items, item],
        };
      })
    );
  }, []);

  const appendOrUpdateTranscript = useCallback(
    (role: "user" | "assistant", chunk: string, finished: boolean) => {
      if (!chunk) return;
      const sid = activeSessionIdRef.current;
      const existingId = streamingMsgRef.current[role];

      if (existingId) {
        setSessions((prev) =>
          prev.map((s) => {
            if (s.id !== sid) return s;
            return {
              ...s,
              updatedAt: Date.now(),
              items: s.items.map((item) => {
                if (item.kind === "message" && item.id === existingId) {
                  const nextText = chunk.startsWith(item.text) ? chunk : item.text + chunk;
                  return { ...item, text: nextText, streaming: !finished };
                }
                return item;
              }),
            };
          })
        );
        if (finished) streamingMsgRef.current[role] = null;
        return;
      }

      const newId = uid("msg");
      if (!finished) streamingMsgRef.current[role] = newId;
      const msg: MessageItem = {
        kind: "message",
        id: newId,
        role,
        text: chunk,
        source: "voice",
        streaming: !finished,
        timestamp: Date.now(),
      };
      appendItem(msg, role === "user" ? chunk : undefined);
    },
    [appendItem]
  );

  const upsertAction = useCallback((incoming: ActionItem) => {
    const sid = activeSessionIdRef.current;
    setSessions((prev) =>
      prev.map((s) => {
        if (s.id !== sid) return s;
        const idx = s.items.findIndex((i) => i.kind === "action" && i.id === incoming.id);
        if (idx === -1) {
          return { ...s, updatedAt: Date.now(), items: [...s.items, incoming] };
        }
        const next = [...s.items];
        next[idx] = { ...next[idx], ...incoming } as ActionItem;
        return { ...s, updatedAt: Date.now(), items: next };
      })
    );
  }, []);

  const updateAction = useCallback(
    (actionId: string, patch: { status?: ActionStatus; result?: Record<string, unknown>; duration_ms?: number }) => {
      const sid = activeSessionIdRef.current;
      setSessions((prev) =>
        prev.map((s) => {
          if (s.id !== sid) return s;
          return {
            ...s,
            updatedAt: Date.now(),
            items: s.items.map((item) =>
              item.kind === "action" && item.id === actionId ? { ...item, ...patch } : item
            ),
          };
        })
      );
    },
    []
  );

  const finalizeStreamingMessages = useCallback(() => {
    const sid = activeSessionIdRef.current;
    const uId = streamingMsgRef.current.user;
    const aId = streamingMsgRef.current.assistant;
    streamingMsgRef.current = { user: null, assistant: null };
    if (!uId && !aId) return;
    setSessions((prev) =>
      prev.map((s) =>
        s.id !== sid
          ? s
          : {
              ...s,
              items: s.items.map((item) =>
                item.kind === "message" && (item.id === uId || item.id === aId)
                  ? { ...item, streaming: false }
                  : item
              ),
            }
      )
    );
  }, []);

  const handleServerJson = useCallback(
    (ev: Record<string, unknown>) => {
      const type = String(ev.type || "");

      if (type === "welcome") {
        if (ev.settings) setSettings(ev.settings as PublicSettings);
        if (Array.isArray(ev.macros)) setMacros(ev.macros as MacroSummary[]);
        return;
      }

      if (type === "macros_updated" && Array.isArray(ev.macros)) {
        setMacros(ev.macros as MacroSummary[]);
        return;
      }

      if (type === "settings_updated" && ev.settings) {
        setSettings(ev.settings as PublicSettings);
        return;
      }

      if (type === "restore_ui") {
        setMinimizedToDot(false);
        try {
          window.focus();
        } catch {
          // ignore
        }
        return;
      }

      if (type === "open_dot_settings") {
        setMinimizedToDot(false);
        setSettingsOpen(true);
        try {
          window.focus();
        } catch {
          // ignore
        }
        return;
      }

      if (type === "status") {
        setStatus(String(ev.status || "idle") as AgentStatus);
        if (typeof ev.voice_enabled === "boolean") {
          setVoiceEnabled(ev.voice_enabled);
          if (!ev.voice_enabled && audio.isCapturing) audio.stopCapture();
        }
        if (typeof ev.screen_enabled === "boolean") {
          setScreenEnabled(ev.screen_enabled);
          if (!ev.screen_enabled) {
            setScreenFrameUrl(null);
            setScreenMeta(null);
          }
        }
        if (typeof ev.recording === "boolean") setRecording(ev.recording);
        if (typeof ev.paused === "boolean") setPaused(ev.paused);
        return;
      }

      if (type === "screen_meta") {
        setScreenMeta({ width: Number(ev.width || 0), height: Number(ev.height || 0) });
        return;
      }

      if (type === "transcript") {
        const role = ev.role === "user" ? "user" : "assistant";
        if (role === "user" && streamingMsgRef.current.assistant) {
          streamingMsgRef.current.assistant = null;
        }
        appendOrUpdateTranscript(role, String(ev.text || ""), Boolean(ev.finished));
        return;
      }

      if (type === "turn_complete") {
        finalizeStreamingMessages();
        return;
      }

      if (type === "interrupt") {
        audio.interruptPlayback();
        finalizeStreamingMessages();
        return;
      }

      if (type === "action_start") {
        upsertAction({
          kind: "action",
          id: String(ev.id || uid("act")),
          tool_name: String(ev.tool_name || "action"),
          summary: String(ev.summary || "Action"),
          args: (ev.args as Record<string, unknown>) || {},
          status: (ev.status as ActionStatus) || "running",
          reason: ev.reason ? String(ev.reason) : undefined,
          timestamp: Date.now(),
        });
        return;
      }

      if (type === "action_update") {
        const id = String(ev.id || ev.call_id || "");
        if (id) {
          updateAction(id, {
            status: (ev.status as ActionStatus) || "done",
            result: ev.result as Record<string, unknown> | undefined,
            duration_ms: typeof ev.duration_ms === "number" ? ev.duration_ms : undefined,
          });
        }
        return;
      }

      if (type === "confirm_request" && ev.confirmation) {
        setPendingConfirm(ev.confirmation as ConfirmationRequest);
        return;
      }

      if (type === "confirm_resolved") {
        setPendingConfirm((curr) => {
          if (!curr) return null;
          if (ev.id && curr.id === ev.id) return null;
          if (ev.action_id && curr.action_id === ev.action_id) return null;
          return curr;
        });
        return;
      }

      if (type === "emergency_stop") {
        audio.stopCapture();
        audio.interruptPlayback();
        setPendingConfirm(null);
        setScreenFrameUrl(null);
        setScreenMeta(null);
        finalizeStreamingMessages();
        const reason = String(ev.reason || "manual");
        const msg =
          reason === "escape_double_tap"
            ? "Stopped (Esc × 2)."
            : reason === "mouse_failsafe"
              ? "Stopped (corner fail-safe)."
              : "Stopped all actions, voice, and screen capture.";
        appendItem({
          kind: "message",
          id: uid("sys"),
          role: "system",
          source: "notice",
          text: msg,
          timestamp: Date.now(),
        });
      }
    },
    [appendItem, appendOrUpdateTranscript, audio, finalizeStreamingMessages, updateAction, upsertAction]
  );

  const ws = useWebSocket({
    onJson: handleServerJson,
    onAudioFrame: (pcm24k) => audio.enqueuePcm24k(pcm24k),
    onScreenFrame: (url) => setScreenFrameUrl(url),
  });

  useEffect(() => {
    if (!ws.connected) return;
    fetch(`${getApiBaseUrl()}/api/settings`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data: { settings?: PublicSettings; options?: SettingsOptions } | null) => {
        if (data?.settings) setSettings(data.settings);
        if (data?.options) setOptions(data.options);
      })
      .catch(() => undefined);
  }, [ws.connected]);

  useEffect(() => {
    if (voiceEnabled && status === "speaking" && audio.inputLevel > 0.24) {
      audio.interruptPlayback();
    }
  }, [audio, status, voiceEnabled]);

  const handleToggleVoice = useCallback(async () => {
    if (voiceEnabledRef.current) {
      audio.stopCapture();
      audio.interruptPlayback();
      ws.sendJson({ type: "voice_toggle", enabled: false });
      setVoiceEnabled(false);
      return;
    }

    const ok = await audio.startCapture((pcm16k) => {
      ws.sendBinary(pcm16k);
    });
    if (!ok) return;
    ws.sendJson({ type: "voice_toggle", enabled: true });
    setVoiceEnabled(true);
  }, [audio, ws]);

  const handleToggleScreen = useCallback(() => {
    const next = !screenEnabled;
    if (!next) {
      setScreenFrameUrl(null);
      setScreenMeta(null);
    }
    setScreenEnabled(next);
    ws.sendJson({ type: "screen_toggle", enabled: next });
  }, [screenEnabled, ws]);

  const handleSendText = useCallback(
    (text: string) => {
      finalizeStreamingMessages();
      appendItem(
        {
          kind: "message",
          id: uid("msg"),
          role: "user",
          text,
          source: "typed",
          timestamp: Date.now(),
        },
        text
      );
      ws.sendJson({ type: "text_message", text });
    },
    [appendItem, finalizeStreamingMessages, ws]
  );

  const handleQuickAction = useCallback(
    (action: QuickAction) => {
      if (action.special === "circle_ask") {
        ws.sendJson({ type: "open_circle_ask" });
        return;
      }
      if (action.special === "record_macro") {
        ws.sendJson({ type: "toggle_record_macro" });
        return;
      }
      if (action.enableScreen && !screenEnabled) {
        setScreenEnabled(true);
        ws.sendJson({ type: "screen_toggle", enabled: true });
      }
      handleSendText(action.prompt);
    },
    [handleSendText, screenEnabled, ws]
  );

  const handleToggleRecord = useCallback(() => {
    ws.sendJson({ type: "toggle_record_macro" });
  }, [ws]);

  const handleMinimizeToDot = useCallback(() => {
    ws.sendJson({ type: "minimize_to_dot" });
    setMinimizedToDot(true);
  }, [ws]);

  const handleStop = useCallback(() => {
    audio.stopCapture();
    audio.interruptPlayback();
    setVoiceEnabled(false);
    setScreenEnabled(false);
    setScreenFrameUrl(null);
    setScreenMeta(null);
    setPendingConfirm(null);
    ws.sendJson({ type: "stop" });
  }, [audio, ws]);

  const handleResume = useCallback(() => {
    ws.sendJson({ type: "resume" });
  }, [ws]);

  const handleRespondConfirm = useCallback(
    (id: string, approved: boolean) => {
      setPendingConfirm(null);
      ws.sendJson({ type: "confirm_response", id, approved });
    },
    [ws]
  );

  const handleNewSession = useCallback(() => {
    const fresh = makeSession();
    setSessions((prev) => [fresh, ...prev]);
    setActiveSessionId(fresh.id);
    setPendingConfirm(null);
    streamingMsgRef.current = { user: null, assistant: null };
    audio.interruptPlayback();
    ws.sendJson({ type: "new_session" });
  }, [audio, ws]);

  const handleDeleteSession = useCallback((id: string) => {
    setSessions((prev) => {
      const next = prev.filter((s) => s.id !== id);
      if (next.length === 0) {
        const fresh = makeSession();
        setActiveSessionId(fresh.id);
        return [fresh];
      }
      if (id === activeSessionIdRef.current) setActiveSessionId(next[0].id);
      return next;
    });
  }, []);

  if (minimizedToDot) {
    return (
      <div className="flex h-dvh w-full flex-col items-center justify-center bg-bg text-ink px-6 text-center">
        <img
          src="./mascot.png"
          alt="Zypher Code"
          className="h-16 w-16 rounded-2xl border border-border object-cover"
        />
        <h2 className="mt-4 text-[16px] font-medium text-ink">
          Running in Companion Mascot
        </h2>
        <p className="mt-1.5 max-w-xs text-[13.5px] text-ink-muted">
          Click the cloud mascot to speak, drag it anywhere, or double-click it to return here.
        </p>
        <button
          type="button"
          onClick={() => setMinimizedToDot(false)}
          className="mt-5 rounded-full bg-btn-inv-bg px-4 py-2 text-[13px] font-medium text-btn-inv-fg hover:opacity-90 transition-opacity"
        >
          Restore chat window
        </button>
      </div>
    );
  }

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-bg text-ink">
      <Sidebar
        open={sidebarOpen}
        mobileOpen={mobileSidebarOpen}
        sessions={sessions}
        activeSessionId={activeSession?.id ?? ""}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        onToggleCollapse={() => setSidebarOpen((p) => !p)}
        onNewSession={handleNewSession}
        onSelectSession={(id) => {
          setActiveSessionId(id);
          setPendingConfirm(null);
        }}
        onDeleteSession={handleDeleteSession}
        onOpenSettings={() => setSettingsOpen(true)}
      />

      <div className="relative flex min-w-0 flex-1 flex-col">
        {/* Minimal 52px Top Header — kept identical to ChatGPT-latest layout */}
        <header className="flex h-[52px] shrink-0 items-center justify-between px-3 sm:px-4">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              title="Open sidebar"
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-muted hover:bg-hover hover:text-ink lg:hidden transition-colors"
            >
              <Menu className="h-[18px] w-[18px]" strokeWidth={1.75} />
            </button>
            {!sidebarOpen && (
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                title="Open sidebar"
                className="hidden lg:inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-muted hover:bg-hover hover:text-ink transition-colors"
              >
                <PanelLeftOpen className="h-[18px] w-[18px]" strokeWidth={1.75} />
              </button>
            )}

            <span className="px-2 py-1 text-[15px] font-medium text-ink">
              Zypher Code
            </span>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={handleMinimizeToDot}
              title="Minimize to Companion Dot"
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[13px] font-medium text-ink-muted hover:bg-hover hover:text-ink transition-colors"
            >
              <Minimize2 className="h-3.5 w-3.5" strokeWidth={1.8} />
              <span className="hidden sm:inline">Minimize to Dot</span>
            </button>
            <button
              type="button"
              onClick={toggleTheme}
              title={theme === "dark" ? "Light mode" : "Dark mode"}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-muted hover:bg-hover hover:text-ink transition-colors"
            >
              {theme === "dark" ? (
                <Sun className="h-[17px] w-[17px]" strokeWidth={1.75} />
              ) : (
                <Moon className="h-[17px] w-[17px]" strokeWidth={1.75} />
              )}
            </button>
          </div>
        </header>

        <ChatStream
          items={activeSession?.items ?? []}
          pendingConfirmation={pendingConfirm}
          status={status}
          onSelectQuickAction={handleQuickAction}
          onRespondConfirm={handleRespondConfirm}
        />

        <ComposerBar
          status={status}
          connected={ws.connected}
          voiceEnabled={voiceEnabled}
          screenEnabled={screenEnabled}
          paused={paused}
          onSendText={handleSendText}
          onToggleVoice={handleToggleVoice}
          onToggleScreen={handleToggleScreen}
          onStop={handleStop}
          onResume={handleResume}
        />

        <ScreenPreview
          visible={screenEnabled}
          frameUrl={screenFrameUrl}
          resolution={screenMeta}
          onStopScreen={handleToggleScreen}
        />
      </div>

      <SettingsModal
        open={settingsOpen}
        settings={settings}
        options={options}
        macros={macros}
        recording={recording}
        onClose={() => setSettingsOpen(false)}
        onSaved={(updated) => setSettings(updated)}
        onMacrosChanged={(next) => setMacros(next)}
        onToggleRecord={handleToggleRecord}
      />
    </div>
  );
}
