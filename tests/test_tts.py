"""Audio tags and voice selection.

Nothing here touches the ElevenLabs API — these are the pure decisions made before
the request goes out, and they are where the "why is it saying the word laughs"
class of bug lives.
"""

import random

import pytest

from aniwe import tts
from aniwe.personas import ROSTER, Persona
from aniwe.tts import DEFAULT_VOICE_ID, apply_tags, strip_tags, supports_tags, voice_for

TAGGED = next(p for p in ROSTER if p.vocal_tags)


# --- strip_tags ------------------------------------------------------------


def test_strip_removes_a_leading_tag():
    assert strip_tags("[laughs] That wig is unreal.") == "That wig is unreal."


def test_strip_removes_several_tags():
    assert strip_tags("[laughs] Wow. [whispers] Look at that.") == "Wow. Look at that."


def test_strip_leaves_ordinary_brackets_alone():
    """Only audio-tag-shaped brackets go. A stray number in brackets is content."""
    assert "[10]" in strip_tags("Scoring [10] out of 10.")


def test_strip_handles_text_with_no_tags():
    assert strip_tags("Plain line.") == "Plain line."


def test_strip_handles_empty_text():
    assert strip_tags("") == ""


# --- supports_tags / apply_tags -------------------------------------------


def test_tags_are_stripped_on_the_default_model():
    """flash v2.5 reads [laughs] out loud as the word "laughs". This is the guard."""
    assert not supports_tags()
    assert apply_tags("[laughs] Nice build.", TAGGED) == "Nice build."


def test_tags_are_applied_on_v3(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    assert supports_tags()
    result = apply_tags("Nice build.", TAGGED)
    assert result.startswith("[") and result.endswith("Nice build.")


def test_applied_tag_comes_from_this_persona(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    result = apply_tags("Nice build.", TAGGED)
    assert any(result.startswith(tag) for tag in TAGGED.vocal_tags)


def test_apply_tags_is_reproducible_with_a_seeded_rng(monkeypatch):
    """Bug 1: this used the global `random`, so a replayed seed still varied."""
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    first = [apply_tags("Line.", TAGGED, random.Random(5)) for _ in range(3)]
    second = [apply_tags("Line.", TAGGED, random.Random(5)) for _ in range(3)]
    assert first == second


def test_apply_tags_on_empty_text_stays_empty(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    assert apply_tags("", TAGGED) == ""


def test_persona_with_no_tags_gets_none_added(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    bare = Persona(
        id="x", name="X", archetype="test", voice_style="",
        catchphrases=("hi",), speech_tics=(), japanese_palette=("hai",),
        pet_category="hair_wig", kaomoji=("(-_-)",), greeting_pool=("hi",), energy="calm",
    )
    assert apply_tags("Nice build.", bare) == "Nice build."


# --- voice_for ------------------------------------------------------------


def test_env_override_beats_the_persona_voice(monkeypatch):
    monkeypatch.setenv(f"ANIWE_VOICE_{TAGGED.id.upper()}", "override-voice")
    assert voice_for(TAGGED) == "override-voice"


def test_persona_voice_is_used_when_there_is_no_override():
    if TAGGED.voice_id:
        assert voice_for(TAGGED) == TAGGED.voice_id


def test_house_default_is_the_last_resort(monkeypatch):
    bare = Persona(
        id="x", name="X", archetype="test", voice_style="",
        catchphrases=("hi",), speech_tics=(), japanese_palette=("hai",),
        pet_category="hair_wig", kaomoji=("(-_-)",), greeting_pool=("hi",), energy="calm",
    )
    assert voice_for(bare) == DEFAULT_VOICE_ID


def test_a_dead_voice_is_skipped_in_favour_of_the_house_voice(monkeypatch):
    """A voice the account cannot reach is one voice being wrong, not the API being
    down — the booth should keep talking in the house voice."""
    monkeypatch.setattr(tts, "_dead_voices", {TAGGED.voice_id or "unused"})
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "house-voice")
    assert voice_for(TAGGED) == "house-voice"


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_every_persona_resolves_to_some_voice(persona):
    assert voice_for(persona)


def test_browser_provider_returns_no_audio_and_no_warning():
    """The default tier must be silent about being the default — it always works."""
    audio, provider, warning = tts.speak("Hello.", TAGGED)
    assert audio is None
    assert provider == "browser"
    assert warning is None


def test_each_persona_has_distinct_browser_speech_settings():
    """Ten hosts sharing one flat browser voice is what makes a booth feel like a form."""
    settings = {(p.speech_rate, p.speech_pitch) for p in ROSTER}
    assert len(settings) > 1
