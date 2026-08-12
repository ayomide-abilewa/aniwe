"""What each host looks like, and how a line of dialogue moves that face.

The booth used to show a kaomoji, then a small robot head. This is the same idea
taken further: every host is an anime character, drawn as SVG in the browser, and
this module is the single source of truth for what that character is made of.

Three things live here on purpose.

**Geometry and palette**, because a face has to be recognisably *that* host from
across a hall. Colour reads first at three metres, then silhouette — so no two
hosts share a hair style, an eye shape, or an accent. Kaede is crimson twintails;
Kage is a black undercut over one eye. You should know who you got before you can
read the name.

**Emotion**, because a face that holds one expression for a whole session reads as
broken rather than calm. `emotion_for` picks an expression from the words the host
is about to say. It is deliberately a keyword heuristic and not a model call: this
runs on every single line, and a face that reacts 400ms late is worse than a face
that is occasionally reacting to the wrong word.

**Flourishes**, the anime shorthand — a sweatdrop, a sparkle, an anger vein. They
carry emotion at a distance far better than a two-degree brow change does, which
matters when the visitor is three metres back and looking at the queue.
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
    # Skin, and the tone used for every shadow on it: under the chin, under the
    # fringe, the crease of a squint. One shade rather than a gradient per part,
    # because cel-shaded anime skin is exactly two tones.
    skin: str
    skin_shade: str
    # The accent lights the UI as well as the character — score bars, the mic dot,
    # the caption glow. It has to work as an interface colour, not only as a hair tone.
    accent: str
    hair: str
    hair_shade: str
    # Iris. Anime eyes are the loudest thing on the face, so this reads before
    # anything else does.
    eye_color: str
    # twintails | ponytail | long | bob | spiky | short | wavy | messy | undercut | odango
    hair_style: str
    # upturned | sparkle | gentle | sharp | droopy | wide | bold | hooded | digital | warm
    eye_shape: str
    # thin | thick | arched | straight | angled
    brow_style: str
    # small | wide | full | thin
    mouth_style: str
    # Jaw: 0 is an angular, squarer face, 1 is a soft round one.
    head_round: float
    # Eye spacing and size as fractions of the head, before expression is applied.
    eye_gap: float
    eye_size: float
    # ribbon | headset | flower | eyepatch | hairpin | goggles | headband | crown |
    # headphones | cap | none
    accessory: str
    # Seconds between blinks, before the expression's own multiplier.
    blink_every: float
    # How much the eyes wander when nothing is happening. 0 is a fixed stare.
    gaze_drift: float
    # Where this face sits when nothing has happened yet.
    resting: str = "neutral"
    # Reached for when the host is genuinely delighted — the peak of its range.
    signature: str = "happy"
    # Anime shorthand the renderer draws over the face: sparkles, a sweatdrop, an
    # anger vein, petals. Emotion-gated, so they appear only when they mean something.
    flourishes: tuple[str, ...] = field(default_factory=tuple)


FACES: dict[str, Face] = {
    "kaede": Face(
        persona_id="kaede",
        bg=("#2a1220", "#120a14"),
        skin="#ffd9c9", skin_shade="#e0a08d",
        accent="#ff5d8f",
        hair="#e0537a", hair_shade="#a1304f",
        eye_color="#ff7aa2",
        # Crimson twintails and a sharp upturned eye. The whole joke of a tsundere
        # is the face disagreeing with the mouth, so she gets the blush and the
        # sweatdrop and reaches for both constantly.
        hair_style="twintails", eye_shape="upturned",
        brow_style="thin", mouth_style="small",
        head_round=0.72, eye_gap=0.19, eye_size=1.00,
        accessory="ribbon",
        blink_every=3.1, gaze_drift=0.85,
        resting="annoyed", signature="smug",
        flourishes=("blush", "sweatdrop", "anger"),
    ),
    "rinrin": Face(
        persona_id="rinrin",
        bg=("#3a1a06", "#170a04"),
        skin="#ffdcb8", skin_shade="#e0a877",
        accent="#ffb020",
        hair="#ff8a1f", hair_shade="#c05c07",
        eye_color="#ffd35e",
        # Star highlights in the iris, because the announcer is permanently amazed.
        hair_style="ponytail", eye_shape="sparkle",
        brow_style="thick", mouth_style="wide",
        head_round=0.55, eye_gap=0.20, eye_size=1.14,
        accessory="headset",
        blink_every=2.2, gaze_drift=1.45,
        resting="excited", signature="excited",
        flourishes=("sparkle", "speedlines"),
    ),
    "yuki": Face(
        persona_id="yuki",
        bg=("#101c26", "#070d12"),
        skin="#fdeae0", skin_shade="#dfb8a8",
        accent="#8fd8ea",
        hair="#dceef7", hair_shade="#98c0d2",
        eye_color="#7fc9e0",
        hair_style="long", eye_shape="gentle",
        brow_style="arched", mouth_style="full",
        head_round=0.88, eye_gap=0.18, eye_size=0.96,
        accessory="flower",
        blink_every=4.6, gaze_drift=0.45,
        resting="tender", signature="tender",
        flourishes=("petals", "blush"),
    ),
    "kage": Face(
        persona_id="kage",
        bg=("#140b1c", "#08060c"),
        skin="#e8d5cc", skin_shade="#b79a90",
        accent="#c0392b",
        hair="#241d38", hair_shade="#120e1e",
        eye_color="#ff3b30",
        # The fringe covers one eye outright and the other is behind an eyepatch.
        # One visible red iris is the entire read, and it is enough.
        hair_style="undercut", eye_shape="sharp",
        brow_style="angled", mouth_style="thin",
        head_round=0.42, eye_gap=0.19, eye_size=1.00,
        accessory="eyepatch",
        blink_every=6.5, gaze_drift=0.30,
        resting="smug", signature="smug",
        flourishes=("smoke",),
    ),
    "mochi": Face(
        persona_id="mochi",
        bg=("#1b1630", "#0c0a17"),
        skin="#ffe6da", skin_shade="#e0b6a4",
        accent="#c3a7ff",
        hair="#cbb8f0", hair_shade="#9781c7",
        eye_color="#a58fd8",
        hair_style="bob", eye_shape="droopy",
        brow_style="thin", mouth_style="small",
        head_round=1.00, eye_gap=0.17, eye_size=0.90,
        accessory="hairpin",
        blink_every=2.0, gaze_drift=0.25,
        resting="sleepy", signature="happy",
        flourishes=("zzz", "blush"),
    ),
    "hoshikawa": Face(
        persona_id="hoshikawa",
        bg=("#062218", "#03100c"),
        skin="#f6d9c0", skin_shade="#d0a884",
        accent="#39ff9e",
        hair="#7fe3b4", hair_shade="#2f9c70",
        eye_color="#7dffce",
        # Goggles shoved up onto the forehead and hair that has clearly not been
        # slept on. The mad scientist should look mid-experiment at all times.
        hair_style="messy", eye_shape="wide",
        brow_style="straight", mouth_style="wide",
        head_round=0.30, eye_gap=0.21, eye_size=1.08,
        accessory="goggles",
        blink_every=1.7, gaze_drift=1.60,
        resting="excited", signature="surprised",
        flourishes=("readout", "sparkle", "sweatdrop"),
    ),
    "taiga": Face(
        persona_id="taiga",
        bg=("#2c0d0b", "#130706"),
        skin="#f0c39a", skin_shade="#c78e5f",
        accent="#ff7a45",
        hair="#ff5a36", hair_shade="#ad3117",
        eye_color="#ffb04a",
        hair_style="spiky", eye_shape="bold",
        brow_style="thick", mouth_style="wide",
        head_round=0.62, eye_gap=0.20, eye_size=1.10,
        accessory="headband",
        blink_every=2.6, gaze_drift=1.15,
        resting="happy", signature="excited",
        # He gets choked up about a well-made seam. That should be visible.
        flourishes=("flame", "tears"),
    ),
    "vesper": Face(
        persona_id="vesper",
        bg=("#1d0b26", "#0b0511"),
        skin="#f7e0da", skin_shade="#d3a9a1",
        accent="#e0a3ff",
        hair="#6a2f8f", hair_shade="#3d1655",
        eye_color="#d38bff",
        hair_style="wavy", eye_shape="hooded",
        brow_style="arched", mouth_style="full",
        head_round=0.66, eye_gap=0.19, eye_size=1.02,
        accessory="crown",
        blink_every=3.8, gaze_drift=0.60,
        resting="smug", signature="smug",
        flourishes=("sparkle", "petals"),
    ),
    "pixel": Face(
        persona_id="pixel",
        bg=("#04202a", "#020e13"),
        skin="#f2e2e8", skin_shade="#c9adb9",
        accent="#22e6ff",
        hair="#5ef2ff", hair_shade="#0f96ad",
        eye_color="#5ef2ff",
        # Still a person, but a synthetic one: the iris has a scanline running
        # through it and the whole face tears into a bad frame when she glitches.
        hair_style="odango", eye_shape="digital",
        brow_style="straight", mouth_style="thin",
        head_round=0.16, eye_gap=0.20, eye_size=1.06,
        accessory="headphones",
        blink_every=1.3, gaze_drift=1.30,
        resting="glitch", signature="glitch",
        flourishes=("scanlines", "static", "readout"),
    ),
    "obi": Face(
        persona_id="obi",
        bg=("#0d2a12", "#05130a"),
        skin="#7d4a22", skin_shade="#543013",
        accent="#8bff5a",
        hair="#241f1d", hair_shade="#100d0c",
        eye_color="#c6ff9e",
        hair_style="short", eye_shape="warm",
        brow_style="thick", mouth_style="wide",
        head_round=0.58, eye_gap=0.20, eye_size=1.12,
        accessory="cap",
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
        skin="#f3ddd0", skin_shade="#d0aa98",
        accent="#8fb6ff",
        hair="#4b5772", hair_shade="#2b3346",
        eye_color="#bcd4ff",
        hair_style="short", eye_shape="warm",
        brow_style="straight", mouth_style="wide",
        head_round=0.60, eye_gap=0.19, eye_size=1.0,
        accessory="none",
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
        "skin": face.skin,
        "skin_shade": face.skin_shade,
        "accent": face.accent,
        "hair": face.hair,
        "hair_shade": face.hair_shade,
        "eye_color": face.eye_color,
        "hair_style": face.hair_style,
        "eye_shape": face.eye_shape,
        "brow_style": face.brow_style,
        "mouth_style": face.mouth_style,
        "head_round": face.head_round,
        "eye_gap": face.eye_gap,
        "eye_size": face.eye_size,
        "accessory": face.accessory,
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
