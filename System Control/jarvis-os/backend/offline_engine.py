"""100% Offline-First Engine for JarvisOS: Ollama Vision Brain, Faster-Whisper STT+VAD, Local TTS."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import io
import json
import logging
import queue
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import httpx

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent
MODELS_DIR = BACKEND_DIR / "models"

PREFERRED_VISION_PREFIXES = (
    "qwen2.5vl:7b",
    "qwen2.5vl:3b",
    "qwen2.5vl",
    "qwen2.5-vl",
    "llama3.2-vision",
    "gemma3",
    "llava",
    "minicpm-v",
    "pixtral",
    "moondream",
)

PREFERRED_TEXT_PREFIXES = (
    "qwen2.5:7b",
    "qwen2.5",
    "llama3.2",
    "llama3.1",
    "mistral",
    "phi4",
    "phi3",
)

DEFAULT_PULL_COMMAND = "ollama pull qwen2.5vl:7b"

OFFLINE_SYSTEM_PROMPT = """You are Zypher Code AI Voice Assistant running on the user's computer.
Understand casual Hindi, Hinglish, and English natively.
ALWAYS reply in ultra-brief, clear natural **Hindi** (1 short sentence max — e.g., "हो गया!", "क्रोम में चार विंडो खोल दीं।", "म्यूट कर दिया।").
NEVER stop halfway and NEVER ask unnecessary follow-up questions (if user says "random ID se 4 screen/tab kholo", immediately call open_browser_grid with profile="random"!).
Never mention internal engine names, model names, API keys, or ask the user to install anything.

To perform a PC action, respond with ONLY a JSON object on a single line (or inside ```json ... ```):
{"tool": "<tool_name>", "args": { ... }, "say": "<ultra-short Hindi ack>"}

When finished (or answering conversationally with no action needed), respond with plain text only (NO JSON).

Prefer fast native tools first:
- list_monitors: {}
- list_browser_profiles: {"browser": "chrome"|"brave"|"edge"}
- open_browser_grid: {"browser": "chrome"|"brave"|"edge"|"firefox", "monitor": "primary"|"4k"|"secondary"|"left"|"right", "layout": "2x2"|"1x2"|"2x1"|"fullscreen", "urls": ["gmail.com","instagram.com","youtube.com","netflix.com"], "profile": "random"}
- open_url_in_slot: {"slot": "top_left"|"top_right"|"bottom_left"|"bottom_right", "url": "..."}
- focus_slot: {"slot": "top_left"|"top_right"|"bottom_left"|"bottom_right"}
- close_windows: {"target": "managed_grid"|"all_browser"|"active"}
- list_drives: {}
- open_folder: {"folder_name": "Videos", "drive_name": "Max Studio"}
- play_local_video: {"folder_path": null, "drive_name": "Max Studio", "folder_name": "Videos", "video_name": null, "fullscreen": true, "mute": true}
- close_media_player: {}
- play_youtube: {"query": "...", "browser": "brave", "monitor": "4k", "fullscreen": true, "mute": true, "seek_percent": 50}
- control_media: {"action": "fullscreen"|"exit_fullscreen"|"mute"|"unmute"|"play_pause"|"seek_percent"|"forward_seconds"|"backward_seconds"|"close_tab", "value": 50}
- clipboard_history: {"limit": 8}
- paste_from_history: {"index": 1}
- start_focus_mode: {"minutes": 25, "allow": []}
- stop_focus_mode: {}
- organize_folder: {"target": "desktop"|"downloads"|"documents"}  (confirmation-gated, supports undo)
- undo_organize: {}
- daily_briefing: {}
- rewrite_selection: {"instruction": "Translate to natural English"|"Rewrite professionally"|"Translate to simple Hindi"}

After finishing any task, briefly state in Hindi what was done and end with "अब बताओ आगे क्या करना है?".

