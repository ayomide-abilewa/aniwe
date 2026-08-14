/* Voice in and voice out.
 *
 * In: the microphone stays open for the whole session and a voice-activity detector
 * decides what is an utterance. There is no push-to-talk button because there are no
 * buttons — which means the VAD has to be right about a convention hall rather than
 * about a quiet room.
 *
 * Out: whatever audio the server sends, played through an AnalyserNode so the mouth
 * moves to the actual waveform. That is the difference between lip sync and a mouth
 * flapping on a timer.
 */

// Speech has to clear the room by this much before it counts. Measured against a
// live noise floor rather than a fixed number: the same threshold cannot work in a
// quiet office and next to a convention sound system.
const SPEECH_OVER_FLOOR = 2.65;
const MIN_SPEECH_MS = 180;      // accept short answers such as "the hair" or "yes"
const SILENCE_TO_END_MS = 1000; // finish about one second after the visitor stops
const MAX_UTTERANCE_MS = 20000; // enough room for a natural answer in a noisy hall
const CALIBRATE_MS = 900;
// Recording now starts on the first speech-shaped frame. Previously we waited 140ms
// before creating MediaRecorder, which threw away the first consonant or whole first
// word of short replies. MIN_SPEECH_MS still rejects clicks after they are captured.

export class VoiceIn {
  constructor({ onUtterance, onLevel, onState }) {
    this.onUtterance = onUtterance;
    this.onLevel = onLevel || (() => {});
    this.onState = onState || (() => {});
    this.stream = null;
    this.ctx = null;
    this.recorder = null;
    this.armed = false;      // allowed to listen at all
    this.speaking = false;   // currently capturing an utterance
    this.floor = 0.012;
    this.chunks = [];
    this.startedAt = 0;
    this.quietSince = 0;
    this.candidateSince = 0;
    this.calibrating = 0;
    this.calibrationSum = 0;
    this.calibrationCount = 0;
    this.muted = false;
    this.ignoreUntil = 0;
  }

  async init() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        // The browser's own processing is doing most of the hard work here. Left
        // off, the host's own voice through the laptop speakers gets transcribed
        // back as visitor speech and the booth talks to itself.
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    const source = this.ctx.createMediaStreamSource(this.stream);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 1024;
    this.analyser.smoothingTimeConstant = 0.4;
    source.connect(this.analyser);
    this.buffer = new Float32Array(this.analyser.fftSize);

    this.mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']
      .find((type) => window.MediaRecorder && MediaRecorder.isTypeSupported(type)) || '';

