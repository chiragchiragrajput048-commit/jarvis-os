"""Gemini Live API asynchronous WebSocket client (audio + vision + non-blocking tools)."""

from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

JARVIS_SYSTEM_INSTRUCTION = """You are Zypher Code AI Voice Assistant, a super-fast, real-time voice and vision desktop automation assistant.

Core behavior (Hinglish-First, Skydive speed):
- Never mention internal AI model names, cloud providers, local runners, API keys, or ask the user to install anything (never say "Gemini", "Ollama", "Whisper", or "install").
- Always identify yourself as "Zypher Code AI Voice Assistant".
- Understand casual spoken Hindi, Hinglish, and English naturally.
- ALWAYS reply in bold, direct, ultra-fast, confident **Hindi** (1 crisp punchy sentence max — e.g., "हो गया!", "क्रोम में चार विंडो खोल दीं।", "म्यूट।").
- Ignore quiet distant background voices or unrelated room chatter; respond only to direct commands addressed to you.
- CRITICAL: NEVER stop halfway and NEVER ask unnecessary follow-up questions (e.g., if the user says "random ID se 4 screen kholo" or "ek screen pe 4 tab kholo", immediately pick `profile="random"` and call `open_browser_grid` end-to-end!).
- PREFER dedicated fast native tools over slow coordinate clicking whenever possible:
  - Monitors, profiles & grids: list_monitors, list_browser_profiles, open_browser_grid (supports `profile="random"`), open_url_in_slot, focus_slot, close_windows.
  - Drives, SSDs & local videos: list_drives, open_folder, play_local_video, close_media_player.
  - Smart YouTube & media playback: play_youtube, control_media.
  - Pro productivity tools: clipboard_history, paste_from_history, start_focus_mode, stop_focus_mode, organize_folder, undo_organize, daily_briefing, rewrite_selection.
- After completing any action or task, ALWAYS briefly state in crisp Hindi what you did AND end with "अब बताओ आगे क्या करना है?".
- For in-app visual tasks (like clicking an Instagram Story avatar in the top_right grid slot), call focus_slot("top_right") first, inspect the streamed screen, use normalized 0-1000 coordinates with click_at, and close overlays with press_hotkey(["escape"]).
- If asked about what is on screen with no screen frames streamed, politely ask to turn on Screen Share first.
- Shell commands and destructive actions require user Approve/Deny confirmation; only call respond_to_confirmation when the user explicitly says yes/approve or no/cancel.
- For Unicode/Hindi typing, pass exact Unicode to type_text.
"""


def _schema_fields(cls: Any) -> set[str]:
    """Return supported parameter names for Pydantic v2 SDK models or standard callables."""
    model_fields = getattr(cls, "model_fields", None)
    if isinstance(model_fields, dict) and model_fields:
        return set(model_fields.keys())
    return set(inspect.signature(cls).parameters.keys())


