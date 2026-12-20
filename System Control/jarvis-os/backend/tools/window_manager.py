"""Multi-monitor detection and instant deterministic 4-window browser grid tiling."""

from __future__ import annotations

import json
import logging
import os
import platform
import random
import shutil
import subprocess
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Optional

from screen_capture import enable_dpi_awareness

logger = logging.getLogger(__name__)

OS_NAME = platform.system().lower()

BROWSER_EXECUTABLES: dict[str, list[str]] = {
    "brave": ["brave.exe", "brave", "brave-browser"],
    "chrome": ["chrome.exe", "google-chrome", "google-chrome-stable", "chromium"],
    "edge": ["msedge.exe", "microsoft-edge"],
    "firefox": ["firefox.exe", "firefox"],
}

WINDOWS_BROWSER_PATHS: dict[str, list[str]] = {
    "brave": [
        r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe",
    ],
    "chrome": [
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "edge": [
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
    "firefox": [
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
    ],
}

MACOS_BROWSER_NAMES: dict[str, str] = {
    "brave": "Brave Browser",
    "chrome": "Google Chrome",
    "edge": "Microsoft Edge",
    "firefox": "Firefox",
}

DEFAULT_GRID_URLS = [
    "https://mail.google.com",
    "https://www.instagram.com",
    "https://www.youtube.com",
    "https://www.netflix.com",
]

SLOT_ALIASES: dict[str, str] = {
    "top_left": "top_left",
    "tl": "top_left",
    "1": "top_left",
    "first": "top_left",
    "pehle": "top_left",
    "top_right": "top_right",
    "tr": "top_right",
    "2": "top_right",
    "second": "top_right",
    "dusre": "top_right",
    "doosre": "top_right",
    "bottom_left": "bottom_left",
    "bl": "bottom_left",
    "3": "bottom_left",
    "third": "bottom_left",
    "teesre": "bottom_left",
    "bottom_right": "bottom_right",
    "br": "bottom_right",
    "4": "bottom_right",
    "fourth": "bottom_right",
    "chauthe": "bottom_right",
    "left": "left",
    "right": "right",
    "top": "top",
    "bottom": "bottom",
    "fullscreen": "fullscreen",
}

_grid_lock = threading.RLock()
# Maps slot_name -> {"hwnd": int | None, "pid": int | None, "browser": str, "url": str, "rect": dict}
_managed_slots: dict[str, dict[str, Any]] = {}
_last_target_monitor: Optional[dict[str, Any]] = None


def _normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return "about:blank"
    if raw in {"gmail", "mail"}:
        return "https://mail.google.com"
    if raw in {"instagram", "insta", "ig"}:
        return "https://www.instagram.com"
    if raw in {"youtube", "yt"}:
        return "https://www.youtube.com"
    if raw == "netflix":
        return "https://www.netflix.com"
    if raw == "google":
        return "https://www.google.com"
    if raw == "github":
        return "https://github.com"
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https", "about"}:
        return "https://www.google.com"
    return raw


def list_monitors() -> list[dict[str, Any]]:
    """Return all connected displays with geometry and auto-tags (primary, 4k, secondary, left, right)."""
    enable_dpi_awareness()
    raw_monitors: list[dict[str, Any]] = []
    try:
        import mss

        with mss.MSS() as sct:
            for idx, mon in enumerate(sct.monitors[1:], start=1):
                raw_monitors.append({
                    "index": idx,
                    "left": int(mon["left"]),
                    "top": int(mon["top"]),
                    "width": int(mon["width"]),
                    "height": int(mon["height"]),
                    "tags": [],
                })
    except Exception as exc:
        logger.warning("Monitor listing fallback: %s", exc)

    if not raw_monitors:
        raw_monitors = [{"index": 1, "left": 0, "top": 0, "width": 1920, "height": 1080, "tags": []}]

    # Sort horizontally for left/right tags when multiple displays exist
    by_left = sorted(raw_monitors, key=lambda m: (m["left"], m["top"]))
    leftmost_idx = by_left[0]["index"]
    rightmost_idx = by_left[-1]["index"]

    for m in raw_monitors:
        tags: list[str] = []
        if m["index"] == 1:
            tags.append("primary")
        else:
            tags.append("secondary")
        if m["width"] >= 3840 or m["height"] >= 2160:
            tags.append("4k")
        if len(raw_monitors) > 1:
            if m["index"] == leftmost_idx:
                tags.append("left")
            if m["index"] == rightmost_idx:
                tags.append("right")
        m["tags"] = tags

    return raw_monitors


def select_monitor(monitor_query: str = "primary") -> dict[str, Any]:
    """Select the best matching display by tag ('4k', 'primary', 'secondary', 'left', 'right') or index."""
    monitors = list_monitors()
    q = str(monitor_query or "primary").strip().lower()

    if q.isdigit():
        idx = int(q)
        for m in monitors:
            if m["index"] == idx:
                return m

    for m in monitors:
        if q in m["tags"]:
            return m

    if "4k" in q or "uhd" in q or "big" in q or "large" in q:
        # Fallback to highest-resolution display if no exact 4K tag is present
        return max(monitors, key=lambda m: m["width"] * m["height"])
    if "ext" in q or "second" in q or "dusra" in q or "other" in q:
        if len(monitors) > 1:
            return monitors[1]
    return monitors[0]


def compute_grid_rects(monitor: dict[str, Any], layout: str = "2x2") -> list[tuple[str, dict[str, int]]]:
    """Pure pixel-exact geometry helper for 2x2, 1x2, 2x1, and fullscreen tiling."""
    left = int(monitor["left"])
    top = int(monitor["top"])
    w = int(monitor["width"])
    h = int(monitor["height"])
    norm = (layout or "2x2").strip().lower()

    if norm in {"fullscreen", "full", "1x1"}:
        return [("fullscreen", {"x": left, "y": top, "w": w, "h": h})]

    if norm in {"1x2", "side_by_side", "vertical_split"}:
        hw = w // 2
        return [
            ("left", {"x": left, "y": top, "w": hw, "h": h}),
            ("right", {"x": left + hw, "y": top, "w": w - hw, "h": h}),
        ]

    if norm in {"2x1", "stacked", "horizontal_split"}:
        hh = h // 2
        return [
            ("top", {"x": left, "y": top, "w": w, "h": hh}),
            ("bottom", {"x": left, "y": top + hh, "w": w, "h": h - hh}),
        ]

    # Default: 2x2 4-window grid
    hw = w // 2
    hh = h // 2
    return [
        ("top_left", {"x": left, "y": top, "w": hw, "h": hh}),
        ("top_right", {"x": left + hw, "y": top, "w": w - hw, "h": hh}),
        ("bottom_left", {"x": left, "y": top + hh, "w": hw, "h": h - hh}),
        ("bottom_right", {"x": left + hw, "y": top + hh, "w": w - hw, "h": h - hh}),
    ]


def resolve_browser_binary(browser: str = "brave") -> tuple[str, Optional[str]]:
    """Return (resolved_browser_name, executable_path_or_None)."""
    wanted = (browser or "brave").strip().lower()
    order = [wanted] + [b for b in ("brave", "chrome", "edge", "firefox") if b != wanted]

    for name in order:
        if OS_NAME == "darwin":
            app = MACOS_BROWSER_NAMES.get(name)
            if app and os.path.isdir(f"/Applications/{app}.app"):
                return name, app
        for exe in BROWSER_EXECUTABLES.get(name, []):
            found = shutil.which(exe)
            if found:
                return name, found
        if OS_NAME == "windows":
            for tmpl in WINDOWS_BROWSER_PATHS.get(name, []):
                expanded = os.path.expandvars(tmpl)
                if os.path.isfile(expanded):
                    return name, expanded

    return "default", None


def _snapshot_visible_hwnds() -> set[int]:
    if OS_NAME != "windows":
        return set()
    try:
        import win32gui

        found: set[int] = set()

        def _enum(hwnd: int, _extra: Any) -> None:
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
                found.add(hwnd)

        win32gui.EnumWindows(_enum, None)
        return found
    except Exception:
        return set()


def _position_hwnd(hwnd: int, rect: dict[str, int]) -> None:
    if OS_NAME != "windows":
        return
    try:
        import win32con
        import win32gui

        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        # Small compensation for Windows invisible resize borders on Chromium apps
        pad = 7
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOP,
            rect["x"] - pad,
            rect["y"],
            rect["w"] + pad * 2,
            rect["h"] + pad,
            win32con.SWP_SHOWWINDOW,
        )
    except Exception as exc:
        logger.debug("Could not position hwnd %s: %s", hwnd, exc)


def _local_state_path(browser: str = "chrome") -> Optional[Path]:
    b = (browser or "chrome").strip().lower()
    if OS_NAME == "windows":
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        rel_map = {
            "chrome": r"Google\Chrome\User Data\Local State",
            "brave": r"BraveSoftware\Brave-Browser\User Data\Local State",
            "edge": r"Microsoft\Edge\User Data\Local State",
        }
        rel = rel_map.get(b)
        return (base / rel) if rel else None
    if OS_NAME == "darwin":
        base = Path.home() / "Library/Application Support"
        rel_map = {
            "chrome": "Google/Chrome/Local State",
            "brave": "BraveSoftware/Brave-Browser/Local State",
            "edge": "Microsoft Edge/Local State",
        }
        rel = rel_map.get(b)
        return (base / rel) if rel else None
    base = Path.home() / ".config"
    rel_map = {
        "chrome": "google-chrome/Local State",
        "brave": "BraveSoftware/Brave-Browser/Local State",
        "edge": "microsoft-edge/Local State",
    }
    rel = rel_map.get(b)
    return (base / rel) if rel else None


def list_browser_profiles(browser: str = "chrome") -> list[dict[str, str]]:
    """Read local Chromium profiles (directory + display name) without touching user data."""
    ls_path = _local_state_path(browser)
    if ls_path is None or not ls_path.exists():
        return []
    try:
        data = json.loads(ls_path.read_text(encoding="utf-8", errors="ignore"))
        cache = data.get("profile", {}).get("info_cache", {}) or {}
        profiles: list[dict[str, str]] = []
        for directory, meta in cache.items():
            if not isinstance(meta, dict):
                continue
            profiles.append({
                "directory": str(directory),
                "name": str(meta.get("name") or directory),
                "user_name": str(meta.get("user_name") or ""),
            })
        return profiles
    except Exception as exc:
        logger.debug("Could not read browser profiles for %s: %s", browser, exc)
        return []


def select_browser_profile(browser: str, profile_query: Optional[str]) -> Optional[dict[str, str]]:
    """Pick exact, indexed, fuzzy-matched, or random browser profile immediately."""
    if not profile_query:
        return None
    profiles = list_browser_profiles(browser)
    if not profiles:
        return None
    q = str(profile_query).strip().lower()
    if q in {"random", "any", "koi bhi", "रैंडम", "auto"}:
        return random.choice(profiles)
    if q.isdigit():
        idx = int(q) - 1
        if 0 <= idx < len(profiles):
            return profiles[idx]
    for p in profiles:
        if q == p["directory"].lower() or q == p["name"].lower():
            return p
    for p in profiles:
        if q in p["name"].lower() or q in p["user_name"].lower():
            return p
    return random.choice(profiles)


def _launch_browser_window(
    browser_name: str,
    binary: Optional[str],
    url: str,
    rect: dict[str, int],
    profile_dir: Optional[str] = None,
) -> Optional[int]:
    is_chromium = browser_name in {"brave", "chrome", "edge"}
    prof_flag = [f"--profile-directory={profile_dir}"] if (is_chromium and profile_dir) else []
    if OS_NAME == "windows" and binary:
        if is_chromium:
            args = [
                binary,
                *prof_flag,
                "--new-window",
                f"--window-position={rect['x']},{rect['y']}",
                f"--window-size={rect['w']},{rect['h']}",
                url,
            ]
        else:
            args = [binary, "-new-window", url]
        proc = subprocess.Popen(args, close_fds=True)
        return proc.pid

    if OS_NAME == "darwin" and binary:
        args = ["open", "-na", binary, "--args", *prof_flag]
        if is_chromium:
            args.extend([
                "--new-window",
                f"--window-position={rect['x']},{rect['y']}",
                f"--window-size={rect['w']},{rect['h']}",
            ])
        args.append(url)
        proc = subprocess.Popen(args)
        return proc.pid

    if OS_NAME == "linux" and binary:
        args = [binary, *prof_flag]
        if is_chromium:
            args.extend([
                "--new-window",
                f"--window-position={rect['x']},{rect['y']}",
                f"--window-size={rect['w']},{rect['h']}",
            ])
        else:
            args.append("-new-window")
        args.append(url)
        proc = subprocess.Popen(args, start_new_session=True)
        return proc.pid

    webbrowser.open(url, new=1)
    return None


def _is_browser_hwnd(hwnd: int) -> bool:
    if OS_NAME != "windows":
        return False
    try:
        import win32gui

        cls = (win32gui.GetClassName(hwnd) or "").lower()
        title = (win32gui.GetWindowText(hwnd) or "").lower()
        if cls == "chrome_widgetwin_1" and title:
            return not any(skip in title for skip in ("visual studio code", "zypher code"))
        return any(tok in title for tok in ("brave", "chrome", "edge", "firefox", "gmail", "instagram", "youtube", "netflix", "new tab"))
    except Exception:
        return False


def open_browser_grid(
    browser: str = "brave",
    monitor: str = "primary",
    layout: str = "2x2",
    urls: Optional[list[str]] = None,
    profile: Optional[str] = None,
) -> dict[str, Any]:
    """Launch and tile browser windows into an exact monitor grid in under ~2 seconds."""
    global _last_target_monitor
    target_mon = select_monitor(monitor)
    slots = compute_grid_rects(target_mon, layout)
    resolved_name, binary = resolve_browser_binary(browser)
    chosen_profile = select_browser_profile(resolved_name, profile)
    prof_dir = chosen_profile["directory"] if chosen_profile else None

    url_list = list(urls) if urls else []
    if not url_list:
        if len(slots) == 4:
            url_list = list(DEFAULT_GRID_URLS)
        else:
            url_list = ["https://www.google.com"] * len(slots)
    while len(url_list) < len(slots):
        url_list.append("about:blank")

    with _grid_lock:
        _last_target_monitor = target_mon
        _managed_slots.clear()

    before_hwnds = _snapshot_visible_hwnds()
    launched_pids: list[tuple[str, Optional[int], str, dict[str, int]]] = []

    for (slot_name, rect), raw_url in zip(slots, url_list):
        clean_url = _normalize_url(raw_url)
        pid = _launch_browser_window(resolved_name, binary, clean_url, rect, profile_dir=prof_dir)
        launched_pids.append((slot_name, pid, clean_url, rect))
        time.sleep(0.06)

    new_hwnds: list[int] = []
    if OS_NAME == "windows":
        deadline = time.monotonic() + 2.8
        while time.monotonic() < deadline and len(new_hwnds) < len(slots):
            curr = _snapshot_visible_hwnds()
            diff = [h for h in (curr - before_hwnds) if _is_browser_hwnd(h)]
            if len(diff) >= len(slots):
                new_hwnds = diff[: len(slots)]
                break
            new_hwnds = diff
            time.sleep(0.10)

        for idx, (slot_name, pid, clean_url, rect) in enumerate(launched_pids):
            hwnd = new_hwnds[idx] if idx < len(new_hwnds) else None
            if hwnd is not None:
                _position_hwnd(hwnd, rect)
            with _grid_lock:
                _managed_slots[slot_name] = {
                    "hwnd": hwnd,
                    "pid": pid,
                    "browser": resolved_name,
                    "url": clean_url,
                    "rect": rect,
                    "profile": prof_dir,
                }
    else:
        for slot_name, pid, clean_url, rect in launched_pids:
            with _grid_lock:
                _managed_slots[slot_name] = {
                    "hwnd": None,
                    "pid": pid,
                    "browser": resolved_name,
                    "url": clean_url,
                    "rect": rect,
                    "profile": prof_dir,
                }

    return {
        "ok": True,
        "browser": resolved_name,
        "requested_browser": browser,
        "profile": chosen_profile,
        "monitor": target_mon,
        "layout": layout,
        "slots": [{"slot": s, "url": u, "rect": r} for s, _p, u, r in launched_pids],
        "windows_snapped": len(new_hwnds) if OS_NAME == "windows" else len(launched_pids),
    }


def _focus_hwnd(hwnd: int) -> bool:
    if OS_NAME != "windows":
        return False
    try:
        import win32con
        import win32gui

        if not win32gui.IsWindow(hwnd):
            return False
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def focus_slot(slot: str) -> dict[str, Any]:
    """Focus a managed grid slot window so subsequent clicks/keys hit it accurately."""
    canon = SLOT_ALIASES.get((slot or "").strip().lower(), (slot or "").strip().lower())
    with _grid_lock:
        info = _managed_slots.get(canon)
    if not info:
        return {"ok": False, "error": f"Slot '{slot}' is not open."}
    if info.get("hwnd") and _focus_hwnd(int(info["hwnd"])):
        return {"ok": True, "slot": canon, "rect": info["rect"], "url": info["url"]}
    return {"ok": False, "error": f"Could not focus slot '{canon}'."}


def open_url_in_slot(slot: str, url: str) -> dict[str, Any]:
    """Navigate an existing grid slot to a URL (or launch a new snapped window into that slot)."""
    canon = SLOT_ALIASES.get((slot or "").strip().lower(), (slot or "").strip().lower())
    clean_url = _normalize_url(url)

    with _grid_lock:
        info = _managed_slots.get(canon)
        mon = _last_target_monitor or select_monitor("primary")

    if info and info.get("hwnd") and _focus_hwnd(int(info["hwnd"])):
        import pyautogui
        import pyperclip

        time.sleep(0.08)
        mod = "command" if OS_NAME == "darwin" else "ctrl"
        pyautogui.hotkey(mod, "l")
        time.sleep(0.05)
        prev = None
        try:
            prev = pyperclip.paste()
        except Exception:
            pass
        pyperclip.copy(clean_url)
        pyautogui.hotkey(mod, "v")
        time.sleep(0.05)
        pyautogui.press("enter")
        if prev is not None:
            try:
                pyperclip.copy(prev)
            except Exception:
                pass
        with _grid_lock:
            _managed_slots[canon]["url"] = clean_url
        return {"ok": True, "slot": canon, "url": clean_url, "reused": True}

    # Slot not open yet — compute exact rect & open right into it
    rects = dict(compute_grid_rects(mon, "2x2" if canon.startswith(("top_", "bottom_")) else "1x2"))
    rect = rects.get(canon) or {"x": mon["left"], "y": mon["top"], "w": mon["width"] // 2, "h": mon["height"] // 2}
    resolved_name, binary = resolve_browser_binary(info["browser"] if info else "brave")
    before = _snapshot_visible_hwnds()
    pid = _launch_browser_window(resolved_name, binary, clean_url, rect)
    hwnd = None
    if OS_NAME == "windows":
        deadline = time.monotonic() + 1.4
        while time.monotonic() < deadline:
            diff = [h for h in (_snapshot_visible_hwnds() - before) if _is_browser_hwnd(h)]
            if diff:
                hwnd = diff[0]
                _position_hwnd(hwnd, rect)
                break
            time.sleep(0.1)
    with _grid_lock:
        _managed_slots[canon] = {
            "hwnd": hwnd,
            "pid": pid,
            "browser": resolved_name,
            "url": clean_url,
            "rect": rect,
        }
    return {"ok": True, "slot": canon, "url": clean_url, "reused": False}


def _close_hwnd(hwnd: int) -> bool:
    if OS_NAME != "windows":
        return False
    try:
        import win32con
        import win32gui

        if win32gui.IsWindow(hwnd):
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            return True
    except Exception:
        pass
    return False


def close_windows(target: str = "managed_grid") -> dict[str, Any]:
    """Close managed grid windows, all browser windows, or the active window cleanly."""
    mode = (target or "managed_grid").strip().lower()
    closed = 0

    if mode == "managed_grid":
        with _grid_lock:
            entries = list(_managed_slots.values())
            _managed_slots.clear()
        if OS_NAME == "windows":
            for entry in entries:
                hwnd = entry.get("hwnd")
                if hwnd and _close_hwnd(int(hwnd)):
                    closed += 1
        elif entries:
            import pyautogui

            for _ in entries:
                pyautogui.hotkey("command" if OS_NAME == "darwin" else "alt", "q" if OS_NAME == "darwin" else "f4")
                closed += 1
        return {"ok": True, "target": mode, "closed_count": closed}

    if mode == "all_browser":
        if OS_NAME == "windows":
            for hwnd in list(_snapshot_visible_hwnds()):
                if _is_browser_hwnd(hwnd) and _close_hwnd(hwnd):
                    closed += 1
        with _grid_lock:
            _managed_slots.clear()
        return {"ok": True, "target": mode, "closed_count": closed}

    if mode == "active":
        if OS_NAME == "windows":
            import win32gui

            hwnd = win32gui.GetForegroundWindow()
            if hwnd and _close_hwnd(hwnd):
                closed = 1
        else:
            import pyautogui

            pyautogui.hotkey("command" if OS_NAME == "darwin" else "alt", "w" if OS_NAME == "darwin" else "f4")
            closed = 1
        return {"ok": True, "target": mode, "closed_count": closed}

    return {"ok": False, "error": f"Unknown target '{target}'."}
