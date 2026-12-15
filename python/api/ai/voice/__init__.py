"""Avi's text-to-speech, behind a pluggable voice adapter.

``AI_VOICE_ADAPTER`` selects the primary adapter (``elevenlabs`` or
``kokoro``). If it fails at request time and ``AI_VOICE_FALLBACK_ADAPTER``
is set, that adapter renders the clip instead so live mode never goes
silent (e.g. ElevenLabs quota exhausted or the network is down).

Synthesis is deterministic for a given ``(adapter, voice, speed,
settings, text)`` tuple, so results are cached on disk as ``.wav`` and
repeat greetings like "Hi Ben!" return instantly.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Optional

from ...config import get_settings
from .base import TtsResult, TtsUnavailable, VoiceAdapter
from .elevenlabs import ElevenLabsAdapter
from .kokoro import KokoroAdapter

__all__ = [
    "TtsResult",
    "TtsUnavailable",
    "VoiceAdapter",
    "get_adapter",
    "prewarm",
    "status",
    "synthesize",
]

logger = logging.getLogger(__name__)

_ADAPTERS: dict[str, VoiceAdapter] = {
    a.name: a for a in (ElevenLabsAdapter(), KokoroAdapter())
}


def get_adapter(name: str) -> VoiceAdapter:
    try:
        return _ADAPTERS[name.lower().strip()]
    except KeyError:
        raise TtsUnavailable(
            f"Unknown voice adapter '{name}'. Choose one of: {', '.join(_ADAPTERS)}."
        )


def _cache_path(adapter: VoiceAdapter, voice: str, speed: float, text: str) -> Path:
    key = f"{adapter.name}|{voice}|{speed:.3f}|{adapter.cache_signature()}|{text}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    safe_voice = "".join(c for c in voice if c.isalnum() or c in "-_")[:40]
    return get_settings().tts_cache_dir / f"{adapter.name}_{safe_voice}_{digest}.wav"


def _synthesize_with(
    adapter: VoiceAdapter,
    text: str,
    *,
    voice: Optional[str],
    speed: float,
    gender_hint: Optional[str],
    lang: str,
) -> TtsResult:
    chosen_voice = adapter.pick_voice(gender=gender_hint, override=voice)
    cache = _cache_path(adapter, chosen_voice, speed, text)
    if cache.exists():
        return TtsResult(
            wav_bytes=cache.read_bytes(),
            sample_rate=24000,  # Both adapters emit 24 kHz; read-back is metadata-only
            cached=True,
            engine=adapter.name,
            voice=chosen_voice,
        )

    rendered = adapter.render(text, voice=chosen_voice, speed=speed, lang=lang)
    try:
        cache.write_bytes(rendered.wav_bytes)
    except OSError:
        logger.warning("Could not write TTS cache file %s", cache, exc_info=True)
    return TtsResult(
        wav_bytes=rendered.wav_bytes,
        sample_rate=rendered.sample_rate,
        cached=False,
        engine=adapter.name,
        voice=chosen_voice,
    )


def synthesize(
    text: str,
    *,
    voice: Optional[str] = None,
    speed: Optional[float] = None,
    gender_hint: Optional[str] = None,
    lang: str = "en-us",
    adapter: Optional[str] = None,
) -> TtsResult:
    """Generate a WAV for ``text`` with the configured (or given) adapter."""
    settings = get_settings()
    if not settings.AI_TTS_ENABLED:
        raise TtsUnavailable("TTS is disabled (set AI_TTS_ENABLED=true).")

    clean = text.strip()
    if not clean:
        raise TtsUnavailable("Refusing to synthesize empty text.")

    chosen_speed = float(speed if speed is not None else settings.AI_TTS_SPEED)
    primary = get_adapter(adapter or settings.AI_VOICE_ADAPTER)
    try:
        return _synthesize_with(
            primary, clean, voice=voice, speed=chosen_speed, gender_hint=gender_hint, lang=lang
        )
    except TtsUnavailable as e:
        fallback_name = (settings.AI_VOICE_FALLBACK_ADAPTER or "").strip()
        # An explicit adapter request (e.g. voice auditioning) must not
        # silently come back in a different voice.
        if adapter or not fallback_name or fallback_name.lower() == primary.name:
            raise
        logger.warning("Voice adapter %s failed (%s); falling back to %s", primary.name, e, fallback_name)
        # The voice override is adapter-specific, so let the fallback pick its own.
        return _synthesize_with(
            get_adapter(fallback_name),
            clean,
            voice=None,
            speed=chosen_speed,
            gender_hint=gender_hint,
            lang=lang,
        )


def prewarm(phrases: list[str], gender_hints: tuple[str, ...] = ("female", "male")) -> int:
    """Render ``phrases`` into the disk cache. Returns how many were new."""
    rendered = 0
    for phrase in phrases:
        for gender in gender_hints:
            try:
                if not synthesize(phrase, gender_hint=gender).cached:
                    rendered += 1
            except TtsUnavailable as e:
                logger.info("TTS prewarm skipped (%s)", e)
                return rendered
    return rendered


def status() -> dict:
    """Cheap, side-effect-free status probe for the status badge."""
    settings = get_settings()
    adapter = get_adapter(settings.AI_VOICE_ADAPTER)
    return {
        "enabled": settings.AI_TTS_ENABLED,
        "engine": adapter.name,
        "fallback_engine": settings.AI_VOICE_FALLBACK_ADAPTER or None,
        **adapter.status(),
    }
