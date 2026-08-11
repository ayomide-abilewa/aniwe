"""Intent classification tests.

With the buttons gone, this module is the entire input surface of the booth. The
expensive failure is not "unknown" — the host just asks again — it is confidently
picking the wrong branch, and above all confirming a character the visitor did not
say. Those cases get the most attention here.
"""

import pytest

from aniwe import intents


class TestNormalize:
    def test_strips_punctuation_and_case(self):
        # Apostrophes survive: "that's" and "thats" both appear in the phrase lists,
        # and stripping them would split the token in two.
        assert intents.normalize("YES! That's her.") == "yes that's her"

    def test_strips_filler(self):
        # "um, no thanks" has to read as a decline, not as whatever "um" collides
        # with once punctuation is gone.
        assert "um" not in intents.normalize("Um, uh, no")

    def test_handles_none_and_empty(self):
        assert intents.normalize("") == ""
        assert intents.normalize("   ") == ""


class TestAffirmAndDeny:
    @pytest.mark.parametrize("said", [
        "yes", "yeah that's her", "yep", "mhm", "exactly", "you got it",
        "spot on", "that's right", "nailed it", "of course", "na so",
    ])
    def test_affirmations(self, said):
        assert intents.classify(said, "confirm") == "affirm"

    @pytest.mark.parametrize("said", [
        "no", "nope", "nah", "not quite", "wrong", "not really", "afraid not",
    ])
    def test_denials(self, said):
        assert intents.classify(said, "confirm") == "deny"

    def test_negation_beats_affirmation(self):
        # The most expensive mistake this module can make: reading a correction as
        # agreement rates the visitor against somebody else's costume.
        assert intents.classify("no, yes I mean the other one", "confirm") != "affirm"

    def test_substrings_do_not_match(self):
        # "snowman" contains "no"; "yesterday" contains "yes". Whole-token matching
        # is what keeps small talk out of the confirm branch.
        assert intents.classify("I'm a snowman", "confirm") == "correction"
        assert intents.classify("we went yesterday", "confirm") == "unknown"


class TestCorrection:
    @pytest.mark.parametrize("said,expected", [
        ("I'm Nezuko", "Nezuko"),
        ("no, I'm Nezuko", "Nezuko"),
        ("it's Marin Kitagawa", "Marin Kitagawa"),
        ("I'm cosplaying as Gojo Satoru", "Gojo Satoru"),
        ("this is Frieren", "Frieren"),
        ("actually Nezuko", "Nezuko"),
        ("I'm dressed as Zero Two", "Zero Two"),
    ])
    def test_extracts_the_name(self, said, expected):
        assert intents.extract_character(said) == expected

    def test_keeps_the_visitors_capitalisation(self):
        # The extracted name goes into a prompt and then onto the screen.
        assert intents.extract_character("I'm Nezuko") == "Nezuko"

    def test_cuts_at_a_clause_boundary(self):
        # The series is part of the answer; a complaint about the wig is not.
        assert intents.extract_character("I'm Nezuko but the wig is wrong") == "Nezuko"
        assert "Demon" in intents.extract_character("I'm Nezuko from Demon Slayer")

    def test_a_name_beats_yes_and_no(self):
        assert intents.classify("no I'm Nezuko", "confirm") == "correction"
        assert intents.classify("I'm Nezuko", "confirm") == "correction"

    def test_bare_denial_is_not_a_correction(self):
        # They said no but gave no name. The host has to ask, not guess again.
        assert intents.classify("no, that's wrong", "confirm") == "deny"

    def test_stopwords_never_become_a_character(self):
        # Whisper hands back whole sentences. Without the stopword filter, "no it's
        # not her" yields the character "not her".
        for said in ("no it's not her", "that's not right", "it's not me", "nope"):
            assert intents.extract_character(said) == ""

    def test_empty_input(self):
        assert intents.extract_character("") == ""
        assert intents.extract_character("   ") == ""

    def test_long_rambling_input_is_trimmed(self):
        rambling = "I am " + " ".join(["word"] * 40)
        assert len(intents.extract_character(rambling).split()) <= 8


class TestPhotoStage:
    @pytest.mark.parametrize("said", [
        "rate me", "take my photo", "I'm ready", "ready", "go ahead", "do it",
        "yes please", "snap am", "let's go", "yes",
    ])
    def test_photo_requests(self, said):
        assert intents.classify(said, "photo") == "photo"

    @pytest.mark.parametrize("said", [
        "just looking", "not now", "maybe later", "I'm not cosplaying", "no photo",
        "I'm shy", "no",
    ])
    def test_declines(self, said):
        assert intents.classify(said, "photo") == "decline_photo"

    def test_bare_yes_depends_on_the_stage(self):
        # The one genuinely ambiguous utterance in the booth. "Yes" means "that's
        # the right character" on confirm and "take the photo" when the host offered.
        assert intents.classify("yes", "confirm") == "affirm"
        assert intents.classify("yes", "photo") == "photo"


