"""Five standout productivity & companion features for Zypher Code AI Voice Assistant.

1. ClipboardVault   — Privacy-first RAM history (last 20 snippets, skips secrets/passwords).
2. FocusGuardian    — Active-window distraction coach with gentle Hindi nudges & timer.
3. DesktopButler    — Smart folder organizer (preview, confirm-gated move, 1-command undo).
4. DailyBriefing    — Live PC Pulse (CPU, RAM, disk, battery, time, active window, alerts).
5. LiveRewrite      — Select text anywhere, translate/rewrite in place via silent AI cascade.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import psutil
import pyautogui
import pyperclip

from config import BACKEND_DIR, ConfigManager

LAST_ORGANIZE_PATH = BACKEND_DIR / ".last_organize.json"

_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{15,}|AQ\.[0-9A-Za-z_\-]{15,}|"
    r"ghp_[0-9A-Za-z]{20,}|xox[baprs]-[0-9A-Za-z\-]{10,}|-----BEGIN\s+[A-Z ]*PRIVATE KEY-----|"
    r"(?:password|passwd|api[_\-]?key|secret|bearer)\s*[:=]\s*\S+)",
    re.IGNORECASE,
)

_DEFAULT_DISTRACTIONS = (
    "youtube",
    "instagram",
    "netflix",
    "reddit",
    "twitter",
    "x.com",
    "facebook",
    "hotstar",
    "twitch",
    "tiktok",
)

_FILE_CATEGORIES: dict[str, set[str]] = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico", ".tiff", ".heic"},
    "Documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv", ".rtf", ".odt"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".flv", ".m4v"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"},
    "Code": {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".json", ".yaml", ".yml", ".xml", ".sql", ".java", ".cpp", ".c", ".cs", ".go", ".rs", ".sh", ".bat", ".ps1"},
    "Installers": {".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage"},
}

_SKIP_EXTS = {".lnk", ".url", ".desktop", ".ini", ".tmp", ".crdownload", ".part"}

_FAST_TEXT_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
)


def _get_active_window_title() -> str:
    try:
        if os.name == "nt":
            import win32gui  # type: ignore[import-untyped]

            hwnd = win32gui.GetForegroundWindow()
            return (win32gui.GetWindowText(hwnd) or "").strip()
    except Exception:
        pass
    try:
        import pygetwindow as gw  # type: ignore[import-untyped]

        win = gw.getActiveWindow()
        return (win.title or "").strip() if win else ""
    except Exception:
        return ""


def _is_secret_like(text: str) -> bool:
    if not text:
        return True
    if _SECRET_RE.search(text):
        return True
    return False


# ---------------------------------------------------------------------------
# 1. ClipboardVault
# ---------------------------------------------------------------------------

class ClipboardVault:
    """Privacy-first in-RAM ring buffer holding the last 20 copied snippets."""

    def __init__(self, max_items: int = 20, enabled: bool = True, poll_interval: float = 1.2) -> None:
        self._max_items = max_items
        self._enabled = enabled
        self._poll_interval = poll_interval
        self._items: deque[dict[str, Any]] = deque(maxlen=max_items)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_seen = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="zypher-clipboard-vault", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def record(self, text: str) -> bool:
        """Record a snippet if valid, unique, non-secret, and within length limit."""
        if not self._enabled or not text:
            return False
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 4000:
            return False
        if _is_secret_like(cleaned):
            return False
        with self._lock:
            if self._items and self._items[0]["text"] == cleaned:
                return False
            # Deduplicate older identical entry so newest bubbles to #1
            existing = [item for item in self._items if item["text"] != cleaned]
            self._items.clear()
            self._items.append({
                "text": cleaned,
                "preview": cleaned.replace("\r", " ").replace("\n", " ")[:90],
                "length": len(cleaned),
                "ts": time.time(),
                "time_label": datetime.datetime.now().strftime("%H:%M"),
            })
            for item in existing[: self._max_items - 1]:
                self._items.append(item)
        return True

    def _run(self) -> None:
        while not self._stop_event.is_set():
            if self._enabled:
                try:
                    raw = pyperclip.paste()
                    if isinstance(raw, str) and raw != self._last_seen:
                        self._last_seen = raw
                        self.record(raw)
                except Exception:
                    pass
            self._stop_event.wait(self._poll_interval)

    def list_items(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            subset = list(self._items)[: max(1, min(self._max_items, limit))]
        return [
            {
                "index": i + 1,
                "preview": item["preview"],
                "text": item["text"],
                "length": item["length"],
                "time": item["time_label"],
            }
            for i, item in enumerate(subset)
        ]

    def get_index(self, index_1based: int) -> Optional[str]:
        with self._lock:
            idx = index_1based - 1
            if 0 <= idx < len(self._items):
                return self._items[idx]["text"]
        return None

    def paste_index(self, index_1based: int = 1) -> dict[str, Any]:
        text = self.get_index(index_1based)
        if text is None:
            return {"ok": False, "error": f"Clipboard history में #{index_1based} नहीं मिला।"}
        try:
            self._last_seen = text
            pyperclip.copy(text)
            time.sleep(0.08)
            hotkey = ["command", "v"] if os.name == "posix" and os.uname().sysname == "Darwin" else ["ctrl", "v"]
            pyautogui.hotkey(*hotkey)
            preview = text.replace("\n", " ")[:60]
            return {"ok": True, "index": index_1based, "preview": preview, "length": len(text)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def clear(self) -> int:
        with self._lock:
            n = len(self._items)
            self._items.clear()
        return n


# ---------------------------------------------------------------------------
# 2. FocusGuardian
# ---------------------------------------------------------------------------

class FocusGuardian:
    """Monitors active window during focus sessions and nudges gently on distractions."""

    def __init__(
        self,
        on_nudge: Optional[Callable[[str, str], None]] = None,
        on_finish: Optional[Callable[[str], None]] = None,
        poll_interval: float = 4.0,
        nudge_cooldown: float = 45.0,
    ) -> None:
        self._on_nudge = on_nudge
        self._on_finish = on_finish
        self._poll_interval = poll_interval
        self._nudge_cooldown = nudge_cooldown
        self._active = False
        self._end_time = 0.0
        self._minutes = 0
        self._allow: set[str] = set()
        self._last_nudge = 0.0
        self._nudges_sent = 0
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self, minutes: int = 25, allow: Optional[list[str]] = None) -> dict[str, Any]:
        mins = max(1, min(240, int(minutes or 25)))
        allowed = {a.strip().lower() for a in (allow or []) if a and a.strip()}
        with self._lock:
            self._active = True
            self._minutes = mins
            self._end_time = time.time() + mins * 60
            self._allow = allowed
            self._last_nudge = 0.0
            self._nudges_sent = 0
        if not self._thread or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run, name="zypher-focus-guardian", daemon=True)
            self._thread.start()
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            was_active = self._active
            nudges = self._nudges_sent
            self._active = False
            self._end_time = 0.0
        self._stop_event.set()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None
        return {"ok": True, "was_active": was_active, "nudges": nudges}

    def status(self) -> dict[str, Any]:
        with self._lock:
            if not self._active:
                return {"active": False, "remaining_seconds": 0, "remaining_minutes": 0, "nudges": self._nudges_sent}
            rem = max(0, int(self._end_time - time.time()))
            return {
                "active": True,
                "minutes": self._minutes,
                "remaining_seconds": rem,
                "remaining_minutes": round(rem / 60.0, 1),
                "allowed": sorted(self._allow),
                "nudges": self._nudges_sent,
            }

    def check_title(self, title: str, now: Optional[float] = None) -> Optional[str]:
        """Return matched distraction keyword if active & cooldown elapsed, else None."""
        t = (title or "").strip().lower()
        if not t:
            return None
        # Never nudge on Zypher Code itself
        if "zypher code" in t:
            return None
        ts = now if now is not None else time.time()
        with self._lock:
            if not self._active:
                return None
            if ts - self._last_nudge < self._nudge_cooldown:
                return None
            for word in _DEFAULT_DISTRACTIONS:
                if word in self._allow:
                    continue
                if word in t:
                    self._last_nudge = ts
                    self._nudges_sent += 1
                    return word
        return None

    def _run(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                active = self._active
                end_time = self._end_time
                mins = self._minutes
            if not active:
                break
            if time.time() >= end_time:
                with self._lock:
                    self._active = False
                    self._end_time = 0.0
                if self._on_finish:
                    try:
                        self._on_finish(f"शाबाश! {mins} मिनट का फोकस सेशन पूरा हो गया।")
                    except Exception:
                        pass
                break
            title = _get_active_window_title()
            hit = self.check_title(title)
            if hit and self._on_nudge:
                try:
                    caption = f"Focus Mode · {hit.title()} detected"
                    hindi = f"अरे, फोकस मोड चालू है — {hit.title()} बंद करके काम पर वापस आ जाओ।"
                    self._on_nudge(caption, hindi)
                except Exception:
                    pass
            self._stop_event.wait(self._poll_interval)


# ---------------------------------------------------------------------------
# 3. DesktopButler (Smart Organize + 1-Command Undo)
# ---------------------------------------------------------------------------

def _resolve_target_folder(target: str = "desktop", folder_path: Optional[str] = None) -> Path:
    if folder_path:
        return Path(folder_path).expanduser().resolve()
    home = Path.home()
    low = (target or "desktop").strip().lower()
    if low in {"downloads", "download"}:
        return (home / "Downloads").resolve()
    if low in {"documents", "docs"}:
        return (home / "Documents").resolve()
    desktop = home / "Desktop"
    # Handle OneDrive redirected Desktop on Windows
    if os.name == "nt" and not desktop.exists():
        od = home / "OneDrive" / "Desktop"
        if od.exists():
            return od.resolve()
    return desktop.resolve()


def _classify_extension(ext: str) -> Optional[str]:
    low = ext.lower()
    if not low or low in _SKIP_EXTS:
        return None
    for cat, exts in _FILE_CATEGORIES.items():
        if low in exts:
            return cat
    return None


def _unique_dest(dest_dir: Path, filename: str) -> Path:
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    i = 1
    while (dest_dir / f"{stem}_{i}{suffix}").exists():
        i += 1
    return dest_dir / f"{stem}_{i}{suffix}"


class DesktopButler:
    """Categorizes messy Desktop/Downloads files cleanly with full undo support."""

    def __init__(self, manifest_path: Path = LAST_ORGANIZE_PATH) -> None:
        self._manifest_path = manifest_path

    def plan_organize(self, target: str = "desktop", folder_path: Optional[str] = None) -> dict[str, Any]:
        folder = _resolve_target_folder(target, folder_path)
        if not folder.exists() or not folder.is_dir():
            return {"ok": False, "error": f"Folder नहीं मिला: {folder}"}
        counts: dict[str, int] = {}
        moves: list[dict[str, str]] = []
        for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            cat = _classify_extension(entry.suffix)
            if not cat:
                continue
            counts[cat] = counts.get(cat, 0) + 1
            moves.append({"src": str(entry), "category": cat, "name": entry.name})
        return {
            "ok": True,
            "folder": str(folder),
            "target": target,
            "total": len(moves),
            "categories": counts,
            "moves": moves,
        }

    def execute_organize(self, target: str = "desktop", folder_path: Optional[str] = None) -> dict[str, Any]:
        plan = self.plan_organize(target=target, folder_path=folder_path)
        if not plan.get("ok"):
            return plan
        if plan["total"] == 0:
            return {"ok": True, "folder": plan["folder"], "moved": 0, "categories": {}, "message": "पहले से साफ है!"}

        folder = Path(plan["folder"])
        applied: list[dict[str, str]] = []
        created_dirs: set[str] = set()
        errors: list[str] = []

        for item in plan["moves"]:
            src = Path(item["src"])
            if not src.exists():
                continue
            cat_dir = folder / item["category"]
            if not cat_dir.exists():
                cat_dir.mkdir(parents=True, exist_ok=True)
                created_dirs.add(str(cat_dir))
            dst = _unique_dest(cat_dir, src.name)
            try:
                shutil.move(str(src), str(dst))
                applied.append({"src": str(src), "dst": str(dst), "category": item["category"]})
            except Exception as exc:
                errors.append(f"{src.name}: {exc}")

        if applied:
            manifest = {
                "folder": str(folder),
                "target": target,
                "ts": time.time(),
                "moves": applied,
                "created_dirs": sorted(created_dirs),
            }
            self._manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

        return {
            "ok": True,
            "folder": str(folder),
            "moved": len(applied),
            "categories": plan["categories"],
            "errors": errors,
            "undo_available": bool(applied),
        }

    def undo_last_organize(self) -> dict[str, Any]:
        if not self._manifest_path.exists():
            return {"ok": False, "error": "Undo करने के लिए कोई पिछला organize रिकॉर्ड नहीं है।"}
        try:
            manifest = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            return {"ok": False, "error": f"Undo रिकॉर्ड पढ़ा नहीं जा सका: {exc}"}

        restored = 0
        errors: list[str] = []
        for item in reversed(manifest.get("moves", [])):
            dst = Path(item["dst"])
            src = Path(item["src"])
            if not dst.exists():
                continue
            try:
                final_src = _unique_dest(src.parent, src.name) if src.exists() else src
                shutil.move(str(dst), str(final_src))
                restored += 1
            except Exception as exc:
                errors.append(f"{dst.name}: {exc}")

        # Clean up empty category directories created during organize
        for d_str in manifest.get("created_dirs", []):
            d_path = Path(d_str)
            try:
                if d_path.exists() and d_path.is_dir() and not any(d_path.iterdir()):
                    d_path.rmdir()
            except Exception:
                pass

        try:
            self._manifest_path.unlink(missing_ok=True)
        except Exception:
            pass

        return {"ok": True, "restored": restored, "folder": manifest.get("folder", ""), "errors": errors}


# ---------------------------------------------------------------------------
# 4. DailyBriefing & PC Pulse
# ---------------------------------------------------------------------------

class BatteryAlertMonitor:
    """Fires a gentle warning if battery drops below threshold while unplugged."""

    def __init__(self, threshold_pct: int = 20, cooldown_seconds: float = 900.0) -> None:
        self._threshold = threshold_pct
        self._cooldown = cooldown_seconds
        self._last_alert = 0.0

    def check(self) -> Optional[str]:
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None
        if not bat or bat.power_plugged:
            return None
        pct = int(round(bat.percent))
        now = time.time()
        if pct < self._threshold and (now - self._last_alert) >= self._cooldown:
            self._last_alert = now
            return f"बैटरी कम है ({pct}%) — चार्जर लगा लो।"
        return None


def get_daily_briefing(
    *,
    monitor_count: int = 1,
    macro_count: int = 0,
    clipboard_count: int = 0,
    focus_status: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Return live PC health stats + natural crisp Hindi spoken briefing."""
    cpu = round(psutil.cpu_percent(interval=0.15), 1)
    mem = psutil.virtual_memory()
    ram_pct = round(mem.percent, 1)
    ram_used_gb = round((mem.total - mem.available) / (1024 ** 3), 1)
    ram_total_gb = round(mem.total / (1024 ** 3), 1)
    root_path = Path.home().anchor or "/"
    disk = psutil.disk_usage(root_path)
    disk_free_gb = round(disk.free / (1024 ** 3), 1)

    bat_pct: Optional[int] = None
    bat_plugged: Optional[bool] = None
    try:
        bat = psutil.sensors_battery()
        if bat:
            bat_pct = int(round(bat.percent))
            bat_plugged = bool(bat.power_plugged)
    except Exception:
        pass

    now = datetime.datetime.now()
    hour = now.hour
    greeting = "शुभ प्रभात" if hour < 12 else ("नमस्ते" if hour < 17 else "शुभ संध्या")
    time_str = now.strftime("%I:%M %p").lstrip("0")
    date_str = now.strftime("%d %b %Y")
    active_win = _get_active_window_title() or "Desktop"

    bat_part = ""
    if bat_pct is not None:
        state = "चार्जिंग पर है" if bat_plugged else "बैटरी पर चल रहा है"
        bat_part = f" बैटरी {bat_pct}% ({state})।"

    hindi_summary = (
        f"{greeting}! अभी {time_str} बजे हैं। "
        f"PC बिल्कुल सही है — CPU {int(round(cpu))}%, RAM {int(round(ram_pct))}%, "
        f"और {int(round(disk_free_gb))} GB स्टोरेज खाली है।{bat_part}"
    )

    return {
        "ok": True,
        "date": date_str,
        "time": time_str,
        "cpu_percent": cpu,
        "ram_percent": ram_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "disk_free_gb": disk_free_gb,
        "battery_percent": bat_pct,
        "battery_plugged": bat_plugged,
        "monitors": monitor_count,
        "active_window": active_win[:80],
        "macros": macro_count,
        "clipboard_items": clipboard_count,
        "focus": focus_status or {"active": False},
        "hindi_summary": hindi_summary,
    }


