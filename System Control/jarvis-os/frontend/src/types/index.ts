export type AgentStatus =
  | "idle"
  | "connecting"
  | "listening"
  | "thinking"
  | "speaking"
  | "watching_screen"
  | "executing"
  | "awaiting_approval"
  | "paused";

export type ActionStatus =
  | "running"
  | "done"
  | "blocked"
  | "cancelled"
  | "denied"
  | "error";

export type MouseSpeed = "slow" | "normal" | "fast";
export type VoiceFocus = "strict" | "normal" | "wide";
export type DotShape = "circle" | "squircle" | "pill";
export type DotTheme = "obsidian" | "pearl" | "slate" | "sage" | "rosewood";
export type DotEyes = "pill" | "dots" | "orb";

export type DotColor =
  | "lavender"
  | "white"
  | "yellow"
  | "sky"
  | "mint"
  | "peach"
  | "rose"
  | "coral"
  | "obsidian"
  | "amber";

export interface DotColorOption {
  id: DotColor;
  label: string;
  swatch: string;
}

export interface PublicSettings {
  voice_name: string;
  voice_focus: VoiceFocus;
  tts_muted: boolean;
  enable_floating_dot: boolean;
  dot_size: number;
  dot_shape: DotShape;
  dot_theme: DotTheme;
  dot_color: DotColor;
  dot_eyes: DotEyes;
  dot_opacity: number;
  dot_snap_to_edges: boolean;
  dot_show_captions: boolean;
  show_click_ripple: boolean;
  clipboard_vault_enabled: boolean;
  mouse_speed: MouseSpeed;
  screen_fps: number;
  require_confirmation: boolean;
}

export interface SelectOption {
  id: string;
  label: string;
  description?: string;
}

export interface DotThemeOption {
  id: DotTheme;
  label: string;
  body: string;
  eye: string;
}

export interface SettingsOptions {
  voices: SelectOption[];
  voice_focus_modes: SelectOption[];
  dot_shapes: { id: DotShape; label: string }[];
  dot_themes: DotThemeOption[];
  dot_colors: DotColorOption[];
  dot_eye_styles: { id: DotEyes; label: string }[];
  mouse_speeds: MouseSpeed[];
  screen_fps: number[];
}

export interface SettingsUpdatePayload {
  voice_name?: string;
  voice_focus?: VoiceFocus;
  tts_muted?: boolean;
  enable_floating_dot?: boolean;
  dot_size?: number;
  dot_shape?: DotShape;
  dot_theme?: DotTheme;
  dot_color?: DotColor;
  dot_eyes?: DotEyes;
  dot_opacity?: number;
  dot_snap_to_edges?: boolean;
  dot_show_captions?: boolean;
  show_click_ripple?: boolean;
  clipboard_vault_enabled?: boolean;
  mouse_speed?: MouseSpeed;
  screen_fps?: number;
  require_confirmation?: boolean;
}

export interface MessageItem {
  kind: "message";
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  source?: "typed" | "voice" | "notice" | "error";
  streaming?: boolean;
  timestamp: number;
}

export interface ActionItem {
  kind: "action";
  id: string;
  tool_name: string;
  summary: string;
  args: Record<string, unknown>;
  status: ActionStatus;
  result?: Record<string, unknown>;
  reason?: string;
  duration_ms?: number;
  timestamp: number;
}

export interface ConfirmationRequest {
  id: string;
  action_id?: string;
  tool_name: string;
  args: Record<string, unknown>;
  summary: string;
  risk: "low" | "medium" | "high" | string;
  reason: string;
  created_at: number;
}

export type TimelineItem = MessageItem | ActionItem;

export interface ChatSession {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  items: TimelineItem[];
}

export interface MacroSummary {
  id: string;
  name: string;
  trigger: string;
  step_count: number;
  created_at: number;
}

export interface QuickAction {
  id: string;
  label: string;
  prompt: string;
  enableScreen?: boolean;
  special?: "circle_ask" | "record_macro";
}
