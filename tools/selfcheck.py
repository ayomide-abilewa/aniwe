"""Offline self-check for the Aniwe upgrade.

Verifies module wiring, prompt assembly, and the anti-repeat rotation without
touching the network, a webcam, or a Whisper download.

    .venv\\Scripts\\python.exe tools\\selfcheck.py
"""

import collections
import os
import pathlib
import sys

# This lives in tools/, so the project root has to go on the path before any
# `from aniwe import ...` below, and every file it reads is resolved from the
# root rather than the working directory.
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"{'PASS' if condition else 'FAIL'}  {label}{'  ' + detail if detail else ''}")
    if not condition:
        FAILURES.append(label)


print("=" * 62)
print("1. Syntax")
print("=" * 62)
import ast

for path in sorted(list((ROOT / "aniwe").glob("*.py")) + [ROOT / "app.py"]):
    try:
        ast.parse(path.read_text(encoding="utf-8"))
        check(str(path.relative_to(ROOT)), True)
    except SyntaxError as exc:
        check(str(path.relative_to(ROOT)), False, str(exc))

print()
print("=" * 62)
print("2. Imports and roster")
print("=" * 62)
from aniwe import backends, lines, prompt, session, sfx, stt, tts, vision
from aniwe.personas import RATING_CATEGORIES, ROSTER

check("modules import", True)
check("sfx module exposes the booth sounds", callable(sfx.play_rank) and callable(sfx.play_shutter))
# app.py imports stt at module level, so importing it must not require
# faster-whisper to be installed yet — the heavy import is lazy.
check("stt imports without faster-whisper", isinstance(stt.is_available(), bool),
      f"whisper {'ready' if stt.is_available() else 'not installed'}")
check("roster size >= 10", len(ROSTER) >= 10, f"got {len(ROSTER)}")
check("persona ids unique", len({p.id for p in ROSTER}) == len(ROSTER))
check("Obi present (Naija host)", any(p.id == "obi" for p in ROSTER))

bad_pet = [p.id for p in ROSTER if p.pet_category not in RATING_CATEGORIES]
check("pet_category values valid", not bad_pet, str(bad_pet))

thin = [p.id for p in ROSTER if len(p.catchphrases) < 3 or len(p.greeting_pool) < 3]
check("every persona has >=3 lines and >=3 greetings", not thin, str(thin))

# thinking_lines defaults to () so a new persona cannot break the app, which means a
# forgotten one would silently fall back to catchphrases. Catch that here instead.
no_thinking = [p.id for p in ROSTER if len(p.thinking_lines) < 3]
check("every persona has >=3 thinking lines", not no_thinking, str(no_thinking))

# The whole point of ten hosts is that they do not sound like one person. A shared
# voice ID undoes that at the audio layer, where it is most obvious.
no_voice = [p.id for p in ROSTER if not p.voice_id]
check("every persona has its own voice id", not no_voice, str(no_voice))
voice_ids = [p.voice_id for p in ROSTER]
check("voice ids are not shared", len(set(voice_ids)) == len(voice_ids))
no_tags = [p.id for p in ROSTER if len(p.vocal_tags) < 2]
check("every persona has vocal tags", not no_tags, str(no_tags))
flat = [p.id for p in ROSTER if not (0.6 <= p.speech_rate <= 1.5 and 0.5 <= p.speech_pitch <= 2.0)]
check("browser speech rate/pitch are in range", not flat, str(flat))
check(
    "browser voices differ between hosts",
    len({(p.speech_rate, p.speech_pitch) for p in ROSTER}) >= 8,
)

# The visitor is one person standing in front of the booth, not an audience. This
# was a real complaint: the loud hosts had drifted into broadcasting at a crowd.
_ALL_LINES = [
    text
    for p in ROSTER
    for text in p.catchphrases + p.greeting_pool + p.thinking_lines + p.speech_tics
]
_BANNED = ("ladies and gentlemen", "ladies and gentleman", "judges", "the crowd goes")
broadcast = [t for t in _ALL_LINES if any(b in t.lower() for b in _BANNED)]
check("no host addresses an audience or judges", not broadcast, str(broadcast[:3]))
check("prompt forbids audience framing", "ladies and gentlemen" in prompt._DIRECT_ADDRESS_RULE.lower())

