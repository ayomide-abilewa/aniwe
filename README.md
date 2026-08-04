# Aniwe

Voice-interactive anime cosplay host for **Aniwe Project Nigeria**. A visitor talks to
the booth, shows their cosplay, and gets a character guess, a scored breakdown, and a
short in-character conversation.

## What makes it feel different every time

The booth has a **cast of 10 original hosts**, not one host with 10 moods. Each has its
own name, catchphrases, speech habits, and pet obsession — from Kaede (tsundere rival,
refuses to admit she's impressed) to Obi (Naija hype-man who mixes Pidgin with anime
slang). On top of the persona, each session draws a **mood** and a **quirk**, giving
roughly 500 combinations before the model's own variation.

Recent hosts are remembered in `.aniwe_state.json` and excluded from the next draw, so
two visitors in the same queue are **guaranteed** different characters.

Even the waiting is in character: while the model works, the booth shows that host's own
thinking lines — Rin-Rin shouts `THE JUDGES ARE DELIBERATING!`, Mochi mumbles
`…mm. looking. slowly.` That wait is the easiest place to lose someone.

Scores stay consistent across hosts on purpose — personality changes the *delivery*, not
the numbers. Congoers compare scores, and a booth that rates the same costume 60 then 85
stops being believable.

## The verdict

Every costume gets seven scores out of 10, averaged to one score out of 100, plus an
anime-style **rank letter** (S / A / B / C / D) — a crowd compares letters much faster
than it compares two-digit numbers.

The full seven-line breakdown stays **on screen**. The **spoken** verdict is only the
headline, the strongest category, and the weakest one. Reading all seven aloud ran well
over a minute and lost the room long before the end.

Reason text is capped twice: the prompt asks for one clause of 12 words, and
`vision._trim` enforces a hard ceiling in code for when the model ignores it.

## What this costs

OpenRouter retired most of its free vision tier, so the default model chain is paid —
but only just. One analysis is ~1.5k prompt tokens and ~500 back, well under a cent.

```powershell
python tools/check_models.py    # shows credit left, and how many analyses that buys
```

To spend as little as possible, pin the cheapest slug that `tools/check_models.py` lists:

```
OPENROUTER_MODEL=google/gemma-3-27b-it
```

To spend nothing at all, run Ollama offline — free, but 30-90s per photo on this
laptop. See **Offline mode** below for why that is an emergency brake, not a demo mode.

## Run locally

