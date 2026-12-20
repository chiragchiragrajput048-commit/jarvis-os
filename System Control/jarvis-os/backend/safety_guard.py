"""Safety guardrails: global Escx2 kill-switch and human-in-the-loop confirmation gate."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, Optional

logger = logging.getLogger(__name__)

# Normalized hotkey sets considered destructive / sensitive when require_confirmation is ON
SENSITIVE_HOTKEYS: set[frozenset[str]] = {
    frozenset({"alt", "f4"}),
    frozenset({"ctrl", "q"}),
    frozenset({"command", "q"}),
    frozenset({"cmd", "q"}),
    frozenset({"ctrl", "shift", "delete"}),
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"shift", "delete"}),
    frozenset({"win", "l"}),
    frozenset({"super", "l"}),
    frozenset({"command", "ctrl", "q"}),
    frozenset({"ctrl", "shift", "q"}),
}

DESTRUCTIVE_TEXT_PATTERNS = [
    re.compile(r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+", re.IGNORECASE),
    re.compile(r"\bremove-item\b.*-recurse", re.IGNORECASE),
    re.compile(r"\bdel\s+/[sqf]", re.IGNORECASE),
    re.compile(r"\brmdir\s+/s", re.IGNORECASE),
    re.compile(r"\bformat\s+[a-zA-Z]:", re.IGNORECASE),
    re.compile(r"\bshutdown\b|\breboot\b|\bstop-computer\b", re.IGNORECASE),
    re.compile(r"\bdrop\s+database\b|\bdrop\s+table\b", re.IGNORECASE),
    re.compile(r"\bgit\s+push\s+.*--force", re.IGNORECASE),
]


def classify_action(
    tool_name: str,
    args: dict[str, Any],
    require_confirmation: bool = True,
) -> tuple[bool, str, str]:
    """Return (needs_confirmation, risk_level, reason) for a requested PC action."""
    if tool_name == "run_shell_command":
        return (
            True,
            "high",
            "Shell commands are always gated behind explicit approval before execution.",
        )

    if tool_name == "organize_folder":
        target = str(args.get("target", "desktop")).title()
        return (
            True,
            "medium",
            f"This will move loose files in {target} into category folders (Undo is available anytime).",
        )

    if not require_confirmation:
        return (False, "low", "")

    if tool_name == "press_hotkey":
        raw_keys = args.get("keys", []) or []
        norm = frozenset(str(k).strip().lower() for k in raw_keys if str(k).strip())
        if norm in SENSITIVE_HOTKEYS:
            combo = " + ".join(str(k).title() for k in raw_keys)
            return (
                True,
                "medium",
                f"Hotkey {combo} can close apps, lock the screen, or permanently delete items.",
            )

    if tool_name == "type_text" and bool(args.get("press_enter", False)):
        text = str(args.get("text", ""))
        for pattern in DESTRUCTIVE_TEXT_PATTERNS:
            if pattern.search(text):
                return (
                    True,
                    "high",
                    "This text looks like a potentially destructive command and will press Enter.",
                )

    return (False, "low", "")


@dataclass
class ConfirmationDecision:
    approved: bool
    source: str = "ui"  # "ui" | "voice" | "cancelled" | "timeout"
    confirmation_id: str = ""


@dataclass
class PendingConfirmation:
    confirmation_id: str
    tool_name: str
    args: dict[str, Any]
    summary: str
    risk: str
    reason: str
    created_at: float = field(default_factory=time.time)
    future: asyncio.Future[ConfirmationDecision] = field(repr=False, default=None)  # type: ignore[assignment]

    def to_payload(self) -> dict[str, Any]:
        return {
            "id": self.confirmation_id,
            "tool_name": self.tool_name,
            "args": self.args,
            "summary": self.summary,
            "risk": self.risk,
            "reason": self.reason,
            "created_at": self.created_at,
        }


class ConfirmationGate:
    """Manages pending Approve/Deny confirmation requests (clickable in UI or answerable by voice)."""

    def __init__(self) -> None:
        self._pending: dict[str, PendingConfirmation] = {}

    @property
    def has_pending(self) -> bool:
        return bool(self._pending)

    def get_latest(self) -> Optional[PendingConfirmation]:
        if not self._pending:
            return None
        return max(self._pending.values(), key=lambda p: p.created_at)

    async def request(
        self,
        *,
        tool_name: str,
        args: dict[str, Any],
        summary: str,
        risk: str,
        reason: str,
        notify: Callable[[dict[str, Any]], Coroutine[Any, Any, None]],
        timeout: float = 120.0,
    ) -> ConfirmationDecision:
        loop = asyncio.get_running_loop()
        cid = f"confirm_{uuid.uuid4().hex[:10]}"
        fut: asyncio.Future[ConfirmationDecision] = loop.create_future()
        item = PendingConfirmation(
            confirmation_id=cid,
            tool_name=tool_name,
            args=args,
            summary=summary,
            risk=risk,
            reason=reason,
            future=fut,
        )
        self._pending[cid] = item

        try:
            await notify(item.to_payload())
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            return ConfirmationDecision(approved=False, source="timeout", confirmation_id=cid)
        except asyncio.CancelledError:
            return ConfirmationDecision(approved=False, source="cancelled", confirmation_id=cid)
        finally:
            self._pending.pop(cid, None)

    def resolve(self, confirmation_id: str, approved: bool, source: str = "ui") -> Optional[PendingConfirmation]:
        item = self._pending.get(confirmation_id)
        if item is None:
            return None
        if not item.future.done():
            item.future.set_result(
                ConfirmationDecision(approved=approved, source=source, confirmation_id=item.confirmation_id)
            )
        return item

    def resolve_latest(self, approved: bool, source: str = "voice") -> Optional[PendingConfirmation]:
        item = self.get_latest()
        if item is None:
            return None
        return self.resolve(item.confirmation_id, approved=approved, source=source)

    def cancel_all(self) -> int:
        count = 0
        for item in list(self._pending.values()):
            if not item.future.done():
                item.future.set_result(
                    ConfirmationDecision(approved=False, source="cancelled", confirmation_id=item.confirmation_id)
                )
                count += 1
        self._pending.clear()
        return count


KillSwitchCallback = Callable[[str], None]


class GlobalKillSwitch:
    """Global Esc x2 kill-switch and Ctrl/Cmd+Shift+Space voice toggle via pynput."""

    def __init__(self, double_tap_window: float = 1.0) -> None:
        self._window = double_tap_window
        self._lock = threading.Lock()
        self._listener: Any = None
        self._callback: Optional[KillSwitchCallback] = None
        self._toggle_voice_cb: Optional[Callable[[], None]] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._last_esc_time = 0.0
        self._esc_held = False
        self._pressed_keys: set[str] = set()
        self._voice_combo_fired = False
        self.active = False

    def start(
        self,
        loop: asyncio.AbstractEventLoop,
        callback: KillSwitchCallback,
        on_toggle_voice: Optional[Callable[[], None]] = None,
        on_circle_ask: Optional[Callable[[], None]] = None,
        on_toggle_record: Optional[Callable[[], None]] = None,
    ) -> bool:
        """Start listening globally for Esc x2, Ctrl/Cmd+Shift+Space, Ctrl/Cmd+Shift+X, and Ctrl/Cmd+Shift+R."""
        with self._lock:
            self._loop = loop
            self._callback = callback
            self._toggle_voice_cb = on_toggle_voice
            self._circle_cb = on_circle_ask
            self._record_cb = on_toggle_record
            if self._listener is not None:
                return self.active

        try:
            from pynput import keyboard

            def _key_tag(key: Any) -> str:
                if key in {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}:
                    return "ctrl"
                if key in {keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r}:
                    return "cmd"
                if key in {keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r}:
                    return "shift"
                if key == keyboard.Key.space:
                    return "space"
                if key == keyboard.Key.esc:
                    return "esc"
                char = getattr(key, "char", None)
                if char:
                    # Handle Windows Ctrl+letter control codes (\x18 = Ctrl+X, \x12 = Ctrl+R)
                    if char == "\x18" or char.lower() == "x":
                        return "x"
                    if char == "\x12" or char.lower() == "r":
                        return "r"
                return ""

            def on_press(key: Any) -> None:
                tag = _key_tag(key)
                if not tag:
                    return
                kill_cb = None
                voice_cb = None
                circle_cb = None
                record_cb = None
                ev_loop = None

                with self._lock:
                    self._pressed_keys.add(tag)

                    has_mod = ("ctrl" in self._pressed_keys) or ("cmd" in self._pressed_keys)
                    if has_mod and "shift" in self._pressed_keys:
                        if "space" in self._pressed_keys and not self._voice_combo_fired:
                            self._voice_combo_fired = True
                            voice_cb = self._toggle_voice_cb
                            ev_loop = self._loop
                        elif "x" in self._pressed_keys and not getattr(self, "_circle_fired", False):
                            self._circle_fired = True
                            circle_cb = self._circle_cb
                            ev_loop = self._loop
                        elif "r" in self._pressed_keys and not getattr(self, "_record_fired", False):
                            self._record_fired = True
                            record_cb = self._record_cb
                            ev_loop = self._loop

                    if tag == "esc" and not self._esc_held:
                        self._esc_held = True
                        now = time.monotonic()
                        if 0 < (now - self._last_esc_time) <= self._window:
                            self._last_esc_time = 0.0
                            kill_cb = self._callback
                            ev_loop = self._loop
                        else:
                            self._last_esc_time = now

                if kill_cb is not None and ev_loop is not None and not ev_loop.is_closed():
                    logger.warning("Global Esc x2 kill-switch triggered!")
                    ev_loop.call_soon_threadsafe(kill_cb, "escape_double_tap")
                elif voice_cb is not None and ev_loop is not None and not ev_loop.is_closed():
                    ev_loop.call_soon_threadsafe(voice_cb)
                elif circle_cb is not None and ev_loop is not None and not ev_loop.is_closed():
                    ev_loop.call_soon_threadsafe(circle_cb)
                elif record_cb is not None and ev_loop is not None and not ev_loop.is_closed():
                    ev_loop.call_soon_threadsafe(record_cb)

            def on_release(key: Any) -> None:
                tag = _key_tag(key)
                if not tag:
                    return
                with self._lock:
                    self._pressed_keys.discard(tag)
                    if tag == "esc":
                        self._esc_held = False
                    if tag in {"space", "shift", "ctrl", "cmd"}:
                        self._voice_combo_fired = False
                    if tag in {"x", "shift", "ctrl", "cmd"}:
                        self._circle_fired = False
                    if tag in {"r", "shift", "ctrl", "cmd"}:
                        self._record_fired = False

            listener = keyboard.Listener(on_press=on_press, on_release=on_release, daemon=True)
            listener.start()
            with self._lock:
                self._listener = listener
                self.active = True
            logger.info("Global hotkeys armed (Escx2, Ctrl+Shift+Space, Ctrl+Shift+X, Ctrl+Shift+R)")
            return True
        except Exception as exc:
            logger.warning("Global keyboard hooks unavailable on this environment: %s", exc)
            with self._lock:
                self.active = False
            return False

    def stop(self) -> None:
        with self._lock:
            listener = self._listener
            self._listener = None
            self.active = False
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
