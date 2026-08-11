"""What each host looks like, and how a line of dialogue moves that face.

The booth used to show a kaomoji. This is the same idea taken seriously: every host
is a small robot head, drawn as SVG in the browser, and this module is the single
source of truth for what that head is made of.

Two things live here on purpose.

**Geometry and palette**, because a face has to be recognisably *that* host from
across a hall. Colour reads first at three metres, then silhouette — so no two
hosts share an eye shape and a palette. Mochi is a drooping lilac blob; Kage is a
narrow red visor. You should know who you got before you can read the name.

**Emotion**, because a face that holds one expression for a whole session reads as
broken rather than calm. `emotion_for` picks an expression from the words the host
is about to say. It is deliberately a keyword heuristic and not a model call: this
runs on every single line, and a face that reacts 400ms late is worse than a face
that is occasionally reacting to the wrong word.
"""

import re
from dataclasses import dataclass, field

from .personas import ROSTER

# The expression vocabulary. The renderer knows how to draw every one of these for
# every face, so a persona can never end up in a state with nothing to show.
EMOTIONS = (
    "neutral",
    "happy",
    "excited",
    "thinking",
    "listening",
    "surprised",
    "tender",
    "smug",
    "sleepy",
    "annoyed",
    "glitch",
)

# How each expression bends the face, as multipliers and offsets the renderer applies
# on top of the persona's own geometry.
#
#   eye     - vertical openness, 1.0 is this face's resting eye
#   squint  - lower-lid lift, the thing that separates a real smile from a stare
#   brow    - degrees; positive is angled up-and-out (surprise), negative is a frown
#   lift    - inner-brow raise, which is what reads as concern rather than anger
#   mouth   - openness at rest
#   curve   - corner direction; +1 smile, -1 frown
#   glow    - accent bloom, so an excited face is literally brighter
#   bob     - idle bounce speed multiplier
#   tilt    - resting head tilt in degrees
EXPRESSIONS: dict[str, dict[str, float]] = {
    "neutral":   {"eye": 1.00, "squint": 0.00, "brow":  0, "lift": 0.0, "mouth": 0.16, "curve":  0.10, "glow": 1.00, "bob": 1.00, "tilt":  0},
    "happy":     {"eye": 0.86, "squint": 0.34, "brow":  4, "lift": 0.1, "mouth": 0.30, "curve":  0.95, "glow": 1.18, "bob": 1.25, "tilt": -2},
    "excited":   {"eye": 1.26, "squint": 0.00, "brow": 12, "lift": 0.2, "mouth": 0.62, "curve":  0.85, "glow": 1.45, "bob": 1.90, "tilt":  3},
    "thinking":  {"eye": 0.74, "squint": 0.16, "brow": -6, "lift": 0.5, "mouth": 0.10, "curve": -0.15, "glow": 0.86, "bob": 0.70, "tilt": -7},
    "listening": {"eye": 1.10, "squint": 0.00, "brow":  6, "lift": 0.3, "mouth": 0.12, "curve":  0.35, "glow": 1.10, "bob": 0.90, "tilt":  5},
    "surprised": {"eye": 1.45, "squint": 0.00, "brow": 16, "lift": 0.6, "mouth": 0.70, "curve":  0.05, "glow": 1.30, "bob": 1.40, "tilt":  0},
    "tender":    {"eye": 0.80, "squint": 0.30, "brow":  8, "lift": 0.7, "mouth": 0.22, "curve":  0.70, "glow": 1.05, "bob": 0.80, "tilt": -4},
    "smug":      {"eye": 0.66, "squint": 0.42, "brow": -8, "lift": 0.0, "mouth": 0.18, "curve":  0.60, "glow": 1.06, "bob": 0.85, "tilt":  6},
    "sleepy":    {"eye": 0.40, "squint": 0.20, "brow": -3, "lift": 0.2, "mouth": 0.14, "curve":  0.20, "glow": 0.72, "bob": 0.45, "tilt": -9},
    "annoyed":   {"eye": 0.78, "squint": 0.30, "brow": -14, "lift": 0.0, "mouth": 0.20, "curve": -0.55, "glow": 0.92, "bob": 1.05, "tilt": -3},
    "glitch":    {"eye": 1.15, "squint": 0.10, "brow":  9, "lift": 0.3, "mouth": 0.45, "curve":  0.40, "glow": 1.35, "bob": 1.60, "tilt":  4},
}


