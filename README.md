# Aniwe

Voice-interactive anime cosplay host for **Aniwe Project Nigeria**. A visitor talks to
the booth, shows their cosplay, and gets a character guess, a scored breakdown, and a
short in-character conversation.

## Quick navigation

- [What the booth does](#the-face)
- [How to run it locally](#run-locally)
- [Voice setup](#voice)
- [Tests](#tests)
- [Troubleshooting](#debugging)
- [Project layout](#layout)
- [Presentation roadmap](docs/ANIWE_PRESENTATION_ROADMAP.md)
- Character references: [Amara](web/concepts/amara-2d-depth-reference.png) and
  [Obi](web/concepts/obi-2d-depth-reference.png)

> This is a Python-backed application, not a static GitHub Pages site. Keep API keys
> in `.env` or `API/`; both are excluded from Git.

## The face

The whole site is a face. It blinks, its eyes track you around the booth, and its mouth
moves in time with what it is actually saying — driven by the waveform the visitor
hears, with a spelling-derived viseme timeline as the fallback for the paths where the
browser will not hand over the audio. Each of the two hosts gets its own face: different
hair silhouette, eye shape, accessory, mouth, palette, and its own resting expression, because a
persona swap the visitor cannot see is not a persona swap.

The booth carries the Obafemi Awolowo University mark in the top-right corner. The
logo is stored locally in `web/oau-logo.png`, so venue wifi cannot make the branding
disappear during a demo.

Expression follows the dialogue rather than being scripted — the emotion is inferred
from the line, so a compliment lands differently from a verdict. Every value eases
frame-rate-independently, so the face behaves the same on a 60Hz laptop and a 120Hz
tablet.

Interaction is **spoken**. The booth listens continuously against a live-calibrated
noise floor, decides what a sentence meant from the stage it is in, and replies. There
are three operator controls in the experience — Start, Next person, and End demo. The
visitor never touches the laptop. The camera opens during the greeting and takes the
photo automatically after their first answer; uploading remains an operator fallback
when no camera is available.

## What makes it feel different every time

The booth has **two original Nigerian hosts**: Obi, a Naija anime hype-man, and Amara,
a sharp-witted Naija anime heroine. Both speak Nigerian English, switch naturally into
Pidgin for warmth and punchlines, and use short Japanese anime reactions where they fit.
Each session also draws a **mood** and a **quirk**, giving 100 combinations before the
model's own variation.

Recent hosts are remembered in `.aniwe_state.json` and excluded from the next draw, so
two visitors in the same queue are **guaranteed** different characters.

There are no canned waiting lines. The booth stays quiet during image analysis, then
returns directly to the character guess, confirmation, rating, and short conversation.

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
python -m pip install -r requirements.lock.txt
# Either put keys in .env, or use these local files (already git-ignored):
#   API/openrouter.txt
#   API/elevenlab.txt
python serve.py
```

Then open **http://localhost:8000** and choose **Automatic camera** or
**Upload a photo**. The first press grants the browser access to audio and camera; the
automatic mode waits for a live frame and takes the picture itself.

`python serve.py --host 0.0.0.0` makes it reachable from a phone on the same wifi, with
one catch: microphones and cameras need a **secure context**. `localhost` counts as one,
so the laptop running the booth is fine; another device on the LAN is not, and will
silently refuse to hand over the mic. For a tablet at the stand, put it behind a TLS
terminator, or run uvicorn directly with `--ssl-certfile`/`--ssl-keyfile`.

`streamlit run app.py` still works and is kept as a fallback: it is the same engine
underneath, minus the face, the voice loop, and the live camera. If the front end
misbehaves ten minutes before a demo, that is the thing to fall back to.

Install from `requirements.lock.txt` — exact versions, known to run the booth. Use
`requirements.txt` (version ranges) only when you deliberately want newer packages, and
re-freeze the lock afterwards. A pre-event `pip install` that quietly pulls a new
Streamlit is not a discovery you want to make with the doors open.

Copy `.env.example` to `.env` to configure. Everything has a working default except
`OPENROUTER_API_KEY`.

**If pip hangs or resets on `files.pythonhosted.org`,** that is your ISP blocking PyPI's
CDN, not a broken project — `pypi.org` resolves while the file host is reset. Install
through a mirror that serves wheels itself:

```powershell
python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.lock.txt
```

This is another reason to keep the lockfile current: the machine that already has the
packages is the one you want to take to the venue.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

The tests are deliberately **offline**: no network, no model downloads,
no camera, and the anti-repeat state file is redirected to a temp dir so a test run can
never reshuffle the rotation the booth is relying on. That means the suite is usable on
the venue laptop, on venue wifi, five minutes before doors.

What it covers is what fails badly in public: `_normalize` repairing a model's
half-written JSON, `_trim` keeping a spoken line short enough for a queue, the persona
rotation, the rank boundaries, and the OpenRouter fallback chain with `requests` faked
out. `tools/selfcheck.py` still exists and is complementary — it is a wiring check across
real module boundaries, not a unit suite.

## Voice

**Input** is continuous browser microphone capture routed to local `faster-whisper`.
The browser applies echo cancellation and noise suppression, while a calibrated
voice-activity detector separates visitor speech from room noise. It runs offline and
defaults to the `base` model in int8 (~1-3s per utterance on a CPU-only laptop).

**Output** has three tiers, each degrading to the next on failure:

| `TTS_PROVIDER` | Needs | Quality |
|---|---|---|
| `elevenlabs` | API key + internet | Best |
| `piper` | `PIPER_VOICE` .onnx path | Good, fully offline |
| `browser` | nothing | Robotic but never fails |

ElevenLabs is the intended main voice. If it sounds like a robot, confirm
`TTS_PROVIDER=elevenlabs`, check the ElevenLabs key and voice IDs, then restart. The
browser voice is only the emergency fallback when the paid service cannot respond.

Obi and Amara each use a separate **Nigerian ElevenLabs voice**, so they sound like two
people rather than one voice doing accents. Run `python tools/check_voices.py` after
adding their voice IDs; any voice the account cannot reach falls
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

### Five-minute booth check

Before people arrive, run these with the laptop plugged in:

```powershell
.\.venv\Scripts\python.exe tools\selfcheck.py
.\.venv\Scripts\python.exe serve.py
```

Open `http://localhost:8000`, allow camera and microphone once, and complete one test
visitor. Confirm the camera takes the picture without a visitor click, the mouth moves
with both premium and fallback speech, **End demo** returns to Start, and **Start next
person** changes the host. Keep the browser console open on the operator side for
backend details; visitors only see in-character recovery lines.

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
- `ANIWE_FORCE_PERSONA=obi` or `ANIWE_FORCE_PERSONA=amara` pins one host
- The sidebar shows the session seed; `new_session(seed=...)` reproduces that session
  in full — persona, mood, quirk, greeting, and the catchphrases and expressions the
  host picks along the way, since every draw runs through the session's own generator.
  Replaying a seed deliberately does **not** write to the anti-repeat history, so
  investigating one visitor cannot change which host the next visitor gets.
- Delete `.aniwe_state.json` to clear the anti-repeat history

## Layout

```
serve.py            entry point — python serve.py
app.py              the older Streamlit UI, kept as a fallback
web/                the front end: one page, one face
docs/               presentation notes and project documentation
requirements.txt        version ranges, for a deliberate upgrade
requirements.lock.txt   exact pins — install from this at the booth
requirements-dev.txt    pytest and ruff; not needed to run the booth
pyproject.toml      pytest and ruff config
.env.example        copy to .env and fill in
aniwe/              the package: everything the booth needs to run
tests/              offline unit tests — no network, no models, no camera
tools/              diagnostics, not needed at the booth
```

| File | Role |
|---|---|
| `serve.py` | Starts the booth on localhost |
| `app.py` | Streamlit UI and stage machine — fallback only |
| `web/index.html` | The page. A face, and overlays that leave when they are done |
| `web/face.js` | SVG face renderer — blink, gaze, expression easing, visemes |
| `web/voice.js` | Mic capture with voice-activity detection, and audio playback |
| `web/app.js` | Session controller: one input funnel, three buttons |
| `tools/check_models.py` | Lists the vision models your OpenRouter key can currently use |
| `tools/selfcheck.py` | Offline wiring test — no network, webcam, or model download |
| `tools/check_voices.py` | Lists the ElevenLabs voices your key can reach, per host |
| `aniwe/server.py` | Starlette JSON API — the stage machine the browser drives |
| `aniwe/faces.py` | Per-persona face geometry and the expression presets |
| `aniwe/visemes.py` | Text to a mouth-shape timeline, for lip sync |
| `aniwe/intents.py` | Reads intent out of a spoken sentence, now that buttons are gone |
| `aniwe/personas.py` | The cast — dataclass + roster |
| `aniwe/prompt.py` | Builds system prompts; holds safety rules and the rubric |
| `aniwe/session.py` | Persona draw, anti-repeat rotation, mood/quirk |
| `aniwe/vision.py` | `analyze_cosplay()` and `converse()`, OpenRouter or Ollama |
| `aniwe/stt.py` | Whisper transcription |
| `aniwe/tts.py` | ElevenLabs / Piper / browser voice, per-persona voice IDs, audio tags |
| `aniwe/sfx.py` | Web Audio shutter, drumroll, fanfare, applause — Streamlit path only |
| `aniwe/backends.py` | Connectivity probing and cloud-failure cooldown |
| `aniwe/lines.py` | Persona-flavoured connective dialogue |
| `aniwe/secrets.py` | Loads `.env` and keys from `API/`, never from source |

## Next milestone

Phase 2 hardware: ESP32-S3-Korvo-2 with pi-cam and an I2S mic array.