Python 3.11 or 3.12 recommended.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
# Either put keys in .env, or use these local files (already git-ignored):
#   API/openrouter.txt
#   API/elevenlab.txt
streamlit run app.py
```

Copy `.env.example` to `.env` to configure. Everything has a working default except
`OPENROUTER_API_KEY`.

## Voice

**Input** is push-to-talk via `st.audio_input` → local `faster-whisper`. Free, runs
offline, no ffmpeg needed. Defaults to the `base` model in int8 (~1-3s per utterance on
a CPU-only laptop). `small` is more accurate but roughly doubles the wait, which is a
long silence with a queue behind you.

Push-to-talk rather than always-listening is deliberate — a convention hall is loud
enough that voice-activity detection false-triggers constantly. Revisit in Phase 2 with
a directional mic.

**Output** has three tiers, each degrading to the next on failure:

| `TTS_PROVIDER` | Needs | Quality |
|---|---|---|
| `elevenlabs` | API key + internet | Best |
| `piper` | `PIPER_VOICE` .onnx path | Good, fully offline |
| `browser` | nothing | Robotic but never fails |

**If it sounds like a robot, `TTS_PROVIDER` is still `browser`.** That is the default,
and it is the Windows speech engine — no key, no internet, and no chance of sounding
human. Set `TTS_PROVIDER=elevenlabs` in `.env` and restart. This one line is the single
biggest jump in how real the booth sounds.

Each of the ten hosts has its **own** ElevenLabs voice, so two visits sound like two
different people rather than one voice doing accents. Run `python tools/check_voices.py` to
see which of those voice IDs your account can actually reach; any it cannot reach falls
back to the house voice automatically, once, and is then remembered. The browser tier
also varies per host via `speech_rate` and `speech_pitch` — even the robot should not be
the same robot every time.

**Laughs, sighs, and gasps** are per-persona audio tags (`[laughs]`, `[whispers]`). They
only work on `eleven_v3`; `eleven_flash_v2_5` would read them out loud as the word
"laughs", so on every other model they are stripped automatically. Set
`ELEVENLABS_MODEL=eleven_v3` to turn them on — slower and dearer per character, but it
is where the personality stops being text and starts being performance.

## Sound

The booth used to be silent between spoken lines, which made it feel like a form rather
than an event. `aniwe/sfx.py` synthesises everything in the browser with Web Audio — no
audio files, no downloads, no licences, and it still works with the wifi off:

- a **camera shutter** on capture, so taking the photo feels like taking a photo
- a **drumroll into a fanfare** at the score reveal, scaled to the rank — S rank gets
  four notes and 2.6 seconds of applause; D rank gets a short warm chime

There is deliberately **no failure sound**. A low score gets the quiet chime, never a sad
trombone. Nobody should be publicly buzzed at with a queue behind them.

## Offline mode

The booth is cloud-first and falls back automatically — no restart, mid-session:

```
wifi OK    → OpenRouter  + Whisper + ElevenLabs/browser
wifi DEAD  → Ollama VLM  + Whisper + Piper
```

### Sizing this for a Lenovo T14s Gen 1 (8GB, integrated graphics)

Be realistic about what this machine can do offline. There is no CUDA, so everything
local is CPU-only, and Windows plus Streamlit plus a browser already claims a large
share of 8GB.

| Component | Offline viability |
|---|---|
| **Whisper STT** (`base`, int8) | **Good.** ~1-3s per utterance, ~300MB. Use this. |
| **Piper TTS** | **Excellent.** ~60MB, faster than real time. Best value here. |
| **Ollama vision** | **Weak.** A 3B VLM fits but takes ~30-90s per photo on CPU. |

So: offline **voice** is genuinely solid, offline **vision** is an emergency brake, not
a working mode. A 30-90s wait per visitor will kill a queue.

**For a real venue, a phone hotspot is a better primary fallback than a local VLM.**
Keep Ollama as the last resort for when both the venue wifi and mobile data are gone.

```powershell
ollama pull qwen2.5vl:3b     # ~2.5GB. Do NOT use a 7B on 8GB — it will swap.
# then download a Piper voice .onnx and set PIPER_VOICE in .env
```

A 3B model also recognises far fewer characters than the cloud, so expect more "I'm not
sure — who are you cosplaying?" and lean on the correction flow, which already re-rates
against whatever the visitor tells it.

## Debugging

- **`Analysis failed: No OpenRouter vision model accepted the request`** — read the
  per-model reasons printed underneath; they come straight from OpenRouter. The usual
  cause is a retired `:free` slug ("This model is unavailable for free… use this slug
  instead"), which the app now follows automatically. Run `python tools/check_models.py` for
  current availability and prices.
- **`OpenRouter has no credit for this key`** — the vision defaults are cheap paid
  models because OpenRouter retired most free vision slugs. Run `python tools/check_models.py`
  to see the balance, pin a cheaper or free slug with `OPENROUTER_MODEL`, or run offline
  with Ollama.
- **Edited a file under `aniwe/` and nothing changed?** Restart Streamlit. It reruns
  `app.py` on every interaction but keeps imported submodules cached.
- `ANIWE_FORCE_PERSONA=obi` pins one host instead of drawing at random
- The sidebar shows the session seed; pass it to `new_session(seed=...)` to reproduce
- Delete `.aniwe_state.json` to clear the anti-repeat history

## Layout

```
app.py              entry point — streamlit run app.py
requirements.txt
.env.example        copy to .env and fill in
aniwe/              the package: everything the booth needs to run
tools/              diagnostics, not needed at the booth
```

| File | Role |
|---|---|
| `app.py` | Streamlit UI and stage machine |
| `tools/check_models.py` | Lists the vision models your OpenRouter key can currently use |
| `tools/selfcheck.py` | Offline wiring test — no network, webcam, or model download |
| `tools/check_voices.py` | Lists the ElevenLabs voices your key can reach, per host |
| `aniwe/personas.py` | The cast — dataclass + roster |
| `aniwe/prompt.py` | Builds system prompts; holds safety rules and the rubric |
| `aniwe/session.py` | Persona draw, anti-repeat rotation, mood/quirk |
| `aniwe/vision.py` | `analyze_cosplay()` and `converse()`, OpenRouter or Ollama |
| `aniwe/stt.py` | Whisper transcription |
| `aniwe/tts.py` | ElevenLabs / Piper / browser voice, per-persona voice IDs, audio tags |
| `aniwe/sfx.py` | Web Audio shutter, drumroll, fanfare, applause — no asset files |
| `aniwe/backends.py` | Connectivity probing and cloud-failure cooldown |
| `aniwe/lines.py` | Persona-flavoured connective dialogue |
| `aniwe/secrets.py` | Loads keys from `API/` or the environment, never from source |

## Next milestone

Animated avatar rendering (currently kaomoji), then Phase 2 hardware:
ESP32-S3-Korvo-2 with pi-cam and an I2S mic array.
