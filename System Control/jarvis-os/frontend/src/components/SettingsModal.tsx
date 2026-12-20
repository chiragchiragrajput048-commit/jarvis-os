import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Loader2, Play, RotateCcw, Square, Trash2, X } from "lucide-react";
import { getApiBaseUrl } from "../lib/config";
import type {
  DotColor,
  MacroSummary,
  MouseSpeed,
  PublicSettings,
  SettingsOptions,
  SettingsUpdatePayload,
  VoiceFocus,
} from "../types";

interface SettingsModalProps {
  open: boolean;
  settings: PublicSettings | null;
  options: SettingsOptions;
  macros: MacroSummary[];
  recording: boolean;
  onClose: () => void;
  onSaved: (settings: PublicSettings) => void;
  onMacrosChanged: (macros: MacroSummary[]) => void;
  onToggleRecord: () => void;
}

function Toggle({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={`relative h-[22px] w-10 shrink-0 rounded-full transition-colors ${
        checked ? "bg-btn-inv-bg" : "bg-ink-subtle/35"
      }`}
    >
      <span
        className={`block h-[18px] w-[18px] rounded-full transition-transform ${
          checked ? "translate-x-5 bg-btn-inv-fg" : "translate-x-0.5 bg-white"
        }`}
      />
    </button>
  );
}

