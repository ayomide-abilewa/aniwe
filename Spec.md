Here's the overview doc for the team:

---

# Anime Avatar (Aniwe) — Technical Plan Overview

## Purpose

A voice-interactive cosplay photo booth for anime conventions. A visitor speaks to the system, shows their cosplay, and receives a character guess, a detailed rating, and a short personality-driven conversation from an anime-style avatar.

**The host is not one character.** Every visitor is met by a different member of a ten-persona cast, so two people who use the booth back to back genuinely feel they spoke to two different people. See "Host Variance" below.

## Architecture

**Phase 1 (prototype):** Laptop only. Built-in webcam for cosplay photos. Built-in mic + speakers for voice interaction. Cloud APIs handle inference, with a local fallback that engages automatically when the venue network drops.

**Phase 2 (booth-ready):** ESP32-S3-Korvo-2 board with pi-cam (for compact standalone capture), dedicated I2S microphone array + speaker amplifier. Laptop still runs the backend.

## Software Stack

| Layer             | Technology                                           | Role                                                                            |
| ----------------- | ---------------------------------------------------- | ------------------------------------------------------------------------------- |
| App               | Streamlit                                            | The booth UI itself — no separate backend server in Phase 1                      |
| Vision + Language | OpenRouter (cloud) with Ollama fallback (offline)     | Analyzes cosplay photo, identifies character, holds conversation, rates costume |
| Speech-to-Text    | Local faster-whisper, push-to-talk                   | Transcribes visitor speech; free and offline-capable                             |
| Text-to-Speech    | ElevenLabs → Piper → browser speech                  | Three tiers, each degrading to the next on failure                               |

FastAPI is not used in Phase 1. Streamlit *is* the application; adding a separate orchestration server would buy nothing while everything runs on one laptop. Revisit if Phase 2 needs the ESP32 to talk to the backend over WiFi.

## Host Variance

The headline feature. Four independent layers multiply out to roughly 500 distinct hosts:

- **10 personas** — original characters evoking familiar archetypes (tsundere rival, tournament announcer, sleepy kuudere, mad scientist, Naija hype-man, …). Original, not existing anime characters, so there is no IP exposure.
- **5 moods** and **10 quirks** layered per session.
- **Per-call sampling** of catchphrases, greetings, and kaomoji.

Random choice alone is not enough: with ten personas, back-to-back repeats happen about one visit in ten — exactly when the two people comparing notes are standing together in the queue. So recent personas are written to disk and excluded from the next three draws, which makes a different host *guaranteed* for consecutive visitors.

**Personality colours delivery, never the numbers.** The safety rules and scoring rubric are identical for every persona. At a convention people compare scores; a booth that rates the same costume 60 and then 85 stops being fun and starts being broken.

## Data Flow

1. System greets visitor in the drawn persona's own words (button press)
2. Visitor holds push-to-talk → microphone captures audio → local Whisper transcribes
3. Visitor asks to be rated → webcam or upload captures the photo
4. Photo + persona/mood/quirk system prompt → vision model (OpenRouter, or Ollama when offline)
5. Model returns strict JSON: character guess, reason, seven category scores, per-category rationale, compliment, suggestion, follow-up question, and a spoken line
6. Visitor confirms or corrects the character; a correction triggers a re-rate against the real character
7. Response text → TTS (ElevenLabs / Piper / browser) → audio plays
8. Up to 4 free-form exchanges, then a persona-specific closing

Push-to-talk rather than always-listening is deliberate: a convention hall is loud enough that voice-activity detection false-triggers constantly. Revisit in Phase 2 with a directional mic.

## Conversation Flow

Spec-defined 11-step structure: Greeting → Permission → Observation → Character Guess → Reason → Confirmation → Compliment → Rating → Optional Suggestion → Follow-up Question → Closing

Each cycle lasts 30 seconds to 2 minutes. Personality varies per session (see Host Variance); the Japanese/Pidgin expressions each host reaches for are drawn from that host's own vocabulary, so the Naija hype-man never says "arigatou" and the sleepy mascot never shouts.

## Character Recognition

The vision model is general-purpose, not a specialized anime classifier. It reliably recognizes popular characters (Naruto, Goku, Luffy, Gojo, Nezuko, etc.) but struggles with obscure or very recent ones. When uncertain it says so and asks for confirmation. Once the visitor states who they are, the model re-evaluates the cosplay against that character.

