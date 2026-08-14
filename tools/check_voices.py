"""List and shortlist ElevenLabs voices available to the Aniwe booth.

Run from the project root:

    .venv\\Scripts\\python.exe tools\\check_voices.py

The API key needs the ElevenLabs ``voices_read`` permission. Speech generation
uses a separate permission, so a key can speak successfully while this check is
still forbidden.
"""

from __future__ import annotations

import os
import pathlib
import sys
from typing import Any

import requests
from dotenv import load_dotenv

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from aniwe import tts
from aniwe.personas import ROSTER
from aniwe.secrets import load_local_secrets

load_dotenv()
load_local_secrets()

VOICES_URL = "https://api.elevenlabs.io/v2/voices"
NIGERIAN_TERMS = ("nigeria", "nigerian", "west african", "african")


def fetch_voices(api_key: str) -> list[dict[str, Any]]:
    """Return every voice visible to this key using the current v2 endpoint."""
    voices: list[dict[str, Any]] = []
    cursor = ""
    while True:
        params = {"page_size": 100, "include_total_count": "true"}
        if cursor:
            params["next_page_token"] = cursor
        response = requests.get(
            VOICES_URL,
            headers={"xi-api-key": api_key},
            params=params,
            timeout=20,
        )
        if response.status_code == 401 and "voices_read" in response.text:
            raise PermissionError(
                "This key needs the ElevenLabs 'voices_read' permission. "
                "Enable it under Developers > API Keys, then run this again."
            )
        response.raise_for_status()
        payload = response.json()
        voices.extend(payload.get("voices", []))
        if not payload.get("has_more"):
            return voices
        cursor = str(payload.get("next_page_token") or "")
        if not cursor:
            return voices


def _details(voice: dict[str, Any]) -> str:
    labels = voice.get("labels") or {}
    values = [
        voice.get("name", ""),
        labels.get("accent", ""),
        labels.get("gender", ""),
        labels.get("age", ""),
        labels.get("use_case", ""),
        voice.get("description", ""),
    ]
    return " | ".join(str(value) for value in values if value).lower()


def nigerian_candidates(voices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer explicit Nigerian labels, with African as a reviewable fallback."""
    return [voice for voice in voices if any(term in _details(voice) for term in NIGERIAN_TERMS)]


def _print_voice(voice: dict[str, Any]) -> None:
    labels = voice.get("labels") or {}
    traits = ", ".join(
        str(labels[key]) for key in ("accent", "gender", "age", "use_case") if labels.get(key)
    )
    print(f"  {voice.get('name', '?'):<24} {voice.get('voice_id', '?')}  {traits or 'unlabelled'}")


def main() -> int:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("No ELEVENLABS_API_KEY found (checked .env and API/elevenlab.txt).")
        return 1

    print(f"Model: {tts.model_id()}")
    print(f"Audio tags: {'ON' if tts.supports_tags() else 'OFF'}")
    try:
        voices = fetch_voices(api_key)
    except Exception as exc:
        print(f"Could not list voices: {exc}")
        return 1

    candidates = nigerian_candidates(voices)
    print(f"\nNigerian/African shortlist ({len(candidates)} of {len(voices)} available):")
    for voice in sorted(candidates, key=lambda item: str(item.get("name", "")).lower()):
        _print_voice(voice)
    if not candidates:
        print("  No labelled candidates found. Add Nigerian voices from Voice Library first.")

    available = {str(voice.get("voice_id")): voice for voice in voices}
    print("\nHost assignments:")
    missing = []
    for persona in ROSTER:
        voice_id = tts.voice_for(persona)
        voice = available.get(voice_id)
        print(f"  {'ok' if voice else 'MISSING':<7} {persona.name:<10} {voice_id}  "
              f"{voice.get('name') if voice else 'will use the fallback voice'}")
        if not voice:
            missing.append(persona.id)

    if missing:
        print("\nSet ANIWE_VOICE_OBI and ANIWE_VOICE_AMARA in .env after auditioning.")
        return 1
    print("\nBoth Aniwe hosts have accessible, distinct voices.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
