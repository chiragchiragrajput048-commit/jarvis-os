"""Zypher Code AI Voice Assistant — Animated Always-on-Top Cloud Mascot Companion.

Renders the user's cloud-with-headphones mascot with:
- 10 customizable studio body colors (live cached pixmap tinting).
- 60fps animated glossy 3D eyes & mouth: natural blinking, joyful ^ ^ smiles,
  listening wide eyes, thinking glances, speaking lip-sync, sleepy paused lids,
  and smooth global mouse cursor tracking (QCursor.pos()).
- Click-through expanding ClickRippleOverlay synced to every AI click.
- Drag-anywhere positioning (optional edge snap), live caption pill, and overlays.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import random
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

import httpx
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from config import DOT_COLORS
from mascot_art import get_color_spec, get_face_meta, render_tinted_rgba
from overlays import CircleAskOverlay, ClickRippleOverlay, GuidePromptBar, SpotlightOverlay

BACKEND_DIR = Path(__file__).resolve().parent
STATE_FILE = BACKEND_DIR / ".dot_state.json"

WS_URL = os.environ.get("JARVIS_WS_URL", "ws://127.0.0.1:8000/ws?role=dot")
API_URL = os.environ.get("JARVIS_API_URL", "http://127.0.0.1:8000")

EDGE_MARGIN = 18


def pil_rgba_to_qpixmap(pil_img) -> QPixmap:
    """Convert an RGBA Pillow Image cleanly into a Qt QPixmap."""
    data = pil_img.tobytes("raw", "RGBA")
    qimg = QImage(data, pil_img.width, pil_img.height, pil_img.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


def load_saved_pos() -> Optional[tuple[int, int]]:
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return int(data["x"]), int(data["y"])
    except Exception:
        pass
    return None


def save_pos(x: int, y: int) -> None:
    try:
        STATE_FILE.write_text(json.dumps({"x": x, "y": y}), encoding="utf-8")
    except Exception:
        pass


class WSClientBridge(threading.Thread):
    """Background asyncio WebSocket client syncing the cloud mascot with Zypher Code backend."""

    def __init__(self, on_message, on_connected) -> None:
        super().__init__(name="zypher-mascot-ws", daemon=True)
        self._on_message = on_message
        self._on_connected = on_connected
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Any = None
        self._stop = False

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._connect_loop())

    async def _connect_loop(self) -> None:
        import websockets

        while not self._stop:
            try:
                async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=20) as ws:
                    self._ws = ws
                    self._on_connected(True)
                    async for raw in ws:
                        if isinstance(raw, str):
                            try:
                                self._on_message(json.loads(raw))
                            except Exception:
                                pass
            except Exception:
                self._ws = None
                self._on_connected(False)
                if not self._stop:
                    await asyncio.sleep(1.5)

    def send_json(self, payload: dict[str, Any]) -> None:
        loop = self._loop
        ws = self._ws
        if loop is None or ws is None or loop.is_closed():
            return

        async def _send() -> None:
            try:
                await ws.send(json.dumps(payload))
            except Exception:
                pass

        asyncio.run_coroutine_threadsafe(_send(), loop)

    def stop(self) -> None:
        self._stop = True
        if self._ws is not None and self._loop and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)


class CaptionPill(QWidget):
    """Sleek click-through floating caption pill positioned neatly beside the cloud mascot."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._text = ""
        self._opacity = 0.0
        self._target_opacity = 0.0
        self._hide_at = 0.0
        self._font = QFont("Segoe UI", 9)
        self._font.setWeight(QFont.Weight.Medium)

    def show_message(self, text: str, ttl_ms: int, mascot_geom: QRectF, mascot_size: int) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        if len(cleaned) > 46:
            cleaned = cleaned[:43] + "..."
        self._text = cleaned
        self._target_opacity = 1.0
        self._hide_at = time.monotonic() + (ttl_ms / 1000.0)

        self.setFont(self._font)
        fm = self.fontMetrics()
        w = max(68, fm.horizontalAdvance(self._text) + 26)
        h = 30
        self.resize(w, h)

        screen = QGuiApplication.screenAt(mascot_geom.center().toPoint()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        pad = (mascot_geom.width() - mascot_size) / 2.0
        y = int(mascot_geom.center().y() - h / 2)
        if mascot_geom.center().x() > geo.center().x():
            x = int(mascot_geom.left() + pad - w - 10)
        else:
            x = int(mascot_geom.right() - pad + 10)

        x = max(geo.left() + 8, min(geo.right() - w - 8, x))
        y = max(geo.top() + 8, min(geo.bottom() - h - 8, y))
        self.move(x, y)
        if not self.isVisible():
            self.show()
        self.update()

    def step_fade(self, dt: float) -> None:
        if self._opacity <= 0.005 and self._target_opacity == 0.0:
            if self.isVisible():
                self.hide()
            return
        if time.monotonic() >= self._hide_at:
            self._target_opacity = 0.0
        speed = 9.0 if self._target_opacity > self._opacity else 5.0
        self._opacity += (self._target_opacity - self._opacity) * min(1.0, dt * speed)
        self.update()

    def paintEvent(self, _event) -> None:
        if self._opacity <= 0.01 or not self._text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(self._opacity)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)

        painter.fillPath(path, QColor(24, 24, 27, 238))
        painter.strokePath(path, QPen(QColor(255, 255, 255, 34), 1.0))

        painter.setFont(self._font)
        painter.setPen(QColor(238, 238, 236, 245))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)


