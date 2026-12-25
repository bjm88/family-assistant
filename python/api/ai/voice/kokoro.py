"""Kokoro-82M voice adapter (local, offline).

Backed by `kokoro-onnx`_: small (~300 MB weights), fast, and it runs on
the same ONNX Runtime stack we already use for InsightFace. Weights are
lazy-downloaded on first use; the first call pays the ~500 ms model load.

.. _kokoro-onnx: https://github.com/thewh1teagle/kokoro-onnx
"""

from __future__ import annotations

import io
import logging
import threading
import urllib.request
from pathlib import Path
from typing import Optional

from ...config import get_settings
from .base import RenderedAudio, TtsUnavailable, VoiceAdapter

logger = logging.getLogger(__name__)


# Public URLs for the Kokoro v1.0 release assets. Both files are hosted
# on the project's GitHub release so no HF auth is required.
_KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/kokoro-v1.0.onnx"
)
_KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/voices-v1.0.bin"
)
_KOKORO_MODEL_FILENAME = "kokoro-v1.0.onnx"
_KOKORO_VOICES_FILENAME = "voices-v1.0.bin"

# The Kokoro pack ships many more — pass any of them through the API's
# ``voice`` parameter to override.
_VOICE_BY_GENDER: dict[str, str] = {
    "female": "af_bella",
    "male": "am_adam",
    "nonbinary": "af_nicole",
}
_DEFAULT_VOICE = "af_bella"


_kokoro_instance = None
_kokoro_lock = threading.Lock()


def _kokoro_paths() -> tuple[Path, Path]:
    model_dir = get_settings().tts_model_dir
    return (
        model_dir / _KOKORO_MODEL_FILENAME,
        model_dir / _KOKORO_VOICES_FILENAME,
    )


def _download_if_missing(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 1_000_000:
        return
    logger.info("Downloading %s -> %s (this is one-time, ~hundreds of MB)", url, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url) as resp, open(tmp, "wb") as f:
        # 1 MB chunks keep memory flat and let us emit progress logs.
        total = int(resp.headers.get("Content-Length", 0) or 0)
        read = 0
        last_log = 0
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            read += len(chunk)
            if total and read - last_log > 50 * (1 << 20):
                logger.info(
                    "  %s: %.0f%% (%.0f / %.0f MB)",
                    dest.name,
                    read * 100.0 / total,
                    read / (1 << 20),
                    total / (1 << 20),
                )
                last_log = read
    tmp.replace(dest)
    logger.info("Downloaded %s (%.0f MB)", dest.name, dest.stat().st_size / (1 << 20))


def _ensure_kokoro_assets() -> tuple[Path, Path]:
    model_path, voices_path = _kokoro_paths()
    _download_if_missing(_KOKORO_MODEL_URL, model_path)
    _download_if_missing(_KOKORO_VOICES_URL, voices_path)
    return model_path, voices_path


def _get_kokoro():
    """Lazy singleton. Downloads weights on first call (~300 MB)."""
    global _kokoro_instance
    if _kokoro_instance is not None:
        return _kokoro_instance
    with _kokoro_lock:
        if _kokoro_instance is not None:
            return _kokoro_instance
        try:
            from kokoro_onnx import Kokoro  # noqa: WPS433 — deliberate lazy import
        except ImportError as e:
            raise TtsUnavailable(
                f"kokoro-onnx is not installed: {e}. Run `uv add kokoro-onnx`."
            )
        try:
            model_path, voices_path = _ensure_kokoro_assets()
        except Exception as e:
            raise TtsUnavailable(
                f"Could not download Kokoro model files: {e}. "
                f"Drop them manually into {_kokoro_paths()[0].parent}."
            )
        try:
            logger.info("Initializing Kokoro TTS (model=%s)", model_path.name)
            _kokoro_instance = Kokoro(str(model_path), str(voices_path))
        except Exception as e:
            raise TtsUnavailable(f"Kokoro failed to initialize: {e}")
        return _kokoro_instance


def _samples_to_wav_bytes(samples, sample_rate: int) -> bytes:
    import soundfile as sf  # noqa: WPS433

    buf = io.BytesIO()
    sf.write(buf, samples, sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


class KokoroAdapter(VoiceAdapter):
    name = "kokoro"

    def pick_voice(self, *, gender: Optional[str], override: Optional[str]) -> str:
        if override and override != "auto":
            return override
        configured = get_settings().AI_KOKORO_VOICE
        if configured and configured != "auto":
            return configured
        if gender:
            g = gender.lower().strip()
            if g in _VOICE_BY_GENDER:
                return _VOICE_BY_GENDER[g]
        return _DEFAULT_VOICE

    def render(self, text: str, *, voice: str, speed: float, lang: str) -> RenderedAudio:
        kokoro = _get_kokoro()
        try:
            samples, sample_rate = kokoro.create(text, voice=voice, speed=speed, lang=lang)
        except Exception as e:
            raise TtsUnavailable(f"Kokoro synthesis failed: {e}")
        return RenderedAudio(
            wav_bytes=_samples_to_wav_bytes(samples, sample_rate),
            sample_rate=sample_rate,
        )

    def status(self) -> dict:
        model_path, voices_path = _kokoro_paths()
        model_present = model_path.exists() and model_path.stat().st_size > 1_000_000
        voices_present = voices_path.exists() and voices_path.stat().st_size > 100_000
        initialized = _kokoro_instance is not None
        if not (model_present and voices_present):
            detail = "Kokoro not yet downloaded — first clip downloads ~330 MB."
        elif initialized:
            detail = "Kokoro ready."
        else:
            detail = "Kokoro downloaded; loads on first clip."
        return {
            "ready": model_present and voices_present,
            "initialized": initialized,
            "detail": detail,
            "default_voice": get_settings().AI_KOKORO_VOICE,
        }
