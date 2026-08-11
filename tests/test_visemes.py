"""Viseme timeline tests.

The properties that matter for lip sync are all structural: the timeline has to
cover exactly the line's duration, never go backwards, and never emit a shape the
renderer cannot draw. Whether "ough" maps to O or U is a judgement call nobody can
see at 60fps; whether the mouth is still moving after the audio stopped is obvious
to everyone in the room.
"""

import pytest

from aniwe import visemes


def _shapes(text: str) -> list[str]:
    return [event.v for event in visemes.timeline(text)]


class TestStructure:
    def test_every_shape_is_drawable(self):
        # The renderer has a lookup table keyed on exactly these names. Anything
        # outside it silently falls back to REST, which reads as a closed mouth
        # halfway through a word.
        line = "Whoa! That's a phenomenal Nezuko — the ombre wig, the bamboo, everything."
        for event in visemes.timeline(line):
            assert event.v in visemes.VISEMES

    def test_timeline_spans_the_whole_line(self):
        events = visemes.timeline("Hello there, cosplayer.")
        assert events[0].t == pytest.approx(0.0)
        last = events[-1]
        assert last.t + last.d == pytest.approx(1.0, abs=1e-4)

    def test_events_are_contiguous_and_ordered(self):
        events = visemes.timeline("Rin-Rin here, and you look incredible!")
        for previous, following in zip(events, events[1:], strict=False):
            assert following.t == pytest.approx(previous.t + previous.d, abs=1e-6)
            assert following.d > 0

    def test_empty_text_still_yields_a_mouth(self):
        # Callers pass whatever a model returned. A line that strips to nothing must
        # not produce an empty timeline the renderer would index into.
        for text in ("", "   ", "...", "[laughs]"):
            events = visemes.timeline(text)
            assert len(events) >= 1
            assert events[0].v == "REST"

    def test_audio_tags_are_not_spoken(self):
        # tts.apply_tags leaves [excited] style markers in the text for ElevenLabs.
        # The mouth must not mime the word "excited".
        with_tag = visemes.timeline("[excited] Yes!")
        without = visemes.timeline("Yes!")
        assert [event.v for event in with_tag] == [event.v for event in without]


class TestShapes:
    def test_digraphs_beat_single_letters(self):
        # "sh" is one mouth position. Two would be a visible flap mid-word.
        assert _shapes("sh") == ["SS", "REST"]
        assert "TH" in _shapes("the")
        assert _shapes("oo")[0] == "U"

    def test_lips_close_on_bilabials(self):
        # If the lips do not shut on an M, the sync illusion collapses — it is the
        # one viseme an audience notices consciously.
        assert "MBP" in _shapes("mama")
        assert "MBP" in _shapes("bump")

    def test_repeats_are_held_not_doubled(self):
        # "little" gives ...DD,DD... The mouth does not move twice, so neither
        # should the timeline.
        shapes = _shapes("little")
        for previous, following in zip(shapes, shapes[1:], strict=False):
            assert not (previous == following == "DD")

    def test_punctuation_rests_the_mouth(self):
        assert "REST" in _shapes("wait, what?")

    def test_unspeakable_characters_are_skipped(self):
        # Whisper and the vision models both emit stray symbols. They have no mouth
        # position and must not become one.
        assert _shapes("a1b2") == _shapes("ab")


class TestBudget:
    def test_long_lines_are_capped(self):
        # A four-exchange conversation can produce a paragraph. The cap keeps the
        # payload small enough for venue wifi.
        long_line = "The stitching is immaculate and the wig is perfect. " * 40
        events = visemes.timeline(long_line)
        assert len(events) <= visemes.MAX_EVENTS

    def test_decimation_preserves_total_duration(self):
        # Thinning is only safe if the line still ends when the audio does.
        long_line = "Absolutely stunning craftsmanship on every single panel. " * 30
        events = visemes.timeline(long_line, max_events=60)
        assert len(events) <= 60
        assert events[-1].t + events[-1].d == pytest.approx(1.0, abs=1e-4)

    def test_custom_budget_is_respected(self):
        events = visemes.timeline("Hello there, cosplayer, you look wonderful.", max_events=5)
        assert len(events) <= 5


class TestEstimate:
    def test_longer_text_takes_longer(self):
        short = visemes.estimate_seconds("Hi.")
        long = visemes.estimate_seconds("Hi, and welcome to the Aniwe cosplay booth today.")
        assert long > short

    def test_never_returns_zero(self):
        # A zero duration would make the browser divide by it while scrubbing the
        # timeline, and the mouth would jam open.
        for text in ("", "!", "[laughs]"):
            assert visemes.estimate_seconds(text) >= 0.45

    def test_speech_rate_scales_the_estimate(self):
        # Mochi speaks at 0.85 and Rin-Rin at 1.2; the mouth has to follow.
        base = visemes.estimate_seconds("You look absolutely wonderful.")
        fast = visemes.estimate_seconds("You look absolutely wonderful.", rate=1.5)
        slow = visemes.estimate_seconds("You look absolutely wonderful.", rate=0.7)
        assert fast < base < slow

    def test_absurd_rate_does_not_explode(self):
        # persona.speech_rate comes from a dataclass, but env overrides exist.
        assert visemes.estimate_seconds("Hello.", rate=0) > 0
        assert visemes.estimate_seconds("Hello.", rate=-3) > 0


class TestPayload:
    def test_payload_is_json_shaped(self):
        payload = visemes.as_payload("Hello!")
        assert isinstance(payload, list)
        assert set(payload[0]) == {"t", "d", "v"}
        assert all(isinstance(event["t"], float) for event in payload)

    def test_payload_is_rounded(self):
        # Full float precision roughly doubles the size of a say payload for
        # digits past the point that no frame can land on.
        for event in visemes.as_payload("Something reasonably long to say here."):
            assert len(str(event["t"]).split(".")[-1]) <= 5