    this.calibrating = performance.now() + CALIBRATE_MS;
    this.tick();
    return true;
  }

  level() {
    this.analyser.getFloatTimeDomainData(this.buffer);
    let sum = 0;
    for (let i = 0; i < this.buffer.length; i++) sum += this.buffer[i] * this.buffer[i];
    return Math.sqrt(sum / this.buffer.length);
  }

  /** Listening is only allowed between the host's lines. */
  arm() {
    this.armed = true;
    // Give echo cancellation time to flush the host's final syllable. Without this,
    // “Did I get it right?” can answer itself from the laptop speaker.
    // A full 1.2s lockout made a natural, immediate answer disappear. Browser echo
    // cancellation only needs a short tail-flush here.
    this.ignoreUntil = performance.now() + 350;
    this.onState('listening');
  }

  /** Called before the host speaks. Anything half-captured is dropped, not sent —
   *  a fragment cut off by the host starting to talk transcribes as nonsense. */
  disarm() {
    this.armed = false;
    if (this.speaking) this.abort();
    this.onState('idle');
  }

  tick() {
    requestAnimationFrame(() => this.tick());
    if (!this.analyser) return;

    const rms = this.level();
    this.onLevel(Math.min(1, rms * 9));
    const now = performance.now();

    if (now < this.calibrating) {
      // Learn the room while the greeting plays. Whatever is in the room now is the
      // floor, whether that is air conditioning or a crowd.
      this.calibrationSum += rms;
      this.calibrationCount++;
      return;
    }
    if (this.calibrationCount) {
      // The greeting plays during startup. Echo cancellation removes most of it,
      // but not all; cap calibration so the host's own speaker cannot make a real
      // visitor too quiet to detect for the rest of the session.
      this.floor = Math.max(0.005, Math.min(0.025, this.calibrationSum / this.calibrationCount));
      this.calibrationCount = 0;
      this.onState(this.armed ? 'listening' : 'idle');
    }

    if (!this.armed || this.muted || now < this.ignoreUntil) return;
    const threshold = Math.max(0.011, this.floor * SPEECH_OVER_FLOOR);

    if (!this.speaking) {
      if (rms > threshold) {
        this.candidateSince = 0;
        this.begin(now);
      } else {
        this.candidateSince = 0;
        // Track the room slowly while nobody is talking, so a hall that gets louder
        // through the day does not gradually turn into a permanent false trigger.
        this.floor = this.floor * 0.995 + rms * 0.005;
      }
      return;
    }

    if (rms > threshold * 0.72) this.quietSince = now;
    const spoken = now - this.startedAt;
    if (spoken > MAX_UTTERANCE_MS) return this.end(spoken);
    if (now - this.quietSince > SILENCE_TO_END_MS) {
      if (spoken - SILENCE_TO_END_MS < MIN_SPEECH_MS) return this.abort();
      return this.end(spoken);
    }
  }

  begin(now) {
    if (!window.MediaRecorder) return;
    this.speaking = true;
    this.startedAt = now;
    this.quietSince = now;
    this.chunks = [];
    try {
      this.recorder = new MediaRecorder(this.stream, this.mime ? { mimeType: this.mime } : undefined);
      this.recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) this.chunks.push(event.data);
      };
      this.recorder.start();
      this.onState('hearing');
    } catch {
      this.speaking = false;
    }
  }

  abort() {
    this.speaking = false;
    try { if (this.recorder && this.recorder.state !== 'inactive') this.recorder.stop(); } catch {}
    this.recorder = null;
    this.chunks = [];
    if (this.armed) this.onState('listening');
  }

  end() {
    if (!this.recorder) { this.speaking = false; return; }
    const recorder = this.recorder;
    this.speaking = false;
    this.recorder = null;
    // Stop listening while we transcribe. Without this the visitor's next sentence
    // starts recording before the host has answered the first one.
    this.armed = false;
    this.onState('thinking');
    recorder.onstop = () => {
      const blob = new Blob(this.chunks, { type: this.mime || 'audio/webm' });
      this.chunks = [];
      if (blob.size > 1200) this.onUtterance(blob);
      else this.onState('listening');
    };
    try { recorder.stop(); } catch { this.onState('listening'); }
  }

  close() {
    this.armed = false;
    if (this.stream) this.stream.getTracks().forEach((track) => track.stop());
    if (this.ctx) this.ctx.close().catch(() => {});
    this.analyser = null;
  }
}

/* --- Voice out ------------------------------------------------------------- */

export class VoiceOut {
  constructor(face) {
    this.face = face;
    this.ctx = null;
    this.current = null;
    this.stopped = false;
    // Names this host would like, best first. Set per session from the payload.
    this.prefer = [];
    this.voiceRate = 1;
    this.voicePitch = 1.1;
  }

  /** Adopt a host's voice for the session. */
  setVoice(voice) {
    if (!voice) return;
    this.prefer = voice.prefer || [];
    this.voiceRate = voice.rate || 1;
    this.voicePitch = voice.pitch || 1.1;
    this.chosen = null;   // re-pick on the next line
  }

  /** The best installed voice for this host.
   *
   * Every host used to land on the same regex, so ten characters came out of one
   * throat — a tsundere and a brooding villain identical but for pitch. The
   * preference list is per persona and ordered, and it falls through to whatever
   * English voice exists rather than to nothing.
   *
   * getVoices() is empty until the engine has loaded, which is why the result is
   * only cached once it is non-empty.
   */
  pickVoice() {
    if (this.chosen) return this.chosen;
    const voices = window.speechSynthesis.getVoices();
    if (!voices.length) return null;
    // Nigerian English must win over a familiar American name. Edge can expose an
    // en-NG voice whose display name differs across Windows versions.
    const nigerian = voices.find((v) => /^en[-_]NG$/i.test(v.lang));
    for (const wanted of this.prefer) {
      const match = voices.find((v) => v.name.toLowerCase().includes(wanted.toLowerCase()));
      if (match && /^en[-_]NG$/i.test(match.lang)) return this.settle(match, voices);
    }
    if (nigerian) return this.settle(nigerian, voices);
    for (const wanted of this.prefer) {
      const match = voices.find((v) => v.name.toLowerCase().includes(wanted.toLowerCase()));
      if (match) return this.settle(match, voices);
    }
    return this.settle(voices.find((v) => /^en/i.test(v.lang)) || voices[0] || null, voices);
  }

