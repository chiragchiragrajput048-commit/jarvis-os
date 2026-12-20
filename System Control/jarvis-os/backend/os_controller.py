"""Cross-platform, DPI-aware PC control engine for JarvisOS."""

from __future__ import annotations

import asyncio
import ctypes
import functools
import logging
import os
import platform
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from screen_capture import MonitorGeometry, enable_dpi_awareness, get_primary_monitor_geometry

logger = logging.getLogger(__name__)

OS_NAME = platform.system().lower()  # "windows" | "darwin" | "linux"

# Curated cross-platform app aliases (no shell=True used anywhere)
WINDOWS_APP_ALIASES: dict[str, list[str]] = {
    "chrome": ["chrome.exe", "google chrome"],
    "google chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "microsoft edge": ["msedge.exe"],
    "firefox": ["firefox.exe"],
    "vscode": ["code.cmd", "code.exe", "code"],
    "vs code": ["code.cmd", "code.exe", "code"],
    "visual studio code": ["code.cmd", "code.exe", "code"],
    "code": ["code.cmd", "code.exe", "code"],
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "files": ["explorer.exe"],
    "terminal": ["wt.exe", "powershell.exe"],
    "windows terminal": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "paint": ["mspaint.exe"],
    "task manager": ["taskmgr.exe"],
    "settings": ["ms-settings:"],
    "spotify": ["spotify.exe"],
    "discord": ["discord.exe"],
    "slack": ["slack.exe"],
    "notion": ["notion.exe"],
    "obsidian": ["obsidian.exe"],
    "word": ["winword.exe"],
    "excel": ["excel.exe"],
    "powerpoint": ["powerpnt.exe"],
}

