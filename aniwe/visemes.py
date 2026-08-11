"""Text to a mouth-shape timeline, for lip sync.

The booth has no phoneme aligner and cannot afford one — an aligner means either a
second model on an 8GB CPU-only laptop or a round trip per line, and the mouth has
to start moving the instant the audio does.

So this approximates. English spelling maps to mouth shapes far more reliably than
it maps to sounds: you cannot tell from the letters whether "ough" is /ʌf/ or /oʊ/,
but either way the lips round. A viseme is a *visible* mouth position, and several
phonemes share each one, which is exactly the slack this needs.

The output is normalised to 0..1 of the line's duration rather than seconds, because
the caller does not know the duration yet. Real audio gets measured after decoding;
browser speech only ever gives an estimate. Same timeline, scaled differently.
"""

import re
from dataclasses import dataclass

# The shapes the renderer can actually draw. Anything more granular is invisible at
# the size a face is displayed, and anything less makes speech look like chewing.
VISEMES = (
    "REST",  # mouth at rest, barely parted
    "MBP",   # lips pressed shut — m, b, p
    "FV",    # lower lip under teeth — f, v
    "TH",    # tongue at teeth — th
    "DD",    # tongue tap, small opening — t, d
    "NN",    # small opening, tongue up — n
    "KK",    # back of mouth, mid opening — k, g, h
    "SS",    # narrow, teeth showing — s, z, sh, ch, j
    "L",     # open with tongue visible — l
    "AA",    # wide open — a, ah
    "E",     # spread, medium — e, eh
    "I",     # narrow spread — i, ee
    "O",     # rounded, medium — o, oh
    "U",     # rounded, small — u, oo, w
)

# Relative durations. Vowels hold, consonants pass through. These are ratios, not
# seconds — the whole sequence gets normalised at the end.
_UNITS: dict[str, float] = {
    "REST": 1.0,
    "MBP": 0.55,
    "FV": 0.60,
    "TH": 0.60,
    "DD": 0.45,
    "NN": 0.50,
    "KK": 0.50,
    "SS": 0.70,
    "L": 0.60,
    "AA": 1.35,
    "E": 1.15,
    "I": 1.00,
    "O": 1.25,
    "U": 1.15,
}

# Two-letter spellings that behave as one shape. Checked before single letters, so
# "sh" never becomes S then H.
_DIGRAPHS: dict[str, str] = {
    "ch": "SS", "sh": "SS", "th": "TH", "ph": "FV", "gh": "KK", "ck": "KK",
    "ng": "NN", "kn": "NN", "wr": "O", "wh": "U", "qu": "U",
    "oo": "U", "ou": "O", "ow": "O", "oa": "O", "oi": "O", "oy": "O",
    "au": "O", "aw": "O", "ee": "I", "ea": "I", "ie": "I", "ei": "E",
    "ai": "AA", "ay": "E", "ue": "U", "ui": "I", "eu": "U",
}

_SINGLES: dict[str, str] = {
    "a": "AA", "e": "E", "i": "I", "o": "O", "u": "U", "y": "I",
    "m": "MBP", "b": "MBP", "p": "MBP",
    "f": "FV", "v": "FV",
    "w": "U", "r": "O",
    "l": "L",
    "s": "SS", "z": "SS", "c": "SS", "x": "SS", "j": "SS",
    "t": "DD", "d": "DD",
    "n": "NN",
    "k": "KK", "g": "KK", "h": "KK", "q": "KK",
}

# How long the mouth rests at each punctuation mark, in the same units as above.
_PAUSES: dict[str, float] = {
    ",": 0.9, ";": 1.0, ":": 1.0, "-": 0.7, "—": 1.1, "–": 1.1,
    ".": 1.6, "!": 1.7, "?": 1.7, "…": 2.0,
}

# Roughly how long one unit lasts at normal speaking rate. Only used when nobody can
# measure the real audio, which is the browser-speech path.
SECONDS_PER_UNIT = 0.095

# A face is repainted 60 times a second; more mouth changes than this per line is
# detail nobody can see, and it is a lot of JSON to push over the wire.
MAX_EVENTS = 420

_WORD = re.compile(r"[a-z0-9']+|[.,;:!?…—–-]", re.IGNORECASE)
_AUDIO_TAG = re.compile(r"\[[a-zA-Z][a-zA-Z ]{0,20}\]")


