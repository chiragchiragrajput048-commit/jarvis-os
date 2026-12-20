"""Smart YouTube launcher & instant in-app media keyboard controls."""

from __future__ import annotations

import logging
import platform
import re
import time
import urllib.parse
from typing import Any, Optional

import httpx

from tools.window_manager import open_browser_grid

logger = logging.getLogger(__name__)

OS_NAME = platform.system().lower()
_YT_VIDEO_ID_RE = re.compile(r'"videoId"\s*:\s*"([a-zA-Z0-9_-]{11})"')


def _resolve_youtube_url(query: str) -> tuple[str, bool]:
    """Resolve top matching YouTube video URL quickly; fall back to search page if offline."""
    search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
    try:
        with httpx.Client(timeout=3.5, follow_redirects=True) as client:
            resp = client.get(
                search_url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            )
            if resp.status_code == 200:
                m = _YT_VIDEO_ID_RE.search(resp.text)
                if m:
                    return f"https://www.youtube.com/watch?v={m.group(1)}", True
    except Exception:
        pass
    return search_url, False


def _percent_to_digit_key(percent: float) -> str:
    p = max(0.0, min(99.0, float(percent)))
    digit = min(9, max(0, int(round(p / 10.0))))
    return str(digit)


def play_youtube(
    query: str,
    browser: str = "brave",
    monitor: str = "4k",
    fullscreen: bool = True,
    mute: bool = True,
    seek_percent: Optional[float] = None,
) -> dict[str, Any]:
    """Open YouTube on the target monitor, start playback, and apply fullscreen/mute/seek."""
    clean_query = (query or "").strip()
    if not clean_query:
        return {"ok": False, "error": "Please specify a YouTube search query."}

    url, direct_video = _resolve_youtube_url(clean_query)
    grid_res = open_browser_grid(
        browser=browser,
        monitor=monitor,
        layout="fullscreen",
        urls=[url],
    )

    if direct_video and (fullscreen or mute or seek_percent is not None):
        # Allow browser video player to render cleanly, then send native YouTube keys
        time.sleep(2.4)
        import pyautogui

        mon = grid_res["monitor"]
        cx = int(mon["left"] + mon["width"] * 0.5)
        cy = int(mon["top"] + mon["height"] * 0.45)
        pyautogui.click(cx, cy)
        time.sleep(0.1)

        if seek_percent is not None:
            pyautogui.press(_percent_to_digit_key(seek_percent))
            time.sleep(0.08)
        if mute:
            pyautogui.press("m")
            time.sleep(0.06)
        if fullscreen:
            pyautogui.press("f")

    return {
        "ok": True,
        "query": clean_query,
        "url": url,
        "direct_video": direct_video,
        "browser": grid_res.get("browser", browser),
        "monitor": grid_res.get("monitor", {}).get("tags", []),
        "fullscreen": fullscreen,
        "mute": mute,
        "seek_percent": seek_percent,
    }


def control_media(action: str, value: Optional[float] = None) -> dict[str, Any]:
    """Instant voice media controls for active YouTube/video tab or media player."""
    import pyautogui

    act = (action or "").strip().lower()
    if act == "fullscreen":
        pyautogui.press("f")
        return {"ok": True, "action": act}
    if act == "exit_fullscreen":
        pyautogui.press("escape")
        return {"ok": True, "action": act}
    if act in {"mute", "unmute", "toggle_mute"}:
        pyautogui.press("m")
        return {"ok": True, "action": act}
    if act in {"play_pause", "play", "pause"}:
        pyautogui.press("k")
        return {"ok": True, "action": act}
    if act == "seek_percent":
        pct = 0.0 if value is None else float(value)
        key = _percent_to_digit_key(pct)
        pyautogui.press(key)
        return {"ok": True, "action": act, "value": pct, "key": key}
    if act == "forward_seconds":
        secs = int(value) if value is not None else 10
        presses = max(1, min(12, int(round(secs / 10.0))))
        for _ in range(presses):
            pyautogui.press("l")
            time.sleep(0.03)
        return {"ok": True, "action": act, "seconds": presses * 10}
    if act == "backward_seconds":
        secs = int(value) if value is not None else 10
        presses = max(1, min(12, int(round(secs / 10.0))))
        for _ in range(presses):
            pyautogui.press("j")
            time.sleep(0.03)
        return {"ok": True, "action": act, "seconds": presses * 10}
    if act == "close_tab":
        pyautogui.hotkey("command" if OS_NAME == "darwin" else "ctrl", "w")
        return {"ok": True, "action": act}

    return {"ok": False, "error": f"Unknown media action '{action}'."}
