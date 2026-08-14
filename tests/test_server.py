"""The warm-up budget and the question flag.

Two small helpers hold up the whole pre-photo conversation. The budget is what
guarantees the small talk ends in a photograph rather than leaving the visitor
waiting on a cue the booth is never going to give; the question flag is what keeps
the shutter from firing on a "yeah" that was answering something else.

Offline by design — these read a transcript and nothing more, so no model, no
camera, no key.
"""

import io

import pytest
from PIL import Image

from aniwe import tts
from aniwe.server import (
    _MAX_WARMUP,
    Booth,
    _host_asked_a_question,
    _photo_problem,
    _speak,
    _wants_to_continue,
    _warmup_turns,
)
from aniwe.session import new_session


def booth(*said: tuple[str, str]) -> Booth:
    """A booth whose transcript is the (speaker, text) pairs given."""
    cast = new_session(forced_id="obi", seed=1)
    made = Booth(id="test", cast=cast)
    made.transcript = [{"who": who, "text": text} for who, text in said]
    return made


def host(text: str) -> tuple[str, str]:
    return (new_session(forced_id="obi", seed=1).persona.name, text)


def jpeg(colour: tuple[int, int, int], size: tuple[int, int] = (640, 480)) -> bytes:
    output = io.BytesIO()
    image = Image.new("RGB", size, colour)
    # Give valid test frames enough visual variance to avoid the blank-frame guard.
    if colour not in ((0, 0, 0), (255, 255, 255)):
        for x in range(0, size[0], 40):
            image.paste((min(255, colour[0] + x % 80), colour[1], colour[2]),
                        (x, 0, min(size[0], x + 20), size[1]))
    image.save(output, format="JPEG")
    return output.getvalue()


def test_caption_and_browser_speech_use_the_exact_same_words(monkeypatch):
    monkeypatch.setattr(tts, "speak", lambda *_args, **_kwargs: (None, "browser", None))
    line = _speak(booth(), "Omo, that cosplay is sugoi!")
    assert line["text"] == line["speech"]


@pytest.mark.parametrize(
    "text",
    ["What anime do you like?", "Tell me more", "Keep going abeg", "Let's talk anime"],
)
def test_clear_engagement_keeps_the_optional_chat_open(text):
    assert _wants_to_continue(text)


@pytest.mark.parametrize("text", ["I made the wig myself.", "Thank you", "That was fun."])
def test_plain_answers_allow_a_short_session_to_end(text):
    assert not _wants_to_continue(text)


# --- camera frame safety ---------------------------------------------------


@pytest.mark.parametrize("payload", [b"", b"not an image", b"\x00" * 200])
def test_broken_camera_frames_are_rejected_before_vision(payload):
    assert _photo_problem(payload)


@pytest.mark.parametrize("colour", [(0, 0, 0), (255, 255, 255)])
def test_blank_camera_frames_are_rejected(colour):
    assert _photo_problem(jpeg(colour)) == "blank"


def test_tiny_image_is_rejected():
    assert _photo_problem(jpeg((80, 90, 100), (120, 120))) == "too_small"


def test_normal_camera_frame_reaches_vision():
    assert _photo_problem(jpeg((80, 90, 100))) == ""


# --- did the host just ask something? ---------------------------------------


def test_no_transcript_means_nothing_was_asked():
    assert _host_asked_a_question(booth()) is False


def test_a_trailing_question_is_seen():
    assert _host_asked_a_question(booth(host("First time at the convention?"))) is True


def test_a_statement_is_not_a_question():
    assert _host_asked_a_question(booth(host("Taking it now, stay as you are."))) is False


def test_trailing_whitespace_does_not_hide_the_question_mark():
    assert _host_asked_a_question(booth(host("How long did the wig take?  \n"))) is True


def test_only_the_hosts_own_last_line_counts():
    """The visitor's question is not the host asking. Reading their "?" as the host's
    would suppress a genuine "yes, take it" on the next turn."""
    said = booth(
        host("Taking it now, stay as you are."),
        ("visitor", "Wait, can you see me okay?"),
    )
    assert _host_asked_a_question(said) is False


def test_the_most_recent_host_line_wins():
    said = booth(
        host("Is this your first con?"),
        ("visitor", "Yeah, first one."),
        host("Wonderful — the camera already has you."),
    )
    assert _host_asked_a_question(said) is False


def test_an_interior_question_does_not_count():
    # "You made that yourself? Incredible." is the host thinking out loud, not asking
    # something it is waiting on. The visitor's next word is still consent.
    assert _host_asked_a_question(booth(host("You made that? Incredible."))) is False


# --- the warm-up budget -----------------------------------------------------


def test_an_empty_transcript_has_spent_nothing():
    assert _warmup_turns(booth()) == 0


def test_the_greeting_counts_against_the_budget():
    """Not counting it buys the visitor an extra round of questions they did not ask
    for, with a queue behind them."""
    assert _warmup_turns(booth(host("Yo! Welcome to the booth."))) == 1


def test_only_the_host_spends_the_budget():
    said = booth(
        host("Welcome in!"),
        ("visitor", "Hey."),
        ("visitor", "Love the setup."),
    )
    assert _warmup_turns(said) == 1


def test_the_budget_is_reached_and_the_conversation_terminates():
    """The property the photo stage relies on: `turns_so_far >= _MAX_WARMUP` has to
    become true, or the booth talks forever and never takes the picture."""
    said = booth(*[host(f"line {index}") for index in range(_MAX_WARMUP)])
    assert _warmup_turns(said) >= _MAX_WARMUP


def test_the_budget_is_not_reached_early():
    said = booth(*[host(f"line {index}") for index in range(_MAX_WARMUP - 1)])
    assert _warmup_turns(said) < _MAX_WARMUP


def test_laptop_demo_takes_the_photo_after_the_first_answer():
    # The greeting is the opener. Once the visitor answers, the host lands the line
    # and takes the picture automatically instead of conducting an interview.
    assert _MAX_WARMUP == 1


@pytest.mark.parametrize("spoken", [0, 1, 5, 40])
def test_counting_never_raises_on_any_transcript(spoken):
    said = booth(*[host(f"line {index}") for index in range(spoken)])
    assert _warmup_turns(said) == spoken
    assert isinstance(_host_asked_a_question(said), bool)
