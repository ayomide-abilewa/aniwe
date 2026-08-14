"""The booth as a single-page app, served by Starlette.

Streamlit got the prototype to a working demo, but it cannot host this front end.
Two reasons, both structural rather than a matter of trying harder:

* It reruns the entire script on every interaction. A face that blinks, tracks, and
  lip-syncs needs to hold its own animation state across turns; a rerun resets it.
* Component iframes are sandboxed, so `getUserMedia` is unavailable inside them. A
  live camera preview and continuous microphone capture have to run in the top-level
  page, which means the page has to be ours.

Everything under `aniwe/` is untouched and still does the actual work — personas,
prompts, vision, STT, TTS, the anti-repeat rotation. This module is transport: it
turns those calls into JSON, and adds the two things a talking face needs that the
Streamlit app never had to produce — a viseme timeline and an emotion per line.

Starlette and uvicorn are already installed as Streamlit's own dependencies, so this
adds no new packages to the venue laptop.
"""

import asyncio
import base64
import contextlib
import io
import os
import re
import time
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat, UnidentifiedImageError
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import faces, intents, lines, stt, tts, visemes, vision
from .personas import Persona
from .secrets import load_local_secrets
from .session import SessionCast, new_session

WEB_ROOT = Path(__file__).resolve().parent.parent / "web"

# Import-time, not inside `run`: the vision and TTS modules read their keys when
# they first build a client, and a test or a tool that imports this module without
# going through `serve.py` would otherwise get the degraded offline path with no
# indication why. The old Streamlit entry point did this and nothing else did.
load_local_secrets()

# How many rounds of free chat before the host wraps up.
#
# One is the whole point: the rating is what the visitor queued for, and the chat is
# the lap of honour, not a second act. Four rounds read as a booth that will not let
# you go — which costs you the people still waiting. Override with ANIWE_EXCHANGES
# when nobody is queuing and a longer demo is the goal.
MAX_EXCHANGES = max(2, int(os.getenv("ANIWE_EXCHANGES", "2") or 2))
# A visitor who is actively asking questions may continue, but a forgotten open mic
# must never turn one booth session into an endless model loop.
_MAX_EXTENDED_EXCHANGES = max(
    MAX_EXCHANGES, int(os.getenv("ANIWE_MAX_EXCHANGES", "5") or 5)
)

# Warm-up rounds before the host stops asking and simply takes the picture.
#
# Counts the host's own lines, and the greeting is one of them: hello, an opener, a
# follow-up, then the shot. Three is a friendly hello — the fourth question is a queue
# not moving, and a visitor who came for a score waiting on an interview.
_MAX_WARMUP = max(0, int(os.getenv("ANIWE_WARMUP", "1") or 1))

# A booth is one visitor at a time, but a stale tab must not be able to drive the
# session the person in front of you is using. So sessions are keyed, and old ones
# are dropped rather than kept forever.
_MAX_SESSIONS = 8
_MAX_IMAGE_BYTES = 12 * 1024 * 1024
_MIN_IMAGE_SIDE = 240


@dataclass
class Booth:
    """One visitor's session: the cast, the stage, and what has been said."""

    id: str
    cast: SessionCast
    stage: str = "welcome"
    transcript: list[dict[str, str]] = field(default_factory=list)
    result: dict[str, Any] | None = None
    character: str = ""
    exchanges: int = 0
    photo: tuple[bytes, str] | None = None
    last_spoken: str = ""
    created: float = field(default_factory=time.monotonic)
    # Serialises the model calls for one booth. Two overlapping analyses would
    # interleave into the same transcript and double-charge the key.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def persona(self) -> Persona:
        return self.cast.persona

    @property
    def face(self) -> faces.Face:
        return faces.face_for(self.persona.id)


_booths: dict[str, Booth] = {}


def _new_booth() -> Booth:
    if len(_booths) >= _MAX_SESSIONS:
        oldest = min(_booths.values(), key=lambda booth: booth.created)
        _booths.pop(oldest.id, None)
    booth = Booth(id=uuid.uuid4().hex, cast=new_session())
    _booths[booth.id] = booth
    return booth


