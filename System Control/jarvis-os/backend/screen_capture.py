"""Ultra-fast, low-CPU, DPI-aware screen capture powered by mss + Pillow."""

from __future__ import annotations

import asyncio
import ctypes
import io
import logging
import platform
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger(__name__)

_dpi_initialized = False


def enable_dpi_awareness() -> None:
    """Ensure Windows reports physical pixel coordinates across mixed/HiDPI displays."""
    global _dpi_initialized
    if _dpi_initialized:
        return
    _dpi_initialized = True
    if platform.system() != "Windows":
        return
    try:
        # Per-monitor DPI awareness v2 (Windows 10+)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            logger.debug("Could not set Windows DPI awareness", exc_info=True)


@dataclass(frozen=True)
class MonitorGeometry:
    left: int
    top: int
    width: int
    height: int
    scale_factor: float = 1.0

    def to_dict(self) -> dict[str, int | float]:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "scale_factor": self.scale_factor,
        }


def get_primary_monitor_geometry() -> MonitorGeometry:
    """Return the primary monitor geometry in physical pixels."""
    enable_dpi_awareness()
    try:
        import mss

        with mss.mss() as sct:
            # monitors[1] is the primary monitor; monitors[0] is the virtual bounding box
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            scale = _detect_scale_factor()
            return MonitorGeometry(
                left=int(mon["left"]),
                top=int(mon["top"]),
                width=int(mon["width"]),
                height=int(mon["height"]),
                scale_factor=scale,
            )
    except Exception as exc:
        logger.warning("Fallback monitor detection after mss error: %s", exc)
        return MonitorGeometry(left=0, top=0, width=1920, height=1080, scale_factor=1.0)


def _detect_scale_factor() -> float:
    if platform.system() == "Windows":
        try:
            user32 = ctypes.windll.user32
            dpi = user32.GetDpiForSystem()
            if dpi and dpi > 0:
                return round(float(dpi) / 96.0, 2)
        except Exception:
            pass
    return 1.0


FrameCallback = Callable[[bytes, int, int, float], None]


class ScreenCaptureManager:
    """Dedicated background thread capturing JPEG screen frames only when enabled."""

    def __init__(
        self,
        fps: float = 1.0,
        max_width: int = 1280,
        jpeg_quality: int = 70,
    ) -> None:
        self._fps = max(0.2, min(2.0, fps))
        self._max_width = max(480, min(1920, max_width))
        self._jpeg_quality = max(30, min(95, jpeg_quality))

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._latest_frame: Optional[bytes] = None
        self._latest_size: tuple[int, int] = (0, 0)
        self._on_frame: Optional[FrameCallback] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    @property
    def latest_frame(self) -> Optional[bytes]:
        with self._lock:
            return self._latest_frame

    @property
    def latest_size(self) -> tuple[int, int]:
        with self._lock:
            return self._latest_size

    def configure(
        self,
        *,
        fps: Optional[float] = None,
        max_width: Optional[int] = None,
        jpeg_quality: Optional[int] = None,
    ) -> None:
        with self._lock:
            if fps is not None:
                self._fps = max(0.2, min(2.0, fps))
            if max_width is not None:
                self._max_width = max(480, min(1920, max_width))
            if jpeg_quality is not None:
                self._jpeg_quality = max(30, min(95, jpeg_quality))

    def start(self, loop: asyncio.AbstractEventLoop, on_frame: FrameCallback) -> None:
        """Start capturing on a dedicated thread. Safe to call repeatedly."""
        with self._lock:
            self._loop = loop
            self._on_frame = on_frame
            if self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._capture_loop,
                name="jarvis-screen-capture",
                daemon=True,
            )
            self._thread.start()
            logger.info("Screen capture started (fps=%.2f, max_width=%d)", self._fps, self._max_width)

    def stop(self) -> None:
        """Immediately halt screen capture and purge cached frame for privacy."""
        with self._lock:
            self._stop_event.set()
            thread = self._thread
            self._thread = None
            self._latest_frame = None
            self._latest_size = (0, 0)
            self._on_frame = None
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=1.5)
        logger.info("Screen capture stopped and frame buffer cleared")

    def _capture_loop(self) -> None:
        enable_dpi_awareness()
        try:
            import mss
            from PIL import Image
        except ImportError as exc:
            logger.error("Screen capture dependencies missing (mss/Pillow): %s", exc)
            return

        # mss instances are thread-local (GDI/X11 handles cannot cross threads safely)
        with mss.mss() as sct:
            while not self._stop_event.is_set():
                started = time.monotonic()
                with self._lock:
                    fps = self._fps
                    max_width = self._max_width
                    quality = self._jpeg_quality
                    callback = self._on_frame
                    loop = self._loop

                try:
                    monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    raw = sct.grab(monitor)
                    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

                    if img.width > max_width:
                        ratio = max_width / float(img.width)
                        new_height = max(1, int(round(img.height * ratio)))
                        img = img.resize((max_width, new_height), Image.Resampling.BILINEAR)

                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=quality, optimize=False)
                    jpeg_bytes = buf.getvalue()
                    width, height = img.size

                    if self._stop_event.is_set():
                        break

                    with self._lock:
                        self._latest_frame = jpeg_bytes
                        self._latest_size = (width, height)

                    if callback is not None and loop is not None and not loop.is_closed():
                        loop.call_soon_threadsafe(callback, jpeg_bytes, width, height, time.time())
                except Exception as exc:
                    logger.warning("Screen capture frame error: %s", exc)

                interval = 1.0 / max(0.2, fps)
                elapsed = time.monotonic() - started
                remaining = interval - elapsed
                if remaining > 0:
                    self._stop_event.wait(timeout=remaining)
