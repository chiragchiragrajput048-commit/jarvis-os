"""Environment loader and dynamic settings manager for Zypher Code AI Voice Assistant."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Literal, Optional

from dotenv import dotenv_values
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent
ENV_PATH = BACKEND_DIR / ".env"

SUPPORTED_MODELS = [
    {"id": "gemini-4-live", "label": "Standard Live", "description": "Low-latency voice & vision"},
    {"id": "gemini-live-1", "label": "Multilingual Live", "description": "Multilingual voice & tools"},
    {"id": "gemini-live-duplex-1", "label": "Duplex Live", "description": "Full-duplex conversation"},
]

SUPPORTED_VOICES = [
    {"id": "Charon", "label": "Bold (Fast)", "description": "Deep, strong & direct"},
    {"id": "Fenrir", "label": "Crisp", "description": "Sharp & energetic"},
    {"id": "Puck", "label": "Upbeat", "description": "Bright & super quick"},
    {"id": "Aoede", "label": "Clear", "description": "Warm & balanced"},
]

VOICE_FOCUS_MODES = [
    {"id": "strict", "label": "Strict", "description": "Only close-mic voice"},
    {"id": "normal", "label": "Normal", "description": "Balanced noise filter"},
    {"id": "wide", "label": "Wide", "description": "Quiet room / far mic"},
]

DOT_SHAPES = [
    {"id": "circle", "label": "Circle"},
    {"id": "squircle", "label": "Rounded"},
    {"id": "pill", "label": "Pill"},
]

DOT_THEMES = [
    {"id": "obsidian", "label": "Obsidian", "body": "#222226", "eye": "#F4F4F1"},
    {"id": "pearl", "label": "Pearl", "body": "#F2F2EE", "eye": "#1F1F23"},
    {"id": "slate", "label": "Slate", "body": "#2C3540", "eye": "#EDF3FA"},
    {"id": "sage", "label": "Sage", "body": "#2A3631", "eye": "#F1F5EE"},
    {"id": "rosewood", "label": "Rosewood", "body": "#3A2E33", "eye": "#F6ECEF"},
]

DOT_EYE_STYLES = [
    {"id": "pill", "label": "Pill Eyes"},
    {"id": "dots", "label": "Mini Dots"},
    {"id": "orb", "label": "Core Dot"},
]

DOT_COLORS = [
    {"id": "lavender", "label": "Lavender", "swatch": "#C9BEF5", "hi": [236, 232, 252], "sh": [184, 174, 232], "dark": False},
    {"id": "white", "label": "White", "swatch": "#F3F5F8", "hi": [252, 252, 254], "sh": [208, 213, 224], "dark": False},
    {"id": "yellow", "label": "Yellow", "swatch": "#F8DB6E", "hi": [255, 240, 165], "sh": [240, 198, 72], "dark": False},
    {"id": "sky", "label": "Sky", "swatch": "#9BD0FA", "hi": [208, 236, 255], "sh": [124, 186, 242], "dark": False},
    {"id": "mint", "label": "Mint", "swatch": "#8FE0BF", "hi": [205, 246, 228], "sh": [114, 206, 170], "dark": False},
    {"id": "peach", "label": "Peach", "swatch": "#F8BF98", "hi": [255, 224, 202], "sh": [240, 164, 122], "dark": False},
    {"id": "rose", "label": "Rose", "swatch": "#F5A8C7", "hi": [255, 212, 228], "sh": [235, 138, 176], "dark": False},
    {"id": "coral", "label": "Coral", "swatch": "#F08E80", "hi": [255, 196, 186], "sh": [234, 118, 102], "dark": False},
    {"id": "obsidian", "label": "Obsidian", "swatch": "#3D414F", "hi": [88, 92, 106], "sh": [42, 46, 58], "dark": True},
    {"id": "amber", "label": "Amber", "swatch": "#F2B65A", "hi": [255, 216, 142], "sh": [230, 148, 48], "dark": False},
]

DOT_COLOR_MAP = {c["id"]: c for c in DOT_COLORS}

MOUSE_SPEED_DURATIONS = {
    "slow": 0.45,
    "normal": 0.20,
    "fast": 0.07,
}

FPS_OPTIONS = [0.5, 1.0]

MouseSpeed = Literal["slow", "normal", "fast"]
VoiceFocus = Literal["strict", "normal", "wide"]
EngineMode = Literal["auto", "offline", "cloud"]
DotShape = Literal["circle", "squircle", "pill"]
DotTheme = Literal["obsidian", "pearl", "slate", "sage", "rosewood"]
DotEyes = Literal["pill", "dots", "orb"]
DotColor = Literal["lavender", "white", "yellow", "sky", "mint", "peach", "rose", "coral", "obsidian", "amber"]


def _parse_bool(value: Optional[str], default: bool = True) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_float(value: Optional[str], default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _parse_int(value: Optional[str], default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


class PublicSettings(BaseModel):
    """Sanitized settings exposed to UI — internal provider names & keys remain hidden."""

    voice_name: str
    voice_focus: VoiceFocus
    tts_muted: bool
    enable_floating_dot: bool
    dot_size: int
    dot_shape: DotShape
    dot_theme: DotTheme
    dot_color: DotColor
    dot_eyes: DotEyes
    dot_opacity: float
    dot_snap_to_edges: bool
    dot_show_captions: bool
    show_click_ripple: bool
    clipboard_vault_enabled: bool
    mouse_speed: MouseSpeed
    screen_fps: float
    require_confirmation: bool


class SettingsUpdate(BaseModel):
    voice_name: Optional[str] = None
    voice_focus: Optional[VoiceFocus] = None
    tts_muted: Optional[bool] = None
    enable_floating_dot: Optional[bool] = None
    dot_size: Optional[int] = Field(default=None, ge=44, le=104)
    dot_shape: Optional[DotShape] = None
    dot_theme: Optional[DotTheme] = None
    dot_color: Optional[DotColor] = None
    dot_eyes: Optional[DotEyes] = None
    dot_opacity: Optional[float] = Field(default=None, ge=0.45, le=1.0)
    dot_snap_to_edges: Optional[bool] = None
    dot_show_captions: Optional[bool] = None
    show_click_ripple: Optional[bool] = None
    clipboard_vault_enabled: Optional[bool] = None
    mouse_speed: Optional[MouseSpeed] = None
    screen_fps: Optional[float] = Field(default=None, ge=0.2, le=2.0)
    screen_max_width: Optional[int] = Field(default=None, ge=480, le=1920)
    screen_jpeg_quality: Optional[int] = Field(default=None, ge=30, le=95)
    require_confirmation: Optional[bool] = None
    # Internal env fields preserved silently for backend configuration
    engine_mode: Optional[EngineMode] = None
    ollama_url: Optional[str] = None
    ollama_model: Optional[str] = None
    whisper_model: Optional[str] = None
    gemini_api_key: Optional[str] = None
    clear_api_key: bool = False
    model: Optional[str] = None


class ConfigManager:
    """Thread-safe configuration backed by backend/.env."""

    def __init__(self, env_path: Path = ENV_PATH) -> None:
        self._env_path = env_path
        self._lock = threading.RLock()
        self._raw_values: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        with self._lock:
            file_vals: dict[str, str] = {}
            if self._env_path.exists():
                loaded = dotenv_values(self._env_path)
                file_vals = {k: str(v) for k, v in loaded.items() if v is not None}
            self._raw_values = file_vals

    def _get(self, key: str, default: str = "") -> str:
        with self._lock:
            if key in self._raw_values:
                return self._raw_values[key]
            return os.environ.get(key, default)

    @property
    def engine_mode(self) -> EngineMode:
        val = self._get("ENGINE_MODE", "auto").strip().lower()
        if val in {"auto", "offline", "cloud"}:
            return val  # type: ignore[return-value]
        return "auto"

    @property
    def ollama_url(self) -> str:
        return self._get("OLLAMA_URL", "http://localhost:11434").strip().rstrip("/") or "http://localhost:11434"

    @property
    def ollama_model(self) -> str:
        return self._get("OLLAMA_MODEL", "auto").strip() or "auto"

    @property
    def whisper_model(self) -> str:
        val = self._get("WHISPER_MODEL", "base").strip().lower()
        return val if val in {"tiny", "base", "small", "medium"} else "base"

    @property
    def tts_muted(self) -> bool:
        return _parse_bool(self._get("TTS_MUTED"), default=False)

    @property
    def enable_floating_dot(self) -> bool:
        return _parse_bool(self._get("ENABLE_FLOATING_DOT"), default=True)

    @property
    def dot_size(self) -> int:
        return max(44, min(104, _parse_int(self._get("DOT_SIZE"), 70)))

    @property
    def dot_shape(self) -> DotShape:
        val = self._get("DOT_SHAPE", "circle").strip().lower()
        return val if val in {"circle", "squircle", "pill"} else "circle"  # type: ignore[return-value]

    @property
    def dot_theme(self) -> DotTheme:
        val = self._get("DOT_THEME", "obsidian").strip().lower()
        return val if val in {"obsidian", "pearl", "slate", "sage", "rosewood"} else "obsidian"  # type: ignore[return-value]

    @property
    def dot_color(self) -> DotColor:
        val = self._get("DOT_COLOR", "lavender").strip().lower()
        return val if val in DOT_COLOR_MAP else "lavender"  # type: ignore[return-value]

    @property
    def show_click_ripple(self) -> bool:
        return _parse_bool(self._get("SHOW_CLICK_RIPPLE"), default=True)

    @property
    def clipboard_vault_enabled(self) -> bool:
        return _parse_bool(self._get("CLIPBOARD_VAULT_ENABLED"), default=True)

    @property
    def dot_eyes(self) -> DotEyes:
        val = self._get("DOT_EYES", "pill").strip().lower()
        return val if val in {"pill", "dots", "orb"} else "pill"  # type: ignore[return-value]

    @property
    def dot_opacity(self) -> float:
        return max(0.45, min(1.0, round(_parse_float(self._get("DOT_OPACITY"), 1.0), 2)))

    @property
    def dot_snap_to_edges(self) -> bool:
        return _parse_bool(self._get("DOT_SNAP_TO_EDGES"), default=False)

    @property
    def dot_show_captions(self) -> bool:
        return _parse_bool(self._get("DOT_SHOW_CAPTIONS"), default=True)

    @property
    def api_key(self) -> str:
        return self._get("GEMINI_API_KEY", "").strip()

    @property
    def model(self) -> str:
        return self._get("GEMINI_LIVE_MODEL", "gemini-4-live").strip() or "gemini-4-live"

    @property
    def voice_name(self) -> str:
        return self._get("GEMINI_VOICE_NAME", "Charon").strip() or "Charon"

    @property
    def voice_focus(self) -> VoiceFocus:
        val = self._get("VOICE_FOCUS", "strict").strip().lower()
        return val if val in {"strict", "normal", "wide"} else "strict"  # type: ignore[return-value]

    @property
    def mouse_speed(self) -> MouseSpeed:
        val = self._get("MOUSE_SPEED", "normal").strip().lower()
        if val in MOUSE_SPEED_DURATIONS:
            return val  # type: ignore[return-value]
        return "normal"

    @property
    def mouse_duration(self) -> float:
        return MOUSE_SPEED_DURATIONS[self.mouse_speed]

    @property
    def screen_fps(self) -> float:
        return max(0.2, min(2.0, _parse_float(self._get("SCREEN_FPS"), 1.0)))

    @property
    def screen_max_width(self) -> int:
        return max(480, min(1920, _parse_int(self._get("SCREEN_MAX_WIDTH"), 1024)))

    @property
    def screen_jpeg_quality(self) -> int:
        return max(30, min(95, _parse_int(self._get("SCREEN_JPEG_QUALITY"), 70)))

    @property
    def require_confirmation(self) -> bool:
        return _parse_bool(self._get("REQUIRE_CONFIRMATION"), default=True)

    @property
    def host(self) -> str:
        return self._get("HOST", "127.0.0.1").strip() or "127.0.0.1"

    @property
    def port(self) -> int:
        return _parse_int(self._get("PORT"), 8000)

    @property
    def cors_origins(self) -> list[str]:
        raw = self._get(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,tauri://localhost,http://tauri.localhost",
        )
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    def get_public_settings(self) -> PublicSettings:
        return PublicSettings(
            voice_name=self.voice_name,
            voice_focus=self.voice_focus,
            tts_muted=self.tts_muted,
            enable_floating_dot=self.enable_floating_dot,
            dot_size=self.dot_size,
            dot_shape=self.dot_shape,
            dot_theme=self.dot_theme,
            dot_color=self.dot_color,
            dot_eyes=self.dot_eyes,
            dot_opacity=self.dot_opacity,
            dot_snap_to_edges=self.dot_snap_to_edges,
            dot_show_captions=self.dot_show_captions,
            show_click_ripple=self.show_click_ripple,
            clipboard_vault_enabled=self.clipboard_vault_enabled,
            mouse_speed=self.mouse_speed,
            screen_fps=self.screen_fps,
            require_confirmation=self.require_confirmation,
        )

    def get_dot_config(self) -> dict[str, object]:
        return {
            "size": self.dot_size,
            "shape": self.dot_shape,
            "theme": self.dot_theme,
            "color": self.dot_color,
            "eyes": self.dot_eyes,
            "opacity": self.dot_opacity,
            "snap_to_edges": self.dot_snap_to_edges,
            "show_captions": self.dot_show_captions,
            "show_click_ripple": self.show_click_ripple,
        }

    def update(self, patch: SettingsUpdate) -> PublicSettings:
        """Persist updated settings cleanly to backend/.env atomically."""
        updates: dict[str, str] = {}

        if patch.engine_mode is not None:
            updates["ENGINE_MODE"] = patch.engine_mode
        if patch.ollama_url is not None and patch.ollama_url.strip():
            updates["OLLAMA_URL"] = patch.ollama_url.strip().rstrip("/")
        if patch.ollama_model is not None and patch.ollama_model.strip():
            updates["OLLAMA_MODEL"] = patch.ollama_model.strip()
        if patch.whisper_model is not None and patch.whisper_model.strip():
            updates["WHISPER_MODEL"] = patch.whisper_model.strip().lower()
        if patch.tts_muted is not None:
            updates["TTS_MUTED"] = "true" if patch.tts_muted else "false"
        if patch.enable_floating_dot is not None:
            updates["ENABLE_FLOATING_DOT"] = "true" if patch.enable_floating_dot else "false"
        if patch.dot_size is not None:
            updates["DOT_SIZE"] = str(patch.dot_size)
        if patch.dot_shape is not None:
            updates["DOT_SHAPE"] = patch.dot_shape
        if patch.dot_theme is not None:
            updates["DOT_THEME"] = patch.dot_theme
        if patch.dot_color is not None:
            updates["DOT_COLOR"] = patch.dot_color
        if patch.show_click_ripple is not None:
            updates["SHOW_CLICK_RIPPLE"] = "true" if patch.show_click_ripple else "false"
        if patch.clipboard_vault_enabled is not None:
            updates["CLIPBOARD_VAULT_ENABLED"] = "true" if patch.clipboard_vault_enabled else "false"
        if patch.dot_eyes is not None:
            updates["DOT_EYES"] = patch.dot_eyes
        if patch.dot_opacity is not None:
            updates["DOT_OPACITY"] = str(round(patch.dot_opacity, 2))
        if patch.dot_snap_to_edges is not None:
            updates["DOT_SNAP_TO_EDGES"] = "true" if patch.dot_snap_to_edges else "false"
        if patch.dot_show_captions is not None:
            updates["DOT_SHOW_CAPTIONS"] = "true" if patch.dot_show_captions else "false"
        if patch.clear_api_key:
            updates["GEMINI_API_KEY"] = ""
        elif patch.gemini_api_key is not None and patch.gemini_api_key.strip():
            updates["GEMINI_API_KEY"] = patch.gemini_api_key.strip()
        if patch.model is not None and patch.model.strip():
            updates["GEMINI_LIVE_MODEL"] = patch.model.strip()
        if patch.voice_name is not None and patch.voice_name.strip():
            updates["GEMINI_VOICE_NAME"] = patch.voice_name.strip()
        if patch.voice_focus is not None:
            updates["VOICE_FOCUS"] = patch.voice_focus
        if patch.mouse_speed is not None:
            updates["MOUSE_SPEED"] = patch.mouse_speed
        if patch.screen_fps is not None:
            updates["SCREEN_FPS"] = str(round(patch.screen_fps, 2))
        if patch.screen_max_width is not None:
            updates["SCREEN_MAX_WIDTH"] = str(patch.screen_max_width)
        if patch.screen_jpeg_quality is not None:
            updates["SCREEN_JPEG_QUALITY"] = str(patch.screen_jpeg_quality)
        if patch.require_confirmation is not None:
            updates["REQUIRE_CONFIRMATION"] = "true" if patch.require_confirmation else "false"

        if updates:
            with self._lock:
                self._write_env_atomic(updates)
                self._raw_values.update(updates)
                for k, v in updates.items():
                    os.environ[k] = v

        return self.get_public_settings()

    def _write_env_atomic(self, updates: dict[str, str]) -> None:
        self._env_path.parent.mkdir(parents=True, exist_ok=True)
        existing_lines: list[str] = []
        if self._env_path.exists():
            existing_lines = self._env_path.read_text(encoding="utf-8").splitlines()

        remaining = dict(updates)
        new_lines: list[str] = []

        for line in existing_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in line:
                new_lines.append(line)
                continue
            key_part = line.split("=", 1)[0].strip()
            if key_part in remaining:
                new_lines.append(f"{key_part}={_format_env_value(remaining.pop(key_part))}")
            else:
                new_lines.append(line)

        if remaining:
            if new_lines and new_lines[-1].strip():
                new_lines.append("")
            for k, v in remaining.items():
                new_lines.append(f"{k}={_format_env_value(v)}")

        content = "\n".join(new_lines) + "\n"
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self._env_path.parent), prefix=".env.", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(content)
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, self._env_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise


def _format_env_value(value: str) -> str:
    clean = value.replace("\r", "").replace("\n", "")
    if any(ch in clean for ch in (" ", "#", '"', "'")):
        escaped = clean.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return clean