def _booth_from(request: Request) -> Booth:
    booth = _booths.get(request.headers.get("x-aniwe-session", ""))
    if booth is None:
        raise LookupError("no such session")
    return booth


# --- Turning a line of dialogue into something the face can perform ----------


def _audio_seconds(audio: bytes, audio_format: str) -> float:
    """Real duration where we can get it cheaply, 0.0 where we can't.

    Piper hands back a WAV, whose header states the length exactly — worth reading,
    because a measured duration is the difference between a mouth that tracks the
    voice and one that drifts a syllable late by the end of a sentence. MP3 needs a
    decoder we do not have, so ElevenLabs lines are measured in the browser instead,
    where the audio element knows.
    """
    if audio_format != "audio/wav":
        return 0.0
    try:
        with contextlib.closing(wave.open(io.BytesIO(audio), "rb")) as handle:
            frames, rate = handle.getnframes(), handle.getframerate()
        return round(frames / float(rate), 3) if rate else 0.0
    except (wave.Error, OSError, ZeroDivisionError):
        return 0.0


def _photo_problem(image_bytes: bytes) -> str:
    """Return an operator-safe reason when a camera frame cannot be judged.

    This runs before any paid vision call. A black first webcam frame, a corrupt
    upload, or a huge phone photo should produce a friendly retake instead of wasting
    credit or sending malformed data deep enough to crash the analysis path.
    """
    if not image_bytes:
        return "empty"
    if len(image_bytes) > _MAX_IMAGE_BYTES:
        return "too_large"
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.verify()
        with Image.open(io.BytesIO(image_bytes)) as image:
            image = image.convert("L")
            if min(image.size) < _MIN_IMAGE_SIDE:
                return "too_small"
            sample = image.copy()
            sample.thumbnail((96, 96))
            stats = ImageStat.Stat(sample)
            mean = stats.mean[0]
            spread = stats.stddev[0]
            if mean < 8 or mean > 248 or spread < 3:
                return "blank"
    except (UnidentifiedImageError, OSError, ValueError):
        return "invalid"
    return ""


def _speak(booth: Booth, text: str, emotion: str | None = None) -> dict[str, Any]:
    """Render one host line: audio if we can get it, plus mouth and expression.

    Never raises. A voice backend failing at a live event has to degrade to browser
    speech, and browser speech failing still has to leave a moving face with subtitles
    — silence with a frozen face is the one outcome that reads as a crashed booth.
    """
    clean = tts.strip_tags(text).strip()
    face = booth.face
    mood = emotion or faces.emotion_for(clean, face)

    booth.transcript.append({"who": booth.persona.name, "text": clean, "emotion": mood})
    booth.last_spoken = clean

    audio_b64, audio_format, measured, warning = "", "", 0.0, None
    try:
        # Every line, including the greeting, uses the configured paid voice first.
        # Browser speech remains an emergency fallback only when ElevenLabs fails.
        audio, provider, warning = tts.speak(text, booth.persona, booth.cast.rng)
    except Exception as exc:  # a voice backend must never take the booth down
        audio, provider, warning = None, "browser", f"Voice error: {exc}"
    if audio:
        audio_format = "audio/wav" if provider == "piper" else "audio/mpeg"
        audio_b64 = base64.b64encode(audio).decode("ascii")
        measured = _audio_seconds(audio, audio_format)

    return {
        "text": clean,
        # One canonical string for screen and speech. Hidden respellings made the
        # subtitle disagree with what visitors heard.
        "speech": clean,
        "emotion": mood,
        "visemes": visemes.as_payload(clean),
        "audio": audio_b64,
        "format": audio_format,
        # Browser speech reports no duration until it has finished, so the mouth has
        # to run on an estimate. Real audio overrides this in the browser.
        "duration": measured or visemes.estimate_seconds(clean, booth.persona.speech_rate),
        "rate": booth.persona.speech_rate,
        "pitch": booth.persona.speech_pitch,
        "prefer": list(booth.persona.browser_voices),
        "warning": warning,
    }


def _hear(booth: Booth, text: str) -> None:
    booth.transcript.append({"who": "visitor", "text": text.strip(), "emotion": ""})


