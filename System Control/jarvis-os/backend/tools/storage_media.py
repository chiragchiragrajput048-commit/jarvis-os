"""Local drives, external SSD fuzzy discovery, folder launcher, and local video player control."""

from __future__ import annotations

import ctypes
import difflib
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

OS_NAME = platform.system().lower()
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}
SKIP_DIR_NAMES = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "node_modules",
    ".git",
    "$recycle.bin",
    "system volume information",
    "__pycache__",
    ".venv",
    "appdata",
    "library",
}

_player_lock = threading.Lock()
_active_player_proc: Optional[subprocess.Popen[Any]] = None
_active_player_title_hint: str = ""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _win_volume_label(root_path: str) -> str:
    if OS_NAME != "windows":
        return ""
    try:
        vol_buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(261)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root_path),
            vol_buf,
            len(vol_buf),
            None,
            None,
            None,
            fs_buf,
            len(fs_buf),
        )
        return vol_buf.value.strip() if ok else ""
    except Exception:
        return ""


def list_drives() -> list[dict[str, Any]]:
    """Detect all mounted internal and external drives/SSDs with volume labels."""
    drives: list[dict[str, Any]] = []
    try:
        import psutil

        for part in psutil.disk_partitions(all=False):
            mp = part.mountpoint
            opts = (part.opts or "").lower()
            label = ""
            if OS_NAME == "windows":
                label = _win_volume_label(mp) or mp.rstrip("\\")
                external = "removable" in opts or not mp.upper().startswith("C:")
            elif OS_NAME == "darwin":
                if mp.startswith("/Volumes/"):
                    label = Path(mp).name
                    external = True
                else:
                    label = "Macintosh HD" if mp == "/" else Path(mp).name
                    external = False
            else:
                label = Path(mp).name or mp
                external = mp.startswith(("/media/", "/mnt/", "/run/media/"))

            total_gb = 0.0
            free_gb = 0.0
            try:
                usage = psutil.disk_usage(mp)
                total_gb = round(usage.total / (1024**3), 1)
                free_gb = round(usage.free / (1024**3), 1)
            except Exception:
                pass

            drives.append({
                "path": mp,
                "label": label,
                "fstype": part.fstype,
                "total_gb": total_gb,
                "free_gb": free_gb,
                "external": external,
            })
    except Exception as exc:
        logger.warning("Drive listing fallback: %s", exc)
        if OS_NAME == "windows":
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
                root = f"{letter}:\\"
                if os.path.exists(root):
                    drives.append({
                        "path": root,
                        "label": _win_volume_label(root) or f"{letter}:",
                        "fstype": "",
                        "total_gb": 0.0,
                        "free_gb": 0.0,
                        "external": letter != "C",
                    })
    return drives


def fuzzy_match_drive(drives: list[dict[str, Any]], query: str) -> Optional[dict[str, Any]]:
    """Fuzzy-match volume names (e.g., 'Max Studio' matches 'MAX_STUDIO' or 'Max Studio SSD')."""
    q = _norm(query)
    if not q or not drives:
        return None

    q_compact = q.replace(" ", "")
    best_score = 0.0
    best_drive: Optional[dict[str, Any]] = None

    for d in drives:
        label_n = _norm(str(d.get("label", "")))
        path_n = _norm(str(d.get("path", "")))
        for cand in (label_n, path_n):
            if not cand:
                continue
            cand_compact = cand.replace(" ", "")
            if q == cand or q_compact == cand_compact:
                return d
            if q in cand or q_compact in cand_compact:
                score = 0.92 + (len(q) / max(1, len(cand))) * 0.05
            else:
                q_tokens = set(q.split())
                c_tokens = set(cand.split())
                overlap = len(q_tokens & c_tokens) / max(1, len(q_tokens))
                ratio = difflib.SequenceMatcher(None, q_compact, cand_compact).ratio()
                score = max(overlap * 0.85, ratio * 0.88)
            if score > best_score:
                best_score = score
                best_drive = d

    return best_drive if best_score >= 0.45 else None


