"""Silent vision tasks for 'Circle to Ask' (Screen X-Ray) and 'Guide Me' Spotlight Mode."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
from typing import Any, Optional

import httpx
from PIL import Image

logger = logging.getLogger(__name__)

# Fast silent vision model cascade (never exposed to end users)
_FAST_VISION_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_CODE_BLOCK_RE = re.compile(r"```(?:[a-zA-Z0-9_+-]+)?\s*\n(.*?)```", re.DOTALL)


def _optimize_image(image_bytes: bytes, max_width: int = 1280, quality: int = 82) -> bytes:
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    if img.width > max_width:
        ratio = max_width / float(img.width)
        img = img.resize((max_width, max(1, int(round(img.height * ratio)))), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


def extract_code_fix(text: str) -> str:
    """Extract fixed code block if present, otherwise return empty string."""
    match = _CODE_BLOCK_RE.search(text or "")
    return match.group(1).strip() if match else ""


async def _try_local_vision(
    *,
    ollama_url: str,
    prompt: str,
    jpeg_bytes: bytes,
) -> Optional[str]:
    try:
        async with httpx.AsyncClient(timeout=1.5) as probe:
            tags_resp = await probe.get(f"{ollama_url.rstrip('/')}/api/tags")
            if tags_resp.status_code != 200:
                return None
            models = [str(m.get("name", "")) for m in tags_resp.json().get("models", []) if m.get("name")]
        vision_model = next(
            (m for m in models if any(tok in m.lower() for tok in ("vl", "vision", "llava", "gemma3", "minicpm"))),
            None,
        )
        if not vision_model:
            return None
        b64 = base64.b64encode(jpeg_bytes).decode("ascii")
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{ollama_url.rstrip('/')}/api/chat",
                json={
                    "model": vision_model,
                    "stream": False,
                    "messages": [{"role": "user", "content": prompt, "images": [b64]}],
                },
            )
            if resp.status_code == 200:
                return str(resp.json().get("message", {}).get("content", "")).strip() or None
    except Exception:
        return None
    return None


async def _try_cloud_vision(
    *,
    api_key: str,
    prompt: str,
    jpeg_bytes: bytes,
) -> Optional[str]:
    if not api_key:
        return None
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return None

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    part_img = types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")

    for model_name in _FAST_VISION_MODELS:
        try:
            resp = await client.aio.models.generate_content(
                model=model_name,
                contents=[prompt, part_img],
            )
            text = (getattr(resp, "text", None) or "").strip()
            if text:
                return text
        except Exception as exc:
            logger.debug("Vision fallback skipped (%s): %s", model_name, str(exc)[:140])
            continue
    return None


async def analyze_screen_crop(
    *,
    image_bytes: bytes,
    question: str,
    ollama_url: str,
    api_key: str,
) -> dict[str, Any]:
    """Answer a 'Circle to Ask' question on a cropped desktop region silently."""
    jpeg = _optimize_image(image_bytes, max_width=1280, quality=85)
    q = (question or "Explain clearly what is shown here.").strip()
    prompt = (
        "You are Zypher Code AI Voice Assistant. "
        "The user selected a small region of their computer screen and asked:\n"
        f'"{q}"\n\n'
        "Rules:\n"
        "- Respond directly, concisely, and clearly in the SAME language/script asked (if Hindi/Hinglish is requested, answer in simple Hindi/Hinglish).\n"
        "- If asked to fix code or an error, briefly explain the bug in 1 line and put ONLY the corrected code inside a single ``` code block so the user can auto-type it.\n"
        "- Never mention internal AI model names, API keys, or installing any software."
    )

    text = await _try_local_vision(ollama_url=ollama_url, prompt=prompt, jpeg_bytes=jpeg)
    if not text:
        text = await _try_cloud_vision(api_key=api_key, prompt=prompt, jpeg_bytes=jpeg)

    if not text:
        return {
            "ok": False,
            "answer": "Could not analyze this selection right now. Please try again in a moment.",
            "code_fix": "",
        }
    return {
        "ok": True,
        "answer": text,
        "code_fix": extract_code_fix(text),
    }


def _parse_guide_json(raw: str) -> list[dict[str, Any]]:
    candidates = [raw.strip()]
    m = _JSON_BLOCK_RE.search(raw)
    if m:
        candidates.insert(0, m.group(1).strip())
    elif "{" in raw and "}" in raw:
        s = raw.find("{")
        e = raw.rfind("}")
        if e > s:
            candidates.append(raw[s : e + 1])

    for cand in candidates:
        try:
            data = json.loads(cand)
        except json.JSONDecodeError:
            continue
        steps_raw = data.get("steps") if isinstance(data, dict) else data if isinstance(data, list) else None
        if not isinstance(steps_raw, list):
            continue
        cleaned: list[dict[str, Any]] = []
        for item in steps_raw[:6]:
            if not isinstance(item, dict):
                continue
            try:
                x = max(20, min(980, int(round(float(item.get("x", 500))))))
                y = max(20, min(980, int(round(float(item.get("y", 500))))))
                radius = max(22, min(110, int(round(float(item.get("radius", 42))))))
            except (TypeError, ValueError):
                continue
            label = str(item.get("label", "Look here")).strip()[:60]
            instruction = str(item.get("instruction", label)).strip()[:180]
            cleaned.append({"x": x, "y": y, "radius": radius, "label": label, "instruction": instruction})
        if cleaned:
            return cleaned
    return []


async def locate_guide_steps(
    *,
    image_bytes: bytes,
    question: str,
    ollama_url: str,
    api_key: str,
) -> dict[str, Any]:
    """Locate on-screen UI elements step-by-step for 'Guide Me' Spotlight Mode."""
    jpeg = _optimize_image(image_bytes, max_width=1280, quality=80)
    prompt = (
        "You are Zypher Code AI Voice Assistant acting as an interactive on-screen teacher.\n"
        f'The user asks: "{question}"\n\n'
        "Look carefully at the attached desktop screenshot and identify 1 to 4 step-by-step UI targets to highlight with a spotlight ring.\n"
        "Respond with ONLY valid JSON (no extra commentary) in this exact format:\n"
        '{"steps": [{"x": 120, "y": 48, "radius": 38, "label": "Click Settings", "instruction": "Short friendly instruction in the user\'s language."}]}\n\n'
        "Coordinates x and y MUST be integers normalized from 0 to 1000 relative to the screenshot (0,0 = top-left, 1000,1000 = bottom-right).\n"
        "radius should roughly match the button/control size in pixels at 1280px width (typically 28–75).\n"
        "If the exact setting is inside a menu that isn't open yet, point Step 1 to the menu/button the user should click first."
    )

    raw = await _try_local_vision(ollama_url=ollama_url, prompt=prompt, jpeg_bytes=jpeg)
    if not raw:
        raw = await _try_cloud_vision(api_key=api_key, prompt=prompt, jpeg_bytes=jpeg)

    steps = _parse_guide_json(raw or "")
    if not steps:
        return {
            "ok": False,
            "steps": [],
            "message": "I couldn't spot that control on your current screen. Open the app window first and try again.",
        }
    return {"ok": True, "steps": steps}