  /** Cache the pick and say so, once per host.
   *
   * A bare Windows install has two voices, so ten hosts collapse onto David and Zira
   * and only rate and pitch tell them apart. Edge with a network offers the rest.
   * That is the difference between ten voices and two, and it is invisible from the
   * outside — so it goes in the console where it can be read off.
   */
  settle(voice, voices) {
    this.chosen = voice;
    if (voice) {
      console.info(
        `[aniwe] voice: ${voice.name}, ${voice.lang} (asked for ${this.prefer[0] || 'anything'}; `
        + `${voices.length} available)`,
      );
    }
    return voice;
  }

  ensureContext() {
    if (!this.ctx) this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (this.ctx.state === 'suspended') this.ctx.resume();
    return this.ctx;
  }

  stop() {
    this.stopped = true;
    if (this.current) {
      try { this.current.pause(); } catch {}
      this.current = null;
    }
    try { window.speechSynthesis.cancel(); } catch {}
    this.face.setSpeaking(false);
  }

  /** Speak one line and resolve when the mouth stops moving. */
  async say(line) {
    this.stopped = false;
    if (!line || !line.text) return;
    this.face.applyEmotion(line.emotion || 'neutral');
    this.face.setSpeaking(true);
    try {
      if (line.audio) await this.playAudio(line);
      else await this.playBrowser(line);
    } finally {
      this.face.setSpeaking(false);
    }
  }

  playAudio(line) {
    return new Promise((resolve) => {
      const ctx = this.ensureContext();
      const audio = new Audio(`data:${line.format};base64,${line.audio}`);
      audio.crossOrigin = 'anonymous';
      this.current = audio;

      let analyser = null;
      let data = null;
      try {
        // The analyser is what makes this real lip sync: the mouth is driven by the
        // waveform the visitor is hearing, sample for sample.
        const source = ctx.createMediaElementSource(audio);
        analyser = ctx.createAnalyser();
        analyser.fftSize = 512;
        analyser.smoothingTimeConstant = 0.55;
        source.connect(analyser);
        analyser.connect(ctx.destination);
        data = new Float32Array(analyser.fftSize);
      } catch {
        // Safari refuses createMediaElementSource on a data URL. Fall back to the
        // timeline, which is why the server sends one with every line.
        this.face.playTimeline(line.visemes, line.duration);
      }

      let raf = 0;
      const pump = () => {
        if (!analyser || this.stopped) return;
        analyser.getFloatTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
        // x6 because speech RMS sits around 0.1-0.2 and a mouth that only opens a
        // fifth of the way looks like mumbling.
        this.face.setAmplitude(Math.min(1, Math.sqrt(sum / data.length) * 6));
        raf = requestAnimationFrame(pump);
      };

      const done = () => {
        cancelAnimationFrame(raf);
        this.face.setAmplitude(0);
        this.current = null;
        resolve();
      };
      audio.onended = done;
      audio.onerror = done;
      audio.onloadedmetadata = () => {
        // MP3 duration is only knowable here. Correct the timeline with the real
        // length so the fallback path stays in sync too.
        if (Number.isFinite(audio.duration) && audio.duration > 0 && !analyser) {
          this.face.playTimeline(line.visemes, audio.duration);
        }
      };
      audio.play().then(() => { if (analyser) pump(); }).catch(() => {
        // Autoplay blocked. The timeline still runs, so the face performs the line
        // even when the tab refuses to make noise.
        this.face.playTimeline(line.visemes, line.duration);
        setTimeout(done, line.duration * 1000);
      });
    });
  }

  /** Split a long line into speakable chunks on sentence boundaries.
   *
   * Windows SAPI, driven through Edge or Chrome, silently drops utterances past
   * roughly 200 characters — no error, no `end` event, just nothing spoken while the
   * caption sits there. The verdict is the longest line in the session at around 400
   * characters, so the single most important thing the booth says was the line most
   * likely to be swallowed.
   *
   * Splitting on sentence ends rather than a hard character count keeps the pauses
   * where the punctuation already put them, so a chunked line still sounds like one
   * sentence after another instead of a line cut in half mid-clause.
   */
  chunk(text, limit = 180) {
    const sentences = String(text).match(/[^.!?…]+[.!?…]+[\s]*|[^.!?…]+$/g) || [text];
    const out = [];
    let held = '';
    const flush = () => { if (held.trim()) out.push(held.trim()); held = ''; };
    for (const sentence of sentences) {
      if ((held + sentence).length > limit && held) flush();
      if (sentence.length <= limit) {
        held += sentence;
        continue;
      }
      for (const piece of this.splitLong(sentence, limit)) {
        if ((held + piece).length > limit && held) flush();
        held += piece + ' ';
      }
    }
    flush();
    return out;
  }

