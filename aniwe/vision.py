"""Vision and language calls, over either OpenRouter or a local Ollama server.

Both speak the OpenAI chat-completions shape, so we build the payload once and
only swap the endpoint, auth and model name.
"""

import base64
import io
import json
import os
import re
import time
from typing import Any

import requests
from PIL import Image

from . import backends
from .personas import RATING_CATEGORIES, Persona
from .prompt import converse_prompt, system_prompt, warmup_prompt

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def _optimize_image(image_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
    """Shrink camera uploads while keeping enough detail to judge a costume."""
    try:
        image = Image.open(io.BytesIO(image_bytes))
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        if image.mode != "RGB":
            image = image.convert("RGB")
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=84, optimize=True)
        return output.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, mime_type


def _ratings_block(value_type: str) -> dict[str, Any]:
    if value_type == "integer":
        prop: dict[str, Any] = {"type": "integer", "minimum": 1, "maximum": 10}
    else:
        prop = {"type": "string"}
    return {
        "type": "object",
        "properties": {category: dict(prop) for category in RATING_CATEGORIES},
        "required": list(RATING_CATEGORIES),
        "additionalProperties": False,
    }


RESULT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "character_guess": {"type": "string"},
        "reason": {"type": "string"},
        "ratings": _ratings_block("integer"),
        "rating_reasons": _ratings_block("string"),
        "compliment": {"type": "string"},
        "suggestion": {"type": "string"},
        "follow_up_question": {"type": "string"},
        "spoken_response": {"type": "string"},
    },
    "required": [
        "character_guess",
        "reason",
        "ratings",
        "rating_reasons",
        "compliment",
        "suggestion",
        "follow_up_question",
        "spoken_response",
    ],
    "additionalProperties": False,
}


def _error_text(response: requests.Response) -> str:
    """OpenRouter explains itself in the body; a bare status code does not."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:200] or f"HTTP {response.status_code}"
    detail = body.get("error", body)
    if isinstance(detail, dict):
        detail = detail.get("message") or detail
    return str(detail)[:200]


def _extract(response: requests.Response) -> str:
    """Pull the assistant message out, turning odd responses into clear errors.

    OpenRouter's free tier sometimes returns HTTP 200 with an `error` body instead
    of `choices` (rate limits, model cold-starts). Left alone that surfaces as a
    bare KeyError and never trips the offline fallback.
    """
    body = response.json()
    choices = body.get("choices")
    if not choices:
        raise RuntimeError(f"Vision backend returned no completion: {_error_text(response)}")
    return choices[0]["message"]["content"]


# Tried in order, best recogniser first. Naming the character is the whole point of
# the booth, and it's exactly what a smaller model gets wrong - it'll score a costume
# perfectly well while calling Nezuko "an anime girl". So this list is ordered by how
# well the model knows anime, not by price.
#
# The order is measured, not assumed — re-measure with tools/test_image.py before
# changing it. On the four photos in `test images/`, gemini-2.5-flash named all four
# (including Yoruichi's stealth outfit and a Junko Enoshima standing next to an
# unrelated Jujutsu Kaisen standee) in 7-9s. qwen2.5-vl-72b missed both of those, took
# 13-24s, and scored the costumes it failed to place 15-25 points lower.
#
# Costs fractions of a cent per visitor (about $1-2 per 1000 analyses). Not free
# though: pin a free slug in OPENROUTER_MODEL, or run Ollama, if that matters.
VISION_MODELS: tuple[str, ...] = (
    "google/gemini-2.5-flash",
    "qwen/qwen2.5-vl-72b-instruct",
    "mistralai/mistral-small-3.2-24b-instruct",
    "google/gemma-3-27b-it",
)

# Set on every successful call so the sidebar can show who actually answered.
# When recognition gets worse, nine times out of ten it's because the first choice
# refused the request and something weaker picked it up without saying anything.
last_model: str = ""


def _remember_model(model: str) -> None:
    global last_model
    last_model = model

# These mean "wrong model or wrong parameters", not "the network is down". Try the
# next candidate, but don't punish the cloud with a cooldown over it.
_MODEL_LEVEL_ERRORS = frozenset({400, 404, 429})

# Provider-side blips: the model and the request are both fine, it just fell over.
# Worth one more go at the SAME model, because falling through to the next candidate
# costs recognition quality — a weaker model scores the costume fine and then calls
# Nezuko "an anime girl", which is the failure that reads as a broken booth.
_TRANSIENT_ERRORS = frozenset({500, 502, 503, 504, 520, 524})
_RETRY_BACKOFF_SECONDS = 1.5

# When OpenRouter retires a slug it tells you the replacement in the error body:
# "This model is unavailable for free. ... use this slug instead: vendor/model"
_SUGGESTED_SLUG = re.compile(r"use this slug instead:\s*([\w./:-]+)")


def _model_candidates() -> list[str]:
    configured = os.getenv("OPENROUTER_MODEL", "").strip()
    if not configured:
        return list(VISION_MODELS)
    # An explicit choice goes first, with the built-ins behind it as a safety net.
    return [configured] + [m for m in VISION_MODELS if m != configured]


def _payload_variants(payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Same request, from most to least demanding of the provider.

    `require_parameters` plus a strict json_schema limits routing to providers that
    actually implement structured outputs. Plenty of models have none, and OpenRouter
    reports that as a 404, which looks exactly like a bad model name. Dropping back to
    an unconstrained request is safe here: _parse_json digs JSON out of prose and
    _normalize fills in anything missing.
    """
    if "response_format" not in payload:
        return [("plain", payload)]
    strict = {**payload, "provider": {"require_parameters": True}}
    loose = {key: value for key, value in payload.items() if key != "response_format"}
    return [("strict schema", strict), ("unconstrained", loose)]


