"""Face and expression tests.

Two kinds of check here. The roster invariants are the ones that would ruin a demo
— a host with no face, or two hosts you cannot tell apart from the back of the
hall. The emotion checks pin down the orderings that are easy to break by adding a
keyword in the wrong place.
"""

import pytest

from aniwe import faces
from aniwe.personas import ROSTER


class TestRoster:
    def test_every_persona_has_a_face(self):
        for persona in ROSTER:
            assert persona.id in faces.FACES

    def test_no_orphan_faces(self):
        # A face for a persona that no longer exists is dead weight that still has
        # to be kept visually distinct from the real ones.
        persona_ids = {persona.id for persona in ROSTER}
        assert set(faces.FACES) <= persona_ids

    def test_hosts_are_distinguishable_at_a_glance(self):
        # Colour reads first at three metres, then silhouette. Two hosts sharing
        # both is a swap the visitor cannot perceive.
        looks = [(face.hair_style, face.eye_shape, face.accent) for face in faces.FACES.values()]
        assert len(set(looks)) == len(looks)

    def test_accents_are_unique(self):
        accents = [face.accent for face in faces.FACES.values()]
        assert len(set(accents)) == len(accents)

    def test_geometry_is_in_range(self):
        for face in faces.FACES.values():
            assert 0.0 <= face.head_round <= 1.0
            assert 0.0 <= face.eye_gap <= 0.5
            assert 0.5 <= face.eye_size <= 1.5
            assert face.blink_every > 0
            assert face.gaze_drift >= 0

    def test_renderer_vocabulary_is_respected(self):
        # These strings are switch cases in web/face.js. A typo here is a face that
        # renders with no eyes and no error.
        eyes = {"upturned", "sparkle", "gentle", "sharp", "droopy", "wide", "bold",
                "hooded", "digital", "warm"}
        hair = {"twintails", "ponytail", "long", "bob", "spiky", "short", "wavy",
                "messy", "undercut", "odango"}
        brows = {"thin", "thick", "arched", "straight", "angled"}
        mouths = {"small", "wide", "full", "thin"}
        accessories = {"ribbon", "headset", "flower", "eyepatch", "hairpin", "goggles",
                       "headband", "crown", "headphones", "cap", "none"}
        for face in faces.FACES.values():
            assert face.eye_shape in eyes
            assert face.hair_style in hair
            assert face.brow_style in brows
            assert face.mouth_style in mouths
            assert face.accessory in accessories

    def test_resting_and_signature_are_real_emotions(self):
        for face in faces.FACES.values():
            assert face.resting in faces.EMOTIONS
            assert face.signature in faces.EMOTIONS

    def test_colours_are_hex(self):
        for face in faces.FACES.values():
            swatches = [face.skin, face.skin_shade, face.accent, face.hair,
                        face.hair_shade, face.eye_color, *face.bg]
            for colour in swatches:
                assert colour.startswith("#") and len(colour) == 7

    def test_missing_persona_gets_a_plain_face(self):
        # A face lookup must never be what ends a session, even for an id that was
        # forced in through the environment and does not exist.
        face = faces.face_for("nobody")
        assert face.persona_id == "nobody"
        assert face.eye_shape in {"upturned", "sparkle", "gentle", "sharp", "droopy",
                                  "wide", "bold", "hooded", "digital", "warm"}


class TestExpressions:
    def test_every_emotion_has_a_preset(self):
        for emotion in faces.EMOTIONS:
            assert emotion in faces.EXPRESSIONS

    def test_presets_are_complete(self):
        # The renderer eases toward every key each frame. A missing one leaves that
        # value wherever the last expression left it.
        keys = set(faces.EXPRESSIONS["neutral"])
        for emotion, preset in faces.EXPRESSIONS.items():
            assert set(preset) == keys, emotion

    def test_expression_extremes_read_correctly(self):
        # These are the orderings the whole face design rests on.
        assert faces.EXPRESSIONS["sleepy"]["eye"] < faces.EXPRESSIONS["neutral"]["eye"]
        assert faces.EXPRESSIONS["surprised"]["eye"] > faces.EXPRESSIONS["neutral"]["eye"]
        assert faces.EXPRESSIONS["annoyed"]["curve"] < 0
        assert faces.EXPRESSIONS["happy"]["curve"] > 0
        assert faces.EXPRESSIONS["excited"]["glow"] > faces.EXPRESSIONS["neutral"]["glow"]


