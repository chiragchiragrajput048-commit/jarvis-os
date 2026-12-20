import type { QuickAction, SettingsOptions } from "../types";

export function getApiBaseUrl(): string {
  const envUrl = import.meta.env.VITE_API_URL as string | undefined;
  if (envUrl && envUrl.trim()) {
    return envUrl.trim().replace(/\/+$/, "");
  }
  if (typeof window === "undefined") {
    return "http://127.0.0.1:8000";
  }
  const { protocol, hostname } = window.location;
  if (protocol === "tauri:" || hostname === "tauri.localhost" || !hostname) {
    return "http://127.0.0.1:8000";
  }
  const httpProto = protocol === "https:" ? "https:" : "http:";
  return `${httpProto}//${hostname}:8000`;
}

export function getWsUrl(): string {
  const base = getApiBaseUrl();
  if (base.startsWith("https://")) {
    return `wss://${base.slice("https://".length)}/ws?role=ui`;
  }
  if (base.startsWith("http://")) {
    return `ws://${base.slice("http://".length)}/ws?role=ui`;
  }
  return "ws://127.0.0.1:8000/ws?role=ui";
}

export const DEFAULT_OPTIONS: SettingsOptions = {
  voices: [
    { id: "Charon", label: "Bold (Fast)", description: "Deep, strong & direct" },
    { id: "Fenrir", label: "Crisp", description: "Sharp & energetic" },
    { id: "Puck", label: "Upbeat", description: "Bright & super quick" },
    { id: "Aoede", label: "Clear", description: "Warm & balanced" },
  ],
  voice_focus_modes: [
    { id: "strict", label: "Strict", description: "Only close-mic voice" },
    { id: "normal", label: "Normal", description: "Balanced noise filter" },
    { id: "wide", label: "Wide", description: "Quiet room / far mic" },
  ],
  dot_shapes: [
    { id: "circle", label: "Circle" },
    { id: "squircle", label: "Rounded" },
    { id: "pill", label: "Pill" },
  ],
  dot_themes: [
    { id: "obsidian", label: "Obsidian", body: "#222226", eye: "#F4F4F1" },
    { id: "pearl", label: "Pearl", body: "#F2F2EE", eye: "#1F1F23" },
    { id: "slate", label: "Slate", body: "#2C3540", eye: "#EDF3FA" },
    { id: "sage", label: "Sage", body: "#2A3631", eye: "#F1F5EE" },
    { id: "rosewood", label: "Rosewood", body: "#3A2E33", eye: "#F6ECEF" },
  ],
  dot_colors: [
    { id: "lavender", label: "Lavender", swatch: "#C9BEF5" },
    { id: "white", label: "White", swatch: "#F3F5F8" },
    { id: "yellow", label: "Yellow", swatch: "#F8DB6E" },
    { id: "sky", label: "Sky", swatch: "#9BD0FA" },
    { id: "mint", label: "Mint", swatch: "#8FE0BF" },
    { id: "peach", label: "Peach", swatch: "#F8BF98" },
    { id: "rose", label: "Rose", swatch: "#F5A8C7" },
    { id: "coral", label: "Coral", swatch: "#F08E80" },
    { id: "obsidian", label: "Obsidian", swatch: "#3D414F" },
    { id: "amber", label: "Amber", swatch: "#F2B65A" },
  ],
  dot_eye_styles: [
    { id: "pill", label: "Pill Eyes" },
    { id: "dots", label: "Mini Dots" },
    { id: "orb", label: "Core Dot" },
  ],
  mouse_speeds: ["slow", "normal", "fast"],
  screen_fps: [0.5, 1.0],
};

export const QUICK_ACTIONS: QuickAction[] = [
  {
    id: "circle-to-ask",
    label: "Circle to Ask",
    prompt: "Circle to Ask",
    special: "circle_ask",
  },
  {
    id: "record-routine",
    label: "Record routine",
    prompt: "ye record karo",
    special: "record_macro",
  },
  {
    id: "guide-me",
    label: "Guide me on screen",
    prompt: "Guide me: show me where Settings is on this screen",
  },
  {
    id: "system-check",
    label: "Check system info",
    prompt: "Check my system info including OS, display resolution, DPI scale, and active window.",
  },
];