schema_keys = set(vision.RESULT_SCHEMA["properties"]["ratings"]["properties"])
check("schema ratings match RATING_CATEGORIES", schema_keys == set(RATING_CATEGORIES))

print()
print("=" * 62)
print("3. Prompt assembly")
print("=" * 62)
persona = ROSTER[0]
sys_prompt = prompt.system_prompt(persona, prompt.MOODS[0], prompt.QUIRKS[0])
# The prompts are hand-wrapped prose, so a phrase can straddle a newline. Flatten
# before matching, or re-flowing a paragraph fails checks unrelated to the change.
sys_flat = " ".join(sys_prompt.split())
check("persona name in prompt", persona.name in sys_prompt)
check("catchphrase in prompt", persona.catchphrases[0] in sys_prompt)
check("mood in prompt", prompt.MOODS[0] in sys_prompt)
check("quirk in prompt", prompt.QUIRKS[0] in sys_prompt)
check("safety rule retained", "Judge the costume, not the person" in sys_flat)
check("score-consistency rule present", "must arrive at the same numbers" in sys_flat)
check("length limits instructed", "12 words MAXIMUM" in sys_flat)
check("fun is instructed", "BE FUN" in sys_flat)
check("catchphrases kept out of the reason fields", "Do NOT put your catchphrases" in sys_flat)

# Naming the character is the moment the visitor came for. Without an explicit
# instruction the model treats character_guess as a throwaway field and hedges.
check("character identification is instructed", "IDENTIFYING THE CHARACTER" in sys_flat)
check("guess format is specified", "Character Name (Series)" in sys_flat)
check("vague guesses are forbidden", "COMMIT TO YOUR BEST GUESS" in sys_flat)
check("uncertainty is routed to speech, not the name field",
      "Uncertainty belongs in your voice" in sys_flat)
check("safety rule against inventing characters survives",
      "Do not invent a character that does not exist" in sys_flat)

# Every photo taken at a convention has someone else's series in the frame. A Gojo
# standee behind a Junko cosplayer was enough to swing the guess to Jujutsu Kaisen.
check("background is ruled out as evidence", "LOOK AT THE PERSON, NOT THE ROOM" in sys_flat)
check("named hedges are forbidden by name", "Original Design" in sys_flat)
check("the app owns the arithmetic", "NEVER STATE A TOTAL SCORE OUT LOUD" in sys_flat)
check("a failed guess does not cost the costume points",
      "do NOT collapse character_accuracy" in sys_flat)
check("anyone can cosplay anyone", "Anyone can cosplay anyone." in sys_flat)
check("the visitor's own body stays off limits",
      "never remark on the visitor's own body or skin" in sys_flat)

conv = prompt.converse_prompt(persona, prompt.MOODS[1], prompt.QUIRKS[1], "Zoro", 82)
check("converse prompt carries score", "82/100" in conv)
check("converse prompt forbids re-scoring", "do not re-score" in conv)

print()
print("=" * 62)
print("4. Variance and anti-repeat rotation")
print("=" * 62)
state = session.STATE_PATH
existing = state.read_text(encoding="utf-8") if state.exists() else None
state.unlink(missing_ok=True)
# A pinned persona in the environment would make every draw identical and fail the
# rotation checks for the wrong reason.
os.environ.pop("ANIWE_FORCE_PERSONA", None)