# ---------------------------------------------------------------------------
# 5. LiveRewrite (Instant Voice Translator & Quick-Rewrite)
# ---------------------------------------------------------------------------

async def _generate_rewrite_text(config: ConfigManager, text: str, instruction: str) -> str:
    """Silently rewrite/translate text using local engine first, then fast cloud cascade."""
    system_prompt = (
        "You are a concise text rewriter and translator. "
        "Output ONLY the final rewritten or translated text with no quotes, no preamble, "
        "no markdown fences, and no explanation."
    )
    user_prompt = f"Instruction: {instruction}\n\nText:\n{text}"

    # 1. Try local engine silently if available
    if config.engine_mode in {"auto", "offline"}:
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                tags = await client.get(f"{config.ollama_url}/api/tags")
                if tags.status_code == 200:
                    models = [m.get("name", "") for m in tags.json().get("models", []) if m.get("name")]
                    if models:
                        model = config.ollama_model if config.ollama_model != "auto" and config.ollama_model in models else models[0]
                        resp = await client.post(
                            f"{config.ollama_url}/api/generate",
                            json={
                                "model": model,
                                "system": system_prompt,
                                "prompt": user_prompt,
                                "stream": False,
                            },
                            timeout=20.0,
                        )
                        if resp.status_code == 200:
                            out = (resp.json().get("response") or "").strip()
                            if out:
                                return out
        except Exception:
            pass

    # 2. Fast cloud cascade (never expose provider names in return text)
    api_key = config.api_key
    if not api_key:
        raise RuntimeError("रीराइट सर्विस अभी उपलब्ध नहीं है।")

    last_err: Optional[Exception] = None
    async with httpx.AsyncClient(timeout=18.0) as client:
        for model in _FAST_TEXT_MODELS:
            try:
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": api_key},
                    json={
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "generationConfig": {"temperature": 0.25},
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    out = "".join(p.get("text", "") for p in parts).strip()
                    if out:
                        return out
                last_err = RuntimeError(f"status {resp.status_code}")
            except Exception as exc:
                last_err = exc
    raise RuntimeError(f"टेक्स्ट बदल नहीं पाया: {last_err}")


async def rewrite_selection(
    config: ConfigManager,
    instruction: str = "Translate to natural English",
    *,
    source_text: Optional[str] = None,
    paste_back: bool = True,
) -> dict[str, Any]:
    """Copy currently selected text (or use `source_text`), rewrite/translate, paste back."""
    prev_clip = ""
    try:
        prev_clip = pyperclip.paste() or ""
    except Exception:
        prev_clip = ""

    captured = (source_text or "").strip()
    if not captured:
        try:
            sentinel = "__ZYPHER_COPY_CHECK__"
            pyperclip.copy(sentinel)
            hotkey_c = ["command", "c"] if os.name == "posix" and os.uname().sysname == "Darwin" else ["ctrl", "c"]
            pyautogui.hotkey(*hotkey_c)
            time.sleep(0.22)
            got = (pyperclip.paste() or "").strip()
            if not got or got == sentinel:
                # Restore previous clipboard cleanly
                if prev_clip:
                    pyperclip.copy(prev_clip)
                return {"ok": False, "error": "पहले माउस से कोई टेक्स्ट सेलेक्ट करो।"}
            captured = got
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    try:
        rewritten = await _generate_rewrite_text(config, captured, instruction)
    except Exception as exc:
        if prev_clip:
            try:
                pyperclip.copy(prev_clip)
            except Exception:
                pass
        return {"ok": False, "error": str(exc)}

    if paste_back:
        try:
            pyperclip.copy(rewritten)
            time.sleep(0.08)
            hotkey_v = ["command", "v"] if os.name == "posix" and os.uname().sysname == "Darwin" else ["ctrl", "v"]
            pyautogui.hotkey(*hotkey_v)
        except Exception as exc:
            return {"ok": False, "error": str(exc), "rewritten": rewritten}

    return {
        "ok": True,
        "original": captured[:140],
        "rewritten": rewritten,
        "instruction": instruction,
        "pasted": paste_back,
    }
