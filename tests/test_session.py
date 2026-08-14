"""The persona draw: rotation, reproducibility, and surviving a bad state file."""

import json

import pytest

from aniwe import session
from aniwe.personas import ROSTER
from aniwe.session import COOLDOWN, new_session


def test_consecutive_draws_never_repeat_within_cooldown():
    """The whole reason this module exists: two people in one queue get two hosts."""
    drawn = [new_session().persona.id for _ in range(12)]
    for index in range(1, len(drawn)):
        window = drawn[max(0, index - COOLDOWN) : index]
        assert drawn[index] not in window, f"{drawn[index]} repeated inside the cooldown"


def test_state_file_keeps_only_the_cooldown_window(isolated_state):
    for _ in range(8):
        new_session()
    recorded = json.loads(isolated_state.read_text(encoding="utf-8"))["recent_personas"]
    assert len(recorded) == COOLDOWN


def test_same_seed_reproduces_the_whole_cast():
    a = new_session(seed=4242)
    b = new_session(seed=4242)
    assert (a.persona.id, a.mood, a.quirk, a.greeting, a.kaomoji) == (
        b.persona.id,
        b.mood,
        b.quirk,
        b.greeting,
        b.kaomoji,
    )


def test_a_returning_host_gets_a_different_greeting():
    """Obi appears every other visitor; his entrance must not feel prerecorded."""
    session._last_greeting_by_persona.clear()
    first = new_session(forced_id="obi", remember=True).greeting
    second = new_session(forced_id="obi", remember=True).greeting
    assert first != second


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_every_opening_introduces_aniwe_and_the_host(persona):
    for greeting in persona.greeting_pool:
        lowered = greeting.lower()
        assert "aniwe" in lowered
        assert persona.name.lower() in lowered
        assert "?" not in greeting


def test_same_seed_reproduces_the_dialogue_too():
    """Bug 1: lines.py used the global `random`, so a replayed seed gave the same
    host saying different lines. That is not a reproduction."""
    from aniwe import lines

    a = new_session(seed=99)
    b = new_session(seed=99)
    assert lines.closing(a) == lines.closing(b)


def test_replaying_a_seed_does_not_touch_the_rotation(isolated_state):
    """Bug 2: reproducing a session used to rewrite the anti-repeat history, so
    debugging one visitor changed which host the next visitor got."""
    new_session()
    before = isolated_state.read_text(encoding="utf-8")
    for _ in range(5):
        new_session(seed=7)
    assert isolated_state.read_text(encoding="utf-8") == before


def test_remember_can_be_forced_on_for_a_seeded_draw(isolated_state):
    new_session(seed=7, remember=True)
    recorded = json.loads(isolated_state.read_text(encoding="utf-8"))["recent_personas"]
    assert len(recorded) == 1


def test_corrupt_state_file_does_not_stop_the_booth(isolated_state):
    isolated_state.write_text("{not json at all", encoding="utf-8")
    assert new_session().persona in ROSTER


def test_missing_state_file_does_not_stop_the_booth(isolated_state):
    assert not isolated_state.exists()
    assert new_session().persona in ROSTER


def test_write_leaves_no_temp_file_behind(isolated_state):
    new_session()
    leftovers = list(isolated_state.parent.glob("*.tmp"))
    assert leftovers == []


def test_unwritable_state_dir_does_not_stop_the_booth(monkeypatch, tmp_path):
    """A read-only stick or a locked file must degrade to "no rotation", not a crash."""
    monkeypatch.setattr(session, "STATE_PATH", tmp_path / "nope" / "deep" / "state.json")
    assert new_session().persona in ROSTER


def test_forced_persona_wins():
    assert new_session(forced_id="obi").persona.id == "obi"


def test_forced_persona_bypasses_the_rotation(isolated_state):
    """ANIWE_FORCE_PERSONA is a debugging pin, so it must not consume rotation slots."""
    for _ in range(4):
        new_session(forced_id="obi")
    assert not isolated_state.exists()


def test_unknown_forced_persona_falls_back_instead_of_raising(monkeypatch):
    """A typo in ANIWE_FORCE_PERSONA must not take the booth down mid-event."""
    monkeypatch.setenv("ANIWE_FORCE_PERSONA", "not-a-real-host")
    assert new_session().persona in ROSTER


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_every_persona_can_be_drawn_and_has_what_lines_needs(persona):
    """lines.py samples these unconditionally — an empty tuple is an IndexError at
    the booth, on the one screen the visitor is watching."""
    assert persona.catchphrases
    assert persona.japanese_palette
    assert persona.greeting_pool
    assert persona.kaomoji
    cast = new_session(forced_id=persona.id)
    assert cast.persona.id == persona.id


def test_cooldown_is_smaller_than_the_roster():
    """If these ever meet, the eligible list empties and the rotation stops working."""
    assert len(ROSTER) > COOLDOWN