def _cast_payload(booth: Booth) -> dict[str, Any]:
    return {
        "session": booth.id,
        "stage": booth.stage,
        "persona": {
            "id": booth.persona.id,
            "name": booth.persona.name,
            "archetype": booth.persona.archetype,
            "energy": booth.persona.energy,
        },
        "face": faces.payload(booth.face),
        # How this host should sound when the browser is doing the talking.
        "voice": {
            "rate": booth.persona.speech_rate,
            "pitch": booth.persona.speech_pitch,
            "prefer": list(booth.persona.browser_voices),
        },
        "exchanges_left": max(0, MAX_EXCHANGES - booth.exchanges),
        "transcript": booth.transcript,
    }


def _scores_payload(result: dict[str, Any]) -> dict[str, Any]:
    """The rating, shaped for the screen. Arithmetic stays in `lines`."""
    ratings = result["ratings"]
    reasons = result["rating_reasons"]
    overall = lines.overall_score(ratings)
    letter, tag = lines.rank(overall)
    best = max(ratings, key=lambda key: ratings[key])
    worst = min(ratings, key=lambda key: ratings[key])
    return {
        "overall": overall,
        "letter": letter,
        "tag": tag,
        "character": result["character_guess"],
        "compliment": result["compliment"],
        "suggestion": result["suggestion"],
        "categories": [
            {
                "key": category,
                "label": category.replace("_", " ").title(),
                "score": score,
                "reason": reasons[category],
                "mark": "best" if category == best else ("worst" if category == worst else ""),
            }
            for category, score in ratings.items()
        ],
        "repaired": result.get("_repaired", []),
        "model": result.get("_model", ""),
        "latency": result.get("_latency_seconds", 0),
    }


# --- Routes ------------------------------------------------------------------


async def index(request: Request) -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html")


async def start(request: Request) -> JSONResponse:
    """Draw a fresh host and greet the visitor. The one deliberate button press."""
    booth = _new_booth()
    booth.stage = "greeting"
    say = await asyncio.to_thread(
        _speak, booth, booth.cast.greeting,
        faces.emotion_for(booth.cast.greeting, booth.face),
    )
    booth.stage = "photo"
    return JSONResponse({**_cast_payload(booth), "say": say, "seed": booth.cast.seed})


async def state(request: Request) -> JSONResponse:
    try:
        booth = _booth_from(request)
    except LookupError:
        return JSONResponse({"error": "session expired"}, status_code=404)
    return JSONResponse(_cast_payload(booth))


async def listen(request: Request) -> JSONResponse:
    """Transcribe one utterance and route it by intent.

    Everything the visitor says arrives here. What happens next depends only on the
    stage the booth is in, so the browser never has to know the state machine — it
    records, posts, and performs whatever comes back.
    """
    try:
        booth = _booth_from(request)
    except LookupError:
        return JSONResponse({"error": "session expired"}, status_code=404)

    form = await request.form()
    upload = form.get("audio")
    text = str(form.get("text") or "").strip()

    if upload is not None and not text:
        if not stt.is_available():
            return JSONResponse(
                {"error": "Voice input needs faster-whisper — pip install -r requirements.txt"},
                status_code=503,
            )
        audio_bytes = await upload.read()
        try:
            text = await asyncio.to_thread(stt.transcribe, audio_bytes)
        except Exception as exc:
            return JSONResponse({"error": f"Could not transcribe that: {exc}"}, status_code=500)

    if not text:
        # Whisper's VAD returning nothing is the normal case for a cough or a passing
        # crowd, not an error. Say so and keep listening rather than making the host
        # answer something nobody said.
        return JSONResponse({"heard": "", "intent": "silence", "say": None,
                             "stage": booth.stage})

    async with booth.lock:
        return JSONResponse(await _route(booth, text))