WINDOWS_COMMON_PATHS: dict[str, list[str]] = {
    "chrome.exe": [
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "msedge.exe": [
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
    "firefox.exe": [
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
    ],
    "code.exe": [
        r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
        r"%ProgramFiles%\Microsoft VS Code\Code.exe",
    ],
    "spotify.exe": [
        r"%AppData%\Spotify\Spotify.exe",
    ],
}

MACOS_APP_ALIASES: dict[str, str] = {
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "edge": "Microsoft Edge",
    "firefox": "Firefox",
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "terminal": "Terminal",
    "finder": "Finder",
    "files": "Finder",
    "calculator": "Calculator",
    "calc": "Calculator",
    "notes": "Notes",
    "settings": "System Settings",
    "system preferences": "System Settings",
    "spotify": "Spotify",
    "discord": "Discord",
    "slack": "Slack",
    "notion": "Notion",
    "obsidian": "Obsidian",
}

LINUX_APP_ALIASES: dict[str, list[str]] = {
    "chrome": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
    "google chrome": ["google-chrome", "google-chrome-stable", "chromium"],
    "firefox": ["firefox"],
    "vscode": ["code"],
    "vs code": ["code"],
    "code": ["code"],
    "terminal": ["gnome-terminal", "konsole", "xfce4-terminal", "alacritty", "kitty", "x-terminal-emulator"],
    "files": ["nautilus", "dolphin", "thunar", "nemo", "xdg-open"],
    "file explorer": ["nautilus", "dolphin", "thunar", "nemo"],
    "calculator": ["gnome-calculator", "kcalc", "galculator"],
    "calc": ["gnome-calculator", "kcalc"],
    "notepad": ["gedit", "kate", "mousepad", "xed"],
    "spotify": ["spotify"],
    "discord": ["discord"],
    "slack": ["slack"],
    "settings": ["gnome-control-center", "systemsettings"],
}

KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "ctl": "ctrl",
    "option": "alt",
    "esc": "escape",
    "return": "enter",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "spacebar": "space",
    " ": "space",
}


def normalize_key(key: str) -> str:
    cleaned = str(key).strip().lower()
    if cleaned in KEY_ALIASES:
        return KEY_ALIASES[cleaned]
    if cleaned in {"win", "windows", "super", "meta", "cmd", "command"}:
        if OS_NAME == "darwin":
            return "command"
        if OS_NAME == "windows":
            return "win"
        return "super"
    return cleaned


def _get_active_window_title() -> str:
    try:
        if OS_NAME == "windows":
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ""
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value
        if OS_NAME == "darwin":
            script = (
                'tell application "System Events" to get name of first application process whose frontmost is true'
            )
            res = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=2,
            )
            return res.stdout.strip()
        if OS_NAME == "linux":
            if shutil.which("xdotool"):
                res = subprocess.run(
                    ["xdotool", "getactivewindow", "getwindowname"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if res.returncode == 0:
                    return res.stdout.strip()
    except Exception:
        logger.debug("Could not read active window title", exc_info=True)
    return ""


def _clamp_int(val: float, low: int, high: int) -> int:
    return max(low, min(high, int(round(val))))


def format_action_summary(tool_name: str, args: dict[str, Any]) -> str:
    """Create a concise, human-readable label for Action Cards in the UI."""
    if tool_name == "click_at":
        btn = args.get("button", "left")
        clicks = int(args.get("clicks", 1) or 1)
        verb = "Double-clicked" if clicks == 2 else "Triple-clicked" if clicks >= 3 else "Clicked"
        prefix = f"{verb} ({btn})" if btn != "left" else verb
        return f"{prefix} at (x: {args.get('x', 0)}, y: {args.get('y', 0)})"
    if tool_name == "move_mouse":
        return f"Moved cursor to (x: {args.get('x', 0)}, y: {args.get('y', 0)})"
    if tool_name == "drag_mouse":
        return (
            f"Dragged ({args.get('start_x', 0)}, {args.get('start_y', 0)}) → "
            f"({args.get('end_x', 0)}, {args.get('end_y', 0)})"
        )
    if tool_name == "type_text":
        txt = str(args.get("text", ""))
        preview = txt if len(txt) <= 44 else txt[:41] + "..."
        suffix = " + Enter" if args.get("press_enter") else ""
        return f'Typed "{preview}"{suffix}'
    if tool_name == "press_hotkey":
        keys = args.get("keys", []) or []
        combo = " + ".join(str(k).upper() if len(str(k)) <= 2 else str(k).title() for k in keys)
        return f"Pressed {combo}"
    if tool_name == "scroll_screen":
        direction = str(args.get("direction", "down")).lower()
        amount = args.get("amount", 3)
        return f"Scrolled {direction} ({amount})"
    if tool_name == "open_application":
        return f"Opened {args.get('app_name', 'application')}"
    if tool_name == "open_url":
        return f"Opened URL {args.get('url', '')}"
    if tool_name == "read_clipboard":
        return "Read clipboard"
    if tool_name == "write_clipboard":
        txt = str(args.get("text", ""))
        preview = txt if len(txt) <= 36 else txt[:33] + "..."
        return f'Copied "{preview}" to clipboard'
    if tool_name == "get_system_info":
        return "Checked system info"
    if tool_name == "run_shell_command":
        cmd = str(args.get("command", ""))
        preview = cmd if len(cmd) <= 48 else cmd[:45] + "..."
        return f"Run shell: {preview}"
    if tool_name == "respond_to_confirmation":
        return "Approve pending action" if args.get("approved") else "Deny pending action"
    if tool_name == "list_monitors":
        return "Listed connected monitors"
    if tool_name == "open_browser_grid":
        layout = args.get("layout", "2x2")
        mon = args.get("monitor", "primary")
        browser = str(args.get("browser", "chrome")).title()
        prof = f" ({args['profile']})" if args.get("profile") else ""
        return f"Opened {browser}{prof} {layout} grid on {mon}"
    if tool_name == "list_browser_profiles":
        return f"Checked {str(args.get('browser', 'chrome')).title()} profiles"
    if tool_name == "open_url_in_slot":
        return f"Opened {args.get('url', '')} in {args.get('slot', 'slot')}"
    if tool_name == "focus_slot":
        return f"Focused {args.get('slot', 'slot')} window"
    if tool_name == "close_windows":
        return f"Closed windows ({args.get('target', 'managed_grid')})"
    if tool_name == "list_drives":
        return "Listed drives & SSDs"
    if tool_name == "open_folder":
        drv = f" ({args['drive_name']})" if args.get("drive_name") else ""
        return f"Opened folder {args.get('folder_name', '')}{drv}"
    if tool_name == "play_local_video":
        return f"Played local video {args.get('video_name') or args.get('folder_name') or ''}".strip()
    if tool_name == "close_media_player":
        return "Closed media player"
    if tool_name == "play_youtube":
        parts = [f"YouTube: {args.get('query', '')}"]
        if args.get("seek_percent") is not None:
            parts.append(f"{int(round(float(args['seek_percent'])))}%")
        if args.get("mute"):
            parts.append("muted")
        return " · ".join(parts)
    if tool_name == "control_media":
        val = f" {args['value']}" if args.get("value") is not None else ""
        return f"Media: {args.get('action', '')}{val}"
    if tool_name == "clipboard_history":
        return "Viewed clipboard history"
    if tool_name == "paste_from_history":
        return f"Pasted clipboard item #{args.get('index', 1)}"
    if tool_name == "start_focus_mode":
        return f"Started Focus Mode ({args.get('minutes', 25)} min)"
    if tool_name == "stop_focus_mode":
        return "Stopped Focus Mode"
    if tool_name == "organize_folder":
        return f"Organized {str(args.get('target', 'desktop')).title()}"
    if tool_name == "undo_organize":
        return "Undid last folder organize"
    if tool_name == "daily_briefing":
        return "Checked PC Pulse & Daily Briefing"
    if tool_name == "rewrite_selection":
        return f"Rewrote selection ({args.get('instruction', 'translate')[:28]})"
    return tool_name.replace("_", " ").title()


def format_dot_caption(tool_name: str, args: dict[str, Any]) -> str:
    """Ultra-short micro-status caption for the Floating Companion Dot pill."""
    if tool_name == "open_browser_grid":
        layout = str(args.get("layout", "2x2"))
        count = 4 if layout == "2x2" else 2 if layout in {"1x2", "2x1"} else 1
        mon = str(args.get("monitor", "primary")).upper() if str(args.get("monitor", "")).lower() == "4k" else "Grid"
        return f"{mon} · {count} window{'s' if count > 1 else ''}"
    if tool_name == "open_url_in_slot":
        slot = str(args.get("slot", "")).replace("_", " ").title()
        url = str(args.get("url", "")).replace("https://", "").replace("http://", "").replace("www.", "").split("/")[0]
        return f"{slot} · {url[:18]}"
    if tool_name == "close_windows":
        return "Closing windows..."
    if tool_name == "open_folder":
        if args.get("drive_name"):
            return f"{args['drive_name']} → {args.get('folder_name', '')}"
        return f"Folder · {args.get('folder_name', '')}"
    if tool_name == "play_local_video":
        return "Local video · Full" if args.get("fullscreen", True) else "Local video"
    if tool_name == "close_media_player":
        return "Player closed"
    if tool_name == "play_youtube":
        bits = ["YouTube"]
        if args.get("seek_percent") is not None:
            bits.append(f"{int(round(float(args['seek_percent'])))}%")
        if args.get("mute"):
            bits.append("Muted")
        return " · ".join(bits)
    if tool_name == "control_media":
        act = str(args.get("action", "")).replace("_", " ").title()
        if args.get("action") == "seek_percent" and args.get("value") is not None:
            return f"Seek · {int(round(float(args['value'])))}%"
        return act
    if tool_name == "list_monitors":
        return "Scanning displays"
    if tool_name == "list_drives":
        return "Scanning drives"
    if tool_name == "clipboard_history":
        return "Clipboard memory"
    if tool_name == "paste_from_history":
        return f"Paste #{args.get('index', 1)}"
    if tool_name == "start_focus_mode":
        return f"Focus · {args.get('minutes', 25)}m"
    if tool_name == "stop_focus_mode":
        return "Focus stopped"
    if tool_name == "organize_folder":
        return f"Organizing {str(args.get('target', 'desktop')).title()}"
    if tool_name == "undo_organize":
        return "Undoing organize"
    if tool_name == "daily_briefing":
        return "PC Pulse"
    if tool_name == "rewrite_selection":
        return "Rewriting text..."
    return format_action_summary(tool_name, args)[:32]


class OSController:
    """Serialized, non-blocking PC automation controller running on a dedicated worker thread."""

    def __init__(
        self,
        get_mouse_duration: Callable[[], float],
        on_failsafe: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._get_mouse_duration = get_mouse_duration
        self._on_failsafe = on_failsafe
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-os")
        self._pyautogui: Any = None
        self._pyperclip: Any = None
        self._monitor: MonitorGeometry = get_primary_monitor_geometry()
        self._init_lock = asyncio.Lock()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def refresh_monitor(self) -> MonitorGeometry:
        self._monitor = get_primary_monitor_geometry()
        return self._monitor

    def _load_pyautogui(self) -> Any:
        enable_dpi_awareness()
        if self._pyautogui is None:
            import pyautogui

            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.02
            self._pyautogui = pyautogui
        return self._pyautogui

    def _load_pyperclip(self) -> Any:
        if self._pyperclip is None:
            import pyperclip

            self._pyperclip = pyperclip
        return self._pyperclip

    def _norm_to_pixel(self, x: float, y: float) -> tuple[int, int]:
        mon = get_primary_monitor_geometry()
        self._monitor = mon
        nx = max(0.0, min(1000.0, float(x)))
        ny = max(0.0, min(1000.0, float(y)))
        px = mon.left + _clamp_int((nx / 1000.0) * max(1, mon.width - 1), 1, max(1, mon.width - 2))
        py = mon.top + _clamp_int((ny / 1000.0) * max(1, mon.height - 1), 1, max(1, mon.height - 2))
        return px, py

    async def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a tool call to the dedicated OS worker thread."""
        loop = asyncio.get_running_loop()
        handler = getattr(self, f"_tool_{tool_name}", None)
        if handler is None:
            return {"ok": False, "error": f"Unknown tool: {tool_name}"}

        fn = functools.partial(self._run_guarded, handler, args)
        return await loop.run_in_executor(self._executor, fn)

    def _run_guarded(self, handler: Callable[..., dict[str, Any]], args: dict[str, Any]) -> dict[str, Any]:
        try:
            return handler(**args)
        except Exception as exc:
            # Check for pyautogui.FailSafeException without hard top-level import
            if exc.__class__.__name__ == "FailSafeException":
                logger.warning("pyautogui corner failsafe triggered!")
                if self._on_failsafe is not None:
                    self._on_failsafe("mouse_failsafe")
                return {
                    "ok": False,
                    "error": "Emergency fail-safe triggered (mouse moved to top-left corner).",
                    "cancelled": True,
                }
            logger.exception("OS tool execution error in %s", handler.__name__)
            return {"ok": False, "error": str(exc)}

    def _tool_click_at(
        self,
        x: float,
        y: float,
        button: str = "left",
        clicks: int = 1,
    ) -> dict[str, Any]:
        pag = self._load_pyautogui()
        btn = str(button).strip().lower()
        if btn not in {"left", "right", "middle"}:
            return {"ok": False, "error": f"Unsupported mouse button: {button}"}
        click_count = max(1, min(3, int(clicks)))
        px, py = self._norm_to_pixel(x, y)
        dur = self._get_mouse_duration()
        pag.moveTo(px, py, duration=dur)
        pag.click(x=px, y=py, clicks=click_count, interval=0.06, button=btn)
        return {
            "ok": True,
            "normalized": {"x": round(float(x), 1), "y": round(float(y), 1)},
            "pixel": {"x": px, "y": py},
            "button": btn,
            "clicks": click_count,
        }

    def _tool_move_mouse(self, x: float, y: float) -> dict[str, Any]:
        pag = self._load_pyautogui()
        px, py = self._norm_to_pixel(x, y)
        pag.moveTo(px, py, duration=self._get_mouse_duration())
        return {
            "ok": True,
            "normalized": {"x": round(float(x), 1), "y": round(float(y), 1)},
            "pixel": {"x": px, "y": py},
        }

    def _tool_drag_mouse(
        self,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
    ) -> dict[str, Any]:
        pag = self._load_pyautogui()
        sx, sy = self._norm_to_pixel(start_x, start_y)
        ex, ey = self._norm_to_pixel(end_x, end_y)
        dur = max(0.2, self._get_mouse_duration() * 1.6)
        pag.moveTo(sx, sy, duration=self._get_mouse_duration())
        pag.dragTo(ex, ey, duration=dur, button="left")
        return {
            "ok": True,
            "start_pixel": {"x": sx, "y": sy},
            "end_pixel": {"x": ex, "y": ey},
        }

    def _tool_type_text(self, text: str, press_enter: bool = False) -> dict[str, Any]:
        pag = self._load_pyautogui()
        value = str(text)
        use_clipboard = any(ord(ch) > 127 or ch == "\n" or ch == "\r" for ch in value)

        if use_clipboard:
            clip = self._load_pyperclip()
            previous: Optional[str] = None
            try:
                previous = clip.paste()
            except Exception:
                previous = None

            clip.copy(value)
            paste_mod = "command" if OS_NAME == "darwin" else "ctrl"
            time.sleep(0.05)
            pag.hotkey(paste_mod, "v")
            time.sleep(0.08)

            if previous is not None:
                try:
                    clip.copy(previous)
                except Exception:
                    pass
            method = "clipboard_unicode"
        else:
            pag.write(value, interval=0.008)
            method = "keyboard"

        if press_enter:
            time.sleep(0.03)
            pag.press("enter")

        return {
            "ok": True,
            "length": len(value),
            "press_enter": bool(press_enter),
            "method": method,
        }

    def _tool_press_hotkey(self, keys: list[str]) -> dict[str, Any]:
        pag = self._load_pyautogui()
        if not keys or not isinstance(keys, list):
            return {"ok": False, "error": "keys must be a non-empty list of key names"}
        normalized = [normalize_key(k) for k in keys if str(k).strip()]
        if not normalized:
            return {"ok": False, "error": "No valid keys provided"}
        if len(normalized) == 1:
            pag.press(normalized[0])
        else:
            pag.hotkey(*normalized, interval=0.04)
        return {"ok": True, "keys": normalized}

    def _tool_scroll_screen(self, direction: str, amount: int = 3) -> dict[str, Any]:
        pag = self._load_pyautogui()
        dir_norm = str(direction).strip().lower()
        steps = max(1, min(30, int(amount)))
        # Convert intuitive scroll "notches" into platform-balanced scroll units
        units = steps * (120 if OS_NAME == "windows" else 4)

        if dir_norm == "up":
            pag.scroll(units)
        elif dir_norm == "down":
            pag.scroll(-units)
        elif dir_norm == "left":
            pag.hscroll(-units)
        elif dir_norm == "right":
            pag.hscroll(units)
        else:
            return {"ok": False, "error": f"Invalid direction '{direction}'. Use up/down/left/right."}

        return {"ok": True, "direction": dir_norm, "amount": steps}

    def _tool_open_application(self, app_name: str) -> dict[str, Any]:
        raw = str(app_name).strip()
        if not raw:
            return {"ok": False, "error": "app_name cannot be empty"}
        key = raw.lower()

        if OS_NAME == "windows":
            candidates = WINDOWS_APP_ALIASES.get(key, [raw, f"{raw}.exe"])
            for cand in candidates:
                if cand.startswith("ms-settings:") and hasattr(os, "startfile"):
                    os.startfile(cand)  # type: ignore[attr-defined]
                    return {"ok": True, "app_name": raw, "launched": cand}
                found = shutil.which(cand)
                if found:
                    kwargs: dict[str, Any] = {"close_fds": True}
                    if cand.lower() in {"cmd.exe", "powershell.exe", "pwsh.exe"}:
                        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
                    subprocess.Popen([found], **kwargs)
                    return {"ok": True, "app_name": raw, "launched": found}
                for path_tmpl in WINDOWS_COMMON_PATHS.get(cand.lower(), []):
                    expanded = os.path.expandvars(path_tmpl)
                    if os.path.isfile(expanded):
                        subprocess.Popen([expanded], close_fds=True)
                        return {"ok": True, "app_name": raw, "launched": expanded}
            return {
                "ok": False,
                "error": f"Could not locate '{raw}'. Try opening it via Start Menu (press win key + type name).",
            }

        if OS_NAME == "darwin":
            target = MACOS_APP_ALIASES.get(key, raw)
            res = subprocess.run(["open", "-a", target], capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                return {"ok": True, "app_name": raw, "launched": target}
            return {"ok": False, "error": res.stderr.strip() or f"Could not open '{target}'"}

        # Linux
        candidates = LINUX_APP_ALIASES.get(key, [raw, key])
        for cand in candidates:
            found = shutil.which(cand)
            if found:
                subprocess.Popen([found], start_new_session=True)
                return {"ok": True, "app_name": raw, "launched": found}
        return {"ok": False, "error": f"Could not find executable for '{raw}' on Linux."}

    def _tool_open_url(self, url: str) -> dict[str, Any]:
        raw = str(url).strip()
        if not raw:
            return {"ok": False, "error": "URL cannot be empty"}
        if "://" not in raw:
            raw = f"https://{raw}"
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme.lower() not in {"http", "https"}:
            return {
                "ok": False,
                "error": f"Blocked unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed.",
            }
        if not parsed.netloc:
            return {"ok": False, "error": f"Invalid URL: {url}"}
        opened = webbrowser.open(raw, new=2)
        return {"ok": bool(opened), "url": raw}

    def _tool_read_clipboard(self) -> dict[str, Any]:
        clip = self._load_pyperclip()
        content = clip.paste()
        text = "" if content is None else str(content)
        truncated = len(text) > 10_000
        return {
            "ok": True,
            "text": text[:10_000],
            "length": len(text),
            "truncated": truncated,
        }

    def _tool_write_clipboard(self, text: str) -> dict[str, Any]:
        clip = self._load_pyperclip()
        value = str(text)
        clip.copy(value)
        return {"ok": True, "length": len(value)}

    def _tool_get_system_info(self) -> dict[str, Any]:
        mon = get_primary_monitor_geometry()
        self._monitor = mon
        return {
            "ok": True,
            "os": platform.system(),
            "os_release": platform.release(),
            "os_version": platform.version(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
            "screen": mon.to_dict(),
            "active_window": _get_active_window_title(),
        }

    def _tool_run_shell_command(self, command: str) -> dict[str, Any]:
        cmd = str(command).strip()
        if not cmd:
            return {"ok": False, "error": "Command cannot be empty"}
        # NOTE: This tool is ALWAYS gated behind explicit user confirmation by SafetyGuard before reaching here.
        if OS_NAME == "windows":
            shell_cmd = ["powershell", "-NoProfile", "-Command", cmd]
        else:
            shell_cmd = ["/bin/sh", "-c", cmd]
        try:
            res = subprocess.run(
                shell_cmd,
                capture_output=True,
                text=True,
                timeout=30,
            )
            stdout = (res.stdout or "")[:8000]
            stderr = (res.stderr or "")[:4000]
            return {
                "ok": res.returncode == 0,
                "exit_code": res.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "truncated": len(res.stdout or "") > 8000 or len(res.stderr or "") > 4000,
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "Command timed out after 30 seconds."}

    # --- High-Speed Native Tools: Multi-Monitor Grid, Drives/Media & Smart YouTube ---

    def _tool_list_monitors(self) -> dict[str, Any]:
        from tools.window_manager import list_monitors

        mons = list_monitors()
        return {"ok": True, "count": len(mons), "monitors": mons}

    def _tool_open_browser_grid(
        self,
        browser: str = "brave",
        monitor: str = "primary",
        layout: str = "2x2",
        urls: Optional[list[str]] = None,
        profile: Optional[str] = None,
    ) -> dict[str, Any]:
        from tools.window_manager import open_browser_grid

        return open_browser_grid(browser=browser, monitor=monitor, layout=layout, urls=urls, profile=profile)

    def _tool_list_browser_profiles(self, browser: str = "chrome") -> dict[str, Any]:
        from tools.window_manager import list_browser_profiles

        profs = list_browser_profiles(browser=browser)
        return {"ok": True, "browser": browser, "count": len(profs), "profiles": profs}

    def _tool_open_url_in_slot(self, slot: str, url: str) -> dict[str, Any]:
        from tools.window_manager import open_url_in_slot

        return open_url_in_slot(slot=slot, url=url)

    def _tool_focus_slot(self, slot: str) -> dict[str, Any]:
        from tools.window_manager import focus_slot

        return focus_slot(slot=slot)

    def _tool_close_windows(self, target: str = "managed_grid") -> dict[str, Any]:
        from tools.window_manager import close_windows

        return close_windows(target=target)

    def _tool_list_drives(self) -> dict[str, Any]:
        from tools.storage_media import list_drives

        drives = list_drives()
        return {"ok": True, "count": len(drives), "drives": drives}

    def _tool_open_folder(self, folder_name: str, drive_name: Optional[str] = None) -> dict[str, Any]:
        from tools.storage_media import open_folder

        return open_folder(folder_name=folder_name, drive_name=drive_name)

    def _tool_play_local_video(
        self,
        folder_path: Optional[str] = None,
        drive_name: Optional[str] = None,
        folder_name: Optional[str] = None,
        video_name: Optional[str] = None,
        fullscreen: bool = True,
        mute: bool = True,
    ) -> dict[str, Any]:
        from tools.storage_media import play_local_video

        return play_local_video(
            folder_path=folder_path,
            drive_name=drive_name,
            folder_name=folder_name,
            video_name=video_name,
            fullscreen=fullscreen,
            mute=mute,
        )

    def _tool_close_media_player(self) -> dict[str, Any]:
        from tools.storage_media import close_media_player

        return close_media_player()

    def _tool_play_youtube(
        self,
        query: str,
        browser: str = "brave",
        monitor: str = "4k",
        fullscreen: bool = True,
        mute: bool = True,
        seek_percent: Optional[float] = None,
    ) -> dict[str, Any]:
        from tools.browser_smart import play_youtube

        return play_youtube(
            query=query,
            browser=browser,
            monitor=monitor,
            fullscreen=fullscreen,
            mute=mute,
            seek_percent=seek_percent,
        )

    def _tool_control_media(self, action: str, value: Optional[float] = None) -> dict[str, Any]:
        from tools.browser_smart import control_media

        return control_media(action=action, value=value)
