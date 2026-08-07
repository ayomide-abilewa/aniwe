"""Schema repair and text trimming.

This is the code that stands between a model having a bad day and a visitor
watching the booth throw a traceback, so it gets the most coverage.
"""

import pytest

from aniwe.personas import RATING_CATEGORIES
from aniwe.vision import (
    _MAX_WORDS,
    RESULT_SCHEMA,
    _model_candidates,
    _normalize,
    _parse_json,
    _payload_variants,
    _trim,
    is_vague_guess,
)


def _good_result():
    return {
        "character_guess": "Nezuko Kamado (Demon Slayer)",
        "reason": "pink kimono, bamboo muzzle",
        "ratings": dict.fromkeys(RATING_CATEGORIES, 8),
        "rating_reasons": dict.fromkeys(RATING_CATEGORIES, "clean build"),
        "compliment": "The bamboo detail is spot on.",
        "suggestion": "Warmer wig roots would finish it.",
        "follow_up_question": "How long did the muzzle take?",
        "spoken_response": "Oh, this one is good.",
    }


# --- _trim -----------------------------------------------------------------


def test_trim_leaves_short_text_alone():
    assert _trim("three little words", 10) == "three little words"


def test_trim_collapses_whitespace():
    assert _trim("  ragged\n\nspacing   here ", 10) == "ragged spacing here"


def test_trim_enforces_the_word_budget():
    assert len(_trim(" ".join(["word"] * 40), 12).split()) <= 12


def test_trim_prefers_a_sentence_boundary():
    text = "This is the first sentence. And here is a second one that runs on and on."
    assert _trim(text, 12) == "This is the first sentence."


def test_trim_ignores_a_boundary_so_early_it_would_gut_the_line():
    """The sentence-boundary preference has a floor. Ending on "Wow." and throwing
    away the actual verdict is worse than a visible truncation."""
    text = "Wow. " + " ".join(["detail"] * 40)
    assert _trim(text, 20) != "Wow."
    assert _trim(text, 20).endswith("…")


def test_trim_falls_back_to_an_ellipsis_when_there_is_no_clean_break():
    assert _trim(" ".join(["word"] * 40), 12).endswith("…")


def test_trim_does_not_leave_dangling_punctuation():
    assert not _trim("alpha beta gamma, delta epsilon", 4).startswith("alpha beta gamma,…")


def test_trim_handles_non_string_input():
    """Models return numbers where strings belong often enough to matter."""
    assert _trim(7, 5) == "7"


def test_trim_handles_empty_input():
    assert _trim("", 5) == ""


# --- _parse_json -----------------------------------------------------------


def test_parse_plain_json():
    assert _parse_json('{"a": 1}') == {"a": 1}


def test_parse_json_wrapped_in_a_fence():
    assert _parse_json('```json\n{"a": 1}\n```') == {"a": 1}


def test_parse_json_wrapped_in_prose():
    """Local 3B models narrate before they answer."""
    assert _parse_json('Sure! Here you go:\n{"a": 1}\nHope that helps.') == {"a": 1}


def test_parse_json_raises_on_genuine_garbage():
    with pytest.raises(ValueError):
        _parse_json("no json here at all")


# --- _normalize ------------------------------------------------------------


def test_normalize_leaves_a_good_result_unrepaired():
    result = _normalize(_good_result())
    assert result["_repaired"] == []
    assert result["ratings"] == dict.fromkeys(RATING_CATEGORIES, 8)


def test_normalize_fills_every_missing_rating():
    result = _normalize({})
    assert set(result["ratings"]) == set(RATING_CATEGORIES)
    assert all(isinstance(v, int) for v in result["ratings"].values())


def test_normalize_survives_a_totally_empty_response():
    """The ZeroDivisionError this prevents lands on the rating screen, with a
    visitor standing there watching."""
    from aniwe.lines import overall_score

    result = _normalize({})
    assert 0 < overall_score(result["ratings"]) <= 100


def test_normalize_reports_what_it_invented():
    repaired = _normalize({})["_repaired"]
    assert f"ratings.{RATING_CATEGORIES[0]}" in repaired
    assert "character_guess" in repaired


def test_normalize_does_not_flag_fields_it_did_not_invent():
    result = _normalize(_good_result())
    assert "compliment" not in result["_repaired"]


def test_normalize_clamps_out_of_range_scores():
    payload = _good_result()
    payload["ratings"] = dict.fromkeys(RATING_CATEGORIES, 99)
    payload["ratings"][RATING_CATEGORIES[0]] = -4
    result = _normalize(payload)
    assert result["ratings"][RATING_CATEGORIES[0]] == 1
    assert result["ratings"][RATING_CATEGORIES[1]] == 10


def test_normalize_coerces_string_and_float_scores():
    payload = _good_result()
    payload["ratings"][RATING_CATEGORIES[0]] = "7"
    payload["ratings"][RATING_CATEGORIES[1]] = 6.6
    result = _normalize(payload)
    assert result["ratings"][RATING_CATEGORIES[0]] == 7
    assert result["ratings"][RATING_CATEGORIES[1]] == 7


def test_a_coerced_score_is_not_reported_as_invented():
    """"7" is the model's real judgement in the wrong type. Only a substituted
    score is a guess, and only guesses belong in the operator warning."""
    payload = _good_result()
    payload["ratings"][RATING_CATEGORIES[0]] = "7"
    assert f"ratings.{RATING_CATEGORIES[0]}" not in _normalize(payload)["_repaired"]