def _openrouter(payload: dict[str, Any], timeout: int) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured.")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "Aniwe Cosplay Host",
    }

    candidates = _model_candidates()
    attempts: list[str] = []
    tried: set[str] = set()
    index = 0

    while index < len(candidates):
        model = candidates[index]
        index += 1
        if model in tried:
            continue
        tried.add(model)

        for label, variant in _payload_variants(payload):
            # One retry on the same model for a provider-side blip, then move on.
            for attempt in range(2):
                try:
                    response = requests.post(
                        OPENROUTER_URL,
                        headers=headers,
                        json={**variant, "model": model},
                        timeout=timeout,
                    )
                except requests.RequestException as exc:
                    # A timeout or dead connection is about the network, not the model.
                    # Stop here rather than making the visitor wait out three more.
                    backends.note_cloud_failure()
                    raise RuntimeError(f"Could not reach OpenRouter: {exc}") from exc

                if response.status_code in _TRANSIENT_ERRORS and attempt == 0:
                    time.sleep(_RETRY_BACKOFF_SECONDS)
                    continue
                break

            if response.status_code == 402:
                # No amount of retrying fixes an empty account.
                backends.note_cloud_failure()
                raise RuntimeError(
                    f"OpenRouter has no credit for this key: {_error_text(response)}\n"
                    "Add credit at openrouter.ai/settings/credits, pin a free model "
                    "with OPENROUTER_MODEL, or run offline with Ollama (see README)."
                )

            if response.status_code in _MODEL_LEVEL_ERRORS:
                detail = _error_text(response)
                attempts.append(f"{model} ({label}): {detail}")
                # When OpenRouter retires a slug it names the replacement. Take it.
                suggested = _SUGGESTED_SLUG.search(detail)
                if suggested and suggested.group(1) not in tried:
                    candidates.append(suggested.group(1))
                continue

            try:
                response.raise_for_status()
                content = _extract(response)
            except Exception as exc:
                attempts.append(f"{model} ({label}): {exc}")
                continue

            backends.note_cloud_success()
            _remember_model(model)
            return content

    backends.note_cloud_failure()
    raise RuntimeError(
        "No OpenRouter vision model accepted the request. Run tools/check_models.py to see "
        "what this key can currently use.\n  " + "\n  ".join(attempts)
    )


