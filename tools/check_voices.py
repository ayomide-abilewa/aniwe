"""Show which ElevenLabs voices this account can actually use.

Each host in the roster ships with a hardcoded premade voice ID so that ten
characters do not all sound like the same person. Premade IDs move around between
plans, though, and a voice your account cannot reach silently falls back to the
house voice — which is exactly the "everyone sounds the same" problem we were
fixing. This tells you before the convention rather than during it.

    .venv\\Scripts\\python.exe tools\\check_voices.py
"""

import os
import pathlib
import sys

import requests
from dotenv import load_dotenv

# Run from tools/, so put the project root on the path before importing aniwe.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from aniwe import tts
from aniwe.personas import ROSTER
from aniwe.secrets import load_local_secrets

load_dotenv()
load_local_secrets()

VOICES_URL = "https://api.elevenlabs.io/v1/voices"


def fetch_voices(api_key: str) -> dict[str, str]:
    """Returns {voice_id: name} for every voice this key can use."""
    response = requests.get(VOICES_URL, headers={"xi-api-key": api_key}, timeout=20)
    response.raise_for_status()
    return {
        voice["voice_id"]: voice.get("name", "?")
        for voice in response.json().get("voices", [])
    }


def main() -> int:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("No ELEVENLABS_API_KEY found (checked .env and API/elevenlab.txt).")
        print("The booth still talks — it just uses the laptop voice.")
        return 1

    print(f"Model: {tts.model_id()}")
    if tts.supports_tags():
        print("  Audio tags ON — [laughs] and [sighs] will be performed.")
    else:
        print("  Audio tags OFF — set ELEVENLABS_MODEL=eleven_v3 to unlock laughs.")
    print()

    try:
        available = fetch_voices(api_key)
    except Exception as exc:
        print(f"Could not list voices: {exc}")
        return 1

    print(f"{len(available)} voice(s) available on this account:")
    for voice_id, name in sorted(available.items(), key=lambda item: item[1].lower()):
        print(f"  {name:<24} {voice_id}")

    print()
    print("Host assignments:")
    missing = []
    for persona in ROSTER:
        voice_id = tts.voice_for(persona)
        name = available.get(voice_id)
        mark = "ok " if name else "MISSING"
        print(f"  {mark} {persona.name:<16} {voice_id}  {name or '— will fall back'}")
        if not name:
            missing.append(persona.id)

    print()
    if missing:
        print(f"{len(missing)} host(s) will share the house voice: {', '.join(missing)}")
        print("Fix by setting ANIWE_VOICE_<ID> in .env to an ID from the list above,")
        print("e.g. ANIWE_VOICE_OBI=<voice_id>.")
        return 1

    print("Every host has its own voice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
