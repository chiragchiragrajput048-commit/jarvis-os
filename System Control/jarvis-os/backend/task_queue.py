"""Non-blocking concurrent voice steering task queue + zero-latency local kill-word interceptor."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

# Instant local voice kill-words checked BEFORE any model or LLM call
_KILL_PATTERNS = (
    re.compile(r"\bband ho jao?\b", re.I),
    re.compile(r"\bruk jao?\b", re.I),
    re.compile(r"\bsab band kar(?:o| de| do)?\b", re.I),
    re.compile(r"\bsab ruk jao?\b", re.I),
    re.compile(r"\bcancel everything\b", re.I),
    re.compile(r"\bstop\s+(?:jarvis|zypher|zypher code|everything|all|now)\b", re.I),
)

_EXACT_KILL_WORDS = {
    "stop",
    "ruk",
    "ruko",
    "band",
    "cancel",
    "abort",
    "halt",
    "stop it",
    "chup",
    "shant",
}


def is_kill_phrase(text: str) -> bool:
    """Return True if spoken text is an instant emergency stop phrase (zero LLM latency)."""
    cleaned = re.sub(r"[?!.,।]+$", "", (text or "").strip().lower()).strip()
    if not cleaned:
        return False
    if cleaned in _EXACT_KILL_WORDS:
        return True
    return any(p.search(cleaned) for p in _KILL_PATTERNS)


class TaskQueueManager:
    """Executes user commands concurrently in FIFO order while mic stays 100% non-blocking."""

    def __init__(self, handler: Callable[[str], Awaitable[None]]) -> None:
        self._handler = handler
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._worker_task: Optional[asyncio.Task[None]] = None
        self._current_task: Optional[asyncio.Task[None]] = None
        self._running = False

    def start(self) -> None:
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._running = True
        self._worker_task = asyncio.create_task(self._worker_loop(), name="zypher-task-queue")

    @property
    def pending_count(self) -> int:
        return self._queue.qsize()

    @property
    def is_busy(self) -> bool:
        return self._current_task is not None and not self._current_task.done()

    async def enqueue(self, text: str) -> int:
        cleaned = (text or "").strip()
        if not cleaned:
            return self._queue.qsize()
        self.start()
        await self._queue.put(cleaned)
        return self._queue.qsize()

    def cancel_all(self) -> int:
        """Immediately flush every queued command and abort the active task."""
        drained = 0
        while True:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
                drained += 1
            except asyncio.QueueEmpty:
                break
        if self._current_task is not None and not self._current_task.done():
            self._current_task.cancel()
            drained += 1
        return drained

    async def shutdown(self) -> None:
        self._running = False
        self.cancel_all()
        if self._worker_task is not None and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except (asyncio.CancelledError, Exception):
                pass

    async def _worker_loop(self) -> None:
        while self._running:
            try:
                text = await self._queue.get()
            except asyncio.CancelledError:
                break
            try:
                self._current_task = asyncio.create_task(self._handler(text))
                await self._current_task
            except asyncio.CancelledError:
                logger.info("Active queued task cancelled immediately.")
            except Exception as exc:
                logger.warning("Queued task error: %s", exc)
            finally:
                self._current_task = None
                self._queue.task_done()