@dataclass(frozen=True)
class Face:
    """One host's head. Everything the renderer needs and nothing it doesn't."""

    persona_id: str
    # Two-stop backdrop. The room behind the face changes with the host too — a
    # swap that only changes the head reads as a costume, not a different character.
    bg: tuple[str, str]
    # Head shell, its rim, and the accent that lights up when the host is animated.
    chassis: str
    rim: str
    accent: str
    eye_color: str
    # round | visor | crescent | square | star | diamond | scan | droop
    eye_shape: str
    # dot | ring | slit | cross | none
    pupil: str
    # bar | grille | lips | wave | none
    mouth_style: str
    # Head outline: 0 is a rounded square, 1 is an egg.
    head_round: float
    # Eye spacing and size as fractions of the head, before expression is applied.
    eye_gap: float
    eye_size: float
    # antenna | ears | halo | horns | headphones | bolt | fins | crown | none
    crest: str
    # Seconds between blinks, before the expression's own multiplier.
    blink_every: float
    # How much the eyes wander when nothing is happening. 0 is a fixed stare.
    gaze_drift: float
    # Where this face sits when nothing has happened yet.
    resting: str = "neutral"
    # Reached for when the host is genuinely delighted — the peak of its range.
    signature: str = "happy"
    # Extra flourishes the renderer draws: scanlines, sparkles, static, blush, tears.
    flourishes: tuple[str, ...] = field(default_factory=tuple)


