"""The connective dialogue between stages.

The model writes the interesting lines since it's the one that saw the photo.
This module just covers the mechanical beats around it (confirming a guess,
wrapping up) that used to be five hardcoded dicts in app.py.

Everything pulls from the persona's own vocabulary, so Obi never says "naruhodo",
and every draw goes through the session's own generator so a seed reproduces the
dialogue as well as the host.
"""

from .session import SessionCast


def _line(cast: SessionCast) -> str:
    """A catchphrase, re-rolled each call so one session doesn't repeat itself."""
    return cast.rng.choice(cast.persona.catchphrases)


def _expression(cast: SessionCast) -> str:
    """An expression this particular character actually uses."""
    return cast.rng.choice(cast.persona.japanese_palette).capitalize()


def _label(category: str) -> str:
    return category.replace("_", " ")


def thinking(cast: SessionCast, about: str = "") -> str:
    """Filler for the seconds the model is working.

    This is the only real dead air in a session, so let the wait be part of the
    character instead of a grey spinner.
    """
    pool = cast.persona.thinking_lines or cast.persona.catchphrases
    line = cast.rng.choice(pool)
    return f"{line}   ({about})" if about else line


# Letter ranks. A crowd reads "S rank" a lot faster than it compares two-digit
# numbers, and every congoer already knows what it means.
_RANKS: tuple[tuple[int, str, str], ...] = (
    (90, "S", "LEGENDARY"),
    (80, "A", "ELITE"),
    (70, "B", "SOLID"),
    (60, "C", "RISING"),
    (0, "D", "ROOKIE"),
)


def rank(overall: int) -> tuple[str, str]:
    """Score -> (letter, tag). Always returns something, even for odd input."""
    for floor, letter, tag in _RANKS:
        if overall >= floor:
            return letter, tag
    return "D", "ROOKIE"


def overall_score(ratings: dict[str, int]) -> int:
    """Seven category scores out of 10 -> one score out of 100.

    Returns 0 for an empty mapping rather than dividing by zero. `_normalize` should
    make that impossible, but this runs on the single most important screen of the
    session and a crash here is a visitor left standing at the booth.
    """
    if not ratings:
        return 0
    return round(sum(ratings.values()) / len(ratings) * 10)


def reveal(cast: SessionCast, guess: str, score: int, spoken: str) -> str:
    """Character guess plus first score. `spoken` is the model's own take."""
    spoken = spoken.strip()
    tail = f"My call: {guess}, scoring {score} out of 100. Did I get it right?"
    return f"{spoken} {tail}" if spoken else f"{_line(cast)} {tail}"


def confirmation(cast: SessionCast, character: str, correct: bool) -> str:
    if not correct:
        return (
            f"{_expression(cast)} — {character}! I read that wrong. "
            "Give me a second, I'm looking at the whole thing again properly."
        )
    return f"{_line(cast)} Called it. Now let me show you exactly where those points came from."


def rating_speech(
    cast: SessionCast,
    overall: int,
    ratings: dict[str, int],
    reasons: dict[str, str],
    compliment: str,
    suggestion: str,
    follow_up: str,
) -> str:
    """The spoken verdict: headline, best, worst, done.

    Reading all seven categories out loud took over a minute and lost the room well
    before the end. The full table stays on screen for whoever wants it; the voice
    only does the two scores that tell a story.
    """
    letter, tag = rank(overall)
    best = max(ratings, key=lambda key: ratings[key])
    worst = min(ratings, key=lambda key: ratings[key])

    parts = [
        f"{_line(cast)}",
        f"{overall} out of 100 — {letter} rank, {tag}!",
        f"Strongest: {_label(best)}, {ratings[best]} out of 10. {reasons[best]}",
    ]
    if worst != best:
        parts.append(f"Weakest: {_label(worst)}, {ratings[worst]} out of 10. {reasons[worst]}")
    parts += [compliment, suggestion, follow_up]
    return " ".join(part.strip() for part in parts if part and part.strip())


def closing(cast: SessionCast) -> str:
    return (
        f"{_line(cast)} Thank you for showing me this — genuinely. "
        "Go enjoy the convention, and come back when the next build is ready."
    )


def declined(cast: SessionCast) -> str:
    return (
        "No pressure at all — the booth isn't going anywhere. "
        "Come back any time you want the verdict."
    )


def camera_ready(cast: SessionCast) -> str:
    """The transition line the visitor hears as the shutter fires.

    The booth does not command a pose or fish for "ready" — it tells them the picture
    is happening, now, in the character's own words. Announcing is the part that
    matters and the part that stays: nobody here gets photographed unawares. What went
    is the instruction, because "strike a pose" is what turns a person mid-laugh into
    a person standing to attention.

    Drawn from a pool rather than fixed, so the second visitor in the queue does not
    hear the first one's line word for word.
    """
    openings = (
        "the camera already has you",
        "I've got you framed",
        "the lens is on you",
        "you're already in the shot",
    )
    closings = (
        "just stay as you are.",
        "no need to do anything.",
        "exactly like that.",
        "don't move a thing.",
    )
    return (
        f"{_expression(cast)}! {cast.rng.choice(openings).capitalize()} — "
        f"taking it now, {cast.rng.choice(closings)}"
    )


def sign_off(cast: SessionCast) -> str:
    """Short farewell in this character's words. Obi doesn't say 'arigatou'."""
    return f"Session complete — {cast.persona.name} says {_expression(cast).lower()}!"
