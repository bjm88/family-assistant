"""ElevenLabs voice adapter (cloud).

Requests raw 16-bit PCM at 24 kHz and wraps it as WAV so the ``/tts``
contract (``audio/wav``) is identical to the local Kokoro adapter.

Browse / audition voices: https://elevenlabs.io/app/voice-library
"""

from __future__ import annotations

import json
import logging
from typing import Optional

import httpx

from ...config import get_settings
from .base import RenderedAudio, TtsUnavailable, VoiceAdapter, pcm16_to_wav

logger = logging.getLogger(__name__)

API_BASE = "https://api.elevenlabs.io/v1"
_SAMPLE_RATE = 24000
_OUTPUT_FORMAT = f"pcm_{_SAMPLE_RATE}"

# ElevenLabs default ("premade") voices, available on every account.
# ``AI_ELEVENLABS_VOICE`` / the API ``voice`` field accept either one of
# these names or any raw voice id (e.g. one added from the Voice Library).
PREMADE_VOICES: dict[str, str] = {
    "alice": "Xb7hH8MSUJpSbSDYk0k2",
    "bill": "pqHfZKP75CvOlQylNhV4",
    "brian": "nPczCjzI2devNBz1zQrb",
    "callum": "N2lVS1w4EtoT3dr4eOWO",
    "charlie": "IKne3meq5aSn9XLyUdCD",
    "charlotte": "XB0fDUnXU5powFXDhCwa",
    "chris": "iP95p4xoKVk53GoZ742B",
    "daniel": "onwK4e9ZLuTAKqWW03F9",
    "eric": "cjVigY5qzO86Huf0OWal",
    "george": "JBFqnCBsd6RMkjVDRZzb",
    "jessica": "cgSgspJ2msm6clMCkdW9",
    "laura": "FGY2WhTYpPnrIDTdsKH5",
    "liam": "TX3LPaxmHKxFdv7VOQHJ",
    "lily": "pFZP5JQG7iQjIQuC4Bku",
    "matilda": "XrExE9yKIg1WjnnlVkGX",
    "river": "SAz9YHcvj6GT2YYXdXww",
    "roger": "CwhRBWXzGAHq8TQ4Fs17",
    "sarah": "EXAVITQu4vr4xnSDxMaL",
    "will": "bIHbv24MWmeRgasZH58o",
}

_VOICE_BY_GENDER: dict[str, str] = {
    "female": "sarah",
    "male": "will",
    "nonbinary": "river",
}
_DEFAULT_VOICE = "will"

# ElevenLabs rejects voice_settings.speed outside this range.
_MIN_SPEED, _MAX_SPEED = 0.7, 1.2


def resolve_voice_id(voice: str) -> str:
    return PREMADE_VOICES.get(voice.lower().strip(), voice.strip())


class ElevenLabsAdapter(VoiceAdapter):
    name = "elevenlabs"

    def pick_voice(self, *, gender: Optional[str], override: Optional[str]) -> str:
        if override and override != "auto":
            return override
        configured = get_settings().AI_ELEVENLABS_VOICE
        if configured and configured != "auto":
            return configured
        if gender:
            g = gender.lower().strip()
            if g in _VOICE_BY_GENDER:
                return _VOICE_BY_GENDER[g]
        return _DEFAULT_VOICE

    def _voice_settings(self, speed: float) -> dict:
        s = get_settings()
        return {
            "stability": s.AI_ELEVENLABS_STABILITY,
            "similarity_boost": s.AI_ELEVENLABS_SIMILARITY,
            "style": s.AI_ELEVENLABS_STYLE,
            "use_speaker_boost": s.AI_ELEVENLABS_SPEAKER_BOOST,
            "speed": min(_MAX_SPEED, max(_MIN_SPEED, speed)),
        }

    def cache_signature(self) -> str:
        s = get_settings()
        return json.dumps(
            {"model": s.AI_ELEVENLABS_MODEL, **self._voice_settings(1.0)},
            sort_keys=True,
        )

    def render(self, text: str, *, voice: str, speed: float, lang: str) -> RenderedAudio:
        s = get_settings()
        if not s.ELEVENLABS_API_KEY:
            raise TtsUnavailable("ELEVENLABS_API_KEY is not set.")
        voice_id = resolve_voice_id(voice)
        try:
            resp = httpx.post(
                f"{API_BASE}/text-to-speech/{voice_id}",
                params={"output_format": _OUTPUT_FORMAT},
                headers={"xi-api-key": s.ELEVENLABS_API_KEY, "Accept": "audio/pcm"},
                json={
                    "text": text,
                    "model_id": s.AI_ELEVENLABS_MODEL,
                    "voice_settings": self._voice_settings(speed),
                },
                timeout=s.AI_ELEVENLABS_TIMEOUT_S,
            )
        except httpx.HTTPError as e:
            raise TtsUnavailable(f"ElevenLabs request failed: {e}")
        if resp.status_code != 200:
            raise TtsUnavailable(
                f"ElevenLabs HTTP {resp.status_code}: {resp.text[:300]}"
            )
        return RenderedAudio(
            wav_bytes=pcm16_to_wav(resp.content, _SAMPLE_RATE),
            sample_rate=_SAMPLE_RATE,
        )

    def status(self) -> dict:
        s = get_settings()
        has_key = bool(s.ELEVENLABS_API_KEY)
        return {
            "ready": has_key,
            "initialized": has_key,
            "detail": (
                f"ElevenLabs ({s.AI_ELEVENLABS_MODEL}) ready."
                if has_key
                else "ELEVENLABS_API_KEY is not set."
            ),
            "default_voice": s.AI_ELEVENLABS_VOICE,
        }