async def _route(booth: Booth, text: str) -> dict[str, Any]:
    """One spoken utterance in, one booth response out."""
    expecting = {"confirm": "confirm", "photo": "photo"}.get(booth.stage, "")
    intent = intents.classify(text, expecting, host_asked=_host_asked_a_question(booth))

    if intent == "restart":
        return await _restart(booth, text)
    if intent == "stop":
        return await _wrap_up(booth, text)
    if intent == "repeat":
        _hear(booth, text)
        say = await asyncio.to_thread(
            _speak, booth, booth.last_spoken or booth.cast.greeting, "listening"
        )
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage}

    if booth.stage == "photo":
        return await _photo_stage(booth, text, intent)
    if booth.stage == "confirm":
        return await _confirm_stage(booth, text, intent)
    if booth.stage in ("rating", "chat"):
        return await _chat_stage(booth, text)
    if booth.stage == "closing":
        return await _restart(booth, text)

    _hear(booth, text)
    say = await asyncio.to_thread(_speak, booth, lines.camera_ready(booth.cast), "listening")
    return {"heard": text, "intent": intent, "say": say, "stage": booth.stage}


def _host_asked_a_question(booth: Booth) -> bool:
    """Did the host's most recent line end on a question?

    Decides whether a bare "yeah" is consent to be photographed or an answer to
    "first time at the convention?". Reading it wrong takes the picture while the
    visitor is still talking.
    """
    for entry in reversed(booth.transcript):
        if entry["who"] == booth.persona.name:
            return entry["text"].rstrip().endswith("?")
    return False


def _warmup_turns(booth: Booth) -> int:
    """How many warm-up lines this host has already spoken.

    The greeting counts — it is the first half of the conversation, and not counting
    it buys the visitor an extra round of questions they did not ask for.
    """
    return sum(1 for entry in booth.transcript if entry["who"] == booth.persona.name)


async def _photo_stage(booth: Booth, text: str, intent: str) -> dict[str, Any]:
    """Before the photo, the host is just talking. Any question gets an answer.

    The capture is triggered from the browser, either because the visitor asked for it
    or because the host has finished making conversation and said it is taking the
    shot now. Nobody has to produce a magic phrase, and nobody is photographed without
    being told it is happening.
    """
    _hear(booth, text)

    if intent == "decline_photo":
        say = await asyncio.to_thread(_speak, booth, lines.declined(booth.cast), "tender")
        booth.stage = "closing"
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage,
                "sign_off": lines.sign_off(booth.cast)}

    if intent in ("photo", "affirm"):
        say = await asyncio.to_thread(_speak, booth, lines.camera_ready(booth.cast), "excited")
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage,
                "capture": True}

    # Anything else is small talk before the photo. The host answers in character
    # rather than repeating the prompt, because being ignored by a robot that only
    # knows one question is exactly what makes a booth feel like a kiosk.
    #
    # The conversation has to end in a photo, or the visitor waits forever for a cue
    # the booth is never going to give. Past the warm-up budget the host says its
    # piece and the shutter follows it — announced, never silent.
    turns_so_far = _warmup_turns(booth)
    final = turns_so_far >= _MAX_WARMUP
    try:
        reply = await asyncio.to_thread(
            vision.warm_up,
            [(entry["who"], entry["text"]) for entry in booth.transcript],
            booth.persona, booth.cast.mood, booth.cast.quirk,
            turns_so_far, final,
        )
    except Exception:
        # The model is unreachable. Talking is optional, but getting to the photo is
        # not, so fall through to the shutter rather than looping on small talk that
        # is never going to arrive.
        reply, final = lines.camera_ready(booth.cast), True
    say = await asyncio.to_thread(_speak, booth, reply, "excited" if final else None)

    if final:
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage,
                "capture": True}
    return {"heard": text, "intent": intent, "say": say, "stage": booth.stage}