class TestPhotoStageConsent:
    """The photo stage now has small talk in front of it.

    That is what makes a bare "yeah" ambiguous: it is consent when the host has just
    offered to take the picture, and an answer when the host has just asked whether
    this is their first convention. Getting it wrong photographs someone mid-sentence.
    """

    def test_bare_agreement_after_a_question_is_not_consent(self):
        assert intents.classify("yeah", "photo", host_asked=True) == "unknown"
        assert intents.classify("yes", "photo", host_asked=True) == "unknown"

    def test_bare_denial_after_a_question_is_not_a_decline(self):
        # "First time at the convention?" "No." That ends the booth if read as a
        # refusal, and the visitor never finds out why.
        assert intents.classify("no", "photo", host_asked=True) == "unknown"

    def test_an_explicit_request_fires_even_after_a_question(self):
        # Only the bare agreements are reinterpreted. Someone who asked for the photo
        # in words gets the photo.
        assert intents.classify("take my photo", "photo", host_asked=True) == "photo"
        assert intents.classify("rate me", "photo", host_asked=True) == "photo"

    @pytest.mark.parametrize("said", [
        "oya", "carry go", "no wahala", "i don ready",   # Pidgin
        "hai", "douzo", "onegaishimasu", "yosh", "ikuzo",   # Japanese
        "go on", "fire away", "hit me", "all set", "do your worst", "take it",
    ])
    def test_consent_phrasings_capture(self, said):
        # Nobody has to produce "I'm ready". These are how people actually hand over
        # permission, in whichever language they were greeted in.
        assert intents.classify(said, "photo") == "photo"

    @pytest.mark.parametrize("said", [
        "my friends want to go to the panel",
        "we should start heading to the queue",
        "how long have you been doing this",
        "the wig took me three weeks",
    ])
    def test_conversation_does_not_fire_the_shutter(self, said):
        # A sentence about going somewhere is not a shutter command. This is why the
        # go-ahead list holds no bare verbs — whole-token matching would not save it.
        assert intents.classify(said, "photo") == "unknown"

    @pytest.mark.parametrize("said", ["okay", "ok", "alright", "fine", "okay then"])
    def test_a_bare_agreement_reads_as_consent_here(self, said):
        assert intents.classify(said, "photo") == "photo"

    @pytest.mark.parametrize("said", ["okay", "ok", "alright", "well ok"])
    def test_all_filler_survives_as_consent(self, said):
        # These words are stripped as filler, so the sentence reaches the matchers
        # empty and looks like silence. At the photo stage it is the whole answer,
        # which is why the unstripped text is checked too.
        assert intents.normalize(said) == ""
        assert intents.classify(said, "photo") == "photo"

    def test_pidgin_yes_is_not_read_as_a_refusal(self):
        # "No wahala" is no problem — it means go. Letting its "no" reach the denial
        # list closes the booth on the word the visitor used to say yes.
        assert intents.classify("no wahala", "photo") == "photo"

    def test_a_denial_outside_the_consent_phrase_still_wins(self):
        # The leftover text is what decides: here the "no" is not part of "go on".
        assert intents.classify("no, don't take it", "photo") == "decline_photo"

    def test_bare_consent_is_only_consent_at_the_photo_stage(self):
        # "Okay" on the confirmation screen is not agreement that the character was
        # right. The host asks again rather than rating the wrong costume.
        assert intents.classify("okay", "confirm") == "unknown"
        assert intents.classify("okay") == "unknown"

    def test_unfiltered_keeps_the_filler(self):
        assert intents.unfiltered("Okay!") == "okay"
        assert intents.unfiltered("Well, alright then.") == "well alright then"
        assert intents.unfiltered("") == ""

    def test_session_control_still_wins_here(self):
        # Someone saying "next person" while the camera is open is handing over, not
        # consenting to be photographed.
        assert intents.classify("okay next person", "photo") == "restart"
        assert intents.classify("actually stop", "photo", host_asked=True) == "stop"


class TestSessionControl:
    @pytest.mark.parametrize("said", [
        "stop", "that's all", "we're done", "goodbye", "I have to go", "i dey go",
    ])
    def test_stop(self, said):
        assert intents.classify(said) == "stop"

    @pytest.mark.parametrize("said", [
        "restart", "start over", "next person", "my friend", "new session",
        "next cosplayer",
    ])
    def test_restart(self, said):
        assert intents.classify(said) == "restart"

    @pytest.mark.parametrize("said", [
        "say that again", "repeat that", "what did you say", "come again", "pardon",
    ])
    def test_repeat(self, said):
        assert intents.classify(said) == "repeat"

    def test_session_control_works_from_any_stage(self):
        # Someone saying "stop" wants to stop, whatever screen they are on.
        for stage in ("", "confirm", "photo"):
            assert intents.classify("stop, we're done", stage) == "stop"

    def test_restart_outranks_stop(self):
        # "we're done, next person" is a handover, not a shutdown — the booth
        # should draw a new host rather than close.
        assert intents.classify("we're done, next person please") == "restart"


class TestFallback:
    def test_unknown_is_returned_not_guessed(self):
        assert intents.classify("what a lovely evening", "confirm") == "unknown"

    def test_empty_is_unknown(self):
        assert intents.classify("", "confirm") == "unknown"
        assert intents.classify("   ") == "unknown"

    def test_always_returns_a_known_intent(self):
        samples = ["", "yes", "no", "I'm Nezuko", "stop", "next person", "rate me",
                   "just looking", "pardon?", "the weather is nice", "na so o"]
        for stage in ("", "confirm", "photo"):
            for said in samples:
                assert intents.classify(said, stage) in intents.INTENTS
