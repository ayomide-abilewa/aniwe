"""The voice each host falls back to when ElevenLabs is unavailable.

Which is most of the time: the account's credits are spent, so `tts.speak` returns
nothing and the browser says every line in the booth. That makes this the voice
visitors actually hear, not a degraded path worth half a test.

The property that matters is *distinctness*. Obi and Amara must still read as two
different people whenever ElevenLabs is unavailable.
"""

import pytest

from aniwe.personas import ROSTER
from aniwe.server import Booth, _cast_payload
from aniwe.session import new_session

# What a bare Windows 11 install ships. Edge adds a long list of "Online (Natural)"
# voices on top, but nothing may be assumed about a laptop at a convention.
BARE_WINDOWS = ("Microsoft David Desktop", "Microsoft Zira Desktop")


def resolve(persona, installed):
    """The voice this persona would get from `installed`, or "" for none.

    Mirrors `pickVoice` in web/voice.js: first preference to match a substring of an
    installed voice name, case-insensitively.
    """
    for wanted in persona.browser_voices:
        for name in installed:
            if wanted.lower() in name.lower():
                return name
    return ""


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_every_host_asks_for_a_voice(persona):
    assert persona.browser_voices, f"{persona.id} would fall back to whatever is first"


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_every_host_still_resolves_on_a_bare_windows_install(persona):
    """A preference list that only names Edge voices resolves to nothing on a laptop
    with no network, which is the exact situation this path exists for."""
    assert resolve(persona, BARE_WINDOWS)


def test_the_hosts_do_not_all_collapse_onto_one_voice():
    # A single fallback regex must not make both hosts sound identical.
    picked = {persona.id: resolve(persona, BARE_WINDOWS) for persona in ROSTER}
    assert len(set(picked.values())) > 1, picked


def test_amara_and_obi_never_sound_alike():
    """The two recurring hosts need clearly different fallback deliveries."""
    amara = next(p for p in ROSTER if p.id == "amara")
    obi = next(p for p in ROSTER if p.id == "obi")
    assert resolve(amara, BARE_WINDOWS) != resolve(obi, BARE_WINDOWS)
    assert amara.speech_pitch > obi.speech_pitch


def test_no_two_hosts_share_every_voice_setting():
    """Same voice name is survivable — two hosts on Zira at different pitch and rate
    still read as two people. Identical on all three does not."""
    settings = [
        (p.browser_voices[:1], p.speech_rate, p.speech_pitch) for p in ROSTER
    ]
    assert len(set(settings)) == len(ROSTER)


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_voice_settings_stay_inside_what_the_web_speech_api_accepts(persona):
    # Out-of-range values are not clamped by the browser, they are ignored — the
    # host silently reverts to a default voice and the character goes with it.
    assert 0.1 <= persona.speech_rate <= 10
    assert 0.0 <= persona.speech_pitch <= 2.0


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
# --- what actually reaches the browser --------------------------------------
#
# The two tests below guard wiring, not copy. `speakable()` knowing how to say "Hmph"
# is worth nothing if the payload never calls it — which is exactly how the thinking
# lines shipped at first: shown correctly, spoken as "H m p h".


def payload_for(persona_id):
    cast = new_session(forced_id=persona_id, seed=1)
    return _cast_payload(Booth(id="test", cast=cast))


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_the_session_payload_carries_this_hosts_voice(persona):
    """The browser receives the selected host's fallback voice settings."""
    voice = payload_for(persona.id)["voice"]
    assert voice["prefer"] == list(persona.browser_voices)
    assert voice["rate"] == persona.speech_rate
    assert voice["pitch"] == persona.speech_pitch