def _post(backend: str, payload: dict[str, Any], timeout: int) -> str:
    """Send a chat-completions request and return the assistant message content."""
    if backend == "ollama":
        # 3B default, not 7B: the target laptop has 8GB total and no CUDA.
        payload = {**payload, "model": os.getenv("OLLAMA_MODEL", "qwen2.5vl:3b")}
        response = requests.post(
            f"{backends.OLLAMA_HOST}/v1/chat/completions",
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=max(timeout, 180),  # local inference on CPU is slow
        )
        response.raise_for_status()
        return _extract(response)

    return _openrouter(payload, timeout)


# Hedges a model reaches for instead of a name. The prompt forbids every one of these,
# but "forbidden" and "never happens" are different things. These have to be caught
# because the confirmation screen asks "is this guess correct?" — and asking someone to
# confirm "Original Design" as though it were an answer is worse than admitting the miss.
_NON_ANSWERS = (
    "original design",
    "original character",
    "own design",
    "unknown",
    "unidentified",
    "unnamed",
    "not sure",
    "unsure",
    "can't place",
    "cannot place",
    "can't identify",
    "cannot identify",
    "no specific",
    "not a specific",
    "generic",
    "unclear",
    "anime girl",
    "anime boy",
    "anime character",
    "n/a",
)


def is_vague_guess(guess: str) -> bool:
    """True when `character_guess` holds a description or a hedge instead of a name.

    The confirmation screen defaults to "let me correct it" when this is True, so a false
    positive costs one extra tap and a false negative costs a visitor being asked to
    confirm a non-answer. Erring toward True is the cheaper mistake.
    """
    text = (guess or "").strip()
    if not text:
        return True
    if any(phrase in text.lower() for phrase in _NON_ANSWERS):
        return True
    # A named guess carries a proper noun; a description doesn't.
    return not any(word[:1].isupper() for word in text.split())


def _parse_json(content: str) -> dict[str, Any]:
    """Local models sometimes wrap JSON in prose or fences. Recover what we can."""
    try:
        return json.loads(content)
    except ValueError:
        start, end = content.find("{"), content.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(content[start : end + 1])


# Hard ceilings on text that gets read aloud. The prompt asks for brevity, and models
# mostly comply, but "mostly" isn't good enough when one 90-word wig monologue holds
# up the entire queue.
_MAX_WORDS = {
    "compliment": 22,
    "suggestion": 22,
    "follow_up_question": 16,
    "spoken_response": 25,
}
_MAX_REASON_WORDS = 16


def _trim(text: str, max_words: int) -> str:
    """Cut to a word budget, preferring a sentence boundary over a hard chop."""
    text = " ".join(str(text).split())
    words = text.split(" ")
    if len(words) <= max_words:
        return text
    clipped = " ".join(words[:max_words])
    # A clean break at punctuation reads as written rather than as truncated, which
    # matters because all of this is spoken aloud. Worth giving up a fair chunk of the
    # budget for: "…a second one that…" is more words but a worse listen than a
    # complete sentence. The floor only rules out a boundary so early that the line
    # would lose its point entirely.
    cut = max(clipped.rfind(". "), clipped.rfind("! "), clipped.rfind("? "))
    if cut > len(clipped) // 3:
        return clipped[: cut + 1]
    return clipped.rstrip(" ,;:—-") + "…"


