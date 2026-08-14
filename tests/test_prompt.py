"""Prompt invariants.

These assert the properties the booth's credibility rests on, not the wording —
the prose should stay free to change without a test telling it not to.
"""

import pytest

from aniwe.personas import ROSTER
from aniwe.prompt import MOODS, QUIRKS, converse_prompt, system_prompt, warmup_prompt


def flat(text: str) -> str:
    """Collapse line wrapping so an assertion tests the sentence, not the margin.

    The prompts are hand-wrapped prose. Without this, re-flowing a paragraph breaks
    tests that have nothing to do with what changed.
    """
    return " ".join(text.split())


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_every_persona_builds_a_prompt_containing_its_own_voice(persona):
    prompt = system_prompt(persona, MOODS[0], QUIRKS[0])
    assert persona.name in prompt
    assert persona.voice_style in prompt
    assert persona.catchphrases[0] in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_the_rubric_is_identical_for_every_host(persona):
    """Personality changes the delivery, never the numbers. A booth that rates the
    same costume 60 then 85 stops being believable."""
    prompt = system_prompt(persona, MOODS[0], QUIRKS[0])
    marker = "your personality changes HOW you deliver the verdict"
    assert marker in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_safety_rules_reach_every_prompt(persona):
    for prompt in (
        system_prompt(persona, MOODS[0], QUIRKS[0]),
        converse_prompt(persona, MOODS[0], QUIRKS[0], "Nezuko", 80),
    ):
        assert "Judge the costume, not the person wearing it." in prompt
        assert "never claim to be" in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_direct_address_rule_reaches_every_prompt(persona):
    for prompt in (
        system_prompt(persona, MOODS[0], QUIRKS[0]),
        converse_prompt(persona, MOODS[0], QUIRKS[0], "Nezuko", 80),
    ):
        assert "ONE PERSON, FACE TO FACE" in prompt


def test_the_analysis_prompt_demands_a_named_character():
    """The one thing visitors actually came for."""
    prompt = flat(system_prompt(ROSTER[0], MOODS[0], QUIRKS[0]))
    assert "Character Name (Series)" in prompt
    assert "COMMIT TO YOUR BEST GUESS" in prompt


def test_the_analysis_prompt_rules_out_the_background():
    """A Gojo standee behind a Junko cosplayer got the character read as Jujutsu Kaisen.
    Every photo taken at a convention has someone else's series in frame."""
    prompt = flat(system_prompt(ROSTER[0], MOODS[0], QUIRKS[0]))
    assert "LOOK AT THE PERSON, NOT THE ROOM" in prompt
    assert "the costume wins" in prompt


def test_the_analysis_prompt_names_the_hedges_it_forbids():
    """Naming them beats asking for "no vague answers" — the model returned the
    title-cased "Original Design" while a general ban was already in place."""
    prompt = flat(system_prompt(ROSTER[0], MOODS[0], QUIRKS[0]))
    for hedge in ("Original Design", "Original Character", "Unknown"):
        assert hedge in prompt


def test_the_analysis_prompt_leaves_the_arithmetic_to_the_app():
    """A host once said "60 out of 100" over a screen reading 59."""
    prompt = flat(system_prompt(ROSTER[0], MOODS[0], QUIRKS[0]))
    assert "NEVER STATE A TOTAL SCORE OUT LOUD" in prompt