  /** Break one over-long sentence into pieces that will actually be spoken.
   *
   * Commas first, then word boundaries, then a hard cut. A visitor talking about
   * their build runs on for a paragraph without ever reaching a full stop, and a
   * sentence with no comma in it used to come back from `chunk` at its original
   * length — straight back over the limit this all exists to stay under.
   */
  splitLong(sentence, limit) {
    const pieces = [];
    for (const clause of sentence.split(/(?<=,)\s+/)) {
      if (clause.length <= limit) {
        pieces.push(clause);
        continue;
      }
      let held = '';
      for (const word of clause.split(/\s+/)) {
        if ((held + word).length > limit && held) { pieces.push(held.trim()); held = ''; }
        // One word past the limit is not speech — a URL, or a keysmash. Cut it and
        // let it sound wrong rather than drop it and leave a hole.
        if (word.length > limit) {
          for (let i = 0; i < word.length; i += limit) pieces.push(word.slice(i, i + limit));
          continue;
        }
        held += word + ' ';
      }
      if (held.trim()) pieces.push(held.trim());
    }
    return pieces;
  }

  playBrowser(line) {
    const spoken = this.pronounce(line.speech || line.text);
    if (!window.speechSynthesis) {
      this.face.playTimeline(line.visemes, line.duration);
      return new Promise((resolve) => setTimeout(resolve, line.duration * 1000));
    }
    // The mouth runs for the whole line, not per chunk: speechSynthesis exposes no
    // audio to analyse, and restarting the timeline on every chunk would reset the
    // face mid-sentence.
    this.face.playTimeline(line.visemes, line.duration);
    return this.speakChunks(this.chunk(spoken), line);
  }

  pronounce(text) {
    const words = [
      [/\bwey\b/gi, 'way'],
      [/\bsheybi\b/gi, 'shay-bee'],
      [/\babeg\b/gi, 'ah-beg'], [/\bsugoi\b/gi, 'soo-goy'],
      [/\byabai\b/gi, 'yah-bye'], [/\bnani\b/gi, 'nah-nee'],
      [/\bdaijoubu\b/gi, 'dye-joh-boo'], [/\bkawaii\b/gi, 'kah-wah-ee'],
      [/\bikuzo\b/gi, 'ee-koo-zoh'],
    ];
    return words.reduce((spoken, [pattern, replacement]) => (
      spoken.replace(pattern, replacement)
    ), text);
  }

  /** Speak chunks strictly one after another, resolving when the last one ends.
   *
   * Sequential rather than queued-up-front on purpose. `speechSynthesis` keeps its
   * own queue, but `stop()` calls `cancel()`, which empties it — so a barge-in in
   * the middle of a verdict would leave the remaining chunks silently discarded
   * while this promise waited on an `end` event that never comes.
   */
  async speakChunks(chunks, line) {
    for (const piece of chunks) {
      if (this.stopped) return;
      await this.speakOne(piece, line);
    }
  }

  speakOne(text, line) {
    return new Promise((resolve) => {
      const utterance = new SpeechSynthesisUtterance(text);
      const voice = this.pickVoice();
      if (voice) utterance.voice = voice;
      utterance.rate = line.rate || this.voiceRate;
      utterance.pitch = line.pitch || this.voicePitch;

      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        clearTimeout(guard);
        resolve();
      };
      utterance.onend = done;
      utterance.onerror = done;

      // Chrome and Edge both stall a queued utterance if a `cancel()` lands in the
      // same tick as the `speak()`. `stop()` owns cancelling; this must not, or the
      // second chunk of every line kills the first.
      window.speechSynthesis.speak(utterance);

      // A dropped chunk costs a pause, never the rest of the line. Sized off this
      // chunk rather than the whole line: 200 characters at ~14 a second, floored
      // so a two-word chunk still gets a fair hearing.
      const seconds = Math.max(2.5, (text.length / 14) / (line.rate || this.voiceRate) + 1.5);
      const guard = setTimeout(done, seconds * 1000);
    });
  }
}