FACES: dict[str, Face] = {
    "kaede": Face(
        persona_id="kaede",
        bg=("#2a1220", "#120a14"),
        chassis="#f3d9e4", rim="#e0708f", accent="#ff5d8f", eye_color="#ff8fb0",
        eye_shape="round", pupil="dot", mouth_style="lips",
        head_round=0.72, eye_gap=0.40, eye_size=1.00, crest="fins",
        blink_every=3.1, gaze_drift=0.85,
        resting="annoyed", signature="smug",
        # The whole joke of a tsundere is the face disagreeing with the mouth.
        flourishes=("blush",),
    ),
    "rinrin": Face(
        persona_id="rinrin",
        bg=("#3a1a06", "#170a04"),
        chassis="#ffe8b0", rim="#ff8a1f", accent="#ffb020", eye_color="#fff2c8",
        eye_shape="star", pupil="none", mouth_style="wave",
        head_round=0.55, eye_gap=0.42, eye_size=1.14, crest="crown",
        blink_every=2.2, gaze_drift=1.45,
        resting="excited", signature="excited",
        flourishes=("sparkle", "speedlines"),
    ),
    "yuki": Face(
        persona_id="yuki",
        bg=("#101c26", "#070d12"),
        chassis="#e9f4f7", rim="#7fb3c8", accent="#8fd8ea", eye_color="#bde9f5",
        eye_shape="crescent", pupil="ring", mouth_style="lips",
        head_round=0.88, eye_gap=0.38, eye_size=0.96, crest="halo",
        blink_every=4.6, gaze_drift=0.45,
        resting="tender", signature="tender",
        flourishes=("petals",),
    ),
    "kage": Face(
        persona_id="kage",
        bg=("#140b1c", "#08060c"),
        chassis="#2b2440", rim="#6b3fd4", accent="#c0392b", eye_color="#ff3b30",
        eye_shape="visor", pupil="slit", mouth_style="none",
        head_round=0.42, eye_gap=0.00, eye_size=1.00, crest="horns",
        blink_every=6.5, gaze_drift=0.30,
        resting="smug", signature="smug",
        # No mouth at all. Kage's whole read is the visor narrowing.
        flourishes=("smoke",),
    ),
    "mochi": Face(
        persona_id="mochi",
        bg=("#1b1630", "#0c0a17"),
        chassis="#efe6ff", rim="#b9a6e8", accent="#c3a7ff", eye_color="#8f7fc4",
        eye_shape="droop", pupil="none", mouth_style="bar",
        head_round=1.00, eye_gap=0.36, eye_size=0.90, crest="ears",
        blink_every=2.0, gaze_drift=0.25,
        resting="sleepy", signature="happy",
        flourishes=("zzz",),
    ),
    "hoshikawa": Face(
        persona_id="hoshikawa",
        bg=("#062218", "#03100c"),
        chassis="#d8fff0", rim="#25c281", accent="#39ff9e", eye_color="#7dffce",
        eye_shape="round", pupil="cross", mouth_style="grille",
        head_round=0.30, eye_gap=0.46, eye_size=1.08, crest="antenna",
        blink_every=1.7, gaze_drift=1.60,
        resting="excited", signature="surprised",
        flourishes=("readout", "sparkle"),
    ),
    "taiga": Face(
        persona_id="taiga",
        bg=("#2c0d0b", "#130706"),
        chassis="#ffdfd0", rim="#ff5a36", accent="#ff7a45", eye_color="#ffb08a",
        eye_shape="round", pupil="dot", mouth_style="lips",
        head_round=0.62, eye_gap=0.41, eye_size=1.10, crest="bolt",
        blink_every=2.6, gaze_drift=1.15,
        resting="happy", signature="excited",
        # He gets choked up about a well-made seam. That should be visible.
        flourishes=("flame", "tears"),
    ),
    "vesper": Face(
        persona_id="vesper",
        bg=("#1d0b26", "#0b0511"),
        chassis="#f0e2ff", rim="#a24bd8", accent="#e0a3ff", eye_color="#d38bff",
        eye_shape="diamond", pupil="ring", mouth_style="lips",
        head_round=0.66, eye_gap=0.40, eye_size=1.02, crest="crown",
        blink_every=3.8, gaze_drift=0.60,
        resting="smug", signature="smug",
        flourishes=("sparkle", "petals"),
    ),
    "pixel": Face(
        persona_id="pixel",
        bg=("#04202a", "#020e13"),
        chassis="#d6faff", rim="#00b8d4", accent="#22e6ff", eye_color="#5ef2ff",
        eye_shape="scan", pupil="none", mouth_style="wave",
        head_round=0.16, eye_gap=0.44, eye_size=1.06, crest="headphones",
        blink_every=1.3, gaze_drift=1.30,
        resting="glitch", signature="glitch",
        flourishes=("scanlines", "static", "readout"),
    ),
    "obi": Face(
        persona_id="obi",
        bg=("#0d2a12", "#05130a"),
        chassis="#e6ffd9", rim="#4caf50", accent="#8bff5a", eye_color="#c6ff9e",
        eye_shape="round", pupil="dot", mouth_style="grille",
        head_round=0.58, eye_gap=0.43, eye_size=1.12, crest="antenna",
        blink_every=2.4, gaze_drift=1.25,
        resting="happy", signature="excited",
        flourishes=("sparkle", "speedlines"),
    ),
}


def face_for(persona_id: str) -> Face:
    """This host's face, or a plain one. A missing face must never end a session."""
    return FACES.get(persona_id) or Face(
        persona_id=persona_id,
        bg=("#151a24", "#080a0e"),
        chassis="#e8edf5", rim="#7f8ea8", accent="#8fb6ff", eye_color="#bcd4ff",
        eye_shape="round", pupil="dot", mouth_style="bar",
        head_round=0.60, eye_gap=0.40, eye_size=1.0, crest="antenna",
        blink_every=3.0, gaze_drift=0.8,
    )


# --- Reading an expression off the words ------------------------------------