def test_normalize_handles_ratings_of_the_wrong_shape():
    payload = _good_result()
    payload["ratings"] = "eight out of ten"
    result = _normalize(payload)
    assert set(result["ratings"]) == set(RATING_CATEGORIES)


def test_normalize_falls_back_to_reason_for_missing_rating_reasons():
    payload = _good_result()
    payload["rating_reasons"] = {}
    result = _normalize(payload)
    assert all(result["rating_reasons"][c] for c in RATING_CATEGORIES)


@pytest.mark.parametrize("field,limit", sorted(_MAX_WORDS.items()))
def test_normalize_enforces_every_spoken_word_ceiling(field, limit):
    """The prompt asks for brevity and models mostly comply. "Mostly" is not good
    enough when one 90-word wig monologue holds up the whole queue."""
    payload = _good_result()
    payload[field] = " ".join(["word"] * 200)
    assert len(_normalize(payload)[field].split()) <= limit


def test_normalize_caps_rating_reasons_length():
    payload = _good_result()
    payload["rating_reasons"] = dict.fromkeys(RATING_CATEGORIES, " ".join(["word"] * 60))
    result = _normalize(payload)
    assert all(len(v.split()) <= 17 for v in result["rating_reasons"].values())


def test_normalize_is_idempotent():
    once = _normalize(_good_result())
    twice = _normalize(dict(once))
    assert once["ratings"] == twice["ratings"]
    assert once["compliment"] == twice["compliment"]


# --- is_vague_guess --------------------------------------------------------


@pytest.mark.parametrize(
    "guess",
    [
        # Both of these came back from a real run against test images/.
        "Original Design",
        "Unknown Original Design",
        "Original Character",
        "Unknown",
        "generic anime girl",
        "an anime swordsman",
        "a ninja character",
        "someone I can't place yet",
        "Not sure",
        "N/A",
        "",
        "   ",
    ],
)
def test_a_hedge_is_recognised_as_a_non_answer(guess):
    """The confirmation screen asks "is this guess correct?". Asking someone to confirm
    "Original Design" as though it were an answer is worse than admitting the miss."""
    assert is_vague_guess(guess)


@pytest.mark.parametrize(
    "guess",
    [
        "Nezuko Kamado (Demon Slayer)",
        "Yoruichi Shihōin (Bleach)",
        "Junko Enoshima (Danganronpa)",
        "Naruto Uzumaki (Naruto)",
        "Mash Kyrielight (Fate/Grand Order)",
        # No series attached is still a name, and the visitor can just tap "yes".
        "Yoruichi Shihouin",
    ],
)
def test_a_real_name_is_not_flagged(guess):
    assert not is_vague_guess(guess)


def test_the_title_case_trap():
    """The old check was `not any(ch.isupper())`. "Original Design" is title-cased, so
    it sailed through and the radio defaulted to "Yes, correct!"."""
    assert any(ch.isupper() for ch in "Original Design")
    assert is_vague_guess("Original Design")


def test_the_normalize_default_is_itself_a_non_answer():
    """_normalize substitutes a placeholder when the model omits the field. The two
    have to agree, or a repaired guess reaches the visitor looking confident."""
    assert is_vague_guess(_normalize({})["character_guess"])


# --- model chain -----------------------------------------------------------


def test_the_chain_leads_with_the_measured_best_recogniser():
    """Ordering is measured with tools/test_image.py, not assumed. gemini-2.5-flash
    named all four test photos; the model that used to lead missed two of them."""
    from aniwe.vision import VISION_MODELS

    assert VISION_MODELS[0] == "google/gemini-2.5-flash"


def test_default_model_chain_is_used_when_nothing_is_pinned():
    from aniwe.vision import VISION_MODELS

    assert _model_candidates() == list(VISION_MODELS)


def test_pinned_model_goes_first_with_the_builtins_behind_it(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL", "some/cheap-model")
    candidates = _model_candidates()
    assert candidates[0] == "some/cheap-model"
    assert len(candidates) > 1


def test_pinning_a_builtin_does_not_duplicate_it(monkeypatch):
    from aniwe.vision import VISION_MODELS

    monkeypatch.setenv("OPENROUTER_MODEL", VISION_MODELS[2])
    candidates = _model_candidates()
    assert candidates[0] == VISION_MODELS[2]
    assert len(candidates) == len(set(candidates))


def test_payload_variants_degrade_from_strict_to_unconstrained():
    variants = _payload_variants({"messages": [], "response_format": {"type": "json_schema"}})
    assert [label for label, _ in variants] == ["strict schema", "unconstrained"]
    assert "response_format" not in variants[1][1]


def test_payload_without_a_schema_has_nothing_to_degrade_to():
    assert len(_payload_variants({"messages": []})) == 1


# --- schema / roster agreement ---------------------------------------------


def test_schema_and_roster_agree_on_the_rating_categories():
    """personas.py carries a "keep in sync" comment. This is that comment, enforced."""
    assert set(RESULT_SCHEMA["properties"]["ratings"]["properties"]) == set(RATING_CATEGORIES)
    assert set(RESULT_SCHEMA["properties"]["rating_reasons"]["properties"]) == set(
        RATING_CATEGORIES
    )
