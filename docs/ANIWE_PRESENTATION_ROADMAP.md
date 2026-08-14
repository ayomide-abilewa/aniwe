# AniWe Interactive Cosplay Host — Presentation Roadmap

## Slide 1 — The idea

An interactive Nigerian anime host that welcomes convention visitors, holds a short
conversation, sees their cosplay, recognises the character, gives a fair visual rating,
and continues chatting in English, Nigerian Pidgin, and short Japanese expressions.

Suggested headline: **“From photo booth to character encounter.”**

## Slide 2 — The problem

- Ordinary photo booths are passive: take a picture, show a frame, finish.
- Generic AI assistants feel like customer support and break convention immersion.
- Long rating speeches create queues and make visitors uncomfortable.
- Loading screens expose the technology instead of sustaining the performance.

## Slide 3 — The visitor journey

1. Obi or Amara welcomes the visitor.
2. The host asks one light question: why they came, how AniWe is going, or their
   favourite character.
3. The visitor takes or uploads a photo.
4. The host shows a silent thinking animation while inspecting the image.
5. A natural “the details just clicked” transition leads into the character guess.
6. The visitor confirms or corrects the guess.
7. The full scorecard appears, while the host says only the best feature, the main
   improvement, and one useful suggestion.
8. Two short post-rating exchanges follow; an engaged visitor can continue briefly.

## Slide 4 — What makes it notable

- Two original Nigerian hosts rather than imported or generic assistant identities.
- Natural code-switching: Nigerian English carries meaning, Pidgin adds warmth and
  humour, and Japanese is used sparingly for anime flavour.
- The subtitle and speech use exactly the same words.
- Lip-sync, blinking, gaze, listening, emotion, and speaking states run in real time.
- The character identifies cosplay from visual evidence and asks for confirmation
  before presenting its verdict.
- The scorecard remains detailed, but the spoken result stays short enough for a queue.
- Local speech recognition keeps visitor audio on the booth machine.
- ElevenLabs speech has a browser-voice fallback, so a voice outage does not end the demo.

## Slide 5 — How it works

**Input:** microphone transcript plus camera/uploaded image.

**Understanding:** stage-aware conversation logic separates greeting, photography,
recognition confirmation, rating, and closing. A vision model returns a named character,
seven evidence-based categories, concise reasons, a compliment, and one suggestion.

**Performance:** Obi or Amara rewrites the experience through a controlled persona,
then ElevenLabs produces expressive speech while the browser drives lip-sync and facial
animation.

**Interface:** the visitor sees the animated host, the exact words heard and spoken,
the camera only when needed, and a persistent visual scorecard after the verdict.

## Slide 6 — Responsible design

- Judge the costume, never the visitor’s body, beauty, gender, ethnicity, or skin.
- Anyone can cosplay any character; recognition uses costume evidence only.
- Ask before taking a photograph and visibly announce the shutter.
- Let the visitor correct an incorrect character guess.
- Reject corrupt, blank, tiny, or oversized images before spending a vision request.
- Keep technical errors in operator diagnostics, not in the character’s dialogue.

## Slide 7 — Reliability engineering

- Session isolation prevents a stale browser tab from controlling another visitor.
- Camera and uploaded-photo flows are independent; an upload failure cannot reopen
  or auto-fire the webcam.
- Recent-line memory reduces repeated greetings, jokes, and questions.
- Hard conversation caps protect queue time while allowing interested visitors to continue.
- The current automated suite covers dialogue, prompts, camera validation, intents,
  speech handling, vision normalisation, and session behaviour.

## Slide 8 — Current limitations and improvements

- Audition and lock dedicated Nigerian male and female ElevenLabs voices.
- Test recognition on a larger, consented dataset of African cosplay photography,
  including alternate costumes, partial builds, crowded backgrounds, and difficult lighting.
- Measure character-recognition accuracy, rating consistency, response latency, queue
  duration, correction rate, visitor laughter/engagement, and speech-recognition success.
- Replace browser-generated analysis bridges with cached ElevenLabs clips for perfectly
  consistent character voices during long model calls.
- Add operator controls for quiet mode, queue mode, accessibility captions, and instant retry.
- Conduct accessibility, privacy, safeguarding, and venue-noise testing before deployment.

## Slide 9 — 2027 physical robot roadmap

### Phase 1: screen-based physical kiosk

- Large portrait display, directional microphone, camera, speakers, status lighting,
  rugged mini-PC, and operator emergency stop.
- Keep the present animated face and software; validate hundreds of real interactions.

### Phase 2: animatronic host bust

- Add safe low-force neck pan/tilt, eye or screen gaze, LED expression lighting, and
  simple arm gestures.
- Map the existing `listening`, `thinking`, `speaking`, and emotion states to robot motion.
- Use pre-approved motion envelopes, current sensing, limit switches, and a physical E-stop.

### Phase 3: mobile convention robot

- Only after stationary safety testing: obstacle detection, mapped operating zone,
  supervised navigation, battery monitoring, remote operator takeover, and automatic
  safe-stop behaviour.
- Keep image analysis and dialogue separate from motor control: AI may request a gesture,
  but a deterministic safety controller decides whether movement is allowed.

## Slide 10 — Proposed timeline

- **Now–3 months:** final voices, brand polish, latency tests, real-event usability pilot.
- **3–6 months:** evaluation dataset, analytics dashboard, accessibility and privacy review.
- **6–9 months:** physical kiosk prototype and venue stress testing.
- **9–12 months:** stationary animatronic bust with safe gesture library.
- **12–18 months:** supervised robot pilot, only after documented safety acceptance.

## Slide 11 — Demo proof points

Show a 60–90 second recording containing:

- A different greeting from Obi and Amara.
- A Nigerian English/Pidgin/Japanese exchange that remains easy to understand.
- Uploading a photograph without the webcam reopening.
- Continuous character speech during image analysis with no loading screen.
- A correct guess, a correction path, and the short spoken rating beside the full scorecard.
- The same captioned words matching the audio and animated mouth.

## Slide 12 — Closing vision

**“AniWe is not only displaying African anime culture; it is building characters that
can welcome, understand, and celebrate the community in its own voice.”**

End with the 2027 direction: the software personality already exists; the next step is
giving it a safe, expressive physical body.