try:
    draws = [session.new_session() for _ in range(24)]
    ids = [d.persona.id for d in draws]

    # strict=False is deliberate: ids[1:] is one shorter, which is what pairs each
    # draw with the one after it. The last element having no partner is the point.
    repeats = [
        (a, b) for a, b in zip(ids, ids[1:], strict=False) if a == b
    ]
    check("no back-to-back repeat", not repeats, str(repeats))

    window_clashes = [
        i for i in range(len(ids) - session.COOLDOWN)
        if ids[i] in ids[i + 1 : i + 1 + session.COOLDOWN]
    ]
    check(
        f"no repeat within cooldown window of {session.COOLDOWN}",
        not window_clashes,
        str(window_clashes),
    )

    counts = collections.Counter(ids)
    check("all personas reachable over 24 draws", len(counts) >= 8, f"{len(counts)} distinct")
    check("greeting varies within persona", len({d.greeting for d in draws}) > 6)
    check("mood/quirk pairs vary", len({(d.mood, d.quirk) for d in draws}) > 15)

    seeded_a = session.new_session(forced_id="obi", seed=99)
    seeded_b = session.new_session(forced_id="obi", seed=99)
    check(
        "same seed reproduces session",
        (seeded_a.greeting, seeded_a.mood, seeded_a.quirk)
        == (seeded_b.greeting, seeded_b.mood, seeded_b.quirk),
    )

    print()
    print("      sample of 8 consecutive hosts:")
    for draw in draws[:8]:
        print(f"        {draw.persona.name:<16} {draw.persona.archetype}")

    print()
    print("=" * 62)
    print("5. Connective dialogue is persona-flavoured")
    print("=" * 62)
    obi = session.new_session(forced_id="obi", seed=7)
    mochi = session.new_session(forced_id="mochi", seed=7)
    obi_conf = lines.confirmation(obi, "Zoro", False)
    mochi_conf = lines.confirmation(mochi, "Zoro", False)
    check("Obi and Mochi phrase corrections differently", obi_conf != mochi_conf)
    check("no hardcoded 'Naruhodo' leaking into Obi", "Naruhodo" not in obi_conf)
    check("sign-off is persona-flavoured", "arigatou" not in lines.sign_off(obi).lower())

    obi_thinks = {lines.thinking(obi) for _ in range(40)}
    check("thinking lines come from this persona's own pool",
          obi_thinks <= set(obi.persona.thinking_lines))
    check("thinking lines vary within a session", len(obi_thinks) >= 3, f"{len(obi_thinks)} distinct")
    check("thinking lines differ between hosts",
          not (obi_thinks & set(mochi.persona.thinking_lines)))
    check("thinking accepts a context suffix", "photo" in lines.thinking(obi, "studying the photo"))

    check("rank bands cover the whole range",
          [lines.rank(s)[0] for s in (95, 84, 73, 62, 41, 0)] == ["S", "A", "B", "C", "D", "D"],
          str([lines.rank(s) for s in (95, 84, 73, 62, 41, 0)]))

    print(f"      Obi:   {obi_conf}")
    print(f"      Mochi: {mochi_conf}")
    print(f"      Obi camera-ready: {lines.camera_ready(obi)}")
    print(f"      Obi sign-off:     {lines.sign_off(obi)}")
    print(f"      Obi thinking:     {lines.thinking(obi)}")
    print(f"      Mochi thinking:   {lines.thinking(mochi)}")

finally:
    state.unlink(missing_ok=True)
    if existing is not None:
        state.write_text(existing, encoding="utf-8")

print()
print("=" * 62)
print("6. Malformed model output is survivable")
print("=" * 62)
# The free-tier cloud model and the local 3B both drift from the schema under
# load. A visitor is standing at the booth; none of this may raise.
empty = vision._normalize({})
check("missing ratings filled", set(empty["ratings"]) == set(RATING_CATEGORIES))
check("filled scores are in range", all(1 <= v <= 10 for v in empty["ratings"].values()))
check("missing reasons filled", set(empty["rating_reasons"]) == set(RATING_CATEGORIES))
check("guess has a fallback", bool(empty["character_guess"]))

junk = vision._normalize(
    {"ratings": {"character_accuracy": "9", "costume_details": None, "color_styling": 99}}
)
check("string score coerced", junk["ratings"]["character_accuracy"] == 9)
check("null score defaulted", junk["ratings"]["costume_details"] == 5)
check("out-of-range score clamped", junk["ratings"]["color_styling"] == 10)