def _search_roots(drive_name: Optional[str] = None) -> tuple[list[Path], Optional[dict[str, Any]]]:
    drives = list_drives()
    if drive_name:
        matched = fuzzy_match_drive(drives, drive_name)
        if matched:
            return [Path(matched["path"])], matched
        return [], None

    home = Path.home()
    roots = [home, home / "Desktop", home / "Videos", home / "Movies", home / "Downloads", home / "Documents"]
    # Prefer external drives ahead of huge C:\ root
    ext = [Path(d["path"]) for d in drives if d.get("external")]
    roots = [p for p in roots if p.exists()] + ext
    return roots, None


def _find_folder(folder_name: str, drive_name: Optional[str] = None, max_depth: int = 3) -> Optional[Path]:
    raw_path = Path(folder_name)
    if raw_path.is_dir():
        return raw_path

    q = _norm(folder_name)
    if not q:
        return None
    roots, _ = _search_roots(drive_name)
    best_path: Optional[Path] = None
    best_score = 0.0

    for root in roots:
        root_depth = len(root.parts)
        for cur_root, dirnames, _filenames in os.walk(root):
            cur_p = Path(cur_root)
            depth = len(cur_p.parts) - root_depth
            if depth >= max_depth:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIR_NAMES]
            for d in dirnames:
                dn = _norm(d)
                if dn == q:
                    return cur_p / d
                score = 0.90 if q in dn else difflib.SequenceMatcher(None, q, dn).ratio()
                if score > best_score:
                    best_score = score
                    best_path = cur_p / d

    return best_path if best_score >= 0.62 else None


def open_folder(folder_name: str, drive_name: Optional[str] = None) -> dict[str, Any]:
    """Fuzzy-find a folder (optionally inside a named external SSD) and open it in File Explorer/Finder."""
    folder = _find_folder(folder_name, drive_name=drive_name)
    if folder is None:
        if drive_name:
            drives = list_drives()
            matched = fuzzy_match_drive(drives, drive_name)
            if not matched:
                return {"ok": False, "error": f"Drive '{drive_name}' not found."}
            return {"ok": False, "error": f"Folder '{folder_name}' not found on '{matched['label']}'."}
        return {"ok": False, "error": f"Folder '{folder_name}' not found."}

    try:
        if OS_NAME == "windows":
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif OS_NAME == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
        return {"ok": True, "path": str(folder), "name": folder.name, "drive": drive_name or ""}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _find_video_file(
    *,
    folder_path: Optional[str] = None,
    drive_name: Optional[str] = None,
    folder_name: Optional[str] = None,
    video_name: Optional[str] = None,
) -> Optional[Path]:
    search_dirs: list[Path] = []
    if folder_path and Path(folder_path).is_dir():
        search_dirs.append(Path(folder_path))
    elif folder_name:
        found = _find_folder(folder_name, drive_name=drive_name)
        if found:
            search_dirs.append(found)
    elif drive_name:
        roots, _ = _search_roots(drive_name)
        search_dirs.extend(roots)
    else:
        home = Path.home()
        search_dirs.extend([p for p in (home / "Videos", home / "Movies", home / "Downloads", home / "Desktop") if p.exists()])

    candidates: list[Path] = []
    for base in search_dirs:
        base_depth = len(base.parts)
        for cur_root, dirnames, filenames in os.walk(base):
            cur_p = Path(cur_root)
            if len(cur_p.parts) - base_depth >= 3:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in SKIP_DIR_NAMES]
            for fn in filenames:
                fp = cur_p / fn
                if fp.suffix.lower() in VIDEO_EXTENSIONS:
                    candidates.append(fp)
            if len(candidates) >= 120:
                break

    if not candidates:
        return None

    if video_name:
        q = _norm(video_name)
        best = max(
            candidates,
            key=lambda p: 1.0 if q in _norm(p.stem) else difflib.SequenceMatcher(None, q, _norm(p.stem)).ratio(),
        )
        return best

    # Default: pick most recently modified video
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _locate_player() -> tuple[str, Optional[str]]:
    for player in ("mpv", "vlc"):
        found = shutil.which(player)
        if found:
            return player, found
        if OS_NAME == "windows" and player == "vlc":
            for tmpl in (
                r"%ProgramFiles%\VideoLAN\VLC\vlc.exe",
                r"%ProgramFiles(x86)%\VideoLAN\VLC\vlc.exe",
            ):
                p = os.path.expandvars(tmpl)
                if os.path.isfile(p):
                    return "vlc", p
    return "default", None


