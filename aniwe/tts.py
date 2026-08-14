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

# Interjections with no vowel in them get read out letter by letter — browser speech
# says "h m m" for "hmm", which is the single most robot-sounding thing the booth does.
# These respellings are for the AUDIO only; the subtitle keeps the original spelling,
# so expressive interjections remain readable on screen.
#
# Order matters: hmph has to be caught before the bare hmm pattern gets to it.
_RESPELLINGS: tuple[tuple[re.Pattern, str], ...] = (
    # Targeted pronunciation hints for fallback voices that do not understand Pidgin
    # or common Japanese anime reactions. Captions keep their natural spelling.
    (re.compile(r"\bwey\b", re.IGNORECASE), "way"),
    (re.compile(r"\bsheybi\b", re.IGNORECASE), "shay-bee"),
    (re.compile(r"\babeg\b", re.IGNORECASE), "ah-beg"),
    (re.compile(r"\bsugoi\b", re.IGNORECASE), "soo-goy"),
    (re.compile(r"\byabai\b", re.IGNORECASE), "yah-bye"),
    (re.compile(r"\bnani\b", re.IGNORECASE), "nah-nee"),
    (re.compile(r"\bdaijoubu\b", re.IGNORECASE), "dye-joh-boo"),
    (re.compile(r"\bkawaii\b", re.IGNORECASE), "kah-wah-ee"),
    (re.compile(r"\bikuzo\b", re.IGNORECASE), "ee-koo-zoh"),
    (re.compile(r"\bh+m+ph\b", re.IGNORECASE), "humph"),
    (re.compile(r"\bt+ch\b", re.IGNORECASE), "tut"),
    (re.compile(r"\bh+m+\b", re.IGNORECASE), "hum"),
    (re.compile(r"\bm+h*m+\b", re.IGNORECASE), "um"),
    # Stylised stutters such as "Th-thinking!" read literally as separate letters,
    # the letters T and H. A stutter is a repeat of the word's own opening, which is
    # what the backreference checks — it leaves real hyphenates like "T-shirt" alone.
    (re.compile(r"\b([bcdfghjklmnpqrstvwxz]{1,3})-(?=\1)", re.IGNORECASE), ""),
    # Written snores sometimes appear mid-sentence. There is no spelling a speech
    # engine reads as sleep, so the audio takes the pause and the subtitle keeps the
    # joke. The trailing dash goes with it — "...— ah." reads as a stray beat.
    (re.compile(r"\bz{2,}\s*[—–-]*", re.IGNORECASE), ""),
)


class QuotaExhausted(RuntimeError):
    """Key is valid, account is out of credits.

    Worth its own type because it looks like an auth failure (ElevenLabs answers 401)
    but means the opposite: retrying, changing voice, or changing model all fail the
    same way. Only a top-up or a different backend fixes it.
    """


def speakable(text: str) -> str:
    """Text as it should be pronounced, which is not always how it should be written."""
    stripped = strip_tags(text)
    spoken = stripped
    for pattern, replacement in _RESPELLINGS:
        spoken = pattern.sub(replacement, spoken)
    if spoken == stripped:
        # Nothing was respelled — leave the author's spacing alone. The cleanup below
        # only exists to tidy what a replacement of "" leaves behind.
        return stripped
    # Respelling to "" can leave doubled spaces and space-before-punctuation behind.
    spoken = re.sub(r"\s+([,.;:!?…])", r"\1", spoken)
    return re.sub(r"\s{2,}", " ", spoken).strip()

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
# Set once a synthesis call comes back quota_exceeded, cleared by the next success.
# Only affects what the diagnostics report — every call still tries.
_out_of_credits = False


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
    text = speakable(text)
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
        timeout=float(os.getenv("ELEVENLABS_TIMEOUT", "8")),
    )
    # Out of credits answers 401, the same status as a bad key or an unreachable voice.
    # Telling them apart matters: the others are worth a retry in the house voice, this
    # one is not, and the operator needs to be told to top up rather than check the key.
    if response.status_code == 401 and "quota_exceeded" in response.text:
        raise QuotaExhausted("ElevenLabs credits exhausted.")
    response.raise_for_status()
    return response.content


_V3_STABILITY = (0.0, 0.5, 1.0)


def settings_for(persona: Persona) -> dict:
    """Per-persona delivery tweaks keep Obi and Amara vocally distinct.

    v3 only accepts three stability values, so the fine-grained per-host numbers are
    snapped to the nearest one. Sending 0.38 to v3 is rejected outright, and a rejected
    request means the whole line falls back to the laptop voice — losing a little
    per-host nuance is the cheaper end of that trade.
    """
    settings = {**BASE_VOICE_SETTINGS, **persona.tts_hint}
    if model_id() in _TAG_CAPABLE_MODELS and "stability" in settings:
        target = float(settings["stability"])
        settings["stability"] = min(_V3_STABILITY, key=lambda allowed: abs(allowed - target))
    return settings


def _elevenlabs(text: str, persona: Persona, rng: random.Random | None = None) -> bytes:
    settings = settings_for(persona)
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
        writer(speakable(text), wav_file)
    return buffer.getvalue()


def speak(
    text: str, persona: Persona, rng: random.Random | None = None
) -> tuple[bytes | None, str, str | None]:
    """Returns (audio_bytes, provider, warning).

    audio_bytes None means the caller should fall back to browser speech.
    """
    global _out_of_credits
    provider = os.getenv("TTS_PROVIDER", "browser").lower()

    if provider == "elevenlabs":
        # Do not spend every line making another doomed request after the account
        # has already reported an exhausted quota. The health endpoint keeps the
        # operator informed; the visitor simply hears the fallback voice.
        if _out_of_credits:
            if piper_available():
                try:
                    return _piper(text), "piper", None
                except Exception:
                    pass
            return None, "browser", None
        try:
            audio = _elevenlabs(text, persona, rng)
            _out_of_credits = False
            return audio, "elevenlabs", None
        except Exception as exc:
            # Free plans block API access to library voices, and convention wifi
            # drops. Either way, keep talking.
            reason = "ElevenLabs unavailable"
            if isinstance(exc, QuotaExhausted):
                reason = "ElevenLabs out of credits"
                _out_of_credits = True
            if piper_available():
                try:
                    return _piper(text), "piper", f"{reason} — using offline voice."
                except Exception:
                    pass
            return None, "browser", f"{reason} — using the laptop voice."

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
        # Naming the configured model while every line is actually coming out of the
        # laptop voice is how you spend an event debugging the wrong thing.
        if _out_of_credits:
            return f"Browser voice · {model_id()} out of credits"
        tags = "with audio tags" if supports_tags() else "no audio tags"
        return f"ElevenLabs · {model_id()} ({tags})"
    if provider == "piper" and piper_available():
        return "Piper (offline)"
    return "Browser voice"
