"""Ranks, spoken verdict assembly, and the score maths."""

import pytest

from aniwe.lines import (
    camera_ready,
    closing,
    overall_score,
    rank,
    rating_speech,
    reveal,
    soft_banter,
)
from aniwe.personas import RATING_CATEGORIES
from aniwe.session import new_session


def test_a_host_does_not_repeat_a_catchphrase_within_one_conversation():
    cast = new_session(forced_id="obi", seed=7)
    samples = [closing(cast) for _ in range(len(cast.persona.catchphrases))]
    openings = [sample.split(" Thank you", 1)[0] for sample in samples]
    assert len(set(openings)) == len(openings)


@pytest.mark.parametrize(
    "score,letter",
    [(100, "S"), (90, "S"), (89, "A"), (80, "A"), (79, "B"), (70, "B"), (69, "C"), (60, "C"), (59, "D"), (0, "D")],
)
def test_rank_boundaries(score, letter):
    assert rank(score)[0] == letter


def test_rank_survives_out_of_range_input():
    """Nothing should be able to make the rank badge raise on the reveal screen."""
    assert rank(-10)[0] == "D"
    assert rank(1000)[0] == "S"


def test_rank_always_returns_a_tag():
    assert all(rank(s)[1] for s in range(0, 101, 5))


def test_overall_score_averages_to_a_hundred_point_scale():
    assert overall_score(dict.fromkeys(RATING_CATEGORIES, 8)) == 80
    assert overall_score(dict.fromkeys(RATING_CATEGORIES, 10)) == 100


def test_overall_score_does_not_divide_by_zero():
    assert overall_score({}) == 0


def test_rating_speech_names_both_ends_and_stays_short():
    """Reading all seven categories aloud ran over a minute and lost the room.
    The spoken verdict is headline, best, worst — and nothing else."""
    cast = new_session(forced_id="obi", seed=1)
    ratings = dict.fromkeys(RATING_CATEGORIES, 6)
    ratings["hair_wig"] = 10
    ratings["props_accessories"] = 2
    speech = rating_speech(
        cast, 60, ratings, dict.fromkeys(RATING_CATEGORIES, "reason"),
        "nice", "add props", "how long?",
    )
    assert "hair wig" in speech and "props accessories" in speech
    # Every other category stays on screen only.
    assert "color styling" not in speech
    assert len(speech.split()) < 90


def test_rating_speech_does_not_repeat_a_category_when_all_scores_tie():
    cast = new_session(forced_id="obi", seed=1)
    ratings = dict.fromkeys(RATING_CATEGORIES, 7)
    speech = rating_speech(
        cast, 70, ratings, dict.fromkeys(RATING_CATEGORIES, "reason"),
        "nice", "keep going", "how long?",
    )
    assert speech.count("Wetin I like pass") == 1
    assert "still need small work" not in speech


@pytest.mark.parametrize("score", [0, 20, 40, 59])
def test_low_score_banter_roasts_the_outfit_not_the_visitor(score):
    cast = new_session(forced_id="obi", seed=score + 1)
    said = soft_banter(cast, score).lower()
    assert any(word in said for word in ("outfit", "costume", "vision"))
    assert not any(word in said for word in ("ugly", "terrible", "embarrassing", "you failed"))


def test_reveal_uses_the_models_own_line_when_there_is_one():
    cast = new_session(forced_id="obi", seed=1)
    spoken = reveal(cast, "Nezuko (Demon Slayer)", 88, "Omo, look at this!")
    assert spoken.startswith("Omo, look at this!")
    assert "Nezuko (Demon Slayer)" in spoken
    assert "88" not in spoken


def test_reveal_falls_back_to_a_catchphrase_when_the_model_said_nothing():
    cast = new_session(forced_id="obi", seed=1)
    spoken = reveal(cast, "Nezuko (Demon Slayer)", 88, "")
    assert "Nezuko (Demon Slayer)" in spoken
    assert spoken.strip()


def test_camera_ready_announces_the_shot_without_commanding_a_pose():
    """The line the visitor hears as the shutter fires.

    Announcing stays — nobody is photographed unawares. The instruction goes: telling
    someone to pose turns a person mid-laugh into a person standing to attention.
    """
    cast = new_session(forced_id="obi", seed=1)
    said = camera_ready(cast).lower()
    assert "taking it now" in said
    for order in ("pose", "strike a", "say ready", "smile for", "hold still"):
        assert order not in said


def test_camera_ready_speaks_in_the_hosts_own_expressions():
    # The Japanese belongs to the character, not to the booth — Obi never says
    # "naruhodo", so the line has to be drawn from this host's own palette.
    cast = new_session(forced_id="obi", seed=1)
    said = camera_ready(cast)
    assert any(word.lower() in said.lower() for word in cast.persona.japanese_palette)


def test_camera_ready_varies_between_visitors():
    """Two people in the same queue should not hear the identical sentence."""
    lines = {camera_ready(new_session(forced_id="obi", seed=seed)) for seed in range(12)}
    assert len(lines) > 1
