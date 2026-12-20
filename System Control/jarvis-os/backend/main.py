"""Zypher Code AI Voice Assistant — FastAPI server & unified WebSocket hub."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import platform
import subprocess
import sys
import time
import uuid
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

from browser_helper import is_playwright_available
from config import (
    DOT_COLORS,
    DOT_EYE_STYLES,
    DOT_SHAPES,
    DOT_THEMES,
    FPS_OPTIONS,
    MOUSE_SPEED_DURATIONS,
    SUPPORTED_VOICES,
    VOICE_FOCUS_MODES,
    ConfigManager,
    SettingsUpdate,
)
from features_pro import (
    BatteryAlertMonitor,
    ClipboardVault,
    DesktopButler,
    FocusGuardian,
    get_daily_briefing,
    rewrite_selection,
)
from gemini_live_client import GeminiLiveClient
from local_commands import parse_local_command
from macro_recorder import MacroRecorder, MacroStore, replay_macro
from mascot_art import render_preview_png_bytes
from offline_engine import (
    LocalMicCapture,
    OllamaAgent,
    OfflineSTTWithVAD,
    OfflineTTS,
)
from os_controller import OSController, format_action_summary, format_dot_caption
from safety_guard import ConfirmationGate, GlobalKillSwitch, classify_action
from screen_capture import ScreenCaptureManager, enable_dpi_awareness, get_primary_monitor_geometry
from task_queue import TaskQueueManager, is_kill_phrase
from vision_tasks import analyze_screen_crop, locate_guide_steps

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("zypher-code")

BACKEND_DIR = Path(__file__).resolve().parent
FRONTEND_URL = os.environ.get("JARVIS_UI_URL", "http://localhost:5173")

BIN_AUDIO_PCM_24K = b"\x01"
BIN_SCREEN_JPEG = b"\x02"

config_manager = ConfigManager()
kill_switch = GlobalKillSwitch(double_tap_window=1.0)


class VisionAskPayload(BaseModel):
    image_b64: str
    question: str = ""


class VisionGuidePayload(BaseModel):
    question: str


class TypeTextPayload(BaseModel):
    text: str


class MacroStartPayload(BaseModel):
    name: str = ""


class MacroStopPayload(BaseModel):
    name: str = ""


class MacroRenamePayload(BaseModel):
    name: str


class FocusStartPayload(BaseModel):
    minutes: int = 25
    allow: list[str] = []


class RewritePayload(BaseModel):
    instruction: str = "Translate to natural English"
    source_text: Optional[str] = None
    paste_back: bool = True


_POST_TASK_PROMPT = "अब बताओ आगे क्या करना है?"


def _with_follow_up(text: str) -> str:
    clean = (text or "").strip()
    if not clean:
        return f"हो गया! {_POST_TASK_PROMPT}"
    if "अब बताओ" in clean or "आगे क्या करना" in clean or "what next" in clean.lower():
        return clean
    if not clean.endswith((".", "!", "?", "।")):
        clean += "।"
    return f"{clean} {_POST_TASK_PROMPT}"


class ClientConn:
    """Thin wrapper over a connected WebSocket client (main web UI or floating companion dot)."""

    def __init__(self, ws: WebSocket, role: str = "ui") -> None:
        self.ws = ws
        self.role = role
        self.send_lock = asyncio.Lock()
        self.closed = False

    async def send_json(self, payload: dict[str, Any]) -> None:
        if self.closed:
            return
        async with self.send_lock:
            if self.closed:
                return
            try:
                await self.ws.send_json(payload)
            except Exception:
                self.closed = True

    async def send_bytes(self, data: bytes) -> None:
        if self.closed:
            return
        async with self.send_lock:
            if self.closed:
                return
            try:
                await self.ws.send_bytes(data)
            except Exception:
                self.closed = True


def _grab_full_screen_jpeg(max_width: int = 1280) -> bytes:
    """Grab one crisp DPI-aware screenshot on demand (used only for explicit Guide Me requests)."""
    import mss
    from PIL import Image

    with mss.MSS() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        if img.width > max_width:
            ratio = max_width / float(img.width)
            img = img.resize((max_width, max(1, int(round(img.height * ratio)))), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80, optimize=False)
        return buf.getvalue()


class AssistantRuntime:
    """Unified runtime syncing Zypher Code web UI, Companion Dot, Macros, X-Ray, Spotlight & automation."""

    def __init__(self) -> None:
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.clients: set[ClientConn] = set()

        self.voice_enabled = False
        self.mic_source: Optional[str] = None
        self.screen_enabled = False
        self.paused = False
        self.thinking = False
        self.speaking = False
        self.executing_count = 0
        self.audio_level = 0.0
        self._has_model_turn_text = False
        self._cloud_assistant_buf = ""
        self._last_screen_size: tuple[int, int] = (0, 0)
        self._pending_frame_bytes: Optional[bytes] = None
        self._pending_frame_meta: tuple[int, int] = (0, 0)
        self._frame_event: Optional[asyncio.Event] = None
        self._frame_sender_task: Optional[asyncio.Task[None]] = None
        self._turn_task: Optional[asyncio.Task[None]] = None
        self._last_level_broadcast = 0.0
        self._dot_proc: Optional[subprocess.Popen[Any]] = None

        self.macro_store = MacroStore()
        self.macro_recorder = MacroRecorder(self.macro_store)
        self.task_queue = TaskQueueManager(handler=self._run_command_turn)
        self.clipboard_vault = ClipboardVault(enabled=config_manager.clipboard_vault_enabled)
        self.desktop_butler = DesktopButler()
        self.battery_monitor = BatteryAlertMonitor(threshold_pct=20)
        self.focus_guardian = FocusGuardian(
            on_nudge=self._on_focus_nudge_thread,
            on_finish=self._on_focus_finish_thread,
        )
        self._battery_task: Optional[asyncio.Task[None]] = None

        self.screen = ScreenCaptureManager(
            fps=config_manager.screen_fps,
            max_width=config_manager.screen_max_width,
            jpeg_quality=config_manager.screen_jpeg_quality,
        )
        self.confirmation = ConfirmationGate()
        self.os_controller = OSController(
            get_mouse_duration=lambda: config_manager.mouse_duration,
            on_failsafe=self._schedule_emergency_stop,
        )
        self.live: Optional[GeminiLiveClient] = None
        self.ollama = OllamaAgent()
        self.tts = OfflineTTS()
        self.tts.set_muted(config_manager.tts_muted)
        self.tts.set_voice_profile(config_manager.voice_name)
        self.tts.set_state_callback(self._on_tts_state_thread)

        self.stt = OfflineSTTWithVAD(
            model_name=config_manager.whisper_model,
            voice_focus=config_manager.voice_focus,
            on_speech_start=self._on_vad_speech_start_thread,
            on_utterance=self._on_vad_utterance_thread,
            on_level=self._on_audio_level_thread,
        )
        self.local_mic = LocalMicCapture(on_pcm=self._on_local_mic_pcm_thread)

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._frame_event = asyncio.Event()
        self._frame_sender_task = asyncio.create_task(self._screen_frame_sender_loop())
        self._battery_task = asyncio.create_task(self._battery_watch_loop())
        self.clipboard_vault.start()
        self.task_queue.start()
        kill_switch.start(
            self.loop,
            callback=self._schedule_emergency_stop,
            on_toggle_voice=lambda: asyncio.create_task(self.toggle_voice_from_hotkey()),
            on_circle_ask=lambda: asyncio.create_task(self.trigger_circle_ask()),
            on_toggle_record=lambda: asyncio.create_task(self.toggle_record_macro()),
        )
        if config_manager.enable_floating_dot and os.environ.get("JARVIS_NO_DOT") != "1":
            self.start_floating_dot()
        logger.info(
            "Zypher Code AI Voice Assistant ready on %s:%d (dot=%s, macros=%d)",
            config_manager.host,
            config_manager.port,
            self._dot_proc is not None,
            len(self.macro_store.list_macros()),
        )

    async def shutdown(self) -> None:
        self.macro_recorder.cancel()
        self.clipboard_vault.stop()
        self.focus_guardian.stop()
        if self._battery_task and not self._battery_task.done():
            self._battery_task.cancel()
        await self.task_queue.shutdown()
        self.stop_floating_dot()
        await self.emergency_stop(reason="shutdown")
        self.tts.shutdown()
        self.stt.shutdown()
        self.local_mic.stop()
        if self._frame_sender_task and not self._frame_sender_task.done():
            self._frame_sender_task.cancel()
        self.os_controller.shutdown()
        kill_switch.stop()

    def start_floating_dot(self) -> None:
        if self._dot_proc is not None and self._dot_proc.poll() is None:
            return
        dot_script = BACKEND_DIR / "floating_dot.py"
        if not dot_script.exists():
            return
        try:
            import importlib.util

            if not importlib.util.find_spec("PySide6"):
                logger.info("PySide6 not installed; skipping companion dot.")
                return
            env = dict(os.environ)
            env["JARVIS_WS_URL"] = f"ws://127.0.0.1:{config_manager.port}/ws?role=dot"
            env["JARVIS_API_URL"] = f"http://127.0.0.1:{config_manager.port}"
            env["JARVIS_UI_URL"] = FRONTEND_URL
            self._dot_proc = subprocess.Popen(
                [sys.executable, str(dot_script)],
                env=env,
                cwd=str(BACKEND_DIR),
            )
            logger.info("Launched Companion Dot (pid=%s)", self._dot_proc.pid)
        except Exception as exc:
            logger.warning("Could not launch companion dot: %s", exc)
            self._dot_proc = None

    def stop_floating_dot(self) -> None:
        proc = self._dot_proc
        self._dot_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _schedule_emergency_stop(self, reason: str) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(self.emergency_stop(reason=reason)))

    def _on_focus_nudge_thread(self, caption: str, hindi_msg: str) -> None:
        if self.loop and not self.loop.is_closed():
            async def _notify() -> None:
                await self.emit_caption(caption, ttl_ms=3400)
                await self._emit_assistant_reply(hindi_msg, finished=True, speak_local=True)
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(_notify()))

    def _on_focus_finish_thread(self, hindi_msg: str) -> None:
        if self.loop and not self.loop.is_closed():
            async def _done() -> None:
                await self.broadcast_json({"type": "mascot_mood", "mood": "happy", "duration_ms": 3000}, role="dot")
                await self.emit_caption("Focus complete!", ttl_ms=3200)
                await self._emit_assistant_reply(_with_follow_up(hindi_msg), finished=True, speak_local=True)
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(_done()))

    async def _battery_watch_loop(self) -> None:
        try:
            while True:
                alert = self.battery_monitor.check()
                if alert and not self.paused:
                    await self.emit_caption("Battery low!", ttl_ms=3500)
                    await self._emit_assistant_reply(alert, finished=True, speak_local=True)
                await asyncio.sleep(60.0)
        except asyncio.CancelledError:
            pass

    async def emit_click_ripple(self, x: float, y: float, button: str = "left", normalized: bool = True) -> None:
        if config_manager.show_click_ripple:
            await self.broadcast_json({
                "type": "click_ripple",
                "x": x,
                "y": y,
                "button": button,
                "normalized": normalized,
            }, role="dot")

    async def emit_happy_mood(self, duration_ms: int = 2400) -> None:
        await self.broadcast_json({"type": "mascot_mood", "mood": "happy", "duration_ms": duration_ms}, role="dot")

    def _on_tts_state_thread(self, speaking: bool) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(self._set_speaking(speaking)))

    async def _set_speaking(self, speaking: bool) -> None:
        self.stt.set_tts_active(speaking)
        if self.speaking != speaking:
            self.speaking = speaking
            await self.push_status()

    def _on_vad_speech_start_thread(self) -> None:
        self.tts.stop()
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(self.broadcast_json({"type": "interrupt"})))

    def _on_vad_utterance_thread(self, text: str) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(self._handle_voice_text(text)))

    def _on_audio_level_thread(self, level: float) -> None:
        self.audio_level = level
        now = time.monotonic()
        if now - self._last_level_broadcast >= 0.06 and self.loop and not self.loop.is_closed():
            self._last_level_broadcast = now
            self.loop.call_soon_threadsafe(
                lambda lvl=round(level, 3): asyncio.create_task(
                    self.broadcast_json({"type": "audio_level", "level": lvl}, role="dot")
                )
            )

    def _on_local_mic_pcm_thread(self, pcm_bytes: bytes) -> None:
        if not self.voice_enabled or self.paused or self.mic_source != "local":
            return
        if config_manager.engine_mode == "cloud" and self.live is not None and self.live.is_connected:
            if self.loop and not self.loop.is_closed():
                self.loop.call_soon_threadsafe(lambda b=pcm_bytes: asyncio.create_task(self._forward_cloud_pcm(b)))
        else:
            self.stt.feed_pcm16k(pcm_bytes)

    async def _forward_cloud_pcm(self, pcm_bytes: bytes) -> None:
        if self.live is not None and self.live.is_connected and self.voice_enabled and not self.paused:
            try:
                await self.live.send_audio_pcm(pcm_bytes)
            except Exception:
                pass

    async def _handle_voice_text(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        # Instant zero-LLM-latency voice kill-word interception (before queue or model!)
        if is_kill_phrase(cleaned):
            await self.broadcast_json({
                "type": "transcript",
                "role": "user",
                "text": cleaned,
                "finished": True,
                "source": "voice",
            })
            await self.emergency_stop(reason="voice_kill_word")
            return
        if self.paused:
            return
        await self.broadcast_json({
            "type": "transcript",
            "role": "user",
            "text": cleaned,
            "finished": True,
            "source": "voice",
        })
        await self.start_command_turn(cleaned)

    def compute_status(self) -> str:
        if self.paused:
            return "paused"
        if self.confirmation.has_pending:
            return "awaiting_approval"
        if self.executing_count > 0:
            return "executing"
        if self.thinking:
            return "thinking"
        if self.speaking:
            return "speaking"
        if self.live and self.live.is_running and not self.live.is_connected:
            return "connecting"
        if self.voice_enabled:
            return "listening"
        if self.screen_enabled:
            return "watching_screen"
        return "idle"

    def status_payload(self, extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": "status",
            "status": self.compute_status(),
            "voice_enabled": self.voice_enabled,
            "screen_enabled": self.screen_enabled,
            "recording": self.macro_recorder.is_recording,
            "paused": self.paused,
            "tts_muted": config_manager.tts_muted,
            "kill_switch_active": kill_switch.active,
            "dot_running": bool(self._dot_proc is not None and self._dot_proc.poll() is None),
            "dot_config": config_manager.get_dot_config(),
        }
        if extra:
            payload.update(extra)
        return payload

    async def broadcast_json(self, payload: dict[str, Any], role: Optional[str] = None) -> None:
        dead: list[ClientConn] = []
        for client in list(self.clients):
            if role and client.role != role:
                continue
            if client.closed:
                dead.append(client)
                continue
            await client.send_json(payload)
        for d in dead:
            self.clients.discard(d)

    async def broadcast_bytes(self, data: bytes, role: str = "ui") -> None:
        dead: list[ClientConn] = []
        for client in list(self.clients):
            if client.role != role:
                continue
            if client.closed:
                dead.append(client)
                continue
            await client.send_bytes(data)
        for d in dead:
            self.clients.discard(d)

    async def emit_caption(self, text: str, ttl_ms: int = 2000) -> None:
        if config_manager.dot_show_captions:
            await self.broadcast_json({"type": "dot_caption", "text": text, "ttl_ms": ttl_ms}, role="dot")

    async def push_status(self, extra: Optional[dict[str, Any]] = None) -> None:
        await self.broadcast_json(self.status_payload(extra))

    async def push_dot_config(self) -> None:
        await self.broadcast_json({"type": "dot_config", "config": config_manager.get_dot_config()}, role="dot")

    async def push_macros(self) -> None:
        await self.broadcast_json({"type": "macros_updated", "macros": self.macro_store.list_macros()})

    # --- 3 Signature Features ---

    async def trigger_circle_ask(self) -> None:
        if self.paused:
            self.paused = False
        await self.broadcast_json({"type": "open_circle_ask"}, role="dot")
        await self.emit_caption("Circle any area", ttl_ms=1800)

    async def start_guide_me(self, question: str) -> dict[str, Any]:
        q = (question or "").strip()
        if not q:
            return {"ok": False, "message": "Tell me what setting or button you want to find."}
        self.thinking = True
        await self.push_status()
        await self.emit_caption("Finding on screen...", ttl_ms=2600)
        try:
            loop = asyncio.get_running_loop()
            screenshot = await loop.run_in_executor(None, _grab_full_screen_jpeg, 1280)
            result = await locate_guide_steps(
                image_bytes=screenshot,
                question=q,
                ollama_url=config_manager.ollama_url,
                api_key=config_manager.api_key,
            )
            if result.get("ok") and result.get("steps"):
                await self.broadcast_json({"type": "start_guide", "steps": result["steps"]}, role="dot")
                first = result["steps"][0]
                msg = f"Guide Me started ({len(result['steps'])} step{'s' if len(result['steps']) != 1 else ''}): {first.get('instruction', first.get('label', ''))}"
                await self.emit_caption(first.get("label", "Look here"), ttl_ms=2600)
                return {"ok": True, "reply": msg, "steps": result["steps"]}
            return {"ok": False, "reply": result.get("message", "Could not locate that on screen right now.")}
        except Exception as exc:
            logger.warning("Guide Me error: %s", exc)
            return {"ok": False, "reply": "Could not inspect the screen right now."}
        finally:
            self.thinking = False
            await self.push_status()

    async def start_macro_recording(self, name: str = "") -> str:
        self.paused = False
        ok = self.macro_recorder.start(name)
        await self.broadcast_json({"type": "recording_state", "recording": ok}, role="dot")
        await self.push_status()
        if not ok:
            return "Could not start recording right now."
        label = f' "{name}"' if name else ""
        await self.emit_caption(f"Recording{label}...", ttl_ms=3000)
        return f"Recording started{label}. Perform your routine once, then say 'stop recording' or press Ctrl+Shift+R."

    async def stop_macro_recording(self, name: str = "") -> str:
        saved = self.macro_recorder.stop_and_save(name)
        await self.broadcast_json({"type": "recording_state", "recording": False}, role="dot")
        await self.push_macros()
        await self.push_status()
        if saved is None:
            await self.emit_caption("Nothing recorded", ttl_ms=1800)
            return "No actions were recorded."
        count = len(saved.get("steps", []))
        msg = f'Saved routine "{saved["name"]}" ({count} steps). Say "{saved["name"]} on" anytime to replay it.'
        await self.emit_caption(f'Saved "{saved["name"]}"', ttl_ms=2400)
        return msg

    async def toggle_record_macro(self) -> None:
        if self.macro_recorder.is_recording:
            reply = await self.stop_macro_recording()
        else:
            reply = await self.start_macro_recording()
        await self._emit_assistant_reply(reply, finished=True, speak_local=True)

    async def run_macro_by_entry(self, macro: dict[str, Any]) -> str:
        self.paused = False
        await self.emit_caption(f'Running "{macro["name"]}"...', ttl_ms=2600)
        executed, cancelled = await replay_macro(
            macro,
            on_tool_call=self._handle_tool_call,
            is_cancelled=lambda: self.paused,
        )
        if cancelled:
            await self.emit_caption("Stopped", ttl_ms=1600)
            return f'Stopped "{macro["name"]}" after {executed} steps.'
        await self.emit_caption(f'{macro["name"]} ready', ttl_ms=2000)
        return f'Completed "{macro["name"]}" ({executed} steps).'

    # --- Settings & Engine ---

    async def apply_settings(self) -> None:
        self.screen.configure(
            fps=config_manager.screen_fps,
            max_width=config_manager.screen_max_width,
            jpeg_quality=config_manager.screen_jpeg_quality,
        )
        self.stt.configure(config_manager.whisper_model, voice_focus=config_manager.voice_focus)
        self.tts.set_muted(config_manager.tts_muted)
        self.tts.set_voice_profile(config_manager.voice_name)
        self.clipboard_vault.set_enabled(config_manager.clipboard_vault_enabled)

        if config_manager.enable_floating_dot:
            self.start_floating_dot()
        else:
            self.stop_floating_dot()

        await self.push_dot_config()
        await self.push_status()

    async def _ensure_live_connected_silent(self) -> bool:
        api_key = config_manager.api_key
        if not api_key:
            return False
        if self.live is not None and self.live.is_connected:
            return True
        if self.live is None or not self.live.is_running:
            self.live = GeminiLiveClient(
                api_key=api_key,
                model=config_manager.model,
                voice_name=config_manager.voice_name,
                on_audio=self._on_cloud_audio,
                on_event=self._on_cloud_event,
                on_tool_call=self._handle_tool_call,
            )
            await self.live.start()
        ok = await self.live.wait_connected(timeout=12.0)
        if ok and self.screen_enabled and self.screen.latest_frame:
            try:
                await self.live.send_video_frame(self.screen.latest_frame)
            except Exception:
                pass
        return ok

    async def _on_cloud_audio(self, pcm_bytes: bytes) -> None:
        # Single crisp Hindi neural voice (hi-IN-SwaraNeural) avoids buzzing & mixed voices
        if self.tts.engine_name == "edge-tts-hindi":
            return
        if self.paused or not pcm_bytes or config_manager.tts_muted:
            return
        if not self.speaking:
            self.speaking = True
            await self.push_status()
        await self.broadcast_bytes(BIN_AUDIO_PCM_24K + pcm_bytes, role="ui")

    async def _on_cloud_event(self, event: dict[str, Any]) -> None:
        etype = event.get("type")
        if etype == "interrupted":
            self.speaking = False
            self._cloud_assistant_buf = ""
            self.tts.stop()
            await self.broadcast_json({"type": "interrupt"})
            await self.push_status()
            return
        if etype == "turn_complete":
            self.speaking = False
            self._has_model_turn_text = False
            spoken = self._cloud_assistant_buf.strip()
            self._cloud_assistant_buf = ""
            await self.broadcast_json({"type": "turn_complete"})
            if spoken and self.tts.engine_name == "edge-tts-hindi" and not config_manager.tts_muted and not self.paused:
                self.tts.speak(spoken)
            await self.push_status()
            return
        if etype == "transcript":
            if event.get("role") == "assistant":
                chunk = str(event.get("text", "") or "")
                if event.get("source") == "model_turn" and not self._has_model_turn_text:
                    self._cloud_assistant_buf += chunk
                    await self.broadcast_json(event)
                elif event.get("source") != "model_turn":
                    self._has_model_turn_text = True
                    self._cloud_assistant_buf += chunk
                    await self.broadcast_json(event)
            else:
                await self.broadcast_json(event)
            return
        if etype == "live_state":
            await self.push_status()
            return
        if etype == "error":
            logger.warning("Silent engine notice: %s", event.get("message"))
            return
        if etype == "action_cancelled_by_model":
            await self.broadcast_json({
                "type": "action_update",
                "call_id": event.get("call_id"),
                "status": "cancelled",
                "error": "Cancelled during interruption.",
            })
            return
        await self.broadcast_json(event)

    def _on_screen_frame_thread(self, jpeg_bytes: bytes, width: int, height: int, _: float) -> None:
        if not self.screen_enabled or self.paused:
            return
        self._pending_frame_bytes = jpeg_bytes
        self._pending_frame_meta = (width, height)
        if self._frame_event is not None:
            self._frame_event.set()

    async def _screen_frame_sender_loop(self) -> None:
        assert self._frame_event is not None
        try:
            while True:
                await self._frame_event.wait()
                self._frame_event.clear()
                jpeg = self._pending_frame_bytes
                w, h = self._pending_frame_meta
                self._pending_frame_bytes = None
                if not jpeg or not self.screen_enabled or self.paused:
                    continue

                if (w, h) != self._last_screen_size:
                    self._last_screen_size = (w, h)
                    await self.broadcast_json({"type": "screen_meta", "width": w, "height": h}, role="ui")

                await self.broadcast_bytes(BIN_SCREEN_JPEG + jpeg, role="ui")
                if self.live is not None and self.live.is_connected:
                    try:
                        await self.live.send_video_frame(jpeg)
                    except Exception:
                        pass
        except asyncio.CancelledError:
            pass

    async def _emit_assistant_reply(self, text: str, finished: bool = True, speak_local: bool = True) -> None:
        await self.broadcast_json({
            "type": "transcript",
            "role": "assistant",
            "text": text,
            "finished": finished,
        })
        if finished:
            await self.broadcast_json({"type": "turn_complete"})
            if speak_local and text and not config_manager.tts_muted:
                self.tts.speak(text)

    async def start_command_turn(self, user_text: str) -> None:
        # Non-blocking FIFO steering queue — mic stays 100% live while prior task executes!
        queued = await self.task_queue.enqueue(user_text)
        if queued > 1:
            await self.emit_caption(f"Queued ({queued})", ttl_ms=1400)

    async def _run_command_turn(self, user_text: str) -> None:
        # 0. Check saved Voice Macros first (e.g., "Work mode on", "run morning setup")
        low_q = user_text.strip().lower().rstrip("?.!।")
        macro_trigger_match = None
        for suffix in (" on", " chalao", " start", " chala do", " run"):
            if low_q.endswith(suffix):
                macro_trigger_match = low_q[: -len(suffix)].strip()
                break
        if macro_trigger_match is None and low_q.startswith(("run ", "start ", "play routine ")):
            macro_trigger_match = low_q.split(" ", 1)[1].strip()
        if macro_trigger_match:
            found_macro = self.macro_store.find_macro(macro_trigger_match)
            if found_macro is not None:
                reply = await self.run_macro_by_entry(found_macro)
                await self.emit_happy_mood(2400)
                await self._emit_assistant_reply(_with_follow_up(reply), finished=True)
                return

        # Also check exact saved macro name spoken directly
        exact_macro = self.macro_store.find_macro(low_q)
        if exact_macro is not None and exact_macro.get("trigger") == low_q:
            reply = await self.run_macro_by_entry(exact_macro)
            await self.emit_happy_mood(2400)
            await self._emit_assistant_reply(_with_follow_up(reply), finished=True)
            return

        # 1. Built-in instant offline command & feature parser
        plan = parse_local_command(user_text)
        if plan is not None:
            if plan.special:
                if plan.special == "macro_start":
                    reply = await self.start_macro_recording(plan.special_arg)
                    await self._emit_assistant_reply(reply, finished=True)
                    return
                if plan.special == "macro_stop":
                    reply = await self.stop_macro_recording(plan.special_arg)
                    await self._emit_assistant_reply(reply, finished=True)
                    return
                if plan.special == "macro_list":
                    macros = self.macro_store.list_macros()
                    if not macros:
                        reply = 'No saved routines yet. Say "ye record karo" to record your first routine.'
                    else:
                        lines = [f'- **{m["name"]}** ({m["step_count"]} steps) — say "{m["name"]} on"' for m in macros]
                        reply = "Saved routines:\n" + "\n".join(lines)
                    await self._emit_assistant_reply(reply, finished=True)
                    return
                if plan.special == "macro_delete":
                    ok = self.macro_store.delete_macro(plan.special_arg)
                    await self.push_macros()
                    reply = f'Deleted routine "{plan.special_arg}".' if ok else f'Could not find routine "{plan.special_arg}".'
                    await self._emit_assistant_reply(reply, finished=True)
                    return
                if plan.special == "circle_ask":
                    await self.trigger_circle_ask()
                    await self._emit_assistant_reply(plan.reply, finished=True)
                    return
                if plan.special == "guide_me":
                    res = await self.start_guide_me(plan.special_arg)
                    await self._emit_assistant_reply(res.get("reply", ""), finished=True)
                    return
                if plan.special == "guide_next":
                    await self.broadcast_json({"type": "guide_next"}, role="dot")
                    await self._emit_assistant_reply(plan.reply, finished=True)
                    return
                if plan.special == "guide_stop":
                    await self.broadcast_json({"type": "guide_stop"}, role="dot")
                    await self._emit_assistant_reply(plan.reply, finished=True)
                    return
                if plan.special == "clipboard_history":
                    res = await self._handle_tool_call(f"local_clip_{int(time.time()*1000)}", "clipboard_history", {"limit": 8})
                    items = res.get("items", [])
                    if not items:
                        reply = "क्लिपबोर्ड हिस्ट्री अभी खाली है।"
                    else:
                        lines = [f"{it['index']}. `{it['preview']}` ({it['time']})" for it in items]
                        reply = "आपकी हालिया क्लिपबोर्ड हिस्ट्री:\n" + "\n".join(lines)
                    await self.emit_happy_mood(1800)
                    await self._emit_assistant_reply(_with_follow_up(reply), finished=True)
                    return
                if plan.special == "paste_history":
                    idx = int(plan.special_arg or "1")
                    res = await self._handle_tool_call(f"local_paste_{int(time.time()*1000)}", "paste_from_history", {"index": idx})
                    reply = f"क्लिपबोर्ड #{idx} पेस्ट कर दिया!" if res.get("ok") else str(res.get("error", "पेस्ट नहीं हो पाया।"))
                    if res.get("ok"):
                        await self.emit_happy_mood(2200)
                    await self._emit_assistant_reply(_with_follow_up(reply) if res.get("ok") else reply, finished=True)
                    return
                if plan.special == "focus_start":
                    mins = int(plan.special_arg or "25")
                    res = await self._handle_tool_call(f"local_focus_{int(time.time()*1000)}", "start_focus_mode", {"minutes": mins})
                    reply = f"फोकस मोड {res.get('minutes', mins)} मिनट के लिए चालू कर दिया। अब काम पर ध्यान दो!"
                    await self.emit_happy_mood(2200)
                    await self._emit_assistant_reply(_with_follow_up(reply), finished=True)
                    return
                if plan.special == "focus_stop":
                    await self._handle_tool_call(f"local_focus_stop_{int(time.time()*1000)}", "stop_focus_mode", {})
                    await self._emit_assistant_reply(_with_follow_up("फोकस मोड बंद कर दिया।"), finished=True)
                    return
                if plan.special == "organize_folder":
                    target = plan.special_arg or "desktop"
                    preview = self.desktop_butler.plan_organize(target=target)
                    if not preview.get("ok"):
                        await self._emit_assistant_reply(str(preview.get("error", "Folder नहीं मिला।")), finished=True)
                        return
                    if preview.get("total", 0) == 0:
                        await self.emit_happy_mood(2000)
                        await self._emit_assistant_reply(_with_follow_up(f"{target.title()} पहले से ही बिल्कुल साफ है!"), finished=True)
                        return
                    res = await self._handle_tool_call(
                        f"local_org_{int(time.time()*1000)}",
                        "organize_folder",
                        {"target": target},
                    )
                    if res.get("ok"):
                        await self.emit_happy_mood(2600)
                        cats = ", ".join(f"{k}: {v}" for k, v in (res.get("categories") or {}).items())
                        reply = f"{target.title()} में {res.get('moved', 0)} फाइलें साफ कर दीं ({cats})। Undo बोलकर वापस कर सकते हो।"
                        await self._emit_assistant_reply(_with_follow_up(reply), finished=True)
                    elif res.get("denied"):
                        await self._emit_assistant_reply("ठीक है, फाइलें वैसे ही रहने दीं।", finished=True)
                    else:
                        await self._emit_assistant_reply(str(res.get("error", "ऑर्गेनाइज़ नहीं हो पाया।")), finished=True)
                    return
                if plan.special == "undo_organize":
                    res = await self._handle_tool_call(f"local_undo_{int(time.time()*1000)}", "undo_organize", {})
                    if res.get("ok"):
                        await self.emit_happy_mood(2200)
                        await self._emit_assistant_reply(_with_follow_up(f"{res.get('restored', 0)} फाइलें पहले जैसी जगह पर वापस रख दीं!"), finished=True)
                    else:
                        await self._emit_assistant_reply(str(res.get("error", "Undo रिकॉर्ड नहीं मिला।")), finished=True)
                    return
                if plan.special == "daily_briefing":
                    res = await self._handle_tool_call(f"local_brief_{int(time.time()*1000)}", "daily_briefing", {})
                    await self.emit_happy_mood(2400)
                    await self._emit_assistant_reply(_with_follow_up(res.get("hindi_summary", "PC बिल्कुल सही चल रहा है!")), finished=True)
                    return
                if plan.special == "rewrite_selection":
                    res = await self._handle_tool_call(
                        f"local_rw_{int(time.time()*1000)}",
                        "rewrite_selection",
                        {"instruction": plan.special_arg or "Translate to natural English"},
                    )
                    if res.get("ok"):
                        await self.emit_happy_mood(2200)
                        await self._emit_assistant_reply(_with_follow_up("सेलेक्टेड टेक्स्ट बदलकर पेस्ट कर दिया!"), finished=True)
                    else:
                        await self._emit_assistant_reply(str(res.get("error", "टेक्स्ट नहीं बदल पाया।")), finished=True)
                    return

            self.thinking = False
            await self.push_status()
            if not plan.actions:
                await self._emit_assistant_reply(plan.reply, finished=True)
                await self.emit_caption(plan.reply if len(plan.reply) <= 34 else "Ready", ttl_ms=2000)
                return

            last_result: dict[str, Any] = {}
            for idx, (tool_name, tool_args) in enumerate(plan.actions):
                if self.paused:
                    return
                last_result = await self._handle_tool_call(f"local_{int(time.time()*1000)}_{idx}", tool_name, tool_args)

            reply = plan.reply
            if plan.summarize_system and last_result.get("ok"):
                scr = last_result.get("screen", {}) or {}
                os_label = f"{last_result.get('os', '')} {last_result.get('os_release', '')}".strip()
                res_str = f"{scr.get('width', '?')}×{scr.get('height', '?')}"
                scale_pct = int(round(float(scr.get("scale_factor", 1.0)) * 100))
                win = last_result.get("active_window") or "Unknown"
                reply = f"You're running {os_label} at {res_str} ({scale_pct}% scale). Active window: {win}."
            elif plan.summarize_monitors and last_result.get("ok"):
                mons = last_result.get("monitors", [])
                desc = ", ".join(
                    f"#{m['index']} {m['width']}×{m['height']} ({'/'.join(m['tags'])})" for m in mons
                )
                reply = f"{len(mons)} display mila: {desc}."
            elif plan.summarize_drives and last_result.get("ok"):
                drvs = last_result.get("drives", [])
                desc = ", ".join(
                    f"{d['label']} ({d['free_gb']}GB free)" for d in drvs
                )
                reply = f"Mounted drives: {desc}."
            elif plan.summarize_clipboard and last_result.get("ok"):
                clip = str(last_result.get("text", "")).strip()
                reply = f"Clipboard contents:\n`{clip[:600]}`" if clip else "Your clipboard is currently empty."
            elif last_result.get("profile"):
                pname = last_result["profile"].get("name", "")
                n_slots = len(last_result.get("slots", []))
                reply = f'हो गया! "{pname}" प्रोफाइल से {n_slots} विंडो खोल दी हैं।'
            elif last_result.get("denied"):
                reply = "Action cancelled."
            elif not last_result.get("ok") and last_result.get("error"):
                reply = str(last_result["error"])

            if last_result.get("ok", True) and not last_result.get("denied"):
                await self.emit_happy_mood(2200)
                reply = _with_follow_up(reply)
            await self._emit_assistant_reply(reply, finished=True)
            await self.emit_caption("Done" if last_result.get("ok", True) else "Stopped", ttl_ms=1800)
            return

        # 2. Silent local vision/reasoning fallback (if available)
        self.thinking = True
        await self.push_status()
        await self.emit_caption("Thinking...", ttl_ms=3000)

        try:
            if config_manager.engine_mode in {"auto", "offline"}:
                async def _emit_local(text: str, finished: bool) -> None:
                    await self._emit_assistant_reply(text, finished=finished, speak_local=True)

                local_reply = await self.ollama.run_turn(
                    user_text=user_text,
                    ollama_url=config_manager.ollama_url,
                    configured_model=config_manager.ollama_model,
                    get_screen_jpeg=lambda: self.screen.latest_frame if self.screen_enabled else None,
                    on_tool_call=self._handle_tool_call,
                    on_reply_text=_emit_local,
                    is_cancelled=lambda: self.paused,
                )
                if local_reply is not None:
                    return

            # 3. Silent background live fallback for open-ended chat/vision
            if config_manager.engine_mode in {"auto", "cloud"} and config_manager.api_key:
                connected = await self._ensure_live_connected_silent()
                if connected and self.live is not None:
                    if self.screen_enabled and self.screen.latest_frame:
                        try:
                            await self.live.send_video_frame(self.screen.latest_frame)
                        except Exception:
                            pass
                    try:
                        await self.live.send_text(user_text)
                        return
                    except Exception:
                        pass

            fallback = (
                "I can open apps and websites, search Google or YouTube, record and replay routines ('ye record karo'), "
                "explain any screen area ('Circle to Ask'), spotlight settings ('Guide me...'), type text, scroll, and check system info."
            )
            await self._emit_assistant_reply(fallback, finished=True, speak_local=True)
            await self.emit_caption("Ready", ttl_ms=1800)
        except asyncio.CancelledError:
            pass
        finally:
            self.thinking = False
            await self.push_status()

    async def _handle_tool_call(self, call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
        action_id = call_id or f"act_{uuid.uuid4().hex[:8]}"

        if name == "respond_to_confirmation":
            approved = bool(args.get("approved", False))
            cid = args.get("confirmation_id")
            resolved = (
                self.confirmation.resolve(str(cid), approved=approved, source="voice")
                if cid
                else self.confirmation.resolve_latest(approved=approved, source="voice")
            )
            if resolved is None:
                return {"ok": False, "error": "There is no pending confirmation dialog right now."}
            await self.broadcast_json({
                "type": "confirm_resolved",
                "id": resolved.confirmation_id,
                "approved": approved,
                "source": "voice",
            })
            await self.push_status()
            return {"ok": True, "confirmation_id": resolved.confirmation_id, "approved": approved, "source": "voice"}

        if self.paused:
            return {"ok": False, "cancelled": True, "error": "Paused."}

        summary = format_action_summary(name, args)
        started_at = time.time()

        needs_confirm, risk, reason = classify_action(
            name, args, require_confirmation=config_manager.require_confirmation
        )

        if needs_confirm:
            await self.emit_caption("Approval needed", ttl_ms=5000)
            await self.broadcast_json({
                "type": "action_start",
                "id": action_id,
                "tool_name": name,
                "summary": summary,
                "args": args,
                "status": "blocked",
                "started_at": started_at,
                "reason": reason,
            })

            async def _notify_confirm(payload: dict[str, Any]) -> None:
                payload["action_id"] = action_id
                await self.broadcast_json({"type": "confirm_request", "confirmation": payload})
                await self.push_status()

            decision = await self.confirmation.request(
                tool_name=name,
                args=args,
                summary=summary,
                risk=risk,
                reason=reason,
                notify=_notify_confirm,
            )
            await self.broadcast_json({
                "type": "confirm_resolved",
                "id": decision.confirmation_id,
                "action_id": action_id,
                "approved": decision.approved,
                "source": decision.source,
            })
            await self.push_status()

            if not decision.approved:
                status_label = "cancelled" if decision.source in {"cancelled", "timeout"} else "denied"
                msg = (
                    "Cancelled."
                    if decision.source == "cancelled"
                    else "Confirmation timed out."
                    if decision.source == "timeout"
                    else "Action denied."
                )
                await self.broadcast_json({
                    "type": "action_update",
                    "id": action_id,
                    "status": status_label,
                    "result": {"ok": False, "error": msg},
                    "duration_ms": int((time.time() - started_at) * 1000),
                })
                await self.emit_caption("Cancelled", ttl_ms=1600)
                return {"ok": False, "denied": True, "reason": msg}

        if self.paused:
            return {"ok": False, "cancelled": True, "error": "Paused."}

        await self.emit_caption(format_dot_caption(name, args), ttl_ms=2600)
        await self.broadcast_json({
            "type": "action_start",
            "id": action_id,
            "tool_name": name,
            "summary": summary,
            "args": args,
            "status": "running",
            "started_at": started_at,
        })

        self.executing_count += 1
        await self.push_status()
        try:
            # Visual cursor ripple feedback synced to every mouse click/move
            if name == "click_at":
                await self.emit_click_ripple(
                    float(args.get("x", 500)),
                    float(args.get("y", 500)),
                    button=str(args.get("button", "left")),
                    normalized=True,
                )
            elif name == "move_mouse":
                await self.emit_click_ripple(
                    float(args.get("x", 500)),
                    float(args.get("y", 500)),
                    button="left",
                    normalized=True,
                )

            if name == "clipboard_history":
                items = self.clipboard_vault.list_items(int(args.get("limit", 8) or 8))
                result = {"ok": True, "count": len(items), "items": items}
            elif name == "paste_from_history":
                result = await asyncio.get_running_loop().run_in_executor(
                    None, self.clipboard_vault.paste_index, int(args.get("index", 1) or 1)
                )
            elif name == "start_focus_mode":
                result = self.focus_guardian.start(
                    minutes=int(args.get("minutes", 25) or 25),
                    allow=args.get("allow") if isinstance(args.get("allow"), list) else None,
                )
                result["ok"] = True
            elif name == "stop_focus_mode":
                result = self.focus_guardian.stop()
            elif name == "organize_folder":
                result = await asyncio.get_running_loop().run_in_executor(
                    None,
                    lambda: self.desktop_butler.execute_organize(
                        target=str(args.get("target", "desktop")),
                        folder_path=args.get("folder_path"),
                    ),
                )
            elif name == "undo_organize":
                result = await asyncio.get_running_loop().run_in_executor(
                    None, self.desktop_butler.undo_last_organize
                )
            elif name == "daily_briefing":
                from tools.window_manager import list_monitors

                mons = list_monitors()
                result = await asyncio.get_running_loop().run_in_executor(
                    None,
                    lambda: get_daily_briefing(
                        monitor_count=len(mons),
                        macro_count=len(self.macro_store.list_macros()),
                        clipboard_count=len(self.clipboard_vault.list_items(20)),
                        focus_status=self.focus_guardian.status(),
                    ),
                )
            elif name == "rewrite_selection":
                result = await rewrite_selection(
                    config_manager,
                    instruction=str(args.get("instruction", "Translate to natural English")),
                    source_text=args.get("source_text"),
                    paste_back=bool(args.get("paste_back", True)),
                )
            else:
                result = await self.os_controller.execute(name, args)
        finally:
            self.executing_count = max(0, self.executing_count - 1)
            await self.push_status()

        duration_ms = int((time.time() - started_at) * 1000)
        final_status = (
            "cancelled" if result.get("cancelled") else "done" if result.get("ok") else "error"
        )
        await self.broadcast_json({
            "type": "action_update",
            "id": action_id,
            "status": final_status,
            "result": result,
            "duration_ms": duration_ms,
        })
        await self.emit_caption("Done" if result.get("ok") else "Could not complete", ttl_ms=1800)
        if result.get("ok"):
            await self.emit_happy_mood(2200)
        return result

    async def set_voice(self, enable: bool, source: str = "browser") -> None:
        if enable:
            self.paused = False
            self.voice_enabled = True
            self.mic_source = source
            self.stt.reset()
            if config_manager.engine_mode == "cloud" and config_manager.api_key:
                await self._ensure_live_connected_silent()
            if source == "local":
                ok = self.local_mic.start()
                if not ok:
                    self.voice_enabled = False
                    self.mic_source = None
                    await self.emit_caption("Mic unavailable", ttl_ms=2200)
                    await self.push_status()
                    return
            await self.emit_caption("Listening...", ttl_ms=1800)
            await self.push_status()
        else:
            self.voice_enabled = False
            self.mic_source = None
            self.speaking = False
            self.audio_level = 0.0
            self.local_mic.stop()
            self.stt.reset()
            self.tts.stop()
            await self.broadcast_json({"type": "interrupt"})
            if self.live is not None:
                await self.live.stop(clear_handle=False)
                self.live = None
            await self.push_status()

    async def toggle_voice_from_hotkey(self) -> None:
        await self.set_voice(not self.voice_enabled, source="local")

    async def set_screen(self, enable: bool) -> None:
        if enable:
            self.paused = False
            self.screen_enabled = True
            self.screen.configure(
                fps=config_manager.screen_fps,
                max_width=config_manager.screen_max_width,
                jpeg_quality=config_manager.screen_jpeg_quality,
            )
            if self.loop:
                self.screen.start(self.loop, self._on_screen_frame_thread)
            await self.emit_caption("Screen share on", ttl_ms=1600)
        else:
            self.screen_enabled = False
            self._pending_frame_bytes = None
            self.screen.stop()
            self._last_screen_size = (0, 0)
        await self.push_status()

    async def handle_text_message(self, payload: dict[str, Any], conn: ClientConn) -> None:
        mtype = payload.get("type")

        if mtype == "ping":
            await conn.send_json({"type": "pong", "ts": time.time()})
            return
        if mtype == "voice_toggle":
            enable = bool(payload.get("enabled", False))
            await self.set_voice(enable, source="local" if conn.role == "dot" else "browser")
            return
        if mtype == "screen_toggle":
            await self.set_screen(bool(payload.get("enabled", False)))
            return
        if mtype == "set_mute":
            muted = bool(payload.get("muted", False))
            updated = config_manager.update(SettingsUpdate(tts_muted=muted))
            self.tts.set_muted(muted)
            await self.broadcast_json({"type": "settings_updated", "settings": updated.model_dump()})
            await self.push_status()
            await self.emit_caption("Voice muted" if muted else "Voice unmuted", ttl_ms=1500)
            return
        if mtype == "update_dot":
            patch_dict = payload.get("patch") or {}
            if isinstance(patch_dict, dict):
                updated = config_manager.update(SettingsUpdate(**patch_dict))
                await self.push_dot_config()
                await self.broadcast_json({"type": "settings_updated", "settings": updated.model_dump()})
            return
        if mtype == "reset_dot_position":
            await self.broadcast_json({"type": "dot_reset_pos"}, role="dot")
            await self.emit_caption("Position reset", ttl_ms=1500)
            return
        if mtype == "toggle_record_macro":
            await self.toggle_record_macro()
            return
        if mtype == "open_circle_ask":
            await self.trigger_circle_ask()
            return
        if mtype == "start_guide_request":
            q = str(payload.get("question", "")).strip()
            if q:
                res = await self.start_guide_me(q)
                if res.get("reply"):
                    await self._emit_assistant_reply(res["reply"], finished=True, speak_local=True)
            return
        if mtype == "speak_text":
            txt = str(payload.get("text", "")).strip()
            if txt and not config_manager.tts_muted:
                self.tts.speak(txt)
            return
        if mtype == "open_settings_dot":
            ui_clients = [c for c in self.clients if c.role == "ui" and not c.closed]
            if ui_clients:
                await self.broadcast_json({"type": "open_dot_settings"}, role="ui")
            else:
                webbrowser.open(FRONTEND_URL, new=2)
            return
        if mtype == "open_ui":
            ui_clients = [c for c in self.clients if c.role == "ui" and not c.closed]
            if ui_clients:
                await self.broadcast_json({"type": "restore_ui"}, role="ui")
            else:
                webbrowser.open(FRONTEND_URL, new=2)
            return
        if mtype == "minimize_to_dot":
            await self.emit_caption("Double-click to reopen", ttl_ms=2400)
            return
        if mtype == "text_message":
            text = str(payload.get("text", "")).strip()
            if not text:
                return
            if is_kill_phrase(text):
                await self.emergency_stop(reason="voice_kill_word")
                return
            self.paused = False
            await self.start_command_turn(text)
            await self.push_status()
            return
        if mtype == "confirm_response":
            cid = str(payload.get("id", ""))
            approved = bool(payload.get("approved", False))
            item = self.confirmation.resolve(cid, approved=approved, source="ui")
            if item is not None:
                await self.broadcast_json({
                    "type": "confirm_resolved",
                    "id": item.confirmation_id,
                    "approved": approved,
                    "source": "ui",
                })
            await self.push_status()
            return
        if mtype == "interrupt":
            self.speaking = False
            self.tts.stop()
            await self.broadcast_json({"type": "interrupt"})
            await self.push_status()
            return
        if mtype == "stop":
            await self.emergency_stop(reason="ui_stop")
            return
        if mtype == "resume":
            self.paused = False
            await self.push_status()
            await self.emit_caption("Ready", ttl_ms=1400)
            return
        if mtype == "new_session":
            await self.reset_session()
            return

    async def handle_binary_audio(self, pcm_bytes: bytes) -> None:
        if not self.voice_enabled or self.paused or not pcm_bytes:
            return
        if config_manager.engine_mode == "cloud" and self.live is not None and self.live.is_connected:
            try:
                await self.live.send_audio_pcm(pcm_bytes)
            except Exception:
                pass
        else:
            self.stt.feed_pcm16k(pcm_bytes)

    async def emergency_stop(self, reason: str = "manual") -> None:
        logger.warning("Emergency STOP triggered (reason=%s)", reason)
        self.paused = True
        self.voice_enabled = False
        self.mic_source = None
        self.screen_enabled = False
        self.thinking = False
        self.speaking = False
        self.executing_count = 0
        self.audio_level = 0.0
        self._pending_frame_bytes = None
        self.macro_recorder.cancel()
        self.task_queue.cancel_all()
        self.local_mic.stop()
        self.stt.reset()
        self.tts.stop()
        self.screen.stop()
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
        cancelled_confirms = self.confirmation.cancel_all()
        cancelled_tools = 0
        if self.live is not None:
            cancelled_tools = self.live.cancel_inflight_tools()
            await self.live.stop(clear_handle=False)
            self.live = None
        await self.broadcast_json({"type": "recording_state", "recording": False}, role="dot")
        await self.broadcast_json({"type": "interrupt"})
        await self.broadcast_json({
            "type": "emergency_stop",
            "reason": reason,
            "cancelled_confirmations": cancelled_confirms,
            "cancelled_tools": cancelled_tools,
        })
        await self.push_status()
        await self.emit_caption("Stopped", ttl_ms=2000)

    async def reset_session(self) -> None:
        self.paused = False
        self.thinking = False
        self.speaking = False
        self.tts.stop()
        self.ollama.clear_history()
        self.task_queue.cancel_all()
        self.confirmation.cancel_all()
        if self._turn_task and not self._turn_task.done():
            self._turn_task.cancel()
        if self.live is not None:
            await self.live.stop(clear_handle=True)
            self.live = None
        await self.push_status()


runtime = AssistantRuntime()


@asynccontextmanager
async def lifespan(_: FastAPI):
    enable_dpi_awareness()
    await runtime.start()
    yield
    await runtime.shutdown()


app = FastAPI(title="Zypher Code AI Voice Assistant", version="3.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config_manager.cors_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    mon = get_primary_monitor_geometry()
    return {
        "status": "ok",
        "name": "Zypher Code AI Voice Assistant",
        "os": platform.system(),
        "screen": mon.to_dict(),
        "kill_switch_active": kill_switch.active,
        "dot_running": bool(runtime._dot_proc is not None and runtime._dot_proc.poll() is None),
        "recording": runtime.macro_recorder.is_recording,
        "macro_count": len(runtime.macro_store.list_macros()),
        "playwright_available": is_playwright_available(),
    }


@app.get("/api/settings")
async def get_settings() -> dict[str, Any]:
    return {
        "settings": config_manager.get_public_settings().model_dump(),
        "options": {
            "voices": SUPPORTED_VOICES,
            "voice_focus_modes": VOICE_FOCUS_MODES,
            "dot_shapes": DOT_SHAPES,
            "dot_themes": DOT_THEMES,
            "dot_colors": [{"id": c["id"], "label": c["label"], "swatch": c["swatch"]} for c in DOT_COLORS],
            "dot_eye_styles": DOT_EYE_STYLES,
            "mouse_speeds": list(MOUSE_SPEED_DURATIONS.keys()),
            "screen_fps": FPS_OPTIONS,
        },
    }


@app.get("/api/mascot/preview")
async def mascot_preview_api(color: str = "lavender", size: int = 128) -> Response:
    png = render_preview_png_bytes(color, max(48, min(256, int(size))))
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


# --- Five Standout Pro Features REST API ---

@app.get("/api/clipboard/history")
async def clipboard_history_api(limit: int = 20) -> dict[str, Any]:
    items = runtime.clipboard_vault.list_items(limit)
    return {"ok": True, "enabled": runtime.clipboard_vault.enabled, "count": len(items), "items": items}


@app.post("/api/clipboard/clear")
async def clipboard_clear_api() -> dict[str, Any]:
    removed = runtime.clipboard_vault.clear()
    return {"ok": True, "removed": removed}


@app.post("/api/focus/start")
async def focus_start_api(payload: FocusStartPayload) -> dict[str, Any]:
    st = runtime.focus_guardian.start(minutes=payload.minutes, allow=payload.allow)
    await runtime.emit_caption(f"Focus · {st['minutes']}m", ttl_ms=2200)
    return {"ok": True, "focus": st}


@app.post("/api/focus/stop")
async def focus_stop_api() -> dict[str, Any]:
    return runtime.focus_guardian.stop()


@app.get("/api/focus/status")
async def focus_status_api() -> dict[str, Any]:
    return runtime.focus_guardian.status()


@app.get("/api/briefing")
async def daily_briefing_api() -> dict[str, Any]:
    from tools.window_manager import list_monitors

    mons = list_monitors()
    return get_daily_briefing(
        monitor_count=len(mons),
        macro_count=len(runtime.macro_store.list_macros()),
        clipboard_count=len(runtime.clipboard_vault.list_items(20)),
        focus_status=runtime.focus_guardian.status(),
    )


@app.get("/api/butler/preview")
async def butler_preview_api(target: str = "desktop") -> dict[str, Any]:
    return runtime.desktop_butler.plan_organize(target=target)


@app.post("/api/butler/undo")
async def butler_undo_api() -> dict[str, Any]:
    return runtime.desktop_butler.undo_last_organize()


@app.post("/api/rewrite")
async def rewrite_api(payload: RewritePayload) -> dict[str, Any]:
    return await rewrite_selection(
        config_manager,
        instruction=payload.instruction,
        source_text=payload.source_text,
        paste_back=payload.paste_back,
    )


@app.put("/api/settings")
async def update_settings(payload: SettingsUpdate) -> dict[str, Any]:
    updated = config_manager.update(payload)
    public = updated.model_dump()
    await runtime.apply_settings()
    await runtime.broadcast_json({"type": "settings_updated", "settings": public})
    return {"ok": True, "settings": public}


@app.post("/api/dot/reset-position")
async def reset_dot_position() -> dict[str, Any]:
    await runtime.broadcast_json({"type": "dot_reset_pos"}, role="dot")
    await runtime.emit_caption("Position reset", ttl_ms=1500)
    return {"ok": True}


# --- Macros REST API ---

@app.get("/api/macros")
async def list_macros_api() -> dict[str, Any]:
    return {
        "macros": runtime.macro_store.list_macros(),
        "recording": runtime.macro_recorder.is_recording,
    }


@app.post("/api/macros/record/start")
async def start_macro_api(payload: MacroStartPayload) -> dict[str, Any]:
    msg = await runtime.start_macro_recording(payload.name)
    return {"ok": runtime.macro_recorder.is_recording, "message": msg}


@app.post("/api/macros/record/stop")
async def stop_macro_api(payload: MacroStopPayload) -> dict[str, Any]:
    msg = await runtime.stop_macro_recording(payload.name)
    return {"ok": True, "message": msg, "macros": runtime.macro_store.list_macros()}


@app.post("/api/macros/{macro_id}/run")
async def run_macro_api(macro_id: str) -> dict[str, Any]:
    macro = runtime.macro_store.find_macro(macro_id)
    if macro is None:
        raise HTTPException(status_code=404, detail="Routine not found")
    msg = await runtime.run_macro_by_entry(macro)
    return {"ok": True, "message": msg}


@app.put("/api/macros/{macro_id}")
async def rename_macro_api(macro_id: str, payload: MacroRenamePayload) -> dict[str, Any]:
    updated = runtime.macro_store.rename_macro(macro_id, payload.name)
    if updated is None:
        raise HTTPException(status_code=404, detail="Routine not found")
    await runtime.push_macros()
    return {"ok": True, "macro": updated}


@app.delete("/api/macros/{macro_id}")
async def delete_macro_api(macro_id: str) -> dict[str, Any]:
    ok = runtime.macro_store.delete_macro(macro_id)
    await runtime.push_macros()
    return {"ok": ok, "macros": runtime.macro_store.list_macros()}


# --- Circle to Ask & Guide Me REST API ---

@app.post("/api/overlay/circle")
async def trigger_circle_api() -> dict[str, Any]:
    await runtime.trigger_circle_ask()
    return {"ok": True}


@app.post("/api/overlay/guide")
async def trigger_guide_api(payload: VisionGuidePayload) -> dict[str, Any]:
    return await runtime.start_guide_me(payload.question)


@app.post("/api/vision/ask")
async def vision_ask_api(payload: VisionAskPayload) -> dict[str, Any]:
    try:
        img_bytes = base64.b64decode(payload.image_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid image payload")
    result = await analyze_screen_crop(
        image_bytes=img_bytes,
        question=payload.question,
        ollama_url=config_manager.ollama_url,
        api_key=config_manager.api_key,
    )
    # Mirror cleanly into chat history
    if result.get("ok") and result.get("answer"):
        await runtime.broadcast_json({
            "type": "transcript",
            "role": "user",
            "text": f"[Screen selection] {payload.question or 'Explain this area'}",
            "finished": True,
        }, role="ui")
        await runtime.broadcast_json({
            "type": "transcript",
            "role": "assistant",
            "text": result["answer"],
            "finished": True,
        }, role="ui")
    return result


@app.post("/api/vision/guide")
async def vision_guide_api(payload: VisionGuidePayload) -> dict[str, Any]:
    return await runtime.start_guide_me(payload.question)


@app.post("/api/action/type")
async def direct_type_api(payload: TypeTextPayload) -> dict[str, Any]:
    if not payload.text.strip():
        return {"ok": False, "error": "Empty text"}
    return await runtime._handle_tool_call(
        f"xray_type_{int(time.time() * 1000)}",
        "type_text",
        {"text": payload.text, "press_enter": False},
    )


@app.post("/api/stop")
async def emergency_stop_http() -> dict[str, Any]:
    await runtime.emergency_stop(reason="http_stop")
    return {"ok": True}


@app.post("/api/shutdown")
async def shutdown_http() -> dict[str, Any]:
    async def _bye() -> None:
        await asyncio.sleep(0.2)
        os._exit(0)

    asyncio.create_task(_bye())
    return {"ok": True}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    role = ws.query_params.get("role", "ui")
    if role not in {"ui", "dot"}:
        role = "ui"

    await ws.accept()
    conn = ClientConn(ws, role=role)
    runtime.clients.add(conn)

    mon = get_primary_monitor_geometry()
    await conn.send_json({
        "type": "welcome",
        "os": platform.system(),
        "screen": mon.to_dict(),
        "settings": config_manager.get_public_settings().model_dump(),
        "dot_config": config_manager.get_dot_config(),
        "macros": runtime.macro_store.list_macros(),
        "kill_switch_active": kill_switch.active,
    })
    await conn.send_json(runtime.status_payload())

    try:
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if "bytes" in message and message["bytes"] is not None:
                await runtime.handle_binary_audio(message["bytes"])
            elif "text" in message and message["text"] is not None:
                try:
                    data = json.loads(message["text"])
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    await runtime.handle_text_message(data, conn)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("WebSocket loop ended (%s): %s", role, exc)
    finally:
        conn.closed = True
        runtime.clients.discard(conn)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=config_manager.host,
        port=config_manager.port,
        reload=False,
        ws_ping_interval=20,
        ws_ping_timeout=20,
    )
