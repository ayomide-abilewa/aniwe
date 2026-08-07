"""Text-to-speech, three backends in descending order of quality.

    elevenlabs -> best voices, needs internet and a paid-ish key
    piper      -> offline neural TTS, flatter but always there
    browser    -> the visitor's own speech engine, zero setup

Any of these can die at a live event, so nothing here raises. Returning None for
the audio means "let the browser say it", not "give up".
"""

import io
import os
import random
import re
import wave
from pathlib import Path

import requests

from .personas import Persona

ELEVENLABS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
# Rachel. Warm premade voice, fine as the house default.
DEFAULT_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"

# Careful: flash v2.5 will literally say the word "laughs" if you leave a [laughs]
# in the text. Only v3 performs the tags, so we strip them everywhere else.
_TAG_CAPABLE_MODELS = frozenset({"eleven_v3"})
_AUDIO_TAG = re.compile(r"\[[a-zA-Z][a-zA-Z ]{0,20}\]\s*")

BASE_VOICE_SETTINGS = {
    "stability": 0.38,
    "similarity_boost": 0.78,
    "style": 0.45,
    "use_speaker_boost": True,
}

PIPER_VOICE_PATH = os.getenv("PIPER_VOICE", "")

_piper_voice = None
# Voice IDs this account can't touch. We retry once, then remember, so a bad ID
# costs one visitor a fallback instead of every visitor a round trip.
_dead_voices: set[str] = set()


def model_id() -> str:
    return os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5").strip() or "eleven_flash_v2_5"


def supports_tags() -> bool:
    return model_id() in _TAG_CAPABLE_MODELS


def strip_tags(text: str) -> str:
    """Drop audio tags so a non-v3 model doesn't narrate them."""
    return _AUDIO_TAG.sub("", text).strip()


def apply_tags(text: str, persona: Persona, rng: random.Random | None = None) -> str:
    """Prefix one of this host's vocal tags.

    A completely flat read is the biggest giveaway that a voice is synthetic. On
    v3 this is where the laugh comes from; everywhere else the tags get removed
    rather than spoken.

    Pass the session's generator as `rng` to keep a seeded session reproducible.
    """
    text = strip_tags(text)
    if not supports_tags() or not persona.vocal_tags or not text:
        return text
    chooser = rng or random
    return f"{chooser.choice(persona.vocal_tags)} {text}"


def voice_for(persona: Persona) -> str:
    """This host's voice. Override per host with e.g. ANIWE_VOICE_OBI."""
    override = os.getenv(f"ANIWE_VOICE_{persona.id.upper()}", "").strip()
    fallback = os.getenv("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID).strip() or DEFAULT_VOICE_ID
    for candidate in (override, persona.voice_id, fallback):
        if candidate and candidate not in _dead_voices:
            return candidate
    return fallback


def _request(text: str, voice_id: str, settings: dict) -> bytes:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY is not configured.")
    response = requests.post(
        ELEVENLABS_URL.format(voice_id=voice_id),
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
        json={"text": text, "model_id": model_id(), "voice_settings": settings},
        timeout=30,
    )
    response.raise_for_status()
    return response.content


def _elevenlabs(text: str, persona: Persona, rng: random.Random | None = None) -> bytes:
    # Per-persona delivery tweaks: Mochi drawls, Rin-Rin detonates.
    settings = {**BASE_VOICE_SETTINGS, **persona.tts_hint}
    spoken = apply_tags(text, persona, rng)
    voice_id = voice_for(persona)
    try:
        return _request(spoken, voice_id, settings)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 0
        default = os.getenv("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID).strip() or DEFAULT_VOICE_ID
        # A voice we can't reach is one voice being wrong, not the API being down.
        # Note it and carry on in the house voice instead of dropping to robot.
        if status in (401, 403, 404, 422) and voice_id != default:
            _dead_voices.add(voice_id)
            return _request(spoken, default, settings)
        raise


def piper_available() -> bool:
    if not PIPER_VOICE_PATH or not Path(PIPER_VOICE_PATH).is_file():
        return False
    try:
        import piper  # noqa: F401

        return True
    except ImportError:
        return False


def _piper(text: str) -> bytes:
    global _piper_voice
    from piper import PiperVoice

    if _piper_voice is None:
        _piper_voice = PiperVoice.load(PIPER_VOICE_PATH)

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        # piper renamed this method in 1.3, so accept either.
        writer = getattr(_piper_voice, "synthesize_wav", None) or _piper_voice.synthesize
        writer(strip_tags(text), wav_file)
    return buffer.getvalue()


def speak(
    text: str, persona: Persona, rng: random.Random | None = None
) -> tuple[bytes | None, str, str | None]:
    """Returns (audio_bytes, provider, warning).

    audio_bytes None means the caller should fall back to browser speech.
    """
    provider = os.getenv("TTS_PROVIDER", "browser").lower()

    if provider == "elevenlabs":
        try:
            return _elevenlabs(text, persona, rng), "elevenlabs", None
        except Exception:
            # Free plans block API access to library voices, and convention wifi
            # drops. Either way, keep talking.
            if piper_available():
                try:
                    return _piper(text), "piper", "ElevenLabs unavailable — using offline voice."
                except Exception:
                    pass
            return None, "browser", "ElevenLabs unavailable — using the laptop voice."

    if provider == "piper":
        if piper_available():
            try:
                return _piper(text), "piper", None
            except Exception:
                return None, "browser", "Piper failed — using the laptop voice."
        return None, "browser", "Piper voice model not found — using the laptop voice."

    return None, "browser", None


def status_line() -> str:
    provider = os.getenv("TTS_PROVIDER", "browser").lower()
    if provider == "elevenlabs" and os.getenv("ELEVENLABS_API_KEY", "").strip():
        tags = "with audio tags" if supports_tags() else "no audio tags"
        return f"ElevenLabs · {model_id()} ({tags})"
    if provider == "piper" and piper_available():
        return "Piper (offline)"
    return "Browser voice"
