"""Per-session rotation between the two Nigerian hosts."""

import contextlib
import json
import os
import random
from dataclasses import dataclass, field
from pathlib import Path

from .personas import ROSTER, Persona, get
from .prompt import MOODS, QUIRKS

STATE_PATH = Path(__file__).resolve().parent.parent / ".aniwe_state.json"

# Bar the immediately previous host so Obi and Amara alternate for real draws.
COOLDOWN = 1

# Exclude each host's previous greeting when they return later in the same demo.
_last_greeting_by_persona: dict[str, str] = {}


@dataclass
class SessionCast:
    persona: Persona
    mood: str
    quirk: str
    seed: int
    greeting: str
    kaomoji: str
    # Every later random choice in a session — catchphrases, expressions, vocal tags —
    # draws from here rather than the global `random`. Otherwise "reproduce a session
    # from its seed" only reproduces the persona, and the dialogue still differs every
    # run, which is the half that makes a bug report hard to act on.
    rng: random.Random = field(default_factory=random.Random)
    recent_lines: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.persona.name} — {self.persona.archetype}"


def _read_recent() -> list[str]:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        recent = data.get("recent_personas", [])
        return [pid for pid in recent if isinstance(pid, str)]
    except (OSError, ValueError):
        # Missing or corrupt state file shouldn't stop the booth.
        return []


def _write_recent(recent: list[str]) -> None:
    """Replace the state file atomically.

    A booth laptop gets closed, unplugged, and force-quit between visitors. A plain
    write truncates first, so a crash in that window leaves an empty or half-written
    file and the rotation silently resets — which shows up as the repeat we added
    this file to prevent.
    """
    payload = json.dumps({"recent_personas": recent[-COOLDOWN:]}, indent=2)
    temp_path = STATE_PATH.with_suffix(".json.tmp")
    try:
        temp_path.write_text(payload, encoding="utf-8")
        os.replace(temp_path, STATE_PATH)
    except OSError:
        # A read-only stick or a locked file costs us the rotation, not the booth.
        with contextlib.suppress(OSError):
            temp_path.unlink(missing_ok=True)


def _pick_persona(
    rng: random.Random, forced_id: str | None, remember: bool = True
) -> Persona:
    if forced_id:
        try:
            return get(forced_id)
        except KeyError:
            # A typo in ANIWE_FORCE_PERSONA must not take the booth down mid-event.
            pass

    recent = _read_recent()
    eligible = [p for p in ROSTER if p.id not in recent[-COOLDOWN:]]
    # With COOLDOWN < len(ROSTER) this cannot empty, but never trust that at a live event.
    chosen = rng.choice(eligible or list(ROSTER))
    if remember:
        _write_recent(recent + [chosen.id])
    return chosen


def new_session(
    forced_id: str | None = None,
    seed: int | None = None,
    remember: bool | None = None,
) -> SessionCast:
    """Draw a fresh character. Pass `seed` to reproduce a session while debugging.

    `remember` controls whether the draw is written to the anti-repeat history, and
    defaults to "only when this is a real draw". Replaying a seed to reproduce a bug
    must not rewrite the rotation — otherwise investigating one session changes which
    host the next visitor in the queue gets.
    """
    if remember is None:
        remember = seed is None
    if seed is None:
        seed = random.randrange(2**31)
    rng = random.Random(seed)

    persona = _pick_persona(
        rng, forced_id or os.getenv("ANIWE_FORCE_PERSONA") or None, remember=remember
    )
    greeting_pool = list(persona.greeting_pool)
    if remember:
        previous = _last_greeting_by_persona.get(persona.id, "")
        fresh = [line for line in greeting_pool if line != previous]
        greeting = rng.choice(fresh or greeting_pool)
        _last_greeting_by_persona[persona.id] = greeting
    else:
        # Seeded debugging stays independent of live conversation history.
        greeting = rng.choice(greeting_pool)

    return SessionCast(
        persona=persona,
        mood=rng.choice(MOODS),
        quirk=rng.choice(QUIRKS),
        seed=seed,
        greeting=greeting,
        kaomoji=rng.choice(persona.kaomoji),
        rng=rng,
    )
