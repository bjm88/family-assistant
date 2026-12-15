"""Shared types for Avi's voice adapters.

A voice adapter turns text into a WAV clip. The dispatcher in
``voice/__init__.py`` owns caching and fallback; adapters only render.
"""

from __future__ import annotations

import io
import wave
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional


class TtsUnavailable(RuntimeError):
    """Raised when the configured adapter can't service a request."""


@dataclass(frozen=True)
class TtsResult:
    wav_bytes: bytes
    sample_rate: int
    cached: bool
    engine: str
    voice: str


@dataclass(frozen=True)
class RenderedAudio:
    wav_bytes: bytes
    sample_rate: int


class VoiceAdapter(ABC):
    name: str

    @abstractmethod
    def pick_voice(self, *, gender: Optional[str], override: Optional[str]) -> str:
        """Resolve the adapter-specific voice id for this request."""

    @abstractmethod
    def render(self, text: str, *, voice: str, speed: float, lang: str) -> RenderedAudio:
        """Synthesize ``text``. Raise :class:`TtsUnavailable` on failure."""

    def cache_signature(self) -> str:
        """Extra settings that change the output (model id, voice settings…)."""
        return ""

    @abstractmethod
    def status(self) -> dict:
        """Side-effect-free probe. Must include ``ready`` and ``initialized``."""


def pcm16_to_wav(pcm: bytes, sample_rate: int, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()
