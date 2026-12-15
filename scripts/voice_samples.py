"""Render the same Avi line in several voices so you can pick one.

    uv run python scripts/voice_samples.py                     # default ElevenLabs shortlist
    uv run python scripts/voice_samples.py --voices sarah george <voice_id>
    uv run python scripts/voice_samples.py --list              # voices on your ElevenLabs account
    uv run python scripts/voice_samples.py --adapter kokoro --voices af_bella am_adam

WAVs land in resources/family/tts_samples/. Set the winner with
AI_ELEVENLABS_VOICE=<name or id> in .env.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from api.ai import voice  # noqa: E402
from api.ai.voice.elevenlabs import API_BASE  # noqa: E402
from api.config import get_settings  # noqa: E402

DEFAULT_TEXT = (
    "Hi Ben! Good to see you. Emma's soccer practice moved to four thirty, "
    "and I've added it to the family calendar. Anything else you need?"
)
SHORTLIST = ["sarah", "laura", "matilda", "jessica", "river", "george", "brian", "eric"]


def list_account_voices() -> None:
    resp = httpx.get(
        f"{API_BASE}/voices",
        headers={"xi-api-key": get_settings().ELEVENLABS_API_KEY},
        timeout=15,
    )
    resp.raise_for_status()
    for v in resp.json()["voices"]:
        labels = v.get("labels") or {}
        desc = ", ".join(str(x) for x in labels.values() if x)
        print(f"{v['voice_id']}  {v['name']:<28} {desc}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", default="elevenlabs")
    parser.add_argument("--voices", nargs="*", default=SHORTLIST)
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--speed", type=float, default=None)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    if args.list:
        list_account_voices()
        return

    out_dir = get_settings().storage_root / "tts_samples"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in args.voices:
        try:
            result = voice.synthesize(args.text, voice=name, speed=args.speed, adapter=args.adapter)
        except voice.TtsUnavailable as e:
            print(f"✗ {name}: {e}")
            continue
        path = out_dir / f"{args.adapter}_{name}.wav"
        path.write_bytes(result.wav_bytes)
        print(f"✓ {name:<12} {path}")


if __name__ == "__main__":
    main()