async def analyze(request: Request) -> JSONResponse:
    """Analyse one photo completely, then return the character guess."""
    try:
        booth = _booth_from(request)
    except LookupError:
        return JSONResponse({"error": "session expired"}, status_code=404)

    form = await request.form()
    upload = form.get("image")
    if upload is None:
        return JSONResponse({"error": "no image"}, status_code=400)
    image_bytes = await upload.read()
    mime = getattr(upload, "content_type", "") or "image/jpeg"
    note = str(form.get("note") or "").strip()

    async with booth.lock:
        problem = _photo_problem(image_bytes)
        if problem:
            say = await asyncio.to_thread(
                _speak, booth, "That picture no enter well. Abeg, choose another one.",
                "surprised",
            )
            booth.stage = "photo"
            return JSONResponse({"say": say, "stage": booth.stage, "retry_photo": True,
                                 "operator_code": f"photo_{problem}"})
        booth.photo = (image_bytes, mime)
        try:
            result = await asyncio.to_thread(
                vision.analyze_cosplay, image_bytes, mime, note,
                booth.persona, booth.cast.mood, booth.cast.quirk,
            )
        except Exception as exc:
            say = await asyncio.to_thread(
                _speak, booth, "The picture check jam small wahala. Abeg, try again.",
                "surprised",
            )
            booth.stage = "photo"
            return JSONResponse({"say": say, "stage": booth.stage, "retry_photo": True,
                                 "operator_code": "analysis_unavailable",
                                 "operator_detail": str(exc)[:240]})

        booth.result = result
        guess = result["character_guess"]
        booth.stage = "confirm"
        reveal = lines.reveal(
            booth.cast, guess, lines.overall_score(result["ratings"]),
            result.get("spoken_response", ""),
        )
        say = await asyncio.to_thread(_speak, booth, reveal, "surprised")
        return JSONResponse({"say": say, "stage": booth.stage, "guess": guess,
                             "vague": vision.is_vague_guess(guess)})


async def _confirm_stage(booth: Booth, text: str, intent: str) -> dict[str, Any]:
    """"Did I get it right?" — answered out loud, in any of the ways people answer."""
    _hear(booth, text)
    result = booth.result or {}

    if intent == "affirm":
        booth.character = result.get("character_guess", "your character")
        say = await asyncio.to_thread(
            _speak, booth, lines.confirmation(booth.cast, booth.character, True), "smug"
        )
        booth.stage = "rating"
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage,
                "scores": _scores_payload(booth.result)}

    if intent == "deny":
        # They said no but gave no name. Ask for it rather than guessing again.
        say = await asyncio.to_thread(
            _speak, booth,
            f"{'Ah' if booth.persona.id != 'obi' else 'Ah ah'} — my mistake. "
            "Tell me who you are then, properly.",
            "surprised",
        )
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage}

    if intent == "correction":
        character = intents.extract_character(text) or text.strip()
        booth.character = character
        say = await asyncio.to_thread(
            _speak, booth, lines.confirmation(booth.cast, character, False), "thinking"
        )
        # Re-rate against what they actually said. Keep the first read if that fails —
        # a worse rating beats no rating with someone standing in front of you.
        with contextlib.suppress(Exception):
            booth.result = await asyncio.to_thread(
                vision.analyze_cosplay,
                booth.photo[0], booth.photo[1],
                f"The visitor confirms the character is {character}. "
                "Re-rate specifically against that character.",
                booth.persona, booth.cast.mood, booth.cast.quirk,
            )
        booth.stage = "rating"
        return {"heard": text, "intent": intent, "say": say, "stage": booth.stage,
                "scores": _scores_payload(booth.result)}

    say = await asyncio.to_thread(
        _speak, booth,
        "Sorry — did I get it right, or should I be looking at someone else?",
        "listening",
    )
    return {"heard": text, "intent": intent, "say": say, "stage": booth.stage}


async def verdict(request: Request) -> JSONResponse:
    """Speak the scores. Split from the reveal so the drumroll lands with the voice."""
    try:
        booth = _booth_from(request)
    except LookupError:
        return JSONResponse({"error": "session expired"}, status_code=404)
    if not booth.result:
        return JSONResponse({"error": "nothing rated yet"}, status_code=409)

    async with booth.lock:
        result = booth.result
        overall = lines.overall_score(result["ratings"])
        speech = lines.rating_speech(
            booth.cast, overall, result["ratings"], result["rating_reasons"],
            result["compliment"], result["suggestion"], result["follow_up_question"],
        )
        say = await asyncio.to_thread(
            _speak, booth, speech, faces.emotion_for_score(overall, booth.face)
        )
        booth.stage = "chat"
        return JSONResponse({"say": say, "stage": booth.stage,
                             "scores": _scores_payload(result)})