class CompanionMascot(QWidget):
    """Animated always-on-top Cloud Mascot with 10 colors, blinking/smiling/cursor-tracking eyes."""

    msg_signal = Signal(dict)
    conn_signal = Signal(bool)

    def __init__(self, *, connect_ws: bool = True) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # Cached tinted pixmaps for instant 0-lag color switching
        self._pixmap_cache: dict[str, QPixmap] = {}
        self._face_meta = get_face_meta()

        # User-customizable mascot settings
        self._mascot_size = 72
        self._dot_color = "lavender"
        self._opacity = 1.0
        self._snap_to_edges = False
        self._show_captions = True
        self._show_click_ripple = True
        self._pixmap = self._get_tinted_pixmap(self._dot_color)

        # Live runtime state
        self._status = "idle"
        self._voice_enabled = False
        self._recording = False
        self._tts_muted = False
        self._audio_level = 0.0
        self._audio_smooth = 0.0
        self._mood = ""
        self._mood_until = 0.0

        # 60fps animation, blinking & cursor gaze state
        self._phase = 0.0
        self._last_tick = time.monotonic()
        self._hovered = False
        self._gaze_x = 0.0
        self._gaze_y = 0.0
        self._target_gaze_x = 0.0
        self._target_gaze_y = 0.0
        self._blink_amount = 0.0  # 0=open, 1=closed
        self._blink_active = False
        self._blink_started = 0.0
        self._blink_duration = 0.16
        self._next_blink_at = time.monotonic() + random.uniform(2.6, 4.8)
        self._pending_double_blink = False
        self._smile_phase = 0.0
        self._next_idle_smile_at = time.monotonic() + random.uniform(11.0, 18.0)

        # Drag & click state
        self._dragging = False
        self._drag_origin_global = QPoint()
        self._drag_origin_pos = QPoint()
        self._moved_distance = 0
        self._snap_target: Optional[QPoint] = None
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(215)
        self._click_timer.timeout.connect(self._on_single_click_confirmed)

        self._caption = CaptionPill()
        self._ripple = ClickRippleOverlay()
        self._circle_overlay = CircleAskOverlay(API_URL)
        self._spotlight = SpotlightOverlay(
            on_step_changed=lambda txt: self._ws_send({"type": "speak_text", "text": txt})
        )
        self._guide_prompt = GuidePromptBar(
            on_submit=lambda q: self._ws_send({"type": "start_guide_request", "question": q})
        )

        self.msg_signal.connect(self._handle_ws_message)
        self.conn_signal.connect(self._handle_conn_state)

        self._apply_window_dimensions(preserve_center=False)
        self._restore_initial_position()

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        self._ws: Optional[WSClientBridge] = None
        if connect_ws:
            self._ws = WSClientBridge(
                on_message=lambda msg: self.msg_signal.emit(msg),
                on_connected=lambda ok: self.conn_signal.emit(ok),
            )
            self._ws.start()

    def _ws_send(self, payload: dict[str, Any]) -> None:
        if self._ws is not None:
            self._ws.send_json(payload)

    def _get_tinted_pixmap(self, color_id: str) -> QPixmap:
        cid = get_color_spec(color_id)["id"]
        if cid not in self._pixmap_cache:
            self._pixmap_cache[cid] = pil_rgba_to_qpixmap(render_tinted_rgba(cid))
        return self._pixmap_cache[cid]

    def set_color(self, color_id: str) -> None:
        cid = get_color_spec(color_id)["id"]
        self._dot_color = cid
        self._pixmap = self._get_tinted_pixmap(cid)
        self.update()

    def trigger_mood(self, mood: str, duration_ms: int = 2400) -> None:
        self._mood = (mood or "").strip().lower()
        self._mood_until = time.monotonic() + (max(300, duration_ms) / 1000.0)
        self.update()

    def _window_dim(self) -> int:
        return max(116, self._mascot_size + 52)

    def _apply_window_dimensions(self, preserve_center: bool = True) -> None:
        old_center = self.geometry().center() if preserve_center else None
        dim = self._window_dim()
        self.resize(dim, dim)
        if old_center is not None:
            nx = int(old_center.x() - dim / 2)
            ny = int(old_center.y() - dim / 2)
            self.move(nx, ny)
            save_pos(nx, ny)

    def _apply_dot_config(self, cfg: dict[str, Any]) -> None:
        if not isinstance(cfg, dict):
            return
        size_changed = False
        if "size" in cfg:
            val = max(44, min(104, int(cfg["size"])))
            if val != self._mascot_size:
                self._mascot_size = val
                size_changed = True
        if "color" in cfg and cfg["color"]:
            self.set_color(str(cfg["color"]))
        if "opacity" in cfg:
            self._opacity = max(0.45, min(1.0, float(cfg["opacity"])))
        if "snap_to_edges" in cfg:
            self._snap_to_edges = bool(cfg["snap_to_edges"])
        if "show_captions" in cfg:
            self._show_captions = bool(cfg["show_captions"])
        if "show_click_ripple" in cfg:
            self._show_click_ripple = bool(cfg["show_click_ripple"])
        if size_changed:
            self._apply_window_dimensions(preserve_center=True)
        self.update()

    def _reset_position(self) -> None:
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        dim = self._window_dim()
        x = geo.right() - dim - 4
        y = geo.bottom() - dim - 36
        self._snap_target = None
        self.move(x, y)
        save_pos(x, y)

    def _restore_initial_position(self) -> None:
        saved = load_saved_pos()
        screen = QGuiApplication.primaryScreen()
        vgeo = screen.virtualGeometry() if screen else QRect(0, 0, 1920, 1080)
        dim = self._window_dim()
        if saved is not None:
            x, y = saved
            x = max(vgeo.left() - 20, min(vgeo.right() - dim + 20, x))
            y = max(vgeo.top() - 20, min(vgeo.bottom() - dim + 20, y))
            self.move(x, y)
            return
        self._reset_position()

    def _handle_conn_state(self, connected: bool) -> None:
        if not connected:
            self._status = "paused"
        self.update()

    def _handle_ws_message(self, msg: dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "welcome":
            if msg.get("dot_config"):
                self._apply_dot_config(msg["dot_config"])
        elif mtype == "dot_config":
            self._apply_dot_config(msg.get("config", {}))
        elif mtype == "dot_reset_pos":
            self._reset_position()
        elif mtype == "open_circle_ask":
            self._circle_overlay.start_selection()
        elif mtype == "open_guide_prompt":
            self._guide_prompt.open_near(self.geometry())
        elif mtype == "start_guide":
            steps = msg.get("steps", [])
            if isinstance(steps, list) and steps:
                self._spotlight.start_guide(steps)
        elif mtype == "guide_next":
            self._spotlight.next_step()
        elif mtype == "guide_stop":
            self._spotlight.stop_guide()
        elif mtype == "recording_state":
            self._recording = bool(msg.get("recording", False))
            self.update()
        elif mtype == "click_ripple" and self._show_click_ripple:
            accent = get_color_spec(self._dot_color)["swatch"]
            if self._dot_color == "obsidian":
                accent = "#A78BFA"
            self._ripple.trigger(
                float(msg.get("x", 500)),
                float(msg.get("y", 500)),
                normalized=bool(msg.get("normalized", True)),
                button=str(msg.get("button", "left")),
                accent_hex=accent,
            )
        elif mtype == "mascot_mood":
            self.trigger_mood(str(msg.get("mood", "happy")), int(msg.get("duration_ms", 2400)))
        elif mtype == "status":
            self._status = str(msg.get("status", "idle"))
            self._voice_enabled = bool(msg.get("voice_enabled", False))
            self._recording = bool(msg.get("recording", self._recording))
            self._tts_muted = bool(msg.get("tts_muted", False))
            if msg.get("dot_config"):
                self._apply_dot_config(msg["dot_config"])
            self.update()
        elif mtype == "audio_level":
            self._audio_level = max(0.0, min(1.0, float(msg.get("level", 0.0))))
        elif mtype == "dot_caption" and self._show_captions:
            text = str(msg.get("text", ""))
            ttl = int(msg.get("ttl_ms", 2200))
            self._caption.show_message(text, ttl, QRectF(self.geometry()), self._mascot_size)
        elif mtype == "emergency_stop":
            self._status = "paused"
            self._voice_enabled = False
            self._recording = False
            self._audio_level = 0.0
            self._mood = ""
            self._spotlight.stop_guide()
            self._circle_overlay.hide()
            if self._show_captions:
                self._caption.show_message("Stopped", 2000, QRectF(self.geometry()), self._mascot_size)

    def update_gaze_from_point(self, cursor_global: QPoint, mascot_center: QPoint) -> tuple[float, float]:
        """Compute normalized eye gaze offset in [-1, 1] pointing toward cursor_global."""
        dx = cursor_global.x() - mascot_center.x()
        dy = cursor_global.y() - mascot_center.y()
        dist = math.hypot(dx, dy)
        if dist < 8.0:
            return 0.0, 0.0
        strength = min(1.0, dist / 240.0)
        return (dx / dist) * strength, (dy / dist) * strength

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._last_tick))
        self._last_tick = now
        self._phase += dt

        # Expire transient happy mood cleanly
        if self._mood and now >= self._mood_until:
            self._mood = ""

        # Smooth voice audio level
        target_audio = self._audio_level if self._status in {"listening", "speaking"} else 0.0
        self._audio_smooth += (target_audio - self._audio_smooth) * min(1.0, dt * 13.0)

        # Smooth cursor tracking gaze
        if self._status == "thinking":
            # Thoughtful glance slightly up-left / up-right
            self._target_gaze_x = math.sin(self._phase * 1.4) * 0.65
            self._target_gaze_y = -0.58 + math.cos(self._phase * 1.1) * 0.14
        elif self._status == "paused":
            self._target_gaze_x = 0.0
            self._target_gaze_y = 0.25
        else:
            cursor = QCursor.pos()
            center = self.geometry().center()
            gx, gy = self.update_gaze_from_point(cursor, center)
            self._target_gaze_x = gx
            self._target_gaze_y = gy

        gaze_lerp = min(1.0, dt * (15.0 if self._status == "executing" else 9.5))
        self._gaze_x += (self._target_gaze_x - self._gaze_x) * gaze_lerp
        self._gaze_y += (self._target_gaze_y - self._gaze_y) * gaze_lerp

        # Natural occasional blinking (and cute double-blink!)
        if self._status not in {"paused"} and self._mood != "happy":
            if not self._blink_active and now >= self._next_blink_at:
                self._blink_active = True
                self._blink_started = now
                self._blink_duration = random.uniform(0.14, 0.19)
                self._pending_double_blink = random.random() < 0.18
            if self._blink_active:
                t = (now - self._blink_started) / self._blink_duration
                if t >= 1.0:
                    self._blink_active = False
                    self._blink_amount = 0.0
                    if self._pending_double_blink:
                        self._pending_double_blink = False
                        self._next_blink_at = now + 0.14
                    else:
                        self._next_blink_at = now + random.uniform(2.8, 5.4)
                else:
                    # Smooth close-open bell curve
                    self._blink_amount = math.sin(t * math.pi)
        else:
            self._blink_amount = 0.0
            self._blink_active = False

        # Gentle occasional happy idle smile moment (~2s every 12-19s)
        if self._status == "idle" and not self._mood and now >= self._next_idle_smile_at:
            self.trigger_mood("happy", 1800)
            self._next_idle_smile_at = now + random.uniform(12.0, 20.0)

        # Edge snap easing
        if self._snap_target is not None and not self._dragging:
            cur = self.pos()
            nx = cur.x() + (self._snap_target.x() - cur.x()) * min(1.0, dt * 14.0)
            ny = cur.y() + (self._snap_target.y() - cur.y()) * min(1.0, dt * 14.0)
            self.move(round(nx), round(ny))
            if abs(self._snap_target.x() - nx) < 0.8 and abs(self._snap_target.y() - ny) < 0.8:
                self.move(self._snap_target)
                save_pos(self._snap_target.x(), self._snap_target.y())
                self._snap_target = None

        self._caption.step_fade(dt)
        self.update()

    def enterEvent(self, _event) -> None:
        self._hovered = True
        self.update()

    def leaveEvent(self, _event) -> None:
        self._hovered = False
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._snap_target = None
            self._moved_distance = 0
            self._drag_origin_global = event.globalPosition().toPoint()
            self._drag_origin_pos = self.pos()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            delta = event.globalPosition().toPoint() - self._drag_origin_global
            self._moved_distance = max(self._moved_distance, delta.manhattanLength())
            self.move(self._drag_origin_pos + delta)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if self._moved_distance < 6:
                self._click_timer.start()
            elif self._snap_to_edges:
                self._compute_edge_snap()
            else:
                save_pos(self.pos().x(), self.pos().y())
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self._open_full_window()
            event.accept()

    def _on_single_click_confirmed(self) -> None:
        self._ws_send({"type": "voice_toggle", "enabled": not self._voice_enabled})

    def _open_full_window(self) -> None:
        self._ws_send({"type": "open_ui"})

    def _compute_edge_snap(self) -> None:
        screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        dim = self._window_dim()
        pad = (dim - self._mascot_size) // 2
        cur = self.pos()
        cx = cur.x() + dim // 2
        cy = cur.y() + dim // 2

        left_x = geo.left() + EDGE_MARGIN - pad
        right_x = geo.right() - EDGE_MARGIN - self._mascot_size - pad
        top_y = geo.top() + EDGE_MARGIN - pad
        bottom_y = geo.bottom() - EDGE_MARGIN - self._mascot_size - pad

        target_x = left_x if abs(cx - geo.left()) < abs(geo.right() - cx) else right_x
        target_y = max(top_y, min(bottom_y, cur.y()))
        if abs(cy - geo.top()) < 110:
            target_y = top_y
        elif abs(geo.bottom() - cy) < 110:
            target_y = bottom_y
        self._snap_target = QPoint(target_x, target_y)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #1F1F23;
                color: #ECECEC;
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 10px;
                padding: 5px;
                font-family: "Segoe UI", "Inter", sans-serif;
                font-size: 12px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 6px;
            }
            QMenu::item:selected {
                background-color: rgba(255, 255, 255, 0.10);
            }
            QMenu::separator {
                height: 1px;
                background: rgba(255, 255, 255, 0.08);
                margin: 4px 6px;
            }
            """
        )

        act_voice = menu.addAction("Stop Listening" if self._voice_enabled else "Start Listening")
        act_circle = menu.addAction("Circle to Ask (Ctrl+Shift+X)")
        act_guide = menu.addAction("Guide Me...")
        act_record = menu.addAction(
            "Stop Recording & Save" if self._recording else "Record Macro (Ctrl+Shift+R)"
        )

        quick_menu = menu.addMenu("Quick Tools")
        act_briefing = quick_menu.addAction("Daily Briefing")
        act_focus = quick_menu.addAction("Focus Mode (25 min)")
        act_focus_stop = quick_menu.addAction("Stop Focus Mode")
        act_clip = quick_menu.addAction("Show Clipboard History")
        act_org = quick_menu.addAction("Organize Desktop")

        color_menu = menu.addMenu("Mascot Color")
        color_actions = {}
        for c in DOT_COLORS:
            prefix = "● " if c["id"] == self._dot_color else "○ "
            color_actions[color_menu.addAction(f"{prefix}{c['label']}")] = c["id"]

        act_stop = menu.addAction("Stop Current Action (Esc×2)")
        menu.addSeparator()
        act_open = menu.addAction("Open Zypher Code")
        act_customize = menu.addAction("Settings...")
        act_snap = menu.addAction("Snap to Edges: ON" if self._snap_to_edges else "Snap to Edges: OFF")
        act_reset = menu.addAction("Reset Position")
        act_mute = menu.addAction("Unmute Voice" if self._tts_muted else "Mute Voice")
        menu.addSeparator()
        act_quit = menu.addAction("Quit Zypher Code")

        chosen = menu.exec(global_pos)
        if chosen in color_actions:
            new_col = color_actions[chosen]
            self.set_color(new_col)
            self._ws_send({"type": "update_dot", "patch": {"dot_color": new_col}})
        elif chosen == act_voice:
            self._ws_send({"type": "voice_toggle", "enabled": not self._voice_enabled})
        elif chosen == act_circle:
            self._circle_overlay.start_selection()
        elif chosen == act_guide:
            self._guide_prompt.open_near(self.geometry())
        elif chosen == act_record:
            self._ws_send({"type": "toggle_record_macro"})
        elif chosen == act_briefing:
            self._ws_send({"type": "text_message", "text": "aaj ka briefing do"})
        elif chosen == act_focus:
            self._ws_send({"type": "text_message", "text": "focus mode 25 minute"})
        elif chosen == act_focus_stop:
            self._ws_send({"type": "text_message", "text": "focus mode band karo"})
        elif chosen == act_clip:
            self._ws_send({"type": "text_message", "text": "clipboard history dikhao"})
        elif chosen == act_org:
            self._ws_send({"type": "text_message", "text": "mera desktop organize karo"})
        elif chosen == act_stop:
            self._ws_send({"type": "stop"})
        elif chosen == act_open:
            self._open_full_window()
        elif chosen == act_customize:
            self._ws_send({"type": "open_settings_dot"})
        elif chosen == act_snap:
            next_snap = not self._snap_to_edges
            self._snap_to_edges = next_snap
            self._ws_send({"type": "update_dot", "patch": {"dot_snap_to_edges": next_snap}})
        elif chosen == act_reset:
            self._reset_position()
        elif chosen == act_mute:
            self._ws_send({"type": "set_mute", "muted": not self._tts_muted})
        elif chosen == act_quit:
            self._quit_all()

    def _quit_all(self) -> None:
        if self._ws is not None:
            self._ws.stop()
        try:
            httpx.post(f"{API_URL}/api/shutdown", timeout=0.8)
        except Exception:
            pass
        self._caption.close()
        self._ripple.close()
        QApplication.quit()

    def _paint_face(self, painter: QPainter, size: float) -> None:
        """Render 60fps animated glossy eyes & expressive mouth in mascot coordinate space."""
        scale = size / 256.0
        spec = get_color_spec(self._dot_color)
        is_dark = bool(spec.get("dark"))
        ink = QColor(244, 245, 250, 255) if is_dark else QColor(26, 28, 36, 255)
        pupil_dark = QColor(26, 30, 42, 255)
        spec_white = QColor(255, 255, 255, 248)
        tongue_col = QColor(244, 146, 168, 255)

        meta = self._face_meta
        lx = (meta["left_eye"]["cx"] - 128.0) * scale
        ly = (meta["left_eye"]["cy"] - 128.0) * scale
        rx = (meta["right_eye"]["cx"] - 128.0) * scale
        ry = (meta["right_eye"]["cy"] - 128.0) * scale
        er = meta["left_eye"]["r"] * scale
        mx = (meta["mouth"]["cx"] - 128.0) * scale
        my = (meta["mouth"]["cy"] - 128.0) * scale

        # Smooth gaze travel (subtle inside cloud cheeks)
        gx = self._gaze_x * 4.4 * scale
        gy = self._gaze_y * 3.6 * scale

        is_happy = self._mood == "happy"
        is_paused = self._status == "paused"
        is_listening = self._status == "listening"
        is_speaking = self._status == "speaking"
        is_thinking = self._status == "thinking"

        # Eyes
        if is_happy:
            pen = QPen(ink, max(1.8, 5.8 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            for ex, ey in ((lx + gx * 0.35, ly + gy * 0.25), (rx + gx * 0.35, ry + gy * 0.25)):
                arc_rect = QRectF(ex - er * 0.92, ey - er * 0.72, er * 1.84, er * 1.65)
                painter.drawArc(arc_rect, 20 * 16, 140 * 16)
        elif is_paused:
            pen = QPen(ink, max(1.5, 4.8 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            for ex, ey in ((lx, ly), (rx, ry)):
                arc_rect = QRectF(ex - er * 0.85, ey - er * 0.3, er * 1.7, er * 1.15)
                painter.drawArc(arc_rect, 200 * 16, 140 * 16)
        elif self._blink_amount > 0.72:
            pen = QPen(ink, max(1.5, 5.0 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            for ex, ey in ((lx + gx * 0.4, ly + gy * 0.4), (rx + gx * 0.4, ry + gy * 0.4)):
                arc_rect = QRectF(ex - er * 0.9, ey - er * 0.15, er * 1.8, er * 0.9)
                painter.drawArc(arc_rect, 200 * 16, 140 * 16)
        else:
            open_y = max(0.2, 1.0 - self._blink_amount * 0.85)
            eye_scale = 1.10 if is_listening else (1.03 if is_speaking else 1.0)
            rx_eye = er * eye_scale
            ry_eye = er * eye_scale * open_y

            painter.setPen(Qt.PenStyle.NoPen)
            for ex_base, ey_base in ((lx, ly), (rx, ry)):
                ex = ex_base + gx
                ey = ey_base + gy
                painter.setBrush(ink)
                painter.drawEllipse(QPointF(ex, ey), rx_eye, ry_eye)

                if is_dark:
                    # Dark cloud: crisp inner pupil tracking gaze even further
                    painter.setBrush(pupil_dark)
                    painter.drawEllipse(
                        QPointF(ex + self._gaze_x * 2.1 * scale, ey + self._gaze_y * 1.8 * scale),
                        rx_eye * 0.48,
                        ry_eye * 0.48,
                    )
                    painter.setBrush(spec_white)
                    painter.drawEllipse(
                        QPointF(ex - rx_eye * 0.28, ey - ry_eye * 0.30),
                        max(1.0, rx_eye * 0.24),
                        max(0.8, ry_eye * 0.24),
                    )
                else:
                    # Glossy anime-style dual specular highlights
                    painter.setBrush(spec_white)
                    painter.drawEllipse(
                        QPointF(ex - rx_eye * 0.28 + gx * 0.18, ey - ry_eye * 0.32 + gy * 0.15),
                        max(1.0, rx_eye * 0.30),
                        max(0.7, ry_eye * 0.30),
                    )
                    if open_y > 0.48:
                        painter.setBrush(QColor(255, 255, 255, 185))
                        painter.drawEllipse(
                            QPointF(ex + rx_eye * 0.28, ey + ry_eye * 0.28),
                            max(0.7, rx_eye * 0.15),
                            max(0.6, ry_eye * 0.15),
                        )

        # Mouth
        mgx = gx * 0.42
        mgy = gy * 0.30
        mx_pos = mx + mgx
        my_pos = my + mgy
        mw = 26.0 * scale

        if is_happy:
            # Cute joyful open grin with soft pink tongue
            path = QPainterPath()
            path.moveTo(mx_pos - mw * 0.56, my_pos - 4.0 * scale)
            path.quadTo(mx_pos, my_pos + 16.0 * scale, mx_pos + mw * 0.56, my_pos - 4.0 * scale)
            path.quadTo(mx_pos, my_pos - 0.5 * scale, mx_pos - mw * 0.56, my_pos - 4.0 * scale)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink if not is_dark else QColor(28, 30, 42, 240))
            painter.drawPath(path)
            if is_dark:
                painter.setPen(QPen(ink, max(1.2, 2.2 * scale)))
                painter.drawPath(path)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tongue_col)
            painter.drawEllipse(QPointF(mx_pos, my_pos + 4.4 * scale), 6.2 * scale, 3.6 * scale)
        elif is_speaking:
            # Smooth lip-sync open talking mouth driven by audio_smooth + harmonic oscillation
            open_h = (5.0 + 9.0 * max(self._audio_smooth, abs(math.sin(self._phase * 12.0)) * 0.72)) * scale
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink if not is_dark else QColor(242, 244, 250, 235))
            painter.drawRoundedRect(
                QRectF(mx_pos - mw * 0.38, my_pos - open_h * 0.35, mw * 0.76, open_h),
                open_h * 0.48,
                open_h * 0.48,
            )
            if not is_dark and open_h > 7.5 * scale:
                painter.setBrush(tongue_col)
                painter.drawEllipse(QPointF(mx_pos, my_pos + open_h * 0.35), 5.0 * scale, 2.5 * scale)
        elif is_listening:
            # Attentive little 'o' mouth
            r_o = (4.6 + self._audio_smooth * 3.0) * scale
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            painter.drawEllipse(QPointF(mx_pos, my_pos + 1.0 * scale), r_o * 1.1, r_o)
        elif is_thinking:
            # Subtle curious tilted curve
            pen = QPen(ink, max(1.3, 3.8 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            wob = math.sin(self._phase * 2.2) * 1.4 * scale
            p_path = QPainterPath()
            p_path.moveTo(mx_pos - mw * 0.34, my_pos + 1.0 * scale)
            p_path.quadTo(mx_pos, my_pos - 1.5 * scale + wob, mx_pos + mw * 0.36, my_pos + 2.5 * scale)
            painter.drawPath(p_path)
        else:
            # Warm calm smile (idle / executing / paused)
            pen = QPen(ink, max(1.4, 4.0 * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            smile_depth = 8.8 * scale if not is_paused else 5.2 * scale
            arc_rect = QRectF(mx_pos - mw * 0.44, my_pos - 7.5 * scale, mw * 0.88, smile_depth * 2.0)
            painter.drawArc(arc_rect, 200 * 16, 140 * 16)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        eff_opacity = self._opacity * (0.76 if self._status == "paused" else 1.0)
        painter.setOpacity(eff_opacity)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        size = float(self._mascot_size)

        # State-driven 60fps organic mascot motion
        if self._status == "speaking":
            bob_y = -abs(math.sin(self._phase * 8.0)) * 5.2
            tilt_deg = math.sin(self._phase * 5.5) * 4.2
            scale_x = 1.0 + math.sin(self._phase * 8.0) * 0.035
            scale_y = 1.0 - math.sin(self._phase * 8.0) * 0.028 + self._audio_smooth * 0.045
        elif self._status == "listening":
            bob_y = math.sin(self._phase * 3.8) * 3.2 - self._audio_smooth * 2.8
            tilt_deg = math.sin(self._phase * 2.2) * 2.0
            boost = 1.0 + self._audio_smooth * 0.085
            scale_x = scale_y = boost
        elif self._status == "thinking":
            bob_y = math.sin(self._phase * 3.0) * 3.0
            tilt_deg = math.sin(self._phase * 3.2) * 7.0
            scale_x = scale_y = 1.0 + math.sin(self._phase * 3.0) * 0.025
        elif self._status == "executing":
            bob_y = math.sin(self._phase * 6.0) * 2.6
            tilt_deg = 3.5 + math.sin(self._phase * 6.0) * 2.0
            scale_x = scale_y = 1.03
        elif self._status == "paused":
            bob_y = 4.0
            tilt_deg = 0.0
            scale_x = scale_y = 0.96
        else:
            bob_y = math.sin(self._phase * 1.9) * 3.5
            tilt_deg = math.sin(self._phase * 1.1) * 1.8
            scale_x = scale_y = 1.0 + math.sin(self._phase * 1.9) * 0.018

        if self._hovered and self._status != "paused":
            scale_x *= 1.06
            scale_y *= 1.06

        accent_hex = get_color_spec(self._dot_color)["swatch"]
        accent_col = QColor(accent_hex if self._dot_color != "obsidian" else "#A78BFA")

        # 1. Soft floating ground shadow
        shadow_scale = max(0.75, 1.0 - (-bob_y) * 0.025)
        sh_w = size * 0.56 * shadow_scale
        sh_h = size * 0.14 * shadow_scale
        sh_y = cy + size * 0.44
        shadow_grad = QRadialGradient(cx, sh_y, sh_w / 2.0)
        shadow_grad.setColorAt(0.0, QColor(0, 0, 0, 95))
        shadow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow_grad)
        painter.drawEllipse(QPointF(cx, sh_y), sh_w / 2.0, sh_h / 2.0)

        # 2. Soundwave / status aura tinted smoothly to mascot color
        if self._recording:
            r = size * 0.54 + math.sin(self._phase * 5.2) * 3.5
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(239, 68, 68, 195), 2.2))
            painter.drawEllipse(QPointF(cx, cy + bob_y * 0.4), r, r)
        elif self._status == "listening":
            r = size * 0.52 + self._audio_smooth * 11.0 + math.sin(self._phase * 4.5) * 3.0
            halo = QRadialGradient(cx, cy + bob_y * 0.4, r)
            hc = QColor(accent_col)
            hc.setAlpha(int(min(130, 48 + self._audio_smooth * 80)))
            halo.setColorAt(0.55, hc)
            hc_zero = QColor(accent_col)
            hc_zero.setAlpha(0)
            halo.setColorAt(1.0, hc_zero)
            painter.setBrush(halo)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy + bob_y * 0.4), r, r)
        elif self._status == "speaking":
            wave = (self._phase * 2.4) % 1.0
            arc_c = QColor(accent_col)
            arc_c.setAlpha(int((1.0 - wave) * 180))
            arc_pen = QPen(arc_c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(arc_pen)
            pad = size * 0.46 + wave * 14.0
            arc_rect = QRectF(cx - pad, cy + bob_y * 0.5 - pad * 0.85, pad * 2.0, pad * 1.7)
            painter.drawArc(arc_rect, 150 * 16, 60 * 16)
            painter.drawArc(arc_rect, -30 * 16, 60 * 16)
        elif self._status == "executing":
            r = size * 0.54 + math.sin(self._phase * 5.0) * 2.0
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(52, 211, 153, 175), 2.1))
            painter.drawEllipse(QPointF(cx, cy + bob_y * 0.4), r, r)

        # 3. Draw tinted Cloud Mascot body + live animated eyes & mouth!
        painter.save()
        painter.translate(cx, cy + bob_y)
        painter.rotate(tilt_deg)
        painter.scale(scale_x, scale_y)

        if not self._pixmap.isNull():
            target_rect = QRectF(-size / 2.0, -size / 2.0, size, size)
            painter.drawPixmap(target_rect, self._pixmap, QRectF(self._pixmap.rect()))
        else:
            painter.setBrush(accent_col)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, 0), size * 0.38, size * 0.30)

        self._paint_face(painter, size)
        painter.restore()


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    mascot = CompanionMascot()
    mascot.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