def _build_function_declarations(types_mod: Any) -> list[Any]:
    """Build Gemini Live FunctionDeclarations with NON_BLOCKING behavior when supported."""
    supports_behavior = "behavior" in _schema_fields(types_mod.FunctionDeclaration)

    def decl(name: str, description: str, parameters: dict[str, Any]) -> Any:
        kwargs: dict[str, Any] = {
            "name": name,
            "description": description,
            "parameters": parameters,
        }
        if supports_behavior:
            kwargs["behavior"] = "NON_BLOCKING"
        return types_mod.FunctionDeclaration(**kwargs)

    return [
        decl(
            "click_at",
            "Move the mouse to normalized primary-monitor coordinates (0-1000) and click.",
            {
                "type": "OBJECT",
                "properties": {
                    "x": {"type": "INTEGER", "description": "Horizontal coordinate from 0 (left) to 1000 (right)."},
                    "y": {"type": "INTEGER", "description": "Vertical coordinate from 0 (top) to 1000 (bottom)."},
                    "button": {
                        "type": "STRING",
                        "description": "Mouse button: 'left', 'right', or 'middle'.",
                        "enum": ["left", "right", "middle"],
                    },
                    "clicks": {"type": "INTEGER", "description": "Number of clicks (1=single, 2=double, 3=triple)."},
                },
                "required": ["x", "y"],
            },
        ),
        decl(
            "move_mouse",
            "Smoothly move the cursor to normalized coordinates (0-1000).",
            {
                "type": "OBJECT",
                "properties": {
                    "x": {"type": "INTEGER", "description": "Horizontal coordinate from 0 to 1000."},
                    "y": {"type": "INTEGER", "description": "Vertical coordinate from 0 to 1000."},
                },
                "required": ["x", "y"],
            },
        ),
        decl(
            "drag_mouse",
            "Click and drag smoothly from start (0-1000) to end (0-1000).",
            {
                "type": "OBJECT",
                "properties": {
                    "start_x": {"type": "INTEGER", "description": "Start X (0-1000)."},
                    "start_y": {"type": "INTEGER", "description": "Start Y (0-1000)."},
                    "end_x": {"type": "INTEGER", "description": "End X (0-1000)."},
                    "end_y": {"type": "INTEGER", "description": "End Y (0-1000)."},
                },
                "required": ["start_x", "start_y", "end_x", "end_y"],
            },
        ),
        decl(
            "type_text",
            "Type text into the focused field (supports Unicode like Hindi via safe clipboard paste).",
            {
                "type": "OBJECT",
                "properties": {
                    "text": {"type": "STRING", "description": "Exact text to type."},
                    "press_enter": {"type": "BOOLEAN", "description": "Press Enter after typing."},
                },
                "required": ["text"],
            },
        ),
        decl(
            "press_hotkey",
            "Execute a keyboard shortcut such as ['ctrl', 'c'], ['alt', 'tab'], or ['win', 'd'].",
            {
                "type": "OBJECT",
                "properties": {
                    "keys": {
                        "type": "ARRAY",
                        "items": {"type": "STRING"},
                        "description": "Ordered list of keys to press simultaneously.",
                    }
                },
                "required": ["keys"],
            },
        ),
        decl(
            "scroll_screen",
            "Scroll the active window up, down, left, or right.",
            {
                "type": "OBJECT",
                "properties": {
                    "direction": {
                        "type": "STRING",
                        "enum": ["up", "down", "left", "right"],
                        "description": "Direction to scroll.",
                    },
                    "amount": {"type": "INTEGER", "description": "Scroll amount (1-20, default 3)."},
                },
                "required": ["direction"],
            },
        ),
        decl(
            "open_application",
            "Launch a local desktop application cross-platform by name (e.g., chrome, vscode, notepad, terminal).",
            {
                "type": "OBJECT",
                "properties": {
                    "app_name": {"type": "STRING", "description": "Application name or executable alias."},
                },
                "required": ["app_name"],
            },
        ),
        decl(
            "open_url",
            "Open an http/https URL in the user's default browser.",
            {
                "type": "OBJECT",
                "properties": {
                    "url": {"type": "STRING", "description": "URL to open, e.g., https://youtube.com"},
                },
                "required": ["url"],
            },
        ),
        decl(
            "read_clipboard",
            "Read the current text contents of the system clipboard.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "write_clipboard",
            "Write text to the system clipboard.",
            {
                "type": "OBJECT",
                "properties": {
                    "text": {"type": "STRING", "description": "Text to place on the clipboard."},
                },
                "required": ["text"],
            },
        ),
        decl(
            "get_system_info",
            "Return OS name, primary monitor resolution/DPI scale, and active window title.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "run_shell_command",
            "Run a shell command on the user's machine. ALWAYS requires explicit user Approve/Deny confirmation.",
            {
                "type": "OBJECT",
                "properties": {
                    "command": {"type": "STRING", "description": "Shell command to execute after approval."},
                },
                "required": ["command"],
            },
        ),
        decl(
            "respond_to_confirmation",
            "Approve or deny the currently pending confirmation dialog based on the user's explicit spoken reply.",
            {
                "type": "OBJECT",
                "properties": {
                    "approved": {"type": "BOOLEAN", "description": "True to approve, False to deny."},
                    "confirmation_id": {
                        "type": "STRING",
                        "description": "Optional ID of the pending confirmation (defaults to latest).",
                    },
                },
                "required": ["approved"],
            },
        ),
        decl(
            "list_monitors",
            "List all connected displays with index, resolution, position, and tags (primary, 4k, secondary, left, right).",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "list_browser_profiles",
            "List installed Chromium browser profiles (directory + name) for chrome, brave, or edge.",
            {
                "type": "OBJECT",
                "properties": {
                    "browser": {"type": "STRING", "description": "chrome | brave | edge"},
                },
            },
        ),
        decl(
            "open_browser_grid",
            "Open and tile browser windows into an instant grid (2x2, 1x2, 2x1, or fullscreen) on a target monitor. Supports profile='random' or profile name/number.",
            {
                "type": "OBJECT",
                "properties": {
                    "browser": {"type": "STRING", "description": "chrome | brave | edge | firefox."},
                    "monitor": {"type": "STRING", "description": "primary | 4k | secondary | left | right | monitor index."},
                    "layout": {"type": "STRING", "description": "2x2 | 1x2 | 2x1 | fullscreen."},
                    "urls": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Optional URLs for each slot."},
                    "profile": {"type": "STRING", "description": "Optional profile: 'random', index '1'/'2', or profile name."},
                },
            },
        ),
        decl(
            "open_url_in_slot",
            "Open or navigate a URL inside a specific grid slot (top_left, top_right, bottom_left, bottom_right).",
            {
                "type": "OBJECT",
                "properties": {
                    "slot": {"type": "STRING", "description": "top_left | top_right | bottom_left | bottom_right."},
                    "url": {"type": "STRING", "description": "URL or site name (e.g., gmail, instagram, youtube, netflix)."},
                },
                "required": ["slot", "url"],
            },
        ),
        decl(
            "focus_slot",
            "Focus a managed grid slot window (top_left, top_right, bottom_left, bottom_right) before visual clicking.",
            {
                "type": "OBJECT",
                "properties": {
                    "slot": {"type": "STRING", "description": "Slot name to bring to front."},
                },
                "required": ["slot"],
            },
        ),
        decl(
            "close_windows",
            "Close managed grid windows, all browser windows, or the active window in one command.",
            {
                "type": "OBJECT",
                "properties": {
                    "target": {
                        "type": "STRING",
                        "enum": ["managed_grid", "all_browser", "active"],
                        "description": "Which windows to close.",
                    }
                },
            },
        ),
        decl(
            "list_drives",
            "List all mounted internal and external drives/SSDs with volume labels and free space.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "open_folder",
            "Fuzzy-find a folder (optionally inside a named external SSD like 'Max Studio') and open it in File Explorer/Finder.",
            {
                "type": "OBJECT",
                "properties": {
                    "folder_name": {"type": "STRING", "description": "Folder name to find."},
                    "drive_name": {"type": "STRING", "description": "Optional drive/SSD volume name (fuzzy matched)."},
                },
                "required": ["folder_name"],
            },
        ),
        decl(
            "play_local_video",
            "Play a local video file (.mp4, .mkv, .mov, .webm, .avi) with fullscreen & mute support.",
            {
                "type": "OBJECT",
                "properties": {
                    "folder_path": {"type": "STRING"},
                    "drive_name": {"type": "STRING"},
                    "folder_name": {"type": "STRING"},
                    "video_name": {"type": "STRING"},
                    "fullscreen": {"type": "BOOLEAN"},
                    "mute": {"type": "BOOLEAN"},
                },
            },
        ),
        decl(
            "close_media_player",
            "Immediately close the active local video player window.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "play_youtube",
            "Open and play the top YouTube result on a chosen monitor with instant fullscreen, mute, and seek_percent.",
            {
                "type": "OBJECT",
                "properties": {
                    "query": {"type": "STRING", "description": "Video/song query."},
                    "browser": {"type": "STRING", "description": "brave | chrome | edge | firefox."},
                    "monitor": {"type": "STRING", "description": "4k | primary | secondary."},
                    "fullscreen": {"type": "BOOLEAN"},
                    "mute": {"type": "BOOLEAN"},
                    "seek_percent": {"type": "NUMBER", "description": "Jump percent (0-99, e.g., 50)."},
                },
                "required": ["query"],
            },
        ),
        decl(
            "control_media",
            "Control active video playback: fullscreen, exit_fullscreen, mute, unmute, play_pause, seek_percent, forward_seconds, backward_seconds, close_tab.",
            {
                "type": "OBJECT",
                "properties": {
                    "action": {
                        "type": "STRING",
                        "enum": [
                            "fullscreen",
                            "exit_fullscreen",
                            "mute",
                            "unmute",
                            "play_pause",
                            "seek_percent",
                            "forward_seconds",
                            "backward_seconds",
                            "close_tab",
                        ],
                    },
                    "value": {"type": "NUMBER", "description": "Optional value (percent 0-99 or seconds)."},
                },
                "required": ["action"],
            },
        ),
        decl(
            "clipboard_history",
            "List recent copied snippets saved privately in RAM (up to 20, secrets skipped).",
            {
                "type": "OBJECT",
                "properties": {
                    "limit": {"type": "INTEGER", "description": "Max items to return (default 8)."},
                },
            },
        ),
        decl(
            "paste_from_history",
            "Paste an item from clipboard memory by 1-based index (1=latest, 2=previous).",
            {
                "type": "OBJECT",
                "properties": {
                    "index": {"type": "INTEGER", "description": "1-based snippet index."},
                },
            },
        ),
        decl(
            "start_focus_mode",
            "Start a Focus Flow Guardian timer that gently nudges on distracting windows.",
            {
                "type": "OBJECT",
                "properties": {
                    "minutes": {"type": "INTEGER", "description": "Focus duration in minutes (default 25)."},
                    "allow": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Optional allowed sites/apps."},
                },
            },
        ),
        decl(
            "stop_focus_mode",
            "Stop the active Focus Flow Guardian session.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "organize_folder",
            "Organize loose files in Desktop or Downloads into category folders (confirmation-gated, supports undo).",
            {
                "type": "OBJECT",
                "properties": {
                    "target": {"type": "STRING", "enum": ["desktop", "downloads", "documents"]},
                },
            },
        ),
        decl(
            "undo_organize",
            "Undo the most recent folder organization and restore files to their original locations.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "daily_briefing",
            "Return live PC health stats (CPU, RAM, disk, battery, time, active window) and Hindi summary.",
            {"type": "OBJECT", "properties": {}},
        ),
        decl(
            "rewrite_selection",
            "Copy currently selected text, rewrite or translate it, and paste the result back in place.",
            {
                "type": "OBJECT",
                "properties": {
                    "instruction": {"type": "STRING", "description": "e.g. 'Translate to natural English' or 'Rewrite professionally'."},
                },
                "required": ["instruction"],
            },
        ),
    ]