@dataclass(frozen=True)
class Viseme:
    """One mouth position. `t` and `d` are fractions of the line, not seconds."""

    t: float
    d: float
    v: str

    def as_dict(self) -> dict[str, float | str]:
        # Short keys: this list is the largest thing in a say payload.
        return {"t": round(self.t, 5), "d": round(self.d, 5), "v": self.v}


def _word_to_visemes(word: str) -> list[str]:
    """Walk a word two characters at a time, falling back to one."""
    shapes: list[str] = []
    index = 0
    lowered = word.lower()
    while index < len(lowered):
        pair = lowered[index : index + 2]
        if len(pair) == 2 and pair in _DIGRAPHS:
            shapes.append(_DIGRAPHS[pair])
            index += 2
            continue
        shape = _SINGLES.get(lowered[index])
        if shape:
            shapes.append(shape)
        index += 1
    return shapes


def _merge_runs(raw: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Collapse a repeated shape into one longer hold.

    "little" gives L,I,DD,DD,L,E — two identical DD frames back to back read as a
    stutter rather than a consonant, because the mouth never actually moves twice.
    """
    merged: list[tuple[str, float]] = []
    for shape, units in raw:
        if merged and merged[-1][0] == shape:
            previous_shape, previous_units = merged[-1]
            # Held, not doubled: a repeat is one longer position, not two.
            merged[-1] = (previous_shape, previous_units + units * 0.45)
        else:
            merged.append((shape, units))
    return merged


def _decimate(events: list[tuple[str, float]], budget: int) -> list[tuple[str, float]]:
    """Thin a very long line down to `budget` events, keeping total duration exact.

    Drops the shortest events and gives their time to the neighbour that follows, so
    the line still ends when the audio does. Losing a 40ms consonant is invisible;
    losing sync by the end of a paragraph is not.
    """
    if len(events) <= budget:
        return events
    working = list(events)
    while len(working) > budget:
        # Never drop the first event; it anchors the start of the line.
        shortest = min(range(1, len(working)), key=lambda i: working[i][1])
        shape, units = working.pop(shortest)
        target = shortest if shortest < len(working) else len(working) - 1
        working[target] = (working[target][0], working[target][1] + units)
    return working


def timeline(text: str, max_events: int = MAX_EVENTS) -> list[Viseme]:
    """Mouth positions for one spoken line, as fractions of its duration.

    Returns a single resting mouth for text with nothing speakable in it, so callers
    never have to special-case an empty result.
    """
    cleaned = _AUDIO_TAG.sub(" ", text or "")
    raw: list[tuple[str, float]] = []

    for token in _WORD.findall(cleaned):
        if token in _PAUSES:
            raw.append(("REST", _PAUSES[token]))
            continue
        shapes = _word_to_visemes(token)
        if not shapes:
            continue
        for shape in shapes:
            raw.append((shape, _UNITS[shape]))
        # A short parting between words. Without it, a whole clause runs together as
        # one continuous chew.
        raw.append(("REST", 0.22))

    raw = _merge_runs(raw)
    raw = _decimate(raw, max_events)

    total = sum(units for _, units in raw)
    if total <= 0:
        return [Viseme(0.0, 1.0, "REST")]

    events: list[Viseme] = []
    elapsed = 0.0
    for shape, units in raw:
        events.append(Viseme(elapsed / total, units / total, shape))
        elapsed += units
    return events


def estimate_seconds(text: str, rate: float = 1.0) -> float:
    """How long this line probably takes to say.

    Only for the browser-speech path, which reports no duration until it has already
    finished. Real audio is measured instead, and measurement always wins.
    """
    cleaned = _AUDIO_TAG.sub(" ", text or "")
    units = 0.0
    for token in _WORD.findall(cleaned):
        if token in _PAUSES:
            units += _PAUSES[token]
            continue
        shapes = _word_to_visemes(token)
        units += sum(_UNITS[shape] for shape in shapes) + 0.22
    safe_rate = rate if rate > 0.1 else 1.0
    return max(0.45, round(units * SECONDS_PER_UNIT / safe_rate, 3))


def as_payload(text: str) -> list[dict[str, float | str]]:
    return [event.as_dict() for event in timeline(text)]
