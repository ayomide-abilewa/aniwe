"""Per-session character draw.

The point of the booth is that the person after you meets somebody else. Plain
random choice doesn't get you there: with ten personas you get a back-to-back
repeat roughly one visit in ten, and that's the worst possible time for it since
those two are standing next to each other in the queue.

So we keep the recent picks on disk and exclude them from the next draw.
"""

import json
import os
import random
from dataclasses import dataclass
from pathlib import Path

from .personas import ROSTER, Persona, get
from .prompt import MOODS, QUIRKS

STATE_PATH = Path(__file__).resolve().parent.parent / ".aniwe_state.json"

# How many recent personas are barred from coming back.
COOLDOWN = 3


@dataclass
class SessionCast:
    persona: Persona
    mood: str
    quirk: str
    seed: int
    greeting: str
    kaomoji: str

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
    try:
        STATE_PATH.write_text(
            json.dumps({"recent_personas": recent[-COOLDOWN:]}, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def _pick_persona(rng: random.Random, forced_id: str | None) -> Persona:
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
    _write_recent(recent + [chosen.id])
    return chosen


def new_session(forced_id: str | None = None, seed: int | None = None) -> SessionCast:
    """Draw a fresh character. Pass `seed` to reproduce a session while debugging."""
    if seed is None:
        seed = random.randrange(2**31)
    rng = random.Random(seed)

    persona = _pick_persona(rng, forced_id or os.getenv("ANIWE_FORCE_PERSONA") or None)
    return SessionCast(
        persona=persona,
        mood=rng.choice(MOODS),
        quirk=rng.choice(QUIRKS),
        seed=seed,
        greeting=rng.choice(persona.greeting_pool),
        kaomoji=rng.choice(persona.kaomoji),
    )