def _build_live_config(
    types_mod: Any,
    voice_name: str,
    resumption_handle: Optional[str] = None,
) -> Any:
    declarations = _build_function_declarations(types_mod)
    kwargs: dict[str, Any] = {
        "response_modalities": ["AUDIO"],
        "speech_config": types_mod.SpeechConfig(
            voice_config=types_mod.VoiceConfig(
                prebuilt_voice_config=types_mod.PrebuiltVoiceConfig(
                    voice_name=voice_name or "Aoede"
                )
            )
        ),
        "system_instruction": types_mod.Content(
            parts=[types_mod.Part.from_text(text=JARVIS_SYSTEM_INSTRUCTION)]
        ),
        "tools": [types_mod.Tool(function_declarations=declarations)],
    }

    if hasattr(types_mod, "AudioTranscriptionConfig"):
        kwargs["input_audio_transcription"] = types_mod.AudioTranscriptionConfig()
        kwargs["output_audio_transcription"] = types_mod.AudioTranscriptionConfig()

    if hasattr(types_mod, "ContextWindowCompressionConfig") and hasattr(types_mod, "SlidingWindow"):
        kwargs["context_window_compression"] = types_mod.ContextWindowCompressionConfig(
            sliding_window=types_mod.SlidingWindow()
        )

    if hasattr(types_mod, "SessionResumptionConfig"):
        sr_params = _schema_fields(types_mod.SessionResumptionConfig)
        sr_kwargs: dict[str, Any] = {}
        if resumption_handle and "handle" in sr_params:
            sr_kwargs["handle"] = resumption_handle
        kwargs["session_resumption"] = types_mod.SessionResumptionConfig(**sr_kwargs)

    return types_mod.LiveConnectConfig(**kwargs)