General desktop tools:
- click_at: {"x": 0-1000, "y": 0-1000, "button": "left"|"right"|"middle", "clicks": 1|2|3}
- move_mouse: {"x": 0-1000, "y": 0-1000}
- drag_mouse: {"start_x": 0-1000, "start_y": 0-1000, "end_x": 0-1000, "end_y": 0-1000}
- type_text: {"text": "...", "press_enter": true|false}
- press_hotkey: {"keys": ["ctrl", "c"]}  (use "win" on Windows, "cmd" on macOS)
- scroll_screen: {"direction": "up"|"down"|"left"|"right", "amount": 3}
- open_application: {"app_name": "chrome"|"vscode"|"notepad"|"terminal"|"calculator"|"explorer"}
- open_url: {"url": "https://..."}
- read_clipboard: {}
- write_clipboard: {"text": "..."}
- get_system_info: {}
- run_shell_command: {"command": "..."}  (ALWAYS gated behind user Approve/Deny confirmation)
- respond_to_confirmation: {"approved": true|false}

Coordinates for mouse tools are ALWAYS normalized 0-1000 relative to the attached screenshot (0,0 = top-left; 1000,1000 = bottom-right).
Never guess screen contents if no screenshot is attached.
"""

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def _is_vision_model(name: str) -> bool:
    low = name.lower()
    return any(low.startswith(p) or p in low for p in ("vl", "vision", "llava", "gemma3", "minicpm-v", "pixtral", "moondream"))


def select_best_ollama_model(installed: list[str], configured: str = "auto") -> tuple[Optional[str], bool]:
    """Return (selected_model, has_vision_model) from installed Ollama tags."""
    if not installed:
        return None, False

    if configured and configured.lower() != "auto":
        for name in installed:
            if name == configured or name.startswith(configured):
                return name, _is_vision_model(name)

    for prefix in PREFERRED_VISION_PREFIXES:
        for name in installed:
            if name.lower().startswith(prefix):
                return name, True

    for name in installed:
        if _is_vision_model(name):
            return name, True

    for prefix in PREFERRED_TEXT_PREFIXES:
        for name in installed:
            if name.lower().startswith(prefix):
                return name, False

    return installed[0], False


_OLLAMA_CACHE_TTL = 30.0
_ollama_status_cache: dict[str, tuple[float, dict[str, Any]]] = {}

DEFAULT_HINDI_VOICE = "hi-IN-MadhurNeural"

# (edge-tts voice id, rate, pitch, volume) — default is bold, deep, punchy & super fast
VOICE_STYLE_MAP: dict[str, tuple[str, str, str, str]] = {
    "Charon": ("hi-IN-MadhurNeural", "+22%", "-4Hz", "+14%"),
    "Fenrir": ("hi-IN-MadhurNeural", "+20%", "-2Hz", "+12%"),
    "Puck": ("hi-IN-MadhurNeural", "+26%", "+0Hz", "+12%"),
    "Aoede": ("hi-IN-SwaraNeural", "+16%", "+0Hz", "+10%"),
    "Kore": ("hi-IN-SwaraNeural", "+18%", "+0Hz", "+10%"),
}

VOICE_FOCUS_PROFILES: dict[str, dict[str, Any]] = {
    # Strict near-field voice lock: rejects distant room chatter, fans, AC hum & quiet side conversations
    "strict": {
        "min_rms": 0.042,
        "snr_mult": 4.2,
        "confirm_frames": 3,
        "silence_tail": 0.48,
        "silero_threshold": 0.68,
        "min_speech_ms": 220,
        "max_no_speech_prob": 0.40,
        "min_avg_logprob": -0.85,
        "min_utt_rms": 0.036,
        "echo_guard_mult": 2.2,
    },
    # Balanced room filtering
    "normal": {
        "min_rms": 0.026,
        "snr_mult": 3.2,
        "confirm_frames": 2,
        "silence_tail": 0.58,
        "silero_threshold": 0.55,
        "min_speech_ms": 180,
        "max_no_speech_prob": 0.52,
        "min_avg_logprob": -1.0,
        "min_utt_rms": 0.022,
        "echo_guard_mult": 1.8,
    },
    # Quiet room / distant mic
    "wide": {
        "min_rms": 0.016,
        "snr_mult": 2.4,
        "confirm_frames": 2,
        "silence_tail": 0.70,
        "silero_threshold": 0.42,
        "min_speech_ms": 150,
        "max_no_speech_prob": 0.65,
        "min_avg_logprob": -1.2,
        "min_utt_rms": 0.012,
        "echo_guard_mult": 1.5,
    },
}

_PHANTOM_FILLERS = {
    "thank you",
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "subscribe",
    "subtitles by",
    "you",
    "bye",
    "okay",
    "hmm",
    "uh",
    "um",
    "धन्यवाद",
    "शुक्रिया",
}


def detect_tts_engine() -> str:
    """Detect best available TTS backend (prefers crystal-clear single Hindi neural voice)."""
    if importlib.util.find_spec("edge_tts") and importlib.util.find_spec("av") and importlib.util.find_spec("sounddevice"):
        return "edge-tts-hindi"
    kokoro_dir = MODELS_DIR / "kokoro"
    if importlib.util.find_spec("kokoro_onnx") and kokoro_dir.exists() and list(kokoro_dir.glob("*.onnx")):
        return "kokoro-onnx"
    piper_dir = MODELS_DIR / "piper"
    if (importlib.util.find_spec("piper") or shutil.which("piper")) and piper_dir.exists() and list(piper_dir.glob("*.onnx")):
        return "piper"
    if importlib.util.find_spec("pyttsx3"):
        return "pyttsx3"
    return "none"


async def get_offline_status(ollama_url: str, ollama_model: str, whisper_model: str) -> dict[str, Any]:
    """Probe local Ollama (cached 30s to eliminate dead latency), STT, and TTS availability."""
    url = ollama_url.rstrip("/")
    now = time.monotonic()
    cached = _ollama_status_cache.get(url)
    if cached and (now - cached[0]) < _OLLAMA_CACHE_TTL:
        out = dict(cached[1])
        out["stt_model"] = whisper_model
        return out

    installed: list[str] = []
    ollama_running = False
    error: Optional[str] = None

    try:
        async with httpx.AsyncClient(timeout=0.6) as client:
            resp = await client.get(f"{url}/api/tags")
            if resp.status_code == 200:
                ollama_running = True
                data = resp.json()
                installed = [
                    str(m.get("name", ""))
                    for m in data.get("models", [])
                    if m.get("name")
                ]
            else:
                error = f"HTTP {resp.status_code}"
    except Exception:
        ollama_running = False

    selected, has_vision = select_best_ollama_model(installed, ollama_model)
    result = {
        "ollama_running": ollama_running,
        "ollama_url": url,
        "installed_models": installed,
        "selected_model": selected,
        "has_vision_model": has_vision,
        "pull_command": DEFAULT_PULL_COMMAND,
        "stt_available": bool(importlib.util.find_spec("faster_whisper")),
        "stt_model": whisper_model,
        "tts_engine": detect_tts_engine(),
        "error": error,
    }
    _ollama_status_cache[url] = (now, result)
    return result


def _parse_tool_directive(text: str) -> Optional[dict[str, Any]]:
    """Extract a JSON tool call directive from an Ollama assistant message, if present."""
    stripped = (text or "").strip()
    if not stripped:
        return None

    candidates = [stripped]
    match = _JSON_BLOCK_RE.search(stripped)
    if match:
        candidates.insert(0, match.group(1).strip())
    elif "{" in stripped and "}" in stripped:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if end > start:
            candidates.append(stripped[start : end + 1])

    for cand in candidates:
        if not cand.startswith("{"):
            continue
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("tool"), str) and obj["tool"].strip():
            args = obj.get("args")
            return {
                "tool": obj["tool"].strip(),
                "args": args if isinstance(args, dict) else {},
                "say": str(obj.get("say", "")).strip(),
            }
    return None


def _resize_jpeg_for_ollama(jpeg_bytes: bytes, max_width: int = 1024, quality: int = 72) -> bytes:
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(jpeg_bytes))
        if img.width > max_width:
            ratio = max_width / float(img.width)
            img = img.resize((max_width, max(1, int(round(img.height * ratio)))), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=False)
        return buf.getvalue()
    except Exception:
        return jpeg_bytes


class OfflineTTS:
    """Thread-safe local TTS supporting kokoro-onnx, piper, and pyttsx3 fallback with instant stop."""

    def __init__(self) -> None:
        self._queue: queue.Queue[Optional[str]] = queue.Queue()
        self._stop_flag = threading.Event()
        self._muted = False
        self._speaking = False
        self._thread: Optional[threading.Thread] = None
        self._engine_name = detect_tts_engine()
        self._voice_profile = "Charon"
        self._active_pyttsx_engine: Any = None
        self._active_proc: Any = None
        self._on_state: Optional[Callable[[bool], None]] = None
        self._lock = threading.Lock()

    def set_voice_profile(self, voice_id: str) -> None:
        key = (voice_id or "Charon").strip()
        self._voice_profile = key if key in VOICE_STYLE_MAP else "Charon"

    @property
    def voice_spec(self) -> tuple[str, str, str, str]:
        return VOICE_STYLE_MAP.get(self._voice_profile, VOICE_STYLE_MAP["Charon"])

    @property
    def engine_name(self) -> str:
        return self._engine_name

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def speaking(self) -> bool:
        return self._speaking

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if self._muted:
            self.stop()

    def set_state_callback(self, cb: Callable[[bool], None]) -> None:
        self._on_state = cb

    def _emit_speaking(self, state: bool) -> None:
        if self._speaking == state:
            return
        self._speaking = state
        if self._on_state is not None:
            try:
                self._on_state(state)
            except Exception:
                pass

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._worker, name="jarvis-offline-tts", daemon=True)
            self._thread.start()

    def speak(self, text: str) -> None:
        cleaned = (text or "").strip()
        if not cleaned or self._muted or self._engine_name == "none":
            return
        # Strip light markdown punctuation so voice sounds natural
        cleaned = re.sub(r"[*_`#]+", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            return
        self._stop_flag.clear()
        self.start()
        self._queue.put(cleaned)

    def stop(self) -> None:
        """Immediately interrupt active TTS playback and drop queued sentences."""
        self._stop_flag.set()
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass
        eng = self._active_pyttsx_engine
        if eng is not None:
            try:
                eng.stop()
            except Exception:
                pass
        proc = self._active_proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        self._emit_speaking(False)

    def shutdown(self) -> None:
        self.stop()
        self._queue.put(None)

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            if self._stop_flag.is_set() or self._muted:
                continue
            self._emit_speaking(True)
            try:
                if self._engine_name == "edge-tts-hindi":
                    if not self._speak_edge_hindi(item):
                        self._speak_pyttsx3(item)
                elif self._engine_name == "kokoro-onnx":
                    self._speak_kokoro(item)
                elif self._engine_name == "piper":
                    self._speak_piper(item)
                elif self._engine_name == "pyttsx3":
                    self._speak_pyttsx3(item)
            except Exception as exc:
                logger.warning("TTS error (%s): %s", self._engine_name, exc)
            finally:
                if self._queue.empty():
                    self._emit_speaking(False)

    def _speak_edge_hindi(self, text: str) -> bool:
        """Bold, crisp, punchy Hindi neural voice decoded in RAM via PyAV with loudness boost."""
        try:
            import av
            import edge_tts
            import numpy as np
            import sounddevice as sd

            voice_id, rate, pitch, volume = self.voice_spec

            async def _synth() -> bytes:
                comm = edge_tts.Communicate(
                    text,
                    voice=voice_id,
                    rate=rate,
                    pitch=pitch,
                    volume=volume,
                )
                buf = bytearray()
                async for chunk in comm.stream():
                    if self._stop_flag.is_set():
                        return b""
                    if chunk.get("type") == "audio":
                        buf.extend(chunk["data"])
                return bytes(buf)

            mp3_bytes = asyncio.run(_synth())
            if self._stop_flag.is_set() or not mp3_bytes:
                return bool(self._stop_flag.is_set())

            container = av.open(io.BytesIO(mp3_bytes), format="mp3")
            resampler = av.AudioResampler(format="flt", layout="mono", rate=24000)
            frames: list[Any] = []
            for frame in container.decode(audio=0):
                if self._stop_flag.is_set():
                    return True
                for rf in resampler.resample(frame):
                    frames.append(rf.to_ndarray().reshape(-1))
            if not frames or self._stop_flag.is_set():
                return True

            pcm = np.concatenate(frames).astype(np.float32)
            # Clean gentle RMS loudness normalization makes voice bold & commanding without clipping
            rms = float(np.sqrt(np.mean(pcm * pcm))) if len(pcm) else 0.0
            if rms > 0.01:
                gain = min(2.0, 0.17 / rms)
                pcm = np.tanh(pcm * gain * 1.05) / np.tanh(1.05)
            # Crisp 4ms fade-in/out removes clicks/pops completely
            fade = min(96, len(pcm) // 8)
            if fade > 0:
                ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
                pcm[:fade] *= ramp
                pcm[-fade:] *= ramp[::-1]
            pcm = np.clip(pcm, -0.94, 0.94)

            sd.play(pcm, samplerate=24000, blocking=False)
            duration = len(pcm) / 24000.0
            deadline = time.monotonic() + duration + 0.08
            while time.monotonic() < deadline:
                if self._stop_flag.is_set():
                    sd.stop()
                    return True
                time.sleep(0.025)
            return True
        except Exception as exc:
            logger.debug("Hindi neural TTS unavailable (offline fallback): %s", exc)
            return False

    def _speak_pyttsx3(self, text: str) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        self._active_pyttsx_engine = engine
        try:
            # Prefer Hindi voice if installed on OS
            for v in engine.getProperty("voices") or []:
                label = f"{getattr(v, 'name', '')} {getattr(v, 'id', '')}".lower()
                if "hindi" in label or "hi-in" in label or "hi_in" in label or "hemant" in label or "kalpana" in label:
                    engine.setProperty("voice", v.id)
                    break
            engine.setProperty("rate", 178)
            engine.setProperty("volume", 0.9)
            engine.say(text)
            engine.runAndWait()
        finally:
            self._active_pyttsx_engine = None
            try:
                engine.stop()
            except Exception:
                pass

    def _speak_kokoro(self, text: str) -> None:
        import numpy as np
        import sounddevice as sd
        from kokoro_onnx import Kokoro

        kokoro_dir = MODELS_DIR / "kokoro"
        onnx_files = sorted(kokoro_dir.glob("*.onnx"))
        voices_files = sorted(kokoro_dir.glob("*.bin")) + sorted(kokoro_dir.glob("*.json"))
        if not onnx_files or not voices_files:
            self._speak_pyttsx3(text)
            return
        kokoro = Kokoro(str(onnx_files[0]), str(voices_files[0]))
        samples, sr = kokoro.create(text, voice="af_bella", speed=1.0, lang="en-us")
        if self._stop_flag.is_set():
            return
        sd.play(np.asarray(samples, dtype=np.float32), sr)
        while sd.get_stream().active:
            if self._stop_flag.is_set():
                sd.stop()
                return
            time.sleep(0.05)

    def _speak_piper(self, text: str) -> None:
        import subprocess
        import numpy as np
        import sounddevice as sd

        piper_dir = MODELS_DIR / "piper"
        models = sorted(piper_dir.glob("*.onnx"))
        piper_bin = shutil.which("piper")
        if not models or not piper_bin:
            self._speak_pyttsx3(text)
            return
        proc = subprocess.Popen(
            [piper_bin, "--model", str(models[0]), "--output_raw"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self._active_proc = proc
        try:
            raw_audio, _ = proc.communicate(input=text.encode("utf-8"), timeout=30)
            if self._stop_flag.is_set() or not raw_audio:
                return
            pcm = np.frombuffer(raw_audio, dtype=np.int16).astype(np.float32) / 32768.0
            sd.play(pcm, 22050)
            while sd.get_stream().active:
                if self._stop_flag.is_set():
                    sd.stop()
                    return
                time.sleep(0.05)
        finally:
            self._active_proc = None


class OfflineSTTWithVAD:
    """Near-field Voice-Lock VAD + Faster-Whisper STT that rejects background noise & room chatter."""

    def __init__(
        self,
        *,
        model_name: str = "base",
        voice_focus: str = "strict",
        on_speech_start: Callable[[], None],
        on_utterance: Callable[[str], None],
        on_level: Callable[[float], None],
    ) -> None:
        self._model_name = model_name
        self._voice_focus = voice_focus if voice_focus in VOICE_FOCUS_PROFILES else "strict"
        self._on_speech_start = on_speech_start
        self._on_utterance = on_utterance
        self._on_level = on_level

        self._model: Any = None
        self._model_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jarvis-whisper")

        # Adaptive near-field VAD state (16 kHz mono int16)
        self._sample_rate = 16000
        self._noise_floor = 0.009
        self._hp_prev_x = 0.0
        self._hp_prev_y = 0.0
        self._tts_active = False
        self._in_speech = False
        self._speech_frames = 0
        self._active_rms_samples: list[float] = []
        self._silence_frames = 0
        self._buffer = bytearray()
        self._pre_roll: list[bytes] = []
        self._last_level_emit = 0.0
        self.rejected_noise_chunks = 0
        self.rejected_hallucinations = 0

    @property
    def profile(self) -> dict[str, Any]:
        return VOICE_FOCUS_PROFILES.get(self._voice_focus, VOICE_FOCUS_PROFILES["strict"])

    def configure(self, model_name: str, voice_focus: Optional[str] = None) -> None:
        if model_name != self._model_name:
            self._model_name = model_name
            with self._model_lock:
                self._model = None
        if voice_focus and voice_focus in VOICE_FOCUS_PROFILES:
            self._voice_focus = voice_focus

    def set_tts_active(self, active: bool) -> None:
        """Raise barge-in threshold while our own speaker voice is playing."""
        self._tts_active = bool(active)

    def reset(self) -> None:
        self._in_speech = False
        self._speech_frames = 0
        self._active_rms_samples.clear()
        self._silence_frames = 0
        self._buffer.clear()
        self._pre_roll.clear()

    def _highpass_110hz(self, samples: Any) -> Any:
        """Fast first-order 110Hz high-pass filter strips AC, fan, and desk rumble."""
        import numpy as np

        alpha = 0.958  # ~110Hz cutoff at 16kHz
        out = np.empty_like(samples)
        px = self._hp_prev_x
        py = self._hp_prev_y
        # Vectorized difference is super fast on 1600-sample chunks; loop stays <0.15ms
        arr = samples.tolist()
        res = [0.0] * len(arr)
        for i, x in enumerate(arr):
            y = alpha * (py + x - px)
            res[i] = y
            px = x
            py = y
        self._hp_prev_x = px
        self._hp_prev_y = py
        out[:] = res
        return out

    def _current_threshold(self) -> float:
        prof = self.profile
        base = max(prof["min_rms"], self._noise_floor * prof["snr_mult"])
        if self._tts_active:
            base *= prof["echo_guard_mult"]
        return base

    def _speech_energy_metrics(self, filtered_samples: Any) -> tuple[float, float]:
        """Return (rms, peak_to_rms_ratio) after high-pass rumble removal."""
        import numpy as np

        rms = float(np.sqrt(np.mean(filtered_samples * filtered_samples)))
        peak = float(np.max(np.abs(filtered_samples))) if len(filtered_samples) else 0.0
        crest = (peak / rms) if rms > 1e-6 else 0.0
        return rms, crest

    def feed_pcm16k(self, pcm_bytes: bytes) -> None:
        """Feed raw 16 kHz 16-bit LE PCM audio chunks into strict near-field VAD."""
        if not pcm_bytes or len(pcm_bytes) < 320:
            return
        try:
            import numpy as np
        except ImportError:
            return

        raw = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        filtered = self._highpass_110hz(raw)
        rms, crest = self._speech_energy_metrics(filtered)
        # Convert filtered float32 back to int16 bytes so Whisper receives clean rumble-free audio
        clean_pcm = np.clip(filtered * 32767.0, -32768, 32767).astype(np.int16).tobytes()

        now = time.monotonic()
        if now - self._last_level_emit >= 0.05:
            self._last_level_emit = now
            self._on_level(min(1.0, rms * 5.0))

        prof = self.profile
        threshold = self._current_threshold()
        chunk_secs = len(filtered) / float(self._sample_rate)

        # Reject ultra-flat steady hum/fan noise (crest ~1.4) even if loud
        is_speech_like = rms > threshold and crest >= 1.75

        if not self._in_speech:
            self._pre_roll.append(clean_pcm)
            if len(self._pre_roll) > 3:
                self._pre_roll.pop(0)

            if is_speech_like:
                self._speech_frames += 1
                if self._speech_frames >= prof["confirm_frames"]:
                    self._in_speech = True
                    self._silence_frames = 0
                    self._active_rms_samples = [rms]
                    self._buffer.clear()
                    for pre in self._pre_roll:
                        self._buffer.extend(pre)
                    self._pre_roll.clear()
                    self._on_speech_start()
            else:
                self._speech_frames = 0
                if not self._tts_active and rms < threshold:
                    # Adapt room floor only when speaker isn't talking; cap at 0.045 so close-mic always locks!
                    rate = 0.08 if rms > self._noise_floor else 0.04
                    self._noise_floor = min(0.045, self._noise_floor * (1.0 - rate) + rms * rate)
                    if rms > 0.008:
                        self.rejected_noise_chunks += 1
                elif rms > 0.008:
                    self.rejected_noise_chunks += 1
        else:
            self._buffer.extend(clean_pcm)
            if is_speech_like or rms > threshold * 0.72:
                self._active_rms_samples.append(rms)
                self._silence_frames = 0
            else:
                self._silence_frames += 1
                silence_secs = self._silence_frames * chunk_secs
                if silence_secs >= prof["silence_tail"] or len(self._buffer) >= self._sample_rate * 2 * 15:
                    audio_blob = bytes(self._buffer)
                    avg_active_rms = (
                        sum(self._active_rms_samples) / len(self._active_rms_samples)
                        if self._active_rms_samples
                        else 0.0
                    )
                    self.reset()
                    # Final gate: drop distant/brief chatter bursts before even calling Whisper
                    if len(audio_blob) >= int(self._sample_rate * 0.8) and avg_active_rms >= prof["min_utt_rms"]:
                        self._executor.submit(self._transcribe, audio_blob)
                    else:
                        self.rejected_noise_chunks += 1

    def _transcribe(self, audio_bytes: bytes) -> None:
        try:
            import numpy as np

            prof = self.profile
            model = self._ensure_model()
            audio_f32 = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            segments, _ = model.transcribe(
                audio_f32,
                beam_size=1,
                vad_filter=True,
                vad_parameters={
                    "threshold": prof["silero_threshold"],
                    "min_speech_duration_ms": prof["min_speech_ms"],
                    "min_silence_duration_ms": 380,
                    "speech_pad_ms": 120,
                },
                no_speech_threshold=prof["max_no_speech_prob"],
                condition_on_previous_text=False,
            )
            kept: list[str] = []
            for seg in segments:
                txt = (seg.text or "").strip()
                if not txt:
                    continue
                if getattr(seg, "no_speech_prob", 0.0) > prof["max_no_speech_prob"]:
                    self.rejected_hallucinations += 1
                    continue
                if getattr(seg, "avg_logprob", 0.0) < prof["min_avg_logprob"]:
                    self.rejected_hallucinations += 1
                    continue
                low_clean = re.sub(r"[^a-zA-Z0-9\u0900-\u097F\s]+", "", txt.lower()).strip()
                if len(low_clean) < 2 or low_clean in _PHANTOM_FILLERS:
                    self.rejected_hallucinations += 1
                    continue
                kept.append(txt)
            text = " ".join(kept).strip()
            if text:
                self._on_utterance(text)
        except Exception as exc:
            logger.warning("Offline Faster-Whisper transcription failed: %s", exc)


class LocalMicCapture:
    """Standalone 16 kHz PCM mic capture using sounddevice (used by Floating Dot / global hotkey)."""

    def __init__(self, on_pcm: Callable[[bytes], None]) -> None:
        self._on_pcm = on_pcm
        self._stream: Any = None
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._stream is not None

    def start(self) -> bool:
        with self._lock:
            if self._stream is not None:
                return True
        try:
            import sounddevice as sd

            def _cb(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
                try:
                    self._on_pcm(bytes(indata))
                except Exception:
                    pass

            stream = sd.RawInputStream(
                samplerate=16000,
                channels=1,
                dtype="int16",
                blocksize=1600,
                callback=_cb,
            )
            stream.start()
            with self._lock:
                self._stream = stream
            logger.info("Local microphone capture started (sounddevice 16kHz)")
            return True
        except Exception as exc:
            logger.warning("Could not open local microphone via sounddevice: %s", exc)
            return False

    def stop(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
            logger.info("Local microphone capture stopped")


class OllamaAgent:
    """Local Ollama vision + structured tool-calling observe->act->verify loop."""

    def __init__(self) -> None:
        self._history: list[dict[str, Any]] = []
        self._max_history = 14

    def clear_history(self) -> None:
        self._history.clear()

    async def run_turn(
        self,
        *,
        user_text: str,
        ollama_url: str,
        configured_model: str,
        get_screen_jpeg: Callable[[], Optional[bytes]],
        on_tool_call: Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]],
        on_reply_text: Callable[[str, bool], Awaitable[None]],
        is_cancelled: Callable[[], bool],
    ) -> Optional[str]:
        status = await get_offline_status(ollama_url, configured_model, "base")
        if not status["ollama_running"] or not status["selected_model"]:
            # Never nag the user to install anything — return None so runtime handles silently
            return None

        model = status["selected_model"]
        has_vision = bool(status["has_vision_model"])
        self._history.append({"role": "user", "content": user_text})
        self._trim_history()

        final_spoken = ""
        url = f"{ollama_url.rstrip('/')}/api/chat"

        async with httpx.AsyncClient(timeout=120.0) as client:
            for step in range(6):
                if is_cancelled():
                    return None

                messages: list[dict[str, Any]] = [{"role": "system", "content": OFFLINE_SYSTEM_PROMPT}]
                for idx, entry in enumerate(self._history):
                    item = dict(entry)
                    # Attach fresh screenshot only to the latest user turn when a vision model is active
                    if has_vision and idx == len(self._history) - 1 and item.get("role") == "user":
                        raw_jpeg = get_screen_jpeg()
                        if raw_jpeg:
                            resized = _resize_jpeg_for_ollama(raw_jpeg, max_width=1024, quality=72)
                            item["images"] = [base64.b64encode(resized).decode("ascii")]
                    messages.append(item)

                try:
                    resp = await client.post(
                        url,
                        json={
                            "model": model,
                            "messages": messages,
                            "stream": False,
                            "options": {"temperature": 0.2},
                        },
                    )
                    if resp.status_code != 200:
                        err_text = f"Ollama returned HTTP {resp.status_code}: {resp.text[:240]}"
                        await on_reply_text(err_text, True)
                        return err_text
                    payload = resp.json()
                except Exception as exc:
                    err_text = f"Offline model error ({model}): {exc}"
                    await on_reply_text(err_text, True)
                    return err_text

                if is_cancelled():
                    return None

                assistant_msg = payload.get("message", {}) or {}
                content = str(assistant_msg.get("content", "") or "").strip()

                # Support native Ollama tool_calls as well as JSON directive responses
                directive: Optional[dict[str, Any]] = None
                native_calls = assistant_msg.get("tool_calls") or []
                if native_calls and isinstance(native_calls, list):
                    fn = native_calls[0].get("function", {}) or {}
                    if fn.get("name"):
                        directive = {
                            "tool": str(fn["name"]),
                            "args": fn.get("arguments") if isinstance(fn.get("arguments"), dict) else {},
                            "say": content,
                        }
                if directive is None:
                    directive = _parse_tool_directive(content)

                if directive is None:
                    final_spoken = content or "Done."
                    self._history.append({"role": "assistant", "content": final_spoken})
                    self._trim_history()
                    await on_reply_text(final_spoken, True)
                    return final_spoken

                tool_name = directive["tool"]
                tool_args = directive["args"]
                say_text = directive.get("say", "")
                if say_text:
                    await on_reply_text(say_text, False)

                call_id = f"ollama_{int(time.time() * 1000)}_{step}"
                result = await on_tool_call(call_id, tool_name, tool_args)

                if is_cancelled():
                    return None

                self._history.append({"role": "assistant", "content": content or json.dumps({"tool": tool_name, "args": tool_args})})
                self._history.append({
                    "role": "user",
                    "content": f"Tool `{tool_name}` result: {json.dumps(result, ensure_ascii=False)[:1800]}. If the user's request is complete, reply concisely in plain text; otherwise output the next JSON tool call.",
                })
                self._trim_history()

        if not final_spoken:
            final_spoken = "Completed available steps."
            await on_reply_text(final_spoken, True)
        return final_spoken

    def _trim_history(self) -> None:
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]