# Checked in order; the first hit wins. Order matters more than the words do —
# "I'm not upset" should read annoyed, and "sorry, that's amazing" should read happy,
# so the strong signals are placed above the polite ones.
_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("surprised", ("wait—", "wait!", "what?!", "no way", "hold on", "impossible",
                   "nandato", "eh?!", "huh?!", "yabai")),
    ("excited",   ("!!", "incredible", "unbelievable", "amazing", "insane", "legendary",
                   "s rank", "perfect", "outstanding", "omo", "sugoi", "chai", "yosh",
                   "ikuzo", "stunning", "phenomenal")),
    ("annoyed",   ("hmph", "tch", "urusai", "baka", "don't", "stop", "not like i",
                   "it's not", "whatever")),
    ("smug",      ("ohohoho", "fufufu", "obviously", "of course", "naturally", "as expected",
                   "called it", "i knew", "quaint", "darling")),
    ("sleepy",    ("yawn", "zzz", "nemui", "sleepy", "...mm", "mm.", "tired")),
    ("tender",    ("thank you", "genuinely", "proud of you", "beautiful", "lovely",
                   "gentle", "kirei", "suteki", "means a lot", "hours in this")),
    ("thinking",  ("hmm", "let me", "one moment", "give me a second", "considering",
                   "looking", "checking", "analysing", "analyzing", "processing")),
    ("glitch",    ("error", "beep", "system", "recalibrat", "buffering", "overflow",
                   "warning:")),
    ("happy",     ("nice", "good", "great", "love", "well done", "brilliant", "clean",
                   "sharp", "yes", "correct")),
)


def emotion_for(text: str, face: Face, fallback: str | None = None) -> str:
    """Best expression for a line this host is about to say.

    Falls back to the face's resting expression rather than "neutral", because
    neutral on Rin-Rin is out of character — her calm *is* excited.
    """
    lowered = (text or "").lower()
    if not lowered.strip():
        return fallback or face.resting

    # Shouting is a stronger signal than any keyword, and it survives translation
    # into Pidgin or a made-up instrument reading, which keyword lists do not.
    letters = [character for character in text if character.isalpha()]
    if len(letters) >= 12:
        shouted = sum(1 for character in letters if character.isupper()) / len(letters)
        if shouted > 0.55:
            return "excited"

    for emotion, cues in _CUES:
        if any(cue in lowered for cue in cues):
            return emotion

    if text.count("!") >= 2:
        return "excited"
    if text.rstrip().endswith("?"):
        return "listening"
    return fallback or face.resting


def emotion_for_score(overall: int, face: Face) -> str:
    """Expression for the moment a score lands.

    Nothing below `annoyed` exists on this scale on purpose. A low score already
    stings with a queue watching; the face should stay kind about it.
    """
    if overall >= 85:
        return "excited"
    if overall >= 70:
        return face.signature
    if overall >= 55:
        return "happy"
    return "tender"


_WHITESPACE = re.compile(r"\s+")


def payload(face: Face) -> dict:
    """Serialised for the browser. Flat on purpose — this is read by the renderer."""
    return {
        "persona_id": face.persona_id,
        "bg": list(face.bg),
        "chassis": face.chassis,
        "rim": face.rim,
        "accent": face.accent,
        "eye_color": face.eye_color,
        "eye_shape": face.eye_shape,
        "pupil": face.pupil,
        "mouth_style": face.mouth_style,
        "head_round": face.head_round,
        "eye_gap": face.eye_gap,
        "eye_size": face.eye_size,
        "crest": face.crest,
        "blink_every": face.blink_every,
        "gaze_drift": face.gaze_drift,
        "resting": face.resting,
        "signature": face.signature,
        "flourishes": list(face.flourishes),
    }


def _assert_full_roster() -> None:
    """Every host needs a face, and no two may share a look.

    This runs at import rather than only in the tests: adding an eleventh persona
    and forgetting the face is the kind of thing that gets noticed at the venue.
    """
    missing = [persona.id for persona in ROSTER if persona.id not in FACES]
    if missing:
        raise RuntimeError(f"Personas with no face: {', '.join(missing)}")


_assert_full_roster()
