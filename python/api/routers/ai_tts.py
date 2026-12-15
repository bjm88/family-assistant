"""Text-to-speech endpoints for Avi.

All responses are ``audio/wav``. The UI plays them via a standard
``<audio>`` element fed an object URL — works over any LAN, still comes
out of the Mac Studio speakers when the browser is on the same machine.

The rendering adapter (ElevenLabs, Kokoro) is chosen by
``AI_VOICE_ADAPTER``. ``/tts/status`` is the cheap probe for the header
badge.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..ai import voice
from ..auth import require_user

logger = logging.getLogger(__name__)
# TTS is a pure text→audio renderer with no per-family scope, but it
# would be a denial-of-service vector left wide open. Require any
# logged-in user.
router = APIRouter(
    prefix="",
    tags=["ai_tts"],
    dependencies=[Depends(require_user)],
)


class SynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    voice: str | None = None
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    gender_hint: str | None = Field(default=None, max_length=32)
    adapter: str | None = Field(default=None, max_length=32)


class StatusResponse(BaseModel):
    enabled: bool
    engine: str
    fallback_engine: str | None
    default_voice: str
    ready: bool
    initialized: bool
    detail: str


@router.get("/tts/status", response_model=StatusResponse)
def tts_status() -> StatusResponse:
    return StatusResponse(**voice.status())


@router.post(
    "/tts",
    responses={
        200: {
            "content": {"audio/wav": {}},
            "description": "A synthesised WAV clip.",
        }
    },
)
def synthesize(payload: SynthesizeRequest) -> Response:
    try:
        result = voice.synthesize(
            payload.text,
            voice=payload.voice,
            speed=payload.speed,
            gender_hint=payload.gender_hint,
            adapter=payload.adapter,
        )
    except voice.TtsUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))

    headers = {
        "X-Tts-Engine": result.engine,
        "X-Tts-Voice": result.voice,
        "X-Tts-Cached": "1" if result.cached else "0",
        "X-Tts-Sample-Rate": str(result.sample_rate),
        # Let the browser cache these too — WAVs for the same text are
        # byte-identical across requests.
        "Cache-Control": "public, max-age=3600",
    }
    return Response(content=result.wav_bytes, media_type="audio/wav", headers=headers)