The rubric evaluates seven dimensions: character accuracy, costume details, colour/styling, hair/wig, props/accessories, pose/expression, and overall presentation. Each is scored out of 10 and averaged into a score out of 100, which also maps to an anime-style rank letter (S/A/B/C/D). Every score carries a written rationale naming specific visible evidence.

Rationales are capped at one short clause — first by the prompt, then by a hard word ceiling in `vision._trim` for when the model ignores it. The full seven-line table is shown on screen, but only the headline plus the strongest and weakest categories are read aloud: reciting all seven ran past a minute and lost the queue.

## API Dependencies

| Service | Purpose | Estimated Monthly Cost (1000 interactions) |
|---------|---------|------------------------------------------|
| OpenRouter | Vision + language inference | ~$1–2 (free vision tier has been retired) |
| ElevenLabs TTS | Voice output — optional | ~$5–11 (depending on char volume) |
| Local Whisper | Voice input | Free |
| Local Piper | Offline voice output | Free |

The booth runs at zero API cost on the current defaults: a free OpenRouter model, local Whisper, and the browser's own speech engine. ElevenLabs is a quality upgrade, not a dependency.

## Key Caveats

- **Character knowledge is limited to the model's training data.** It was not fine-tuned on cosplay photos. Accuracy varies by character popularity and image quality.
- **Convention noise will degrade speech recognition.** Crowd noise and event music reduce transcription accuracy regardless of engine. A directional microphone or headset is strongly advised for real event use.
- **API latency is variable.** OpenRouter has no SLA, and the free tier occasionally returns a rate-limit body instead of a completion. Each call takes 1–3 seconds under normal load; combined with STT and TTS the full cycle is ~5–10 seconds per exchange.
- **Prompt engineering requires iteration.** The personality spec is detailed, but getting the tone, response length, and character accuracy right will take multiple rounds of testing and tuning.
- **Rating is relative and opinion-based.** The model's scale comes from its training data, not a standardized rubric, so treat scores as a fun verdict rather than a competition result. What *is* enforced is consistency: the rubric and safety rules are identical across all ten hosts, and the prompt states explicitly that personality changes how a verdict is delivered, never what the numbers are. Worth spot-checking at setup by running the same photo past three different hosts — the scores should land within a few points while the delivery differs completely.
- **Offline vision is an emergency brake, not a working mode.** The target laptop (Lenovo T14s Gen 1, 8GB RAM, integrated graphics, no CUDA) runs everything local on CPU. A 3B vision model fits in ~2.5GB but takes roughly 30–90 seconds per photo, which will kill a queue. A 7B will swap and is not an option. **A phone hotspot is a better primary fallback than a local VLM;** keep Ollama for when both venue wifi and mobile data are gone. Offline *voice* is a different story — Whisper `base` (~1–3s) and Piper (faster than real time) are genuinely good on this hardware.
- **A local model recognizes fewer characters.** Expect more "who are you cosplaying?" when offline, and lean on the correction flow, which already re-rates against whatever the visitor says.
- **Models drift from the schema under load.** The free cloud tier and the local 3B both sometimes omit fields or return prose around the JSON. Malformed responses are repaired rather than crashing the score screen, and every repaired field is listed in the operator sidebar — a substituted score is a guess, not a judgement.
- **ESP32 adds hardware complexity.** The laptop-only prototype works immediately. Adding the ESP32-S3-Korvo-2 in Phase 2 introduces WiFi streaming, audio routing, and GPIO-level firmware concerns.

## Resolved Decisions

1. **STT:** local faster-whisper (`base`, int8). Free, works offline, ~1–3s on this CPU.
2. **Ollama fallback:** yes, built and automatic — cloud failures trigger a 60s cooldown so each subsequent visitor is not made to eat a timeout, and the cloud timeout drops from 75s to 20s whenever a local backend is standing by.
3. **TTS tier:** starts on the free browser voice; set `TTS_PROVIDER` to upgrade to ElevenLabs or offline Piper without a code change.
4. **Structured output:** yes — strict `json_schema` on every analysis call, with parsing and repair behind it.

## Still Open

- Animated avatar rendering (currently kaomoji)
- Voice-activity detection to replace push-to-talk, once a directional mic exists
- Whether persona should be selectable by the visitor rather than always drawn