partial = vision._normalize({"reason": "Only the reason survived."})
check(
    "reason reused as missing rationale",
    partial["rating_reasons"]["hair_wig"] == "Only the reason survived.",
)
check("repairs are recorded for the operator", len(empty["_repaired"]) >= 14)
check(
    "a complete result records no repairs",
    vision._normalize(
        {
            "character_guess": "Zoro",
            "reason": "r",
            "compliment": "c",
            "suggestion": "s",
            "follow_up_question": "q",
            "spoken_response": "sp",
            "ratings": {c: 7 for c in RATING_CATEGORIES},
            "rating_reasons": {c: "because" for c in RATING_CATEGORIES},
        }
    )["_repaired"]
    == [],
)

check("fenced JSON recovered", vision._parse_json('```json\n{"a": 1}\n```')["a"] == 1)

# A module that is imported but never called is the most invisible bug there is:
# everything passes, and the booth is simply silent. Check the wiring, not the import.
_app_source = (ROOT / "app.py").read_text(encoding="utf-8")
check("rank sound is actually played", "sfx.play_rank(" in _app_source)
check("shutter sound is actually played", "sfx.play_shutter(" in _app_source)
check("rank sound fires once per visitor", "rating_sfx" in _app_source)
check("on-screen text has audio tags stripped", "tts.strip_tags(text)" in _app_source)
check("browser voice is per-persona", "persona.speech_rate" in _app_source)
check("the answering model is shown to the operator", '_model' in _app_source)
check("recognition is not sampled at high temperature", '"temperature": 0.6' in
      (ROOT / "aniwe" / "vision.py").read_text(encoding="utf-8"))
# Measured with tools/test_image.py against test images/, not assumed. The model that
# used to lead here missed Yoruichi's stealth outfit and read a Junko cosplay as
# Jujutsu Kaisen because of a standee behind her.
check("strongest recogniser is tried first",
      vision.VISION_MODELS[0] == "google/gemini-2.5-flash", vision.VISION_MODELS[0])
check("a hedge is caught before it reaches the visitor",
      vision.is_vague_guess("Original Design") and not vision.is_vague_guess("Yoruichi (Bleach)"))

# A prompt asking for short text is a request, not a guarantee. These caps are what
# actually keeps the spoken verdict short when the model ignores the word limits.
rambling = " ".join(f"word{i}" for i in range(120))
capped = vision._normalize(
    {
        "rating_reasons": {c: rambling for c in RATING_CATEGORIES},
        "compliment": rambling,
        "suggestion": rambling,
        "follow_up_question": rambling,
    }
)
check(
    "over-long reasons are truncated",
    all(len(v.split()) <= vision._MAX_REASON_WORDS + 1 for v in capped["rating_reasons"].values()),
    f"longest {max(len(v.split()) for v in capped['rating_reasons'].values())} words",
)
check(
    "over-long spoken fields are truncated",
    all(len(capped[k].split()) <= limit + 1 for k, limit in vision._MAX_WORDS.items()),
)
check(
    "short text passes through untouched",
    vision._trim("Wig spikes are perfect.", 16) == "Wig spikes are perfect.",
)
_boundary = "Wig spikes are perfect and fully styled. " + rambling
check(
    "truncation prefers a sentence boundary",
    vision._trim(_boundary, 9) == "Wig spikes are perfect and fully styled.",
    vision._trim(_boundary, 9),
)

print()
print("=" * 62)
print("7. Backends degrade safely (no network calls made)")
print("=" * 62)
check("tts.status_line works", isinstance(tts.status_line(), str), tts.status_line())
check("piper_available is boolean", isinstance(tts.piper_available(), bool))
check("cloud_configured is boolean", isinstance(backends.cloud_configured(), bool))

# Audio tags are stage directions. On flash v2.5 they get read out loud as the
# literal word "laughs", and on screen they look like a bug either way.
check("audio tags are stripped", tts.strip_tags("[laughs] Nice fit!") == "Nice fit!")
check("multiple tags stripped", tts.strip_tags("[sighs] Fine. [whispers] It's good.") == "Fine. It's good.")
check("square brackets in normal text survive", tts.strip_tags("Score [9] of 10") == "Score [9] of 10")
_obi = next(p for p in ROSTER if p.id == "obi")
_tagged = tts.apply_tags("Omo, this is clean!", _obi)
check(
    "tags are only added on models that perform them",
    ("[" in _tagged) == tts.supports_tags(),
    f"model {tts.model_id()}",
)
check("tagging never doubles up", tts.strip_tags(_tagged) == "Omo, this is clean!")
check("voice_for returns this host's voice", tts.voice_for(_obi) == _obi.voice_id)

