"""Audio tags and voice selection.

Nothing here touches the ElevenLabs API — these are the pure decisions made before
the request goes out, and they are where the "why is it saying the word laughs"
class of bug lives.
"""

import random

import pytest

from aniwe import tts
from aniwe.personas import ROSTER, Persona
from aniwe.tts import (
    DEFAULT_VOICE_ID,
    QuotaExhausted,
    apply_tags,
    speakable,
    strip_tags,
    supports_tags,
    voice_for,
)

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


# --- speakable -------------------------------------------------------------
#
# Every one of these came out of the booth sounding wrong. A vowel-free interjection
# is read as an initialism by both browser speech and the cheaper ElevenLabs models,
# so "hmm" arrives as "h m m" — the most robot-sounding thing the booth does.


@pytest.mark.parametrize(
    "written,heard",
    [
        ("Hmm.", "hum."),
        ("hmm", "hum"),
        ("Hmmm, let me see.", "hum, let me see."),
        ("Hmph. Don't let it go to your head.", "humph. Don't let it go to your head."),
        ("Tch. You did the research.", "tut. You did the research."),
        ("Mm. Let me follow this seam.", "um. Let me follow this seam."),
        ("Mhm, correct work.", "um, correct work."),
    ],
)
def test_a_vowelless_interjection_is_respelled_for_the_voice(written, heard):
    assert speakable(written) == heard


def test_pidgin_and_japanese_words_are_respelled_for_fallback_voices():
    assert speakable("Omo, wetin you dey think, sheybi? The part wey clean. Abeg.") == (
        "Omo, wetin you dey think, shay-bee? The part way clean. ah-beg."
    )
    assert speakable("Sugoi, yabai, nani, daijoubu, kawaii, ikuzo.") == (
        "soo-goy, yah-bye, nah-nee, dye-joh-boo, kah-wah-ee, ee-koo-zoh."
    )


def test_the_snore_becomes_a_pause_rather_than_a_letter_salad():
    """Mochi snores mid-sentence. No spelling of "zzz" reads as sleep, so the audio
    drops it and the caption keeps the joke. The dash it hangs off goes too, or the
    line arrives as "...— ah." with a stray beat in it."""
    assert speakable("...zzz— ah. sorry. still looking.") == "... ah. sorry. still looking."


def test_a_line_with_nothing_to_respell_is_returned_exactly(monkeypatch):
    """The punctuation cleanup exists to tidy up after a deletion. Running it on every
    line closed up "…Slowly" and "*yawn* …one moment", which are deliberate pauses."""
    for line in (
        "So. The truth reveals itself. …Slowly. As always.",
        "*yawn* …one moment. thinking is hard.",
        "My cosplay-o-meter reads…! ...impossible. Recalibrating!",
    ):
        assert speakable(line) == line


def test_respelling_does_not_leave_ragged_punctuation_behind():
    assert "  " not in speakable("hm. brain loading. please wait. …zzz")
    assert speakable("well zzz .") == "well."


def test_a_glitch_stutter_keeps_the_word_and_loses_the_letters():
    """Pixel's "Th-thinking!" is read as "T H thinking" by every engine tried. The
    caption keeps the stutter; the audio just says the word."""
    assert speakable("Th-thinking! Thinking!") == "thinking! Thinking!"
    assert speakable("N-no, wait.") == "no, wait."


def test_a_real_hyphenate_is_not_mistaken_for_a_stutter():
    """The stutter rule only fires when the letters repeat the word's own opening."""
    assert speakable("A T-shirt and an X-ray.") == "A T-shirt and an X-ray."
    assert speakable("Hand-stitched, top-tier work.") == "Hand-stitched, top-tier work."


def test_a_real_word_containing_the_pattern_is_left_alone():
    """Whole-token matching only. "Hmmwhat" is not a word, but "summer" contains mm
    and "chomp" contains a Tch-like run — neither is an interjection."""
    assert speakable("The summer chomp of it.") == "The summer chomp of it."
    assert speakable("Mmm-hmm") == "um-hum"


def test_speakable_strips_tags_too():
    """The respelling runs on text bound for audio, so it has to do the tag job as well
    or a stripped tag would come back on the browser path.

    Case is not preserved — this string is only ever spoken, never shown.
    """
    assert speakable("[laughs] Hmm, nice.") == "hum, nice."


def test_speakable_leaves_ordinary_lines_untouched():
    line = "That wig is genuinely beautiful work."
    assert speakable(line) == line