async def _chat_stage(booth: Booth, text: str) -> dict[str, Any]:
    _hear(booth, text)
    booth.exchanges += 1
    wants_more = _wants_to_continue(text)
    should_close = (
        booth.exchanges >= _MAX_EXTENDED_EXCHANGES
        or (booth.exchanges >= MAX_EXCHANGES and not wants_more)
    )
    try:
        reply = await asyncio.to_thread(
            vision.converse,
            [(entry["who"], entry["text"]) for entry in booth.transcript],
            booth.persona, booth.cast.mood, booth.cast.quirk,
            booth.character or "your character",
            lines.overall_score(booth.result["ratings"]) if booth.result else 0,
            should_close,
        )
    except Exception as exc:
        say = await asyncio.to_thread(
            _speak, booth, "I missed that. Please say it again.", "listening"
        )
        return {"heard": text, "intent": "chat", "say": say, "stage": booth.stage,
                "warning": str(exc)}

    say = await asyncio.to_thread(_speak, booth, reply)
    payload = {"heard": text, "intent": "chat", "say": say, "stage": booth.stage,
               "exchanges_left": max(0, MAX_EXCHANGES - booth.exchanges)}

    if should_close:
        booth.stage = "closing"
        payload["stage"] = booth.stage
        payload["sign_off"] = lines.sign_off(booth.cast)
        payload["then"] = await asyncio.to_thread(
            _speak, booth, lines.closing(booth.cast), "tender"
        )
    return payload


def _wants_to_continue(text: str) -> bool:
    """True when the visitor clearly invites another conversational turn."""
    lowered = re.sub(r"\s+", " ", text.lower()).strip()
    if "?" in text:
        return True
    invitations = (
        "tell me more", "keep going", "continue", "what do you think",
        "what about", "how about", "which anime", "your favourite",
        "your favorite", "another question", "let us talk", "let's talk",
    )
    return any(phrase in lowered for phrase in invitations)


async def _wrap_up(booth: Booth, text: str) -> dict[str, Any]:
    _hear(booth, text)
    say = await asyncio.to_thread(_speak, booth, lines.closing(booth.cast), "tender")
    booth.stage = "closing"
    return {"heard": text, "intent": "stop", "say": say, "stage": booth.stage,
            "sign_off": lines.sign_off(booth.cast)}


async def _restart(booth: Booth, text: str) -> dict[str, Any]:
    """Hand the booth to the next person. New host, guaranteed different."""
    _booths.pop(booth.id, None)
    fresh = _new_booth()
    fresh.stage = "photo"
    say = await asyncio.to_thread(_speak, fresh, fresh.cast.greeting)
    return {"heard": text, "intent": "restart", "say": say,
            "restarted": True, **_cast_payload(fresh)}


async def restart(request: Request) -> JSONResponse:
    """The restart button. Same path a spoken "next cosplayer" takes."""
    try:
        booth = _booth_from(request)
    except LookupError:
        booth = _new_booth()
    async with booth.lock:
        return JSONResponse(await _restart(booth, ""))


async def stop(request: Request) -> JSONResponse:
    try:
        booth = _booth_from(request)
    except LookupError:
        return JSONResponse({"error": "session expired"}, status_code=404)
    async with booth.lock:
        return JSONResponse(await _wrap_up(booth, ""))


async def health(request: Request) -> JSONResponse:
    """What the operator needs to know before doors open, in one call."""
    from . import backends

    return JSONResponse({
        "vision": backends.status_line(),
        "voice_out": tts.status_line(),
        "voice_in": f"Whisper {stt.model_size()}" if stt.is_available() else "unavailable",
        "sessions": len(_booths),
    })


routes = [
    Route("/", index),
    Route("/api/start", start, methods=["POST"]),
    Route("/api/state", state),
    Route("/api/listen", listen, methods=["POST"]),
    Route("/api/analyze", analyze, methods=["POST"]),
    Route("/api/verdict", verdict, methods=["POST"]),
    Route("/api/restart", restart, methods=["POST"]),
    Route("/api/stop", stop, methods=["POST"]),
    Route("/api/health", health),
    Mount("/static", StaticFiles(directory=str(WEB_ROOT)), name="static"),
]

app = Starlette(routes=routes)
# The face renderer and the viseme timelines are the bulk of what crosses the wire.
# Both compress hard, and venue wifi is the thing most likely to be bad.
app.add_middleware(GZipMiddleware, minimum_size=1024)


def run(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level=os.getenv("ANIWE_LOG", "warning"))
