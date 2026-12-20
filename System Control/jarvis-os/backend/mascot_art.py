"""Shared Cloud Mascot asset loader and 10-color studio tint renderer."""

from __future__ import annotations

import io
import json
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from config import DOT_COLOR_MAP, DOT_COLORS

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
BLANK_PATH = ASSETS_DIR / "mascot_cloud_blank.png"
ORIG_PATH = ASSETS_DIR / "mascot_cloud.png"
MASK_PATH = ASSETS_DIR / "mascot_body_mask.png"
FACE_PATH = ASSETS_DIR / "mascot_face.json"

_LOCK = threading.Lock()
_BASE_CACHE: dict[str, Any] = {}


def _load_base() -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    with _LOCK:
        if "blank" in _BASE_CACHE:
            return _BASE_CACHE["blank"], _BASE_CACHE["mask"], _BASE_CACHE["face"]
        src = BLANK_PATH if BLANK_PATH.exists() else ORIG_PATH
        blank_img = Image.open(src).convert("RGBA")
        blank_arr = np.array(blank_img, dtype=np.float32)
        if MASK_PATH.exists():
            mask_arr = np.array(Image.open(MASK_PATH).convert("L"), dtype=np.float32) / 255.0
        else:
            mask_arr = np.zeros(blank_arr.shape[:2], dtype=np.float32)
        if FACE_PATH.exists():
            face = json.loads(FACE_PATH.read_text(encoding="utf-8"))
        else:
            face = {
                "size": [256, 256],
                "left_eye": {"cx": 91.2, "cy": 135.6, "r": 13.8},
                "right_eye": {"cx": 164.7, "cy": 135.4, "r": 13.8},
                "mouth": {"cx": 127.2, "cy": 148.0, "w": 28.0, "h": 14.0},
            }
        _BASE_CACHE["blank"] = blank_arr
        _BASE_CACHE["mask"] = mask_arr
        _BASE_CACHE["face"] = face
        return blank_arr, mask_arr, face


def get_face_meta() -> dict[str, Any]:
    _, _, face = _load_base()
    return face


def get_color_spec(color_id: str) -> dict[str, Any]:
    return DOT_COLOR_MAP.get((color_id or "lavender").strip().lower(), DOT_COLORS[0])


def render_tinted_rgba(color_id: str) -> Image.Image:
    """Return a 256x256 RGBA PIL image of the blank cloud mascot tinted to `color_id`."""
    spec = get_color_spec(color_id)
    blank_arr, mask_arr, _ = _load_base()
    b_rgb = blank_arr[:, :, :3]
    b_a = blank_arr[:, :, 3:4]
    b_luma = (0.299 * b_rgb[:, :, 0] + 0.587 * b_rgb[:, :, 1] + 0.114 * b_rgb[:, :, 2]) / 255.0
    t = np.clip((b_luma - 0.72) / 0.24, 0.0, 1.0)[:, :, None]
    sh_rgb = np.array(spec["sh"], dtype=np.float32)
    hi_rgb = np.array(spec["hi"], dtype=np.float32)
    target = sh_rgb * (1.0 - t) + hi_rgb * t
    m = mask_arr[:, :, None]
    out = b_rgb * (1.0 - m) + target * m
    rgba = np.clip(np.dstack([out, b_a]), 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


@lru_cache(maxsize=12)
def render_preview_png_bytes(color_id: str, size: int = 128) -> bytes:
    """Render a crisp PNG preview with neutral happy eyes & smile for Settings UI."""
    spec = get_color_spec(color_id)
    im = render_tinted_rgba(spec["id"])
    face = get_face_meta()
    d = ImageDraw.Draw(im, "RGBA")
    is_dark = bool(spec.get("dark"))
    lx, ly = face["left_eye"]["cx"], face["left_eye"]["cy"]
    rx, ry = face["right_eye"]["cx"], face["right_eye"]["cy"]
    er = face["left_eye"]["r"]
    mx, my = face["mouth"]["cx"], face["mouth"]["cy"]

    if is_dark:
        for ex, ey in ((lx, ly), (rx, ry)):
            d.ellipse((ex - er, ey - er, ex + er, ey + er), fill=(242, 244, 250, 255))
            d.ellipse((ex - 6, ey - 6, ex + 6, ey + 6), fill=(30, 34, 46, 255))
            d.ellipse((ex - 8, ey - 9, ex - 2, ey - 3), fill=(255, 255, 255, 245))
        d.arc((mx - 12, my - 10, mx + 12, my + 8), start=18, end=162, fill=(242, 244, 250, 255), width=4)
    else:
        dark = (26, 28, 36, 255)
        for ex, ey in ((lx, ly), (rx, ry)):
            d.ellipse((ex - er, ey - er, ex + er, ey + er), fill=dark)
            d.ellipse((ex - 8.5, ey - 9, ex - 1.5, ey - 2), fill=(255, 255, 255, 248))
            d.ellipse((ex + 2, ey + 2, ex + 6, ey + 6), fill=(255, 255, 255, 180))
        d.arc((mx - 12, my - 10, mx + 12, my + 8), start=18, end=162, fill=dark, width=4)

    clamped = max(48, min(256, int(size)))
    if clamped != 256:
        im = im.resize((clamped, clamped), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()