def _normalize(result: dict[str, Any]) -> dict[str, Any]:
    """Fill in whatever a model left out.

    The default OpenRouter model is free tier and the offline path is a local 3B.
    Both drift from the schema under load. A missing `ratings` key crashes the rating
    stage with a KeyError or ZeroDivisionError, with a visitor standing there waiting.

    Repairs are recorded in `_repaired` so the operator can tell a real verdict from
    a partly-invented one. A substituted score is a guess, not a judgement.
    """
    repaired: list[str] = []

    ratings = result.get("ratings")
    if not isinstance(ratings, dict):
        ratings = {}
    clean_ratings: dict[str, int] = {}
    for category in RATING_CATEGORIES:
        raw = ratings.get(category)
        try:
            score = int(round(float(raw)))
        except (TypeError, ValueError):
            score, raw = 5, None
        clamped = max(1, min(10, score))
        if raw is None:
            repaired.append(f"ratings.{category}")
        clean_ratings[category] = clamped
    result["ratings"] = clean_ratings

    reasons = result.get("rating_reasons")
    if not isinstance(reasons, dict):
        reasons = {}
    fallback = _trim(
        result.get("reason")
        or result.get("suggestion")
        or "This score reflects the visible cosplay details.",
        _MAX_REASON_WORDS,
    )
    clean_reasons: dict[str, str] = {}
    for category in RATING_CATEGORIES:
        if reasons.get(category):
            clean_reasons[category] = _trim(reasons[category], _MAX_REASON_WORDS)
        else:
            clean_reasons[category] = fallback
            repaired.append(f"rating_reasons.{category}")
    result["rating_reasons"] = clean_reasons

    defaults = {
        "character_guess": "someone I can't place yet",
        "reason": "",
        "compliment": "There is real effort visible here.",
        "suggestion": "Keep building — this is a strong base.",
        "follow_up_question": "Which part of this look do you like most?",
        "spoken_response": "",
    }
    for key, value in defaults.items():
        if not result.get(key):
            result[key] = value
            if key not in ("reason", "spoken_response"):
                repaired.append(key)

    for key, limit in _MAX_WORDS.items():
        result[key] = _trim(result[key], limit)

    result["_repaired"] = repaired
    return result


def analyze_cosplay(
    image_bytes: bytes,
    mime_type: str,
    visitor_message: str,
    persona: Persona,
    mood: str,
    quirk: str,
) -> dict[str, Any]:
    started = time.perf_counter()
    image_bytes, mime_type = _optimize_image(image_bytes, mime_type)
    encoded = base64.b64encode(image_bytes).decode("ascii")

    payload: dict[str, Any] = {
        "messages": [
            {"role": "system", "content": system_prompt(persona, mood, quirk)},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Visitor says: {visitor_message or 'Please rate my cosplay.'}",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            },
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "cosplay_analysis",
                "strict": True,
                "schema": RESULT_SCHEMA,
            },
        },
        # Identification is factual recall, and high temperature is what turns a
        # confident "Nezuko Kamado" into a hedged "a girl in a pink kimono". The
        # personality comes from the system prompt, not from sampling randomness,
        # so this can stay low without making every host sound the same.
        "temperature": 0.6,
        "max_tokens": 1400,
    }

    backend = backends.vision_backend()
    try:
        content = _post(backend, payload, backends.cloud_timeout())
    except Exception:
        # Cloud died mid-session. Retry once locally so the visitor still gets a score.
        if backend == "openrouter" and backends.ollama_available():
            content = _post("ollama", payload, backends.cloud_timeout())
            backend = "ollama"
        else:
            raise

    result = _normalize(_parse_json(content))
    result["_latency_seconds"] = round(time.perf_counter() - started, 1)
    result["_backend"] = backend
    result["_model"] = os.getenv("OLLAMA_MODEL", "qwen2.5vl:3b") if backend == "ollama" else last_model
    return result