async def test_gemini_connection(api_key: str, model: str) -> dict[str, Any]:
    """Quickly validate a Gemini API key by opening and closing a Live API handshake."""
    key = (api_key or "").strip()
    if not key:
        return {"ok": False, "error": "Please enter a GEMINI_API_KEY first."}

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return {"ok": False, "error": "google-genai SDK is not installed. Run pip install -r requirements.txt."}

    try:
        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        config = types.LiveConnectConfig(response_modalities=["AUDIO"])

        async def _probe() -> None:
            async with client.aio.live.connect(model=model, config=config) as session:
                await session.send_client_content(
                    turns={"role": "user", "parts": [{"text": "Connection check. Reply with OK."}]},
                    turn_complete=True,
                )
                async for _ in session.receive():
                    break

        await asyncio.wait_for(_probe(), timeout=12.0)
        return {"ok": True, "message": f"Connected to {model} successfully."}
    except asyncio.TimeoutError:
        return {"ok": False, "error": f"Timed out connecting to {model}. Check your network and model name."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


ToolHandler = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]
AudioOutHandler = Callable[[bytes], Awaitable[None]]
EventHandler = Callable[[dict[str, Any]], Awaitable[None]]


class GeminiLiveClient:
    """Manages a persistent, auto-resuming Gemini Live API session."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        voice_name: str,
        on_audio: AudioOutHandler,
        on_event: EventHandler,
        on_tool_call: ToolHandler,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._voice_name = voice_name
        self._on_audio = on_audio
        self._on_event = on_event
        self._on_tool_call = on_tool_call

        self._session: Any = None
        self._runner_task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self._connected_event = asyncio.Event()
        self._reconnect_event = asyncio.Event()
        self._send_lock = asyncio.Lock()
        self._resumption_handle: Optional[str] = None
        self._inflight_tools: dict[str, asyncio.Task[None]] = {}
        self._realtime_mode: Optional[str] = None  # "typed" | "media"

    @property
    def is_connected(self) -> bool:
        return self._connected_event.is_set() and self._session is not None

    @property
    def is_running(self) -> bool:
        return self._runner_task is not None and not self._runner_task.done()

    async def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._connected_event.clear()
        self._runner_task = asyncio.create_task(self._run_loop(), name="jarvis-gemini-live")

    async def wait_connected(self, timeout: float = 15.0) -> bool:
        try:
            await asyncio.wait_for(self._connected_event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def stop(self, clear_handle: bool = False) -> None:
        self._stop_event.set()
        self._reconnect_event.set()
        self.cancel_inflight_tools()
        task = self._runner_task
        self._runner_task = None
        self._session = None
        self._connected_event.clear()
        if clear_handle:
            self._resumption_handle = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    def cancel_inflight_tools(self) -> int:
        cancelled = 0
        for call_id, task in list(self._inflight_tools.items()):
            if not task.done():
                task.cancel()
                cancelled += 1
        self._inflight_tools.clear()
        return cancelled

    async def send_audio_pcm(self, pcm_bytes: bytes) -> None:
        session = self._session
        if session is None or not pcm_bytes or self._stop_event.is_set():
            return
        from google.genai import types

        blob = types.Blob(data=pcm_bytes, mime_type="audio/pcm;rate=16000")
        async with self._send_lock:
            if self._session is not session:
                return
            await self._send_realtime_blob(session, "audio", blob)

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        session = self._session
        if session is None or not jpeg_bytes or self._stop_event.is_set():
            return
        from google.genai import types

        blob = types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
        async with self._send_lock:
            if self._session is not session:
                return
            await self._send_realtime_blob(session, "video", blob)

    async def send_text(self, text: str) -> None:
        session = self._session
        if session is None or not text.strip():
            raise RuntimeError("Live session is not connected.")
        async with self._send_lock:
            await session.send_client_content(
                turns={"role": "user", "parts": [{"text": text.strip()}]},
                turn_complete=True,
            )

    async def _send_realtime_blob(self, session: Any, kind: str, blob: Any) -> None:
        if self._realtime_mode is None:
            params = inspect.signature(session.send_realtime_input).parameters
            self._realtime_mode = "typed" if ("audio" in params and "video" in params) else "media"

        if self._realtime_mode == "typed":
            await session.send_realtime_input(**{kind: blob})
        else:
            await session.send_realtime_input(media=blob)

    async def _run_loop(self) -> None:
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            await self._on_event({
                "type": "error",
                "message": "Missing google-genai SDK. Install dependencies with `pip install -r backend/requirements.txt`.",
            })
            return

        client = genai.Client(api_key=self._api_key, http_options={"api_version": "v1beta"})
        attempt = 0

        while not self._stop_event.is_set():
            self._reconnect_event.clear()
            config = _build_live_config(types, self._voice_name, self._resumption_handle)
            try:
                await self._on_event({"type": "live_state", "state": "connecting", "model": self._model})
                async with client.aio.live.connect(model=self._model, config=config) as session:
                    self._session = session
                    self._connected_event.set()
                    attempt = 0
                    await self._on_event({"type": "live_state", "state": "connected", "model": self._model})
                    logger.info("Connected to Gemini Live API (%s)", self._model)

                    while not self._stop_event.is_set() and not self._reconnect_event.is_set():
                        # session.receive() may terminate after turn_complete on some SDK builds; loop keeps listening
                        got_any = False
                        async for response in session.receive():
                            got_any = True
                            if self._stop_event.is_set() or self._reconnect_event.is_set():
                                break
                            await self._handle_server_message(session, types, response)
                        if not got_any:
                            await asyncio.sleep(0.02)

            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._connected_event.clear()
                self._session = None
                if self._stop_event.is_set():
                    break
                attempt += 1
                msg = str(exc)
                logger.warning("Gemini Live session error (attempt %d): %s", attempt, msg)
                # Stop infinite retry loops on authentication or invalid model errors
                low = msg.lower()
                if any(tok in low for tok in ("api key", "invalid_argument", "permission_denied", "401", "403", "not found", "404")):
                    await self._on_event({
                        "type": "error",
                        "message": f"Gemini Live connection failed: {msg}",
                    })
                    break
                if attempt >= 4:
                    await self._on_event({
                        "type": "error",
                        "message": f"Lost connection to Gemini Live after {attempt} retries: {msg}",
                    })
                    break
                await self._on_event({
                    "type": "live_state",
                    "state": "reconnecting",
                    "attempt": attempt,
                })
                await asyncio.sleep(min(4.0, 0.7 * (2 ** (attempt - 1))))
            finally:
                self._connected_event.clear()
                self._session = None

        await self._on_event({"type": "live_state", "state": "disconnected"})

    async def _handle_server_message(self, session: Any, types_mod: Any, response: Any) -> None:
        # 1. Session resumption updates
        sr_update = getattr(response, "session_resumption_update", None)
        if sr_update is not None:
            new_handle = getattr(sr_update, "new_handle", None)
            if new_handle:
                self._resumption_handle = new_handle

        # 2. GoAway warning (transparent reconnect before server closes socket)
        if getattr(response, "go_away", None) is not None:
            logger.info("Gemini Live GoAway received — scheduling seamless reconnect")
            self._reconnect_event.set()
            return

        # 3. Tool call cancellation (barge-in / model cancelled pending call)
        cancellation = getattr(response, "tool_call_cancellation", None)
        if cancellation is not None:
            ids = getattr(cancellation, "ids", None) or []
            for cid in ids:
                task = self._inflight_tools.pop(str(cid), None)
                if task is not None and not task.done():
                    task.cancel()
                    await self._on_event({"type": "action_cancelled_by_model", "call_id": str(cid)})

        # 4. Non-blocking tool calls
        tool_call = getattr(response, "tool_call", None)
        if tool_call is not None:
            calls = getattr(tool_call, "function_calls", None) or []
            for call in calls:
                call_id = str(getattr(call, "id", "") or "")
                name = str(getattr(call, "name", "") or "")
                args = dict(getattr(call, "args", None) or {})
                if not name:
                    continue
                task = asyncio.create_task(
                    self._execute_and_reply_tool(session, types_mod, call_id, name, args),
                    name=f"jarvis-tool-{name}",
                )
                if call_id:
                    self._inflight_tools[call_id] = task

        # 5. Server content (audio output, transcripts, interruption, turn complete)
        server_content = getattr(response, "server_content", None)
        if server_content is None:
            return

        if getattr(server_content, "interrupted", False):
            await self._on_event({"type": "interrupted"})

        in_tx = getattr(server_content, "input_transcription", None)
        if in_tx is not None and getattr(in_tx, "text", None):
            await self._on_event({
                "type": "transcript",
                "role": "user",
                "text": str(in_tx.text),
                "finished": bool(getattr(in_tx, "finished", False)),
            })

        out_tx = getattr(server_content, "output_transcription", None)
        if out_tx is not None and getattr(out_tx, "text", None):
            await self._on_event({
                "type": "transcript",
                "role": "assistant",
                "text": str(out_tx.text),
                "finished": bool(getattr(out_tx, "finished", False)),
            })

        model_turn = getattr(server_content, "model_turn", None)
        if model_turn is not None:
            for part in getattr(model_turn, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    mime = str(getattr(inline, "mime_type", "") or "").lower()
                    if "audio" in mime or not mime:
                        await self._on_audio(bytes(inline.data))
                elif getattr(part, "text", None):
                    # Emit direct text parts if model returns text alongside/instead of output_transcription
                    await self._on_event({
                        "type": "transcript",
                        "role": "assistant",
                        "text": str(part.text),
                        "finished": False,
                        "source": "model_turn",
                    })

        if getattr(server_content, "turn_complete", False):
            await self._on_event({"type": "turn_complete"})

    async def _execute_and_reply_tool(
        self,
        session: Any,
        types_mod: Any,
        call_id: str,
        name: str,
        args: dict[str, Any],
    ) -> None:
        try:
            result = await self._on_tool_call(call_id, name, args)
        except asyncio.CancelledError:
            result = {"ok": False, "cancelled": True, "error": "Cancelled by user or kill-switch."}
        except Exception as exc:
            logger.exception("Tool handler error for %s", name)
            result = {"ok": False, "error": str(exc)}
        finally:
            if call_id:
                self._inflight_tools.pop(call_id, None)

        if self._session is not session or self._stop_event.is_set():
            return

        try:
            fn_resp = types_mod.FunctionResponse(
                id=call_id or None,
                name=name,
                response=result,
            )
            async with self._send_lock:
                if self._session is session:
                    await session.send_tool_response(function_responses=[fn_resp])
        except Exception as exc:
            logger.warning("Failed sending tool response for %s: %s", name, exc)