def test_speakable_handles_empty_text():
    assert speakable("") == ""


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_no_host_has_an_unpronounceable_line_left_in_their_copy(persona):
    """The roster is the source of these. If someone adds a new "Tsk" to a catchphrase,
    this is what tells them to teach speakable() about it first."""
    import re

    corpus = " ".join(
        (*persona.catchphrases, *persona.greeting_pool)
    )
    for token in re.findall(r"[A-Za-z']{2,}", speakable(corpus)):
        assert re.search(r"[aeiouyAEIOUY]", token), f"{token!r} will be spelled out loud"


# --- diagnostics ------------------------------------------------------------


def test_diagnostics_admit_the_laptop_voice_once_credits_run_out(monkeypatch):
    """The operator reads this line to decide whether something is wrong. Naming the
    configured model while the laptop voice is actually talking sends them hunting."""
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "sk-test")
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    monkeypatch.setattr(tts, "_out_of_credits", False)
    assert "ElevenLabs" in tts.status_line()

    monkeypatch.setattr(tts, "_out_of_credits", True)
    line = tts.status_line()
    assert "out of credits" in line
    assert not line.startswith("ElevenLabs")


def test_exhausted_quota_is_not_retried_on_every_line(monkeypatch):
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setattr(tts, "_out_of_credits", True)
    called = False

    def should_not_run(*args, **kwargs):
        nonlocal called
        called = True
        return b"mp3"

    monkeypatch.setattr(tts, "_elevenlabs", should_not_run)
    monkeypatch.setattr(tts, "piper_available", lambda: False)
    audio, provider, warning = tts.speak("Hmm.", TAGGED)
    assert (audio, provider, warning) == (None, "browser", None)
    assert called is False


def test_quota_failure_is_reported_as_credits_not_as_a_generic_outage(monkeypatch):
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setattr(tts, "_out_of_credits", False)
    monkeypatch.setattr(tts, "piper_available", lambda: False)

    def _broke(*a, **k):
        raise tts.QuotaExhausted("nope")

    monkeypatch.setattr(tts, "_elevenlabs", _broke)
    audio, provider, warning = tts.speak("Hmm.", TAGGED)
    assert (audio, provider) == (None, "browser")
    assert "out of credits" in warning


# --- voice settings ---------------------------------------------------------


def test_per_host_stability_is_preserved_on_the_older_models(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_multilingual_v2")
    for persona in ROSTER:
        expected = {**tts.BASE_VOICE_SETTINGS, **persona.tts_hint}["stability"]
        assert tts.settings_for(persona)["stability"] == expected


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_v3_only_ever_receives_a_stability_it_accepts(persona, monkeypatch):
    """v3 rejects anything but these three. A rejected request is a silent downgrade to
    the laptop voice, which is exactly what turning v3 on is meant to fix."""
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    assert tts.settings_for(persona)["stability"] in (0.0, 0.5, 1.0)


def test_snapping_picks_the_nearest_allowed_value(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v3")
    loud = Persona(**{**TAGGED.__dict__, "tts_hint": {"stability": 0.66}})
    steady = Persona(**{**TAGGED.__dict__, "tts_hint": {"stability": 0.9}})
    assert tts.settings_for(loud)["stability"] == 0.5
    assert tts.settings_for(steady)["stability"] == 1.0


# --- quota ------------------------------------------------------------------


def test_quota_exhaustion_is_not_mistaken_for_a_dead_voice(monkeypatch):
    """Out of credits answers 401, the same as an unreachable voice. Treating it as a
    dead voice blacklists all ten hosts one by one, so even after a top-up the process
    keeps using the house voice for everyone until it restarts."""
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr(tts, "_dead_voices", set())

    class Response:
        status_code = 401
        text = '{"detail":{"status":"quota_exceeded"}}'

    monkeypatch.setattr(tts.requests, "post", lambda *a, **k: Response())
    with pytest.raises(QuotaExhausted):
        tts._elevenlabs("Nice build.", TAGGED)
    assert not tts._dead_voices


def test_running_out_of_credits_says_so_in_the_warning(monkeypatch):
    """The operator needs "top up", not "check your key" — the key is fine."""
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setattr(tts, "_out_of_credits", False)
    monkeypatch.setattr(
        tts, "_elevenlabs", lambda *a, **k: (_ for _ in ()).throw(QuotaExhausted("x"))
    )
    monkeypatch.setattr(tts, "piper_available", lambda: False)
    audio, provider, warning = tts.speak("Hello.", TAGGED)
    assert audio is None and provider == "browser"
    assert "credits" in warning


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
