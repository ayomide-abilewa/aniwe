"""The connective dialogue between stages.

The model writes the interesting lines since it's the one that saw the photo.
This module just covers the mechanical beats around it (confirming a guess,
wrapping up) that used to be five hardcoded dicts in app.py.

Everything pulls from the persona's own vocabulary, so Obi never says "naruhodo",
and every draw goes through the session's own generator so a seed reproduces the
dialogue as well as the host.
"""

from .session import SessionCast


def _fresh_choice(cast: SessionCast, choices: tuple[str, ...]) -> str:
    """Choose copy this visitor has not recently heard."""
    available = [choice for choice in choices if choice not in cast.recent_lines]
    if not available:
        cast.recent_lines.clear()
        available = list(choices)
    chosen = cast.rng.choice(available)
    cast.recent_lines.append(chosen)
    del cast.recent_lines[:-8]
    return chosen


def _line(cast: SessionCast) -> str:
    """A catchphrase not recently used in this visitor's conversation."""
    return _fresh_choice(cast, cast.persona.catchphrases)


def _expression(cast: SessionCast) -> str:
    """An expression this particular character actually uses."""
    return _fresh_choice(cast, cast.persona.japanese_palette).capitalize()


def _label(category: str) -> str:
    return category.replace("_", " ")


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
    """Name the character and confirm it; the score lands after confirmation."""
    spoken = spoken.strip()
    tail = f"Now I see it—my call is {guess}. Did I get it right?"
    return f"{spoken} {tail}" if spoken else f"{_line(cast)} {tail}"


def soft_banter(cast: SessionCast, overall: int) -> str:
    """Play with the score without ever making the visitor the joke."""
    if overall >= 90:
        pool = (
            "Okay, leave some aura for everybody else.",
            "This one came to collect trophies, apparently.",
        )
    elif overall >= 80:
        pool = (
            "You did not come here to play; I respect the warning.",
            "This look has main-character confidence and receipts to match.",
        )
    elif overall >= 70:
        pool = (
            "Solid work. The outfit understood the assignment.",
            "You are cooking; a few details just need more seasoning.",
        )
    elif overall >= 60:
        pool = (
            "Not bad at all. The look has entered its training arc.",
            "The foundation is there; the final episode needs more budget.",
        )
    else:
        pool = (
            "You survived my score. The outfit still has a training arc ahead.",
            "I see the vision; some of the costume is still buffering.",
        )
    return cast.rng.choice(pool)


def confirmation(cast: SessionCast, character: str, correct: bool) -> str:
    if not correct:
        return (
            f"{_expression(cast)} — {character}! I read that wrong, but I see it now."
        )
    return "Correct."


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
    best = max(ratings, key=lambda key: ratings[key])
    worst = min(ratings, key=lambda key: ratings[key])

    parts = [
        f"Wetin I like pass for your costume na the way you do your {_label(best)}: "
        f"{reasons[best]}"
    ]
    if worst != best:
        parts.append(
            f"The part wey still need small work na your {_label(worst)}: {reasons[worst]}"
        )
    parts += [suggestion, "Abeg, which part of this look you like pass?"]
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