export function SettingsModal({
  open,
  settings,
  options,
  macros,
  recording,
  onClose,
  onSaved,
  onMacrosChanged,
  onToggleRecord,
}: SettingsModalProps) {
  const [enableDot, setEnableDot] = useState(true);
  const [dotSize, setDotSize] = useState(72);
  const [dotColor, setDotColor] = useState<DotColor>("lavender");
  const [dotOpacity, setDotOpacity] = useState(1.0);
  const [dotSnap, setDotSnap] = useState(false);
  const [dotCaptions, setDotCaptions] = useState(true);
  const [showClickRipple, setShowClickRipple] = useState(true);
  const [clipboardVaultEnabled, setClipboardVaultEnabled] = useState(true);

  const [voiceName, setVoiceName] = useState("Charon");
  const [voiceFocus, setVoiceFocus] = useState<VoiceFocus>("strict");
  const [ttsMuted, setTtsMuted] = useState(false);
  const [mouseSpeed, setMouseSpeed] = useState<MouseSpeed>("normal");
  const [screenFps, setScreenFps] = useState(1.0);
  const [requireConfirm, setRequireConfirm] = useState(true);

  const [saving, setSaving] = useState(false);
  const [resettingPos, setResettingPos] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !settings) return;
    setEnableDot(settings.enable_floating_dot);
    setDotSize(settings.dot_size);
    setDotColor(settings.dot_color || "lavender");
    setDotOpacity(settings.dot_opacity);
    setDotSnap(settings.dot_snap_to_edges);
    setDotCaptions(settings.dot_show_captions);
    setShowClickRipple(settings.show_click_ripple ?? true);
    setClipboardVaultEnabled(settings.clipboard_vault_enabled ?? true);
    setVoiceName(settings.voice_name);
    setVoiceFocus(settings.voice_focus || "strict");
    setTtsMuted(settings.tts_muted);
    setMouseSpeed(settings.mouse_speed);
    setScreenFps(settings.screen_fps);
    setRequireConfirm(settings.require_confirmation);
    setSaveError(null);
  }, [open, settings]);

  // Live preview push to the floating desktop dot while adjusting sliders/themes
  const pushLivePreview = async (patch: SettingsUpdatePayload) => {
    try {
      await fetch(`${getApiBaseUrl()}/api/settings`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
    } catch {
      // non-fatal during live preview
    }
  };

  const handleResetPosition = async () => {
    setResettingPos(true);
    try {
      await fetch(`${getApiBaseUrl()}/api/dot/reset-position`, { method: "POST" });
    } catch {
      // ignore
    } finally {
      window.setTimeout(() => setResettingPos(false), 350);
    }
  };

  const handleRunMacro = async (id: string) => {
    onClose();
    try {
      await fetch(`${getApiBaseUrl()}/api/macros/${id}/run`, { method: "POST" });
    } catch {
      // ignore
    }
  };

  const handleDeleteMacro = async (id: string) => {
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/macros/${id}`, { method: "DELETE" });
      if (res.ok) {
        const data = (await res.json()) as { macros?: MacroSummary[] };
        if (data.macros) onMacrosChanged(data.macros);
      }
    } catch {
      // ignore
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveError(null);
    const payload: SettingsUpdatePayload = {
      enable_floating_dot: enableDot,
      dot_size: dotSize,
      dot_color: dotColor,
      dot_opacity: dotOpacity,
      dot_snap_to_edges: dotSnap,
      dot_show_captions: dotCaptions,
      show_click_ripple: showClickRipple,
      clipboard_vault_enabled: clipboardVaultEnabled,
      voice_name: voiceName,
      voice_focus: voiceFocus,
      tts_muted: ttsMuted,
      mouse_speed: mouseSpeed,
      screen_fps: screenFps,
      require_confirmation: requireConfirm,
    };

    try {
      const res = await fetch(`${getApiBaseUrl()}/api/settings`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as { settings: PublicSettings };
      onSaved(data.settings);
      onClose();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.14 }}
            onClick={onClose}
            className="absolute inset-0 bg-black/50"
          />
          <motion.div
            initial={{ opacity: 0, scale: 0.98, y: 6 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.98, y: 4 }}
            transition={{ duration: 0.16, ease: "easeOut" }}
            className="relative z-10 flex max-h-[88vh] w-full max-w-[520px] flex-col overflow-hidden rounded-2xl border border-border bg-bg text-ink"
          >
            {/* Header */}
            <div className="flex items-center justify-between border-b border-border px-5 py-4">
              <h2 className="text-[16px] font-semibold">Settings</h2>
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg p-1.5 text-ink-muted hover:bg-hover hover:text-ink transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto px-5 py-4 space-y-6 text-[13.5px]">
              {/* Companion Dot Customization */}
              <section className="space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-[13.5px] font-medium text-ink">Companion Dot</div>
                    <div className="text-[11.5px] text-ink-subtle">
                      Drag anywhere on your screen to reposition
                    </div>
                  </div>
                  <Toggle
                    checked={enableDot}
                    onChange={(next) => {
                      setEnableDot(next);
                      void pushLivePreview({ enable_floating_dot: next });
                    }}
                  />
                </div>

                {/* Live Mascot Preview (10 studio colors synced directly with desktop companion) */}
                <div className="space-y-3 rounded-2xl border border-border bg-composer px-4 py-4">
                  <div className="flex items-center justify-between gap-4">
                    <div className="flex flex-1 items-center justify-center min-h-[84px]">
                      <img
                        src={`${getApiBaseUrl()}/api/mascot/preview?color=${dotColor}&size=160`}
                        onError={(e) => {
                          (e.currentTarget as HTMLImageElement).src = "./mascot.png";
                        }}
                        alt="Zypher Code Mascot"
                        style={{
                          width: Math.min(86, Math.max(44, Math.round(dotSize * 0.96))),
                          height: Math.min(86, Math.max(44, Math.round(dotSize * 0.96))),
                          opacity: dotOpacity,
                        }}
                        className="object-contain transition-all duration-150"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={handleResetPosition}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-bg px-3 py-1.5 text-[12px] font-medium text-ink-muted hover:text-ink transition-colors"
                    >
                      <RotateCcw className={`h-3 w-3 ${resettingPos ? "animate-spin" : ""}`} />
                      <span>Reset position</span>
                    </button>
                  </div>

                  <div className="space-y-2 border-t border-border pt-3">
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="text-ink-muted">Mascot color</span>
                      <span className="capitalize text-ink">{dotColor}</span>
                    </div>
                    <div className="grid grid-cols-5 sm:grid-cols-10 gap-2">
                      {(options.dot_colors || []).map((c) => {
                        const selected = dotColor === c.id;
                        return (
                          <button
                            key={c.id}
                            type="button"
                            title={c.label}
                            aria-label={`Color ${c.label}`}
                            onClick={() => {
                              setDotColor(c.id);
                              void pushLivePreview({ dot_color: c.id });
                            }}
                            style={{ backgroundColor: c.swatch }}
                            className={`h-7 w-7 rounded-full border transition-transform ${
                              selected
                                ? "scale-110 border-btn-inv-bg ring-2 ring-[var(--btn-inv-bg)] ring-offset-2 ring-offset-[var(--composer)]"
                                : "border-black/20 dark:border-white/20 hover:scale-105"
                            }`}
                          />
                        );
                      })}
                    </div>
                  </div>
                </div>

                {/* Size & Opacity Sliders */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="text-ink-muted">Size</span>
                      <span className="font-mono text-ink">{dotSize}px</span>
                    </div>
                    <input
                      type="range"
                      min={44}
                      max={104}
                      step={2}
                      value={dotSize}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        setDotSize(val);
                        void pushLivePreview({ dot_size: val });
                      }}
                      className="w-full accent-[var(--btn-inv-bg)]"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="text-ink-muted">Opacity</span>
                      <span className="font-mono text-ink">{Math.round(dotOpacity * 100)}%</span>
                    </div>
                    <input
                      type="range"
                      min={0.45}
                      max={1}
                      step={0.05}
                      value={dotOpacity}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        setDotOpacity(val);
                        void pushLivePreview({ dot_opacity: val });
                      }}
                      className="w-full accent-[var(--btn-inv-bg)]"
                    />
                  </div>
                </div>

                <div className="space-y-2.5 pt-0.5">
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[13px] text-ink">Snap to screen edges</div>
                      <div className="text-[11.5px] text-ink-subtle">
                        Off lets you leave the dot freely anywhere
                      </div>
                    </div>
                    <Toggle
                      checked={dotSnap}
                      onChange={(next) => {
                        setDotSnap(next);
                        void pushLivePreview({ dot_snap_to_edges: next });
                      }}
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <div className="text-[13px] text-ink">Show floating action captions</div>
                    <Toggle
                      checked={dotCaptions}
                      onChange={(next) => {
                        setDotCaptions(next);
                        void pushLivePreview({ dot_show_captions: next });
                      }}
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[13px] text-ink">Click ripple effect</div>
                      <div className="text-[11.5px] text-ink-subtle">
                        Shows a subtle ring wherever actions click
                      </div>
                    </div>
                    <Toggle
                      checked={showClickRipple}
                      onChange={(next) => {
                        setShowClickRipple(next);
                        void pushLivePreview({ show_click_ripple: next });
                      }}
                    />
                  </div>
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[13px] text-ink">Clipboard memory</div>
                      <div className="text-[11.5px] text-ink-subtle">
                        Keeps last 20 copied snippets in RAM (skips passwords)
                      </div>
                    </div>
                    <Toggle
                      checked={clipboardVaultEnabled}
                      onChange={(next) => {
                        setClipboardVaultEnabled(next);
                        void pushLivePreview({ clipboard_vault_enabled: next });
                      }}
                    />
                  </div>
                </div>
              </section>

              {/* Saved Routines (Show Once, Repeat Forever) */}
              <section className="space-y-3 border-t border-border pt-4">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-[13.5px] font-medium text-ink">Saved Routines</div>
                    <div className="text-[11.5px] text-ink-subtle">
                      Say &ldquo;ye record karo&rdquo; once, then &ldquo;&lt;name&gt; on&rdquo; anytime
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      onToggleRecord();
                      onClose();
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-[12px] font-medium transition-colors ${
                      recording
                        ? "bg-btn-inv-bg text-btn-inv-fg"
                        : "border border-border bg-composer text-ink hover:bg-hover"
                    }`}
                  >
                    {recording ? (
                      <>
                        <Square className="h-3 w-3 fill-current" />
                        <span>Stop &amp; save</span>
                      </>
                    ) : (
                      <span>Record new</span>
                    )}
                  </button>
                </div>

                {macros.length === 0 ? (
                  <div className="rounded-xl border border-border bg-composer px-3.5 py-2.5 text-[12px] text-ink-subtle">
                    No routines recorded yet.
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    {macros.map((m) => (
                      <div
                        key={m.id}
                        className="flex items-center justify-between gap-2 rounded-xl border border-border bg-composer px-3 py-2"
                      >
                        <div className="min-w-0">
                          <div className="truncate text-[13px] font-medium text-ink">{m.name}</div>
                          <div className="text-[11px] text-ink-subtle">
                            {m.step_count} steps · Say &ldquo;{m.name} on&rdquo;
                          </div>
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            onClick={() => void handleRunMacro(m.id)}
                            title="Run routine"
                            className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-border bg-bg text-ink hover:bg-hover"
                          >
                            <Play className="h-3 w-3 fill-current" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDeleteMacro(m.id)}
                            title="Delete routine"
                            className="inline-flex h-7 w-7 items-center justify-center rounded-full text-ink-subtle hover:bg-hover hover:text-ink"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Voice */}
              <section className="space-y-3 border-t border-border pt-4">
                <div className="text-[13.5px] font-medium text-ink">Voice &amp; Noise Filter</div>
                <div className="flex items-center justify-between gap-4">
                  <span className="text-[13px] text-ink-muted">Voice style</span>
                  <select
                    value={voiceName}
                    onChange={(e) => {
                      const val = e.target.value;
                      setVoiceName(val);
                      void pushLivePreview({ voice_name: val });
                    }}
                    className="rounded-xl border border-border bg-composer px-3 py-1.5 text-[13px] text-ink focus:outline-none"
                  >
                    {options.voices.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[13px] text-ink-muted">Background noise filter</span>
                    <span className="text-[11px] text-ink-subtle">
                      {voiceFocus === "strict"
                        ? "Ignores room chatter & noise"
                        : voiceFocus === "normal"
                        ? "Balanced filtering"
                        : "Sensitive mic"}
                    </span>
                  </div>
                  <div className="grid grid-cols-3 rounded-xl border border-border bg-composer p-0.5">
                    {(options.voice_focus_modes || []).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => {
                          const vf = m.id as VoiceFocus;
                          setVoiceFocus(vf);
                          void pushLivePreview({ voice_focus: vf });
                        }}
                        className={`rounded-lg py-1.5 text-[12px] transition-colors ${
                          voiceFocus === m.id ? "bg-bg text-ink border border-border" : "text-ink-muted"
                        }`}
                      >
                        {m.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[13px] text-ink">Mute spoken responses</span>
                  <Toggle checked={ttsMuted} onChange={setTtsMuted} />
                </div>
              </section>

              {/* Desktop & Safety */}
              <section className="space-y-3 border-t border-border pt-4">
                <div className="text-[13.5px] font-medium text-ink">Desktop &amp; Safety</div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label className="text-[12px] text-ink-muted">Mouse speed</label>
                    <div className="grid grid-cols-3 rounded-xl border border-border bg-composer p-0.5">
                      {options.mouse_speeds.map((spd) => (
                        <button
                          key={spd}
                          type="button"
                          onClick={() => setMouseSpeed(spd)}
                          className={`rounded-lg py-1.5 text-[12px] capitalize transition-colors ${
                            mouseSpeed === spd ? "bg-bg text-ink border border-border" : "text-ink-muted"
                          }`}
                        >
                          {spd}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[12px] text-ink-muted">Screen capture rate</label>
                    <div className="grid grid-cols-2 rounded-xl border border-border bg-composer p-0.5">
                      {options.screen_fps.map((f) => (
                        <button
                          key={f}
                          type="button"
                          onClick={() => setScreenFps(f)}
                          className={`rounded-lg py-1.5 text-[12px] transition-colors ${
                            Math.abs(screenFps - f) < 0.05
                              ? "bg-bg text-ink border border-border"
                              : "text-ink-muted"
                          }`}
                        >
                          {f} FPS
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="flex items-center justify-between pt-1">
                  <div>
                    <div className="text-[13px] text-ink">Confirm sensitive actions</div>
                    <div className="text-[11.5px] text-ink-subtle">
                      System commands always ask before running
                    </div>
                  </div>
                  <Toggle checked={requireConfirm} onChange={setRequireConfirm} />
                </div>
              </section>

              {saveError && (
                <div className="rounded-xl border border-border bg-composer px-3 py-2 text-[12px] text-ink">
                  {saveError}
                </div>
              )}
            </div>

            {/* Footer */}
            <div className="flex items-center justify-end gap-2 border-t border-border px-5 py-3.5">
              <button
                type="button"
                onClick={onClose}
                className="rounded-full border border-border px-4 py-1.5 text-[13px] font-medium text-ink-muted hover:bg-hover hover:text-ink transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSave}
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-full bg-btn-inv-bg px-4 py-1.5 text-[13px] font-medium text-btn-inv-fg hover:opacity-90 disabled:opacity-50 transition-opacity"
              >
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>Save</span>
              </button>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