def warm_up(
    history: list[tuple[str, str]],
    persona: Persona,
    mood: str,
    quirk: str,
    turns_so_far: int,
    final: bool = False,
) -> str:
    """Small talk before the photo, while the visitor is still settling in.

    Same shape as `converse`, different prompt: this host has not seen the costume and
    has not scored anything, so it must not reference a verdict. `final` says the
    shutter follows this line immediately, so it announces the picture instead of
    asking one more question nobody will get to answer.
    """
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": warmup_prompt(persona, mood, quirk, turns_so_far, final)}
    ]
    for speaker, text in history[-8:]:
        role = "assistant" if speaker == persona.name else "user"
        messages.append({"role": role, "content": text})

    payload = {"messages": messages, "temperature": 0.9, "max_tokens": 160}
    backend = backends.vision_backend()
    try:
        content = _post(backend, payload, backends.cloud_timeout())
    except Exception:
        if backend == "openrouter" and backends.ollama_available():
            content = _post("ollama", payload, backends.cloud_timeout())
        else:
            raise
    reply = _naturalize_spoken_reply(content)
    # The shutter is about to fire. A trailing question would be asked and abandoned
    # in the same breath, which is the same defect `converse` guards on its last turn.
    return _drop_trailing_question(reply) if final else reply


def converse(
    history: list[tuple[str, str]],
    persona: Persona,
    mood: str,
    quirk: str,
    character: str,
    overall_score: int,
    last_turn: bool = False,
) -> str:
    """Free-form in-character reply. `history` is (speaker, text), oldest first.

    `last_turn` says the sign-off follows immediately, so the reply must not end on a
    question — otherwise the host asks something and hangs up before hearing it.
    """
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": converse_prompt(
                persona, mood, quirk, character, overall_score, last_turn
            ),
        }
    ]
    for speaker, text in history[-8:]:
        role = "assistant" if speaker == persona.name else "user"
        messages.append({"role": role, "content": text})

    payload = {"messages": messages, "temperature": 0.9, "max_tokens": 220}
    backend = backends.vision_backend()
    try:
        content = _post(backend, payload, backends.cloud_timeout())
    except Exception:
        if backend == "openrouter" and backends.ollama_available():
            content = _post("ollama", payload, backends.cloud_timeout())
        else:
            raise
    reply = _naturalize_spoken_reply(content)
    return _drop_trailing_question(reply) if last_turn else reply


_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_ASSISTANT_OPENER = re.compile(
    r"^(?:(?:um+|uh+|erm+|hmm+)[,.:;!? —–-]+|"
    r"(?:one moment|give me (?:one )?second|hold on)[,.:;!? —–-]*|"
    r"as an ai(?: language model)?[,.:;!? -]*|"
    r"(?:that(?:'s| is)|what) a (?:great|good|wonderful) question[.!,:; -]*|"
    r"i (?:really )?appreciate you sharing(?: that)?[.!,:; -]*|"
    r"based on what i can see[,.:;!? -]*)",
    re.IGNORECASE,
)


def _naturalize_spoken_reply(reply: str) -> str:
    """Remove stock chatbot openings even when a model ignores the prompt."""
    clean = " ".join(str(reply).split()).strip()
    original = clean
    while clean:
        changed = _ASSISTANT_OPENER.sub("", clean, count=1).lstrip()
        if changed == clean:
            break
        clean = changed
    return clean or original


def _drop_trailing_question(reply: str) -> str:
    """Cut a closing question off the host's last line.

    The prompt asks for this and usually gets it, but "usually" is not good enough
    when the sign-off plays immediately after: the host asks something and then says
    goodbye without waiting, which reads as not listening.

    Only the trailing run of questions goes. Interior ones stay, because several of
    the hosts think out loud in rhetorical questions — strip those from a host
    and you get a line with the energy cut out of the middle.
    """
    stripped = reply.strip()
    if not stripped.endswith("?"):
        return stripped
    sentences = [part for part in _SENTENCE_END.split(stripped) if part.strip()]
    kept = list(sentences)
    while kept and kept[-1].strip().endswith("?"):
        kept.pop()
    # Every sentence was a question — keep the original rather than say nothing.
    return " ".join(kept).strip() if kept else stripped
    # Every sentence was a question — keep the original rather than say nothing.
    return " ".join(kept).strip() if kept else stripped