class TestEmotionForText:
    @pytest.fixture
    def face(self):
        return faces.face_for("taiga")

    def test_shouting_beats_keywords(self, face):
        # Survives Pidgin, invented instrument readings, and anything else the
        # keyword lists were never going to cover.
        assert faces.emotion_for("THAT WIG IS ABSOLUTELY PERFECT", face) == "excited"

    def test_question_is_listening(self, face):
        assert faces.emotion_for("So who are you meant to be?", face) == "listening"

    def test_cue_words_win_over_the_fallback(self, face):
        assert faces.emotion_for("Hmm, let me look at that seam.", face) == "thinking"
        assert faces.emotion_for("Thank you, genuinely.", face) == "tender"

    def test_strong_cues_outrank_polite_ones(self, face):
        # "sorry, that's amazing" contains no annoyance. Ordering in _CUES is what
        # makes this work, so it is worth pinning.
        assert faces.emotion_for("Sorry — that is amazing!", face) == "excited"

    def test_empty_falls_back_to_resting(self, face):
        assert faces.emotion_for("", face) == face.resting
        assert faces.emotion_for("   ", face) == face.resting

    def test_explicit_fallback_wins_over_resting(self, face):
        assert faces.emotion_for("mmm", face, fallback="smug") == "smug"

    def test_unremarkable_text_rests_in_character(self):
        # Neutral on Rin-Rin is out of character; her calm is excited.
        rinrin = faces.face_for("rinrin")
        assert faces.emotion_for("The fabric drapes downward.", rinrin) == rinrin.resting

    def test_always_returns_a_drawable_emotion(self, face):
        samples = ["", "!!!", "what?!", "zzz", "error: buffering", "beautiful",
                   "obviously, darling", "Na so!", "hmm.", "STOP"]
        for text in samples:
            assert faces.emotion_for(text, face) in faces.EMOTIONS


class TestEmotionForScore:
    @pytest.fixture
    def face(self):
        return faces.face_for("kaede")

    def test_high_scores_are_excited(self, face):
        assert faces.emotion_for_score(95, face) == "excited"

    def test_good_scores_use_the_signature(self, face):
        assert faces.emotion_for_score(75, face) == face.signature

    def test_low_scores_stay_kind(self, face):
        # A low score already stings with a queue watching. Nothing on this scale
        # is allowed to be harsh about it.
        for score in (0, 20, 40, 54):
            assert faces.emotion_for_score(score, face) == "tender"

    def test_covers_the_whole_range(self, face):
        for score in range(0, 101):
            assert faces.emotion_for_score(score, face) in faces.EMOTIONS


class TestPayload:
    def test_payload_is_json_safe(self):
        payload = faces.payload(faces.face_for("pixel"))
        assert isinstance(payload["bg"], list)
        assert isinstance(payload["flourishes"], list)

    def test_payload_carries_everything_the_renderer_reads(self):
        payload = faces.payload(faces.face_for("kage"))
        expected = {"persona_id", "bg", "skin", "skin_shade", "accent", "hair",
                    "hair_shade", "eye_color", "hair_style", "eye_shape", "brow_style",
                    "mouth_style", "head_round", "eye_gap", "eye_size", "accessory",
                    "blink_every", "gaze_drift", "resting", "signature", "flourishes"}
        assert set(payload) == expected

    def test_every_face_serialises(self):
        for persona in ROSTER:
            assert faces.payload(faces.face_for(persona.id))["persona_id"] == persona.id