_previous_override = os.environ.get("ANIWE_VOICE_OBI")
os.environ["ANIWE_VOICE_OBI"] = "override-voice-id"
try:
    check("per-host env override wins", tts.voice_for(_obi) == "override-voice-id")
finally:
    if _previous_override is None:
        os.environ.pop("ANIWE_VOICE_OBI", None)
    else:
        os.environ["ANIWE_VOICE_OBI"] = _previous_override

# A voice the account cannot reach must cost one visitor a fallback, not every
# visitor a failed request.
tts._dead_voices.add(_obi.voice_id)
try:
    check("a dead voice falls back to the house voice", tts.voice_for(_obi) != _obi.voice_id)
finally:
    tts._dead_voices.discard(_obi.voice_id)

# Force a configured key for the cooldown test. Without one, cloud_available() is
# False for the wrong reason and both checks below would pass vacuously.
_real_key = os.environ.get("OPENROUTER_API_KEY")
os.environ["OPENROUTER_API_KEY"] = "selfcheck-dummy-key"
try:
    check("cloud reads as available when configured", backends.cloud_available())
    backends.note_cloud_failure()
    check("cloud marked down after failure", not backends.cloud_available())
    backends.note_cloud_success()
    check("cloud recovers after success", backends.cloud_available())
    check(
        "cooldown is long enough to spare the next visitor a timeout",
        backends._COOLDOWN_SECONDS >= 30,
        f"{backends._COOLDOWN_SECONDS}s",
    )
finally:
    if _real_key is None:
        os.environ.pop("OPENROUTER_API_KEY", None)
    else:
        os.environ["OPENROUTER_API_KEY"] = _real_key
    backends.note_cloud_success()

check("no key configured means no cloud", not backends.cloud_available() or bool(_real_key))

print()
print("=" * 62)
print("8. A full session survives a garbage model response")
print("=" * 62)
# This is the path app.py walks after analyze_cosplay returns. If _normalize's
# output shape and lines.rating_speech's expectations ever drift apart, the booth
# dies at the score screen — the one moment a visitor is actually watching.
state = session.STATE_PATH
existing = state.read_text(encoding="utf-8") if state.exists() else None
try:
    cast = session.new_session(forced_id="obi", seed=1)
    result = vision._normalize(vision._parse_json("here you go!\n{\"character_guess\": \"Zoro\"}\nhope that helps"))
    ratings = result["ratings"]
    overall = round(sum(ratings.values()) / len(ratings) * 10)
    check("overall score is a sane percentage", 0 <= overall <= 100, f"{overall}/100")

    speech = lines.rating_speech(
        cast,
        overall,
        ratings,
        result["rating_reasons"],
        result["compliment"],
        result["suggestion"],
        result["follow_up_question"],
    )
    check("rating speech builds from a repaired result", bool(speech.strip()))
    # Deliberately NOT all seven categories: reading the full table aloud ran past a
    # minute and lost the queue. The voice covers the headline plus the high and low.
    check(
        "spoken verdict stays short enough for a queue",
        len(speech.split()) <= 90,
        f"{len(speech.split())} words",
    )
    check("spoken verdict announces the rank", "rank" in speech.lower())
    best = max(ratings, key=lambda key: ratings[key])
    check("strongest category is named", best.replace("_", " ") in speech)

    reveal = lines.reveal(cast, result["character_guess"], overall, result["spoken_response"])
    check("reveal falls back to a catchphrase when spoken_response is empty", "Zoro" in reveal)
    check("closing renders", bool(lines.closing(cast).strip()))
finally:
    state.unlink(missing_ok=True)
    if existing is not None:
        state.write_text(existing, encoding="utf-8")

print()
print("=" * 62)
if FAILURES:
    print(f"{len(FAILURES)} CHECK(S) FAILED:")
    for name in FAILURES:
        print(f"  - {name}")
    sys.exit(1)
print("ALL CHECKS PASSED")
print("=" * 62)
