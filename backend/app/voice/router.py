"""
Pit-Wall Voice Radio Router (Zero Google Cloud Credits Required).
Provides:
- POST /api/voice/transcribe: Audio STT via optional local faster-whisper or free Groq Whisper (whisper-large-v3-turbo),
  acting as a cross-browser fallback for browsers where Web Speech API is disabled (e.g. Brave / Firefox).
- POST /api/voice/synthesize: Open-source neural TTS via edge-tts (default en-GB-RyanNeural),
  complementing client-side browser speechSynthesis.
- GET /api/voice/status: Reports voice capability flags.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

import edge_tts
import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.app.auth.dependencies import get_current_user
from backend.app.llm import get_groq_config

logger = logging.getLogger("pitwall.voice")

router = APIRouter(prefix="/api/voice", tags=["Voice Radio"])

DEFAULT_TTS_VOICE = "en-GB-RyanNeural"
MAX_AUDIO_BYTES = 10 * 1024 * 1024  # 10 MB cap
MAX_TTS_CHARS = 1200


class SynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    voice: Optional[str] = Field(default=DEFAULT_TTS_VOICE)


def strip_markdown_for_speech(raw_text: str) -> str:
    """Clean markdown formatting, URLs, and code fences so TTS reads naturally."""
    txt = raw_text or ""
    txt = re.sub(r"```[\s\S]*?```", " ", txt)
    txt = re.sub(r"`([^`]+)`", r"\1", txt)
    txt = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", txt)
    txt = re.sub(r"https?://\S+", " ", txt)
    txt = re.sub(r"[*_~>#|]+", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) > MAX_TTS_CHARS:
        txt = txt[:MAX_TTS_CHARS].rsplit(" ", 1)[0].strip() + "."
    return txt


def _has_faster_whisper() -> bool:
    return bool(importlib.util.find_spec("faster_whisper"))


def _transcribe_with_faster_whisper(audio_bytes: bytes, suffix: str) -> str:
    """Optional offline local transcription when faster-whisper is installed."""
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel("base.en", device="cpu", compute_type="int8")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(audio_bytes)
        tmp.flush()
        segments, _ = model.transcribe(tmp.name, language="en")
        return " ".join((seg.text or "").strip() for seg in segments).strip()


@router.get("/status")
async def voice_status(_user: Any = Depends(get_current_user)) -> Dict[str, Any]:
    """Return available backend voice STT/TTS capabilities."""
    groq_cfg = get_groq_config()
    return {
        "tts_neural_available": True,
        "default_voice": DEFAULT_TTS_VOICE,
        "stt_backend_available": bool(groq_cfg.get("api_key") or _has_faster_whisper()),
        "stt_provider": (
            "faster_whisper"
            if _has_faster_whisper()
            else ("groq_whisper" if groq_cfg.get("api_key") else "browser_only")
        ),
        "google_credits_required": False,
    }


@router.post("/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    _user: Any = Depends(get_current_user),
) -> Dict[str, Any]:
    """Transcribe uploaded microphone audio via local faster-whisper or Groq Whisper."""
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio recording received.")
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio recording exceeds 10 MB limit.")

    filename = (file.filename or "radio.webm").strip() or "radio.webm"
    suffix = Path(filename).suffix or ".webm"

    if _has_faster_whisper():
        try:
            text = await asyncio.to_thread(_transcribe_with_faster_whisper, audio_bytes, suffix)
            return {"text": text, "provider": "faster_whisper"}
        except Exception as exc:
            logger.warning(f"Local faster-whisper transcription failed cleanly: {exc}")

    groq_cfg = get_groq_config()
    groq_key = groq_cfg.get("api_key") or ""
    if not groq_key:
        raise HTTPException(
            status_code=503,
            detail="Backend speech transcription is not configured; browser speech recognition can still be used.",
        )

    url = f"{groq_cfg['base_url']}/audio/transcriptions"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0)) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {groq_key}"},
                data={
                    "model": "whisper-large-v3-turbo",
                    "language": "en",
                    "response_format": "json",
                },
                files={
                    "file": (
                        filename,
                        audio_bytes,
                        file.content_type or "audio/webm",
                    )
                },
            )
            resp.raise_for_status()
            payload = resp.json()
            text = str(payload.get("text") or "").strip()
            return {"text": text, "provider": "groq_whisper"}
    except httpx.HTTPStatusError as exc:
        logger.warning(f"Groq Whisper HTTP {exc.response.status_code}: {exc.response.text[:200]}")
        raise HTTPException(status_code=502, detail="Speech transcription service temporarily unavailable.") from exc
    except Exception as exc:
        logger.warning(f"Groq Whisper transcription error: {exc}")
        raise HTTPException(status_code=502, detail="Could not transcribe audio clip.") from exc


@router.post("/synthesize")
async def synthesize_speech(
    req: SynthesizeRequest,
    _user: Any = Depends(get_current_user),
) -> StreamingResponse:
    """Synthesize clean Formula 1 Race Engineer speech (MP3) using edge-tts."""
    clean_text = strip_markdown_for_speech(req.text)
    if not clean_text:
        raise HTTPException(status_code=400, detail="No speakable text provided.")

    voice_name = (req.voice or DEFAULT_TTS_VOICE).strip() or DEFAULT_TTS_VOICE
    if not re.fullmatch(r"[a-zA-Z]{2,3}-[A-Z]{2}-[A-Za-z0-9]+Neural", voice_name):
        voice_name = DEFAULT_TTS_VOICE

    buf = io.BytesIO()
    try:
        communicate = edge_tts.Communicate(clean_text, voice_name, rate="+4%")
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                buf.write(chunk["data"])
    except Exception as exc:
        logger.warning(f"edge-tts synthesis failed cleanly: {exc}")
        raise HTTPException(status_code=502, detail="Neural voice synthesis temporarily unavailable.") from exc

    audio_data = buf.getvalue()
    if not audio_data:
        raise HTTPException(status_code=502, detail="Neural voice synthesis returned empty audio.")

    return StreamingResponse(
        io.BytesIO(audio_data),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
