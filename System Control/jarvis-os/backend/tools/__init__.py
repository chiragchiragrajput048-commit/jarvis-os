"""Dedicated native Python PC automation tools for Skydive-speed execution."""

from tools.browser_smart import control_media, play_youtube
from tools.storage_media import (
    close_media_player,
    fuzzy_match_drive,
    list_drives,
    open_folder,
    play_local_video,
)
from tools.window_manager import (
    close_windows,
    compute_grid_rects,
    focus_slot,
    list_monitors,
    open_browser_grid,
    open_url_in_slot,
    resolve_browser_binary,
)

__all__ = [
    "list_monitors",
    "compute_grid_rects",
    "resolve_browser_binary",
    "open_browser_grid",
    "open_url_in_slot",
    "focus_slot",
    "close_windows",
    "list_drives",
    "fuzzy_match_drive",
    "open_folder",
    "play_local_video",
    "close_media_player",
    "play_youtube",
    "control_media",
]