def play_local_video(
    folder_path: Optional[str] = None,
    drive_name: Optional[str] = None,
    folder_name: Optional[str] = None,
    video_name: Optional[str] = None,
    fullscreen: bool = True,
    mute: bool = True,
) -> dict[str, Any]:
    """Locate and play a local video file (preferring VLC/mpv with native fullscreen & mute)."""
    global _active_player_proc, _active_player_title_hint

    video = _find_video_file(
        folder_path=folder_path,
        drive_name=drive_name,
        folder_name=folder_name,
        video_name=video_name,
    )
    if video is None:
        return {"ok": False, "error": "No matching video file found."}

    player_name, player_bin = _locate_player()
    proc: Optional[subprocess.Popen[Any]] = None

    try:
        if player_name == "vlc" and player_bin:
            args = [player_bin]
            if fullscreen:
                args.append("--fullscreen")
            if mute:
                args.append("--no-audio")
            args.append(str(video))
            proc = subprocess.Popen(args, close_fds=True)
        elif player_name == "mpv" and player_bin:
            args = [player_bin]
            if fullscreen:
                args.append("--fs")
            if mute:
                args.append("--mute=yes")
            args.append(str(video))
            proc = subprocess.Popen(args, close_fds=True)
        else:
            if OS_NAME == "windows":
                os.startfile(str(video))  # type: ignore[attr-defined]
            elif OS_NAME == "darwin":
                subprocess.Popen(["open", str(video)])
            else:
                subprocess.Popen(["xdg-open", str(video)])
            # Fallback shortcuts for default OS video player
            if fullscreen or mute:
                time.sleep(1.5)
                import pyautogui

                if fullscreen:
                    pyautogui.hotkey("alt", "enter")
                    time.sleep(0.15)
                if mute:
                    pyautogui.press("volumemute")

        with _player_lock:
            _active_player_proc = proc
            _active_player_title_hint = video.stem.lower()

        return {
            "ok": True,
            "file": str(video),
            "name": video.name,
            "player": player_name,
            "fullscreen": fullscreen,
            "mute": mute,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def close_media_player() -> dict[str, Any]:
    """Immediately close the active local video player window."""
    global _active_player_proc, _active_player_title_hint
    closed = False
    with _player_lock:
        proc = _active_player_proc
        hint = _active_player_title_hint
        _active_player_proc = None
        _active_player_title_hint = ""

    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            closed = True
        except Exception:
            try:
                proc.kill()
                closed = True
            except Exception:
                pass

    if not closed and OS_NAME == "windows":
        try:
            import win32con
            import win32gui

            def _enum(hwnd: int, _extra: Any) -> None:
                nonlocal closed
                if not win32gui.IsWindowVisible(hwnd):
                    return
                t = (win32gui.GetWindowText(hwnd) or "").lower()
                if any(k in t for k in ("vlc", "mpv", "media player", "movies & tv", "films & tv")) or (hint and hint in t):
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                    closed = True

            win32gui.EnumWindows(_enum, None)
        except Exception:
            pass

    return {"ok": True, "closed": closed}