def test_a_failed_identification_does_not_cost_the_costume_points():
    prompt = flat(system_prompt(ROSTER[0], MOODS[0], QUIRKS[0]))
    assert "do NOT collapse character_accuracy" in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_uncertainty_is_routed_into_the_voice_not_the_name_field(persona):
    """The safety block used to end with a blanket "if unsure, say so plainly", which
    reads as permission to hedge in character_guess — and the model took it."""
    prompt = flat(system_prompt(persona, MOODS[0], QUIRKS[0]))
    assert "commit to your single best named guess" in prompt
    assert "Uncertainty belongs in your voice, never in the name field." in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_anyone_can_cosplay_anyone(persona):
    """A booth in Lagos rates mostly Black cosplayers. A model that quietly rules out
    characters over the wearer's own appearance is the one failure that would make
    this thing unusable, so it is stated outright in every prompt."""
    prompt = flat(system_prompt(persona, MOODS[0], QUIRKS[0]))
    assert "Anyone can cosplay anyone." in prompt
    assert "Never rule out a character because the visitor does not resemble them" in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_the_prompt_still_forbids_remarking_on_the_visitors_body(persona):
    """Canon skin tone became usable evidence for identifying a CHARACTER. That must
    not leak into permission to talk about the person standing there."""
    prompt = flat(system_prompt(persona, MOODS[0], QUIRKS[0]))
    assert "never remark on the visitor's own body or skin" in prompt
    assert "Never comment on the visitor's body, weight, attractiveness, or skin." in prompt


def test_the_converse_prompt_freezes_the_score():
    prompt = converse_prompt(ROSTER[0], MOODS[0], QUIRKS[0], "Nezuko", 84)
    assert "84" in prompt
    assert "Nezuko" in prompt
    assert "do not re-score" in prompt


def test_mood_and_quirk_land_in_the_prompt():
    prompt = system_prompt(ROSTER[0], MOODS[2], QUIRKS[3])
    assert MOODS[2] in prompt
    assert QUIRKS[3] in prompt


def test_there_are_enough_combinations_to_feel_different_each_visit():
    # Two strong recurring hosts, with enough variation to avoid canned copy.
    assert len(ROSTER) == 2
    assert len(ROSTER) * len(MOODS) * len(QUIRKS) >= 100


# --- The chat before the photo -------------------------------------------------


def test_the_warmup_prompt_never_mentions_a_score():
    """This stage used to borrow `converse_prompt`, which opens with "you have already
    rated this cosplay at 0/100" — the host referring to a verdict it had not reached,
    on a costume it had not seen."""
    prompt = flat(warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=0))
    assert "0/100" not in prompt
    assert "already rated" not in prompt
    assert "you have not rated anything" in prompt


def test_the_warmup_prompt_forbids_ordering_a_pose():
    """The whole point of the change: the booth takes the picture, it does not direct
    a performance or wait on a magic word."""
    prompt = flat(warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=1))
    assert "Never order them to pose or to say a magic word" in prompt
    assert "There is no phrase they have to get right" in prompt


def test_the_opener_asks_about_them_rather_than_the_costume():
    prompt = flat(warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=0))
    assert "first time at the convention" in prompt
    assert "ONE easy opener" in prompt


def test_later_warmup_turns_react_before_asking():
    prompt = flat(warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=2))
    assert "React to what they just said first" in prompt
    assert "first time at the convention" not in prompt


def test_the_final_warmup_line_does_not_ask_a_question():
    """The shutter fires the moment this line ends. A question here is a host talking
    over its own camera."""
    prompt = flat(warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=9, final=True))
    assert "Do not ask another question" in prompt
    assert "taking it NOW" in prompt


def test_the_warmup_prompt_keeps_the_japanese():
    prompt = flat(warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=1))
    assert "a word or two of Japanese" in prompt


def test_spoken_prompts_ban_assistant_style_filler():
    warm = warmup_prompt(ROSTER[0], MOODS[0], QUIRKS[0], turns_so_far=0).lower()
    chat = converse_prompt(ROSTER[0], MOODS[0], QUIRKS[0], "Nezuko", 78).lower()
    for prompt in (warm, chat):
        assert "as an ai" in prompt
        assert "customer support" in prompt


@pytest.mark.parametrize("persona", ROSTER, ids=lambda p: p.id)
def test_safety_and_address_rules_reach_the_warmup_prompt(persona):
    # Small talk is still the booth talking to a stranger about their appearance.
    prompt = warmup_prompt(persona, MOODS[0], QUIRKS[0], turns_so_far=0)
    assert "Judge the costume, not the person wearing it." in prompt
    assert "ONE PERSON, FACE TO FACE" in prompt
    assert persona.name in prompt
