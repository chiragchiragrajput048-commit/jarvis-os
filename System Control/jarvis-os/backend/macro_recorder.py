"""Show Once, Repeat Forever — Local Voice Macro Recorder & Fast Replayer."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from screen_capture import get_primary_monitor_geometry

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent
MACROS_FILE = BACKEND_DIR / "macros.json"

MAX_STEPS = 80


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-zA-Z0-9\s\u0900-\u097F_-]", "", (name or "").lower())).strip()


class MacroStore:
    """Thread-safe local JSON storage for saved voice macros."""

    def __init__(self, path: Path = MACROS_FILE) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._macros: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self._path.exists():
                self._macros = []
                return
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                self._macros = data if isinstance(data, list) else []
            except Exception as exc:
                logger.warning("Could not read macros.json: %s", exc)
                self._macros = []

    def _save(self) -> None:
        try:
            self._path.write_text(json.dumps(self._macros, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.warning("Could not write macros.json: %s", exc)

    def list_macros(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "id": m["id"],
                    "name": m["name"],
                    "trigger": m.get("trigger", m["name"].lower()),
                    "step_count": len(m.get("steps", [])),
                    "created_at": m.get("created_at", 0),
                }
                for m in self._macros
            ]

    def save_macro(self, name: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        clean_name = (name or "").strip()
        with self._lock:
            if not clean_name:
                clean_name = f"Routine {len(self._macros) + 1}"
            norm = _norm_name(clean_name)
            # Replace existing macro with the same name for easy re-recording
            self._macros = [m for m in self._macros if _norm_name(m.get("name", "")) != norm]
            entry = {
                "id": f"mac_{uuid.uuid4().hex[:8]}",
                "name": clean_name,
                "trigger": norm,
                "steps": steps[:MAX_STEPS],
                "created_at": time.time(),
            }
            self._macros.insert(0, entry)
            self._save()
            return entry

    def find_macro(self, query: str) -> Optional[dict[str, Any]]:
        q = _norm_name(query)
        if not q:
            return None
        with self._lock:
            for m in self._macros:
                if _norm_name(m.get("name", "")) == q or _norm_name(m.get("trigger", "")) == q:
                    return m
            for m in self._macros:
                t = _norm_name(m.get("trigger", ""))
                if t and (t in q or q in t):
                    return m
        return None

    def delete_macro(self, macro_id_or_name: str) -> bool:
        target_norm = _norm_name(macro_id_or_name)
        with self._lock:
            before = len(self._macros)
            self._macros = [
                m
                for m in self._macros
                if m.get("id") != macro_id_or_name and _norm_name(m.get("name", "")) != target_norm
            ]
            if len(self._macros) != before:
                self._save()
                return True
        return False

    def rename_macro(self, macro_id: str, new_name: str) -> Optional[dict[str, Any]]:
        clean = (new_name or "").strip()
        if not clean:
            return None
        with self._lock:
            for m in self._macros:
                if m.get("id") == macro_id:
                    m["name"] = clean
                    m["trigger"] = _norm_name(clean)
                    self._save()
                    return {
                        "id": m["id"],
                        "name": m["name"],
                        "trigger": m["trigger"],
                        "step_count": len(m.get("steps", [])),
                        "created_at": m.get("created_at", 0),
                    }
        return None


class MacroRecorder:
    """Records user desktop actions locally using pynput only while explicitly recording."""

    def __init__(self, store: MacroStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._recording = False
        self._pending_name = ""
        self._steps: list[dict[str, Any]] = []
        self._text_buf: list[str] = []
        self._mods: set[str] = set()
        self._mouse_listener: Any = None
        self._key_listener: Any = None
        self._started_at = 0.0
        self._monitor = get_primary_monitor_geometry()

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    @property
    def step_count(self) -> int:
        with self._lock:
            return len(self._steps) + (1 if self._text_buf else 0)

    def start(self, name: str = "") -> bool:
        with self._lock:
            if self._recording:
                if name.strip():
                    self._pending_name = name.strip()
                return True
            self._recording = True
            self._pending_name = name.strip()
            self._steps = []
            self._text_buf = []
            self._mods = set()
            self._started_at = time.monotonic()
            self._monitor = get_primary_monitor_geometry()

        try:
            from pynput import keyboard, mouse

            def _flush_text() -> None:
                if self._text_buf:
                    combined = "".join(self._text_buf)
                    self._text_buf.clear()
                    if combined:
                        self._steps.append({"tool": "type_text", "args": {"text": combined, "press_enter": False}})

            def on_click(x: float, y: float, button: Any, pressed: bool) -> None:
                if not pressed:
                    return
                with self._lock:
                    if not self._recording or len(self._steps) >= MAX_STEPS:
                        return
                    # Ignore clicks during the first 350ms (clicking the Record button itself)
                    if time.monotonic() - self._started_at < 0.35:
                        return
                    _flush_text()
                    mon = self._monitor
                    nx = int(round(max(0.0, min(1000.0, ((x - mon.left) / max(1, mon.width - 1)) * 1000.0))))
                    ny = int(round(max(0.0, min(1000.0, ((y - mon.top) / max(1, mon.height - 1)) * 1000.0))))
                    btn_name = "right" if button == mouse.Button.right else "middle" if button == mouse.Button.middle else "left"
                    self._steps.append({
                        "tool": "click_at",
                        "args": {"x": nx, "y": ny, "button": btn_name, "clicks": 1},
                    })

            def _mod_name(key: Any) -> str:
                if key in {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}:
                    return "ctrl"
                if key in {keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr}:
                    return "alt"
                if key in {keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r}:
                    return "shift"
                if key in {keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r}:
                    return "win"
                return ""

            def on_press(key: Any) -> None:
                mod = _mod_name(key)
                with self._lock:
                    if not self._recording or len(self._steps) >= MAX_STEPS:
                        return
                    if mod:
                        self._mods.add(mod)
                        return
                    # Never record Esc (used for emergency stop / cancel)
                    if key == keyboard.Key.esc:
                        return
                    if key == keyboard.Key.space and not (self._mods & {"ctrl", "alt", "win"}):
                        self._text_buf.append(" ")
                        return
                    if key == keyboard.Key.backspace and not (self._mods & {"ctrl", "alt", "win"}):
                        if self._text_buf:
                            self._text_buf.pop()
                        else:
                            self._steps.append({"tool": "press_hotkey", "args": {"keys": ["backspace"]}})
                        return
                    if key == keyboard.Key.enter and not (self._mods & {"ctrl", "alt", "win"}):
                        if self._text_buf:
                            combined = "".join(self._text_buf)
                            self._text_buf.clear()
                            self._steps.append({"tool": "type_text", "args": {"text": combined, "press_enter": True}})
                        else:
                            self._steps.append({"tool": "press_hotkey", "args": {"keys": ["enter"]}})
                        return

                    # Chorded hotkey (ignore our own global hotkeys Ctrl+Shift+Space/X/R)
                    active_mods = sorted(self._mods & {"ctrl", "alt", "win"})
                    if active_mods or (self._mods & {"shift"} and hasattr(key, "name")):
                        key_name = getattr(key, "name", None) or getattr(key, "char", None)
                        if not key_name:
                            return
                        low_k = str(key_name).lower()
                        combo = sorted(self._mods) + [low_k]
                        if set(combo) in {
                            {"ctrl", "shift", "space"},
                            {"ctrl", "shift", "x"},
                            {"ctrl", "shift", "r"},
                        }:
                            return
                        _flush_text()
                        self._steps.append({"tool": "press_hotkey", "args": {"keys": combo}})
                        return

                    char = getattr(key, "char", None)
                    if char and len(char) == 1 and ord(char) >= 32:
                        self._text_buf.append(char)
                        return
                    if hasattr(key, "name") and key.name in {
                        "tab", "up", "down", "left", "right", "delete", "home", "end", "page_up", "page_down"
                    }:
                        _flush_text()
                        self._steps.append({"tool": "press_hotkey", "args": {"keys": [key.name.replace("_", "")]}})

            def on_release(key: Any) -> None:
                mod = _mod_name(key)
                if mod:
                    with self._lock:
                        self._mods.discard(mod)

            self._mouse_listener = mouse.Listener(on_click=on_click, daemon=True)
            self._key_listener = keyboard.Listener(on_press=on_press, on_release=on_release, daemon=True)
            self._mouse_listener.start()
            self._key_listener.start()
            logger.info("Macro recording started (name=%r)", self._pending_name)
            return True
        except Exception as exc:
            logger.warning("Could not start macro recorder: %s", exc)
            with self._lock:
                self._recording = False
            return False

    def stop_and_save(self, override_name: str = "") -> Optional[dict[str, Any]]:
        with self._lock:
            if not self._recording:
                return None
            self._recording = False
            if self._text_buf:
                combined = "".join(self._text_buf)
                self._text_buf.clear()
                if combined:
                    self._steps.append({"tool": "type_text", "args": {"text": combined, "press_enter": False}})
            steps = list(self._steps)
            self._steps = []
            name = (override_name or self._pending_name or "").strip()
            self._pending_name = ""
            ml = self._mouse_listener
            kl = self._key_listener
            self._mouse_listener = None
            self._key_listener = None

        for listener in (ml, kl):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass

        if not steps:
            return None
        saved = self.store.save_macro(name, steps)
        logger.info("Saved macro %r with %d steps", saved["name"], len(steps))
        return saved

    def cancel(self) -> None:
        with self._lock:
            self._recording = False
            self._steps = []
            self._text_buf = []
            self._pending_name = ""
            ml = self._mouse_listener
            kl = self._key_listener
            self._mouse_listener = None
            self._key_listener = None
        for listener in (ml, kl):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass


async def replay_macro(
    macro: dict[str, Any],
    *,
    on_tool_call: Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]],
    is_cancelled: Callable[[], bool],
) -> tuple[int, bool]:
    """Replay saved macro steps swiftly (~2s target) respecting emergency stop."""
    steps = macro.get("steps", []) or []
    executed = 0
    for idx, step in enumerate(steps):
        if is_cancelled():
            return executed, True
        tool = str(step.get("tool", ""))
        args = dict(step.get("args", {}) or {})
        if not tool:
            continue
        await on_tool_call(f"macro_{macro['id']}_{idx}", tool, args)
        executed += 1
        # Crisp pacing so Start/app launches settle cleanly without dragging
        delay = 0.28 if (tool == "press_hotkey" and args.get("keys") == ["enter"]) else 0.14
        if tool == "type_text" and args.get("press_enter"):
            delay = 0.45
        await asyncio.sleep(delay)
    return executed, False
