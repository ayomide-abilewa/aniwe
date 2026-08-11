/* The session controller.
 *
 * Streamlit reruns a whole script per interaction; this holds one continuous process
 * for the life of the page, which is what lets the face keep its own animation state
 * across turns.
 *
 * There are three buttons in the entire booth — start, restart, stop — plus the photo
 * controls, which are the one place a browser genuinely requires a click (a file
 * picker cannot be opened without a user gesture, by design). Everything else is
 * spoken. Anything the visitor says goes to one endpoint, and the server decides what
 * it meant based on the stage; this file never branches on intent.
 */

import { FaceRenderer } from './face.js';
import { VoiceIn, VoiceOut } from './voice.js';

// Expression presets. Mirrors EXPRESSIONS in aniwe/faces.py — kept here rather than
// fetched so the face can animate before the first request comes back.
const EXPRESSIONS = {
  neutral:   { eye: 1.00, squint: 0.00, brow: 0,   lift: 0.0, mouth: 0.16, curve: 0.10, glow: 1.00, bob: 1.00, tilt: 0 },
  happy:     { eye: 0.86, squint: 0.34, brow: 4,   lift: 0.1, mouth: 0.30, curve: 0.95, glow: 1.18, bob: 1.25, tilt: -2 },
  excited:   { eye: 1.26, squint: 0.00, brow: 12,  lift: 0.2, mouth: 0.62, curve: 0.85, glow: 1.45, bob: 1.90, tilt: 3 },
  thinking:  { eye: 0.74, squint: 0.16, brow: -6,  lift: 0.5, mouth: 0.10, curve: -0.15, glow: 0.86, bob: 0.70, tilt: -7 },
  listening: { eye: 1.10, squint: 0.00, brow: 6,   lift: 0.3, mouth: 0.12, curve: 0.35, glow: 1.10, bob: 0.90, tilt: 5 },
  surprised: { eye: 1.45, squint: 0.00, brow: 16,  lift: 0.6, mouth: 0.70, curve: 0.05, glow: 1.30, bob: 1.40, tilt: 0 },
  tender:    { eye: 0.80, squint: 0.30, brow: 8,   lift: 0.7, mouth: 0.22, curve: 0.70, glow: 1.05, bob: 0.80, tilt: -4 },
  smug:      { eye: 0.66, squint: 0.42, brow: -8,  lift: 0.0, mouth: 0.18, curve: 0.60, glow: 1.06, bob: 0.85, tilt: 6 },
  sleepy:    { eye: 0.40, squint: 0.20, brow: -3,  lift: 0.2, mouth: 0.14, curve: 0.20, glow: 0.72, bob: 0.45, tilt: -9 },
  annoyed:   { eye: 0.78, squint: 0.30, brow: -14, lift: 0.0, mouth: 0.20, curve: -0.55, glow: 0.92, bob: 1.05, tilt: -3 },
  glitch:    { eye: 1.15, squint: 0.10, brow: 9,   lift: 0.3, mouth: 0.45, curve: 0.40, glow: 1.35, bob: 1.60, tilt: 4 },
};

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export class Booth {
  constructor() {
    this.session = '';
    this.stage = 'idle';
    this.thinkingLines = [];
    this.photoBlob = null;
    this.cameraStream = null;
    this.busy = false;
    this.thinkingTimer = 0;
    this.pointerBound = false;

    this.face = new FaceRenderer($('face'));
    this.voiceOut = new VoiceOut(this.face);
    this.voiceIn = null;

    $('startBtn').addEventListener('click', () => this.start());
    $('restartBtn').addEventListener('click', () => this.restart());
    $('stopBtn').addEventListener('click', () => this.stop());
    $('uploadBtn').addEventListener('click', () => $('fileInput').click());
    $('shootBtn').addEventListener('click', () => this.takeTheShot());
    $('fileInput').addEventListener('change', (event) => {
      const file = event.target.files[0];
      if (file) this.useFile(file);
      event.target.value = '';
    });
    // Typed input is the operator's safety net for when the mic is unusable. It is
    // hidden until something has actually gone wrong with voice.
    $('typedInput').addEventListener('keydown', (event) => {
      if (event.key === 'Enter' && event.target.value.trim()) {
        const text = event.target.value.trim();
        event.target.value = '';
        this.submit({ text });
      }
    });

    this.health();
  }

  /* --- Plumbing ------------------------------------------------------------ */

  async post(path, body, timeoutMs = 90000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(`/api/${path}`, {
        method: 'POST',
        headers: this.session ? { 'x-aniwe-session': this.session } : {},
        body: body || undefined,
        signal: controller.signal,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok && !data.say) throw new Error(data.error || `HTTP ${response.status}`);
      return data;
    } finally {
      clearTimeout(timer);
    }
  }

  async health() {
    try {
      const info = await fetch('/api/health').then((r) => r.json());
      $('diag').textContent = `${info.vision} · ${info.voice_out} · ${info.voice_in}`;
    } catch {
      $('diag').textContent = 'server unreachable';
    }
  }

  toast(message, bad = false) {
    const node = $('toast');
    node.textContent = message;
    node.classList.toggle('bad', bad);
    node.classList.add('show');
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => node.classList.remove('show'), bad ? 7000 : 4000);
  }

  setPanel(name) {
    // Panels are the only chrome. Exactly one is visible at a time, and "none" is a
    // valid state — during a spoken line the face should be the only thing on screen.
    for (const panel of document.querySelectorAll('.panel')) {
      panel.classList.toggle('on', panel.dataset.panel === name);
    }
  }

  setMic(state) {
    $('mic').dataset.state = state;
    $('micLabel').textContent = {
      idle: '', listening: 'listening', hearing: 'hearing you',
      thinking: 'thinking', off: 'mic off',
    }[state] || '';
    if (state === 'listening') this.face.setListening(true);
    if (state === 'idle' || state === 'off') this.face.setListening(false);
  }

  /* --- Speech -------------------------------------------------------------- */

  /** Say one line: subtitle, audio, mouth, expression. Resolves when it finishes. */
  async say(line) {
    if (!line || !line.text) return;
    this.stopThinking();
    this.voiceIn?.disarm();
    $('caption').textContent = line.text;
    $('caption').classList.add('on');
    if (line.warning) this.toast(line.warning);
    await this.voiceOut.say(line);
  }

  /** Fill the wait with this host's own words. The one real dead spot in a session.
   *
   * Spoken as well as shown. These lines were subtitles only, which meant the booth
   * fell silent for precisely the stretch where the wait is longest — a face with
   * words under it and no voice behind them reads as a machine that has hung.
   */
  startThinking() {
    this.face.setThinking(true);
    const pool = this.thinkingLines.length
      ? this.thinkingLines
      : [{ text: 'One moment…', speech: 'One moment.' }];
    let index = Math.floor(Math.random() * pool.length);
    const show = () => {
      const said = pool[index % pool.length];
      // Caption keeps the character's spelling; the voice gets the respelling. "…mm"
      // reads right and speaks as "m m".
      $('caption').textContent = said.text;
      $('caption').classList.add('on', 'muted');
      this.voiceOut.mutter(said.speech || said.text);
      index++;
    };
    show();
    clearInterval(this.thinkingTimer);
    // Long enough for the line to be spoken and land before the next one starts.
    this.thinkingTimer = setInterval(show, 4200);
  }

  stopThinking() {
    clearInterval(this.thinkingTimer);
    this.thinkingTimer = 0;
    // The answer is ready — cut the muttering off wherever it got to, rather than
    // letting the host talk over itself.
    this.voiceOut.hush();
    $('caption').classList.remove('muted');
    this.face.setThinking(false);
  }

  /* --- Session ------------------------------------------------------------- */

  async start() {
    if (this.busy) return;
    this.busy = true;
    $('startBtn').disabled = true;

    // The click that starts the booth is also the user gesture the browser needs
    // before it will let us open a mic or play audio. There is no second chance at
    // it, so both get set up here.
    this.voiceOut.ensureContext();
    this.followPointer();
    if (!this.voiceIn) {
      this.voiceIn = new VoiceIn({
        onUtterance: (blob) => this.submit({ blob }),
        onLevel: () => {},
        onState: (state) => this.setMic(state),
      });
      try {
        await this.voiceIn.init();
      } catch {
        this.voiceIn = null;
        this.setMic('off');
        this.enableTyping('No microphone — type to the host instead.');
      }
    }

    try {
      const data = await this.post('start');
      this.adopt(data);
      await this.say(data.say);
      this.afterTurn(data);
    } catch (error) {
      this.toast(error.message, true);
      $('startBtn').disabled = false;
      $('shell').classList.remove('live');
    } finally {
      this.busy = false;
    }
  }

  /** The eyes follow the visitor around the booth.
   *
   * `lookAt` pushes the idle saccade timer forward, so the face stops wandering
   * while it is being led and picks its own drift back up a moment after the
   * pointer stops. Coordinates are normalised against the face box rather than the
   * window: the face slides left when the score card is up, and the gaze has to
   * stay relative to where it actually is.
   */
  followPointer() {
    if (this.pointerBound) return;
    this.pointerBound = true;
    window.addEventListener('pointermove', (event) => {
      const box = $('face').getBoundingClientRect();
      if (!box.width || !box.height) return;
      this.face.lookAt(
        ((event.clientX - box.left) / box.width) * 2 - 1,
        ((event.clientY - box.top) / box.height) * 2 - 1,
      );
    }, { passive: true });
  }

  adopt(data) {
    this.session = data.session;
    this.stage = data.stage;
    this.thinkingLines = data.thinking_lines || [];
    // Each host gets its own browser voice. This is what plays whenever ElevenLabs
    // is unavailable, which at the moment is every line.
    this.voiceOut.setVoice(data.voice);
    this.face.setFace(data.face, EXPRESSIONS);
    $('hostName').textContent = data.persona.name;
    $('hostRole').textContent = data.persona.archetype;
    document.body.style.setProperty('--bg-a', data.face.bg[0]);
    document.body.style.setProperty('--bg-b', data.face.bg[1]);
    document.body.style.setProperty('--accent', data.face.accent);
    $('scores').classList.remove('on');
    $('shell').classList.remove('rated');
    $('shell').classList.add('live');
  }

  async restart() {
    if (this.busy) return;
    this.busy = true;
    this.closeCamera();
    this.voiceOut.stop();
    this.voiceIn?.disarm();
    try {
      const data = await this.post('restart');
      this.adopt(data);
      await this.say(data.say);
      this.afterTurn(data);
    } catch (error) {
      this.toast(error.message, true);
    } finally {
      this.busy = false;
    }
  }

  async stop() {
    this.closeCamera();
    this.voiceOut.stop();
    this.voiceIn?.disarm();
    this.setMic('idle');
    try {
      const data = await this.post('stop');
      this.stage = data.stage;
      this.setPanel('none');
      await this.say(data.say);
      this.finish(data.sign_off);
    } catch (error) {
      this.toast(error.message, true);
    }
  }

  finish(signOff) {
    this.setPanel('closing');
    $('signOff').textContent = signOff || 'Session complete.';
    this.setMic('idle');
  }

  /* --- One turn ------------------------------------------------------------ */

  /** Everything the visitor says or types goes through here. */
  async submit({ blob, text }) {
    if (this.busy) return;
    this.busy = true;
    this.voiceIn?.disarm();
    this.startThinking();
    const form = new FormData();
    if (blob) form.append('audio', blob, 'utterance.webm');
    if (text) {
      form.append('text', text);
      this.addHeard(text);
    }
    try {
      const data = await this.post('listen', form);
      this.stopThinking();
      if (data.intent === 'silence') {
        // Whisper heard nothing intelligible. Normal in a hall; not worth a reply.
        this.voiceIn?.arm();
        return;
      }
      if (data.heard && !text) this.addHeard(data.heard);
      if (data.restarted) this.adopt(data);
      await this.say(data.say);
      if (data.then) await this.say(data.then);
      this.afterTurn(data);
    } catch (error) {
      this.stopThinking();
      this.toast(error.message, true);
      this.voiceIn?.arm();
    } finally {
      this.busy = false;
    }
  }

  addHeard(text) {
    $('heard').textContent = `“${text}”`;
    $('heard').classList.add('on');
    clearTimeout(this._heardTimer);
    this._heardTimer = setTimeout(() => $('heard').classList.remove('on'), 5200);
  }

  /** Where the session goes after a line has been said. */
  async afterTurn(data) {
    this.stage = data.stage || this.stage;

    if (data.capture || (this.stage === 'photo' && data.intent === 'photo')) {
      // The host has just said out loud that it is taking the picture, so it has to
      // actually happen. If the preview is not up yet, open it first and shoot from
      // it — announcing a shot and then presenting a viewfinder instead is the booth
      // losing its place. With no camera at all, the upload button is the way through
      // and openCamera has already said so.
      if (!this.cameraStream) await this.openCamera();
      if (this.cameraStream) return this.takeTheShot();
      return;
    }
    if (this.stage === 'confirm') {
      this.setPanel('none');
      if (data.scores) return this.reveal(data.scores);
      this.voiceIn?.arm();
      return;
    }
    if (data.scores) return this.reveal(data.scores);
    if (this.stage === 'closing') {
      this.finish(data.sign_off);
      // Roll straight into the next visitor. A booth that needs an operator to
      // press something between people stops being self-running at exactly the
      // moment there is a queue.
      await sleep(6000);
      if (this.stage === 'closing') this.restart();
      return;
    }
    // The camera comes up as soon as the host starts talking to them, not at the
    // moment of the shot. The visitor can see themselves for the whole conversation,
    // which is what lets the picture be taken without a countdown and still be
    // something they watched happen.
    if (this.stage === 'photo' && !this.cameraStream) await this.openCamera();
    this.voiceIn?.arm();
  }

  /** The score lands: panel in, verdict spoken, then straight into free chat. */
  async reveal(scores) {
    this.setPanel('none');
    this.renderScores(scores);
    $('scores').classList.add('on');
    $('shell').classList.add('rated');
    this.rankSound(scores.letter);
    try {
      const data = await this.post('verdict');
      if (data.scores) this.renderScores(data.scores);
      await this.say(data.say);
      this.stage = data.stage;
      this.voiceIn?.arm();
    } catch (error) {
      this.toast(error.message, true);
      this.voiceIn?.arm();
    }
  }

  renderScores(scores) {
    $('scoreValue').textContent = scores.overall;
    $('scoreRank').textContent = scores.letter;
    $('scoreTag').textContent = scores.tag;
    $('scoreChar').textContent = scores.character;
    $('scoreGood').textContent = scores.compliment;
    $('scoreNext').textContent = scores.suggestion;
    $('scoreRows').innerHTML = '';
    for (const row of scores.categories) {
      const item = document.createElement('div');
      item.className = `row ${row.mark}`;
      item.innerHTML =
        `<span class="rowLabel">${row.label}</span>` +
        `<span class="bar"><i style="width:${row.score * 10}%"></i></span>` +
        `<span class="rowScore">${row.score}</span>` +
        `<span class="rowWhy">${row.reason}</span>`;
      $('scoreRows').appendChild(item);
    }
    $('scoreMeta').textContent = scores.repaired && scores.repaired.length
      ? `${scores.repaired.length} field(s) filled in by the app`
      : (scores.model || '');
  }

  /* --- The camera ---------------------------------------------------------- */

  async openCamera() {
    this.setPanel('camera');
    $('shootBtn').disabled = false;
    $('countdown').textContent = '';
    const video = $('cam');
    if (this.cameraStream) return;
    try {
      this.cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      video.srcObject = this.cameraStream;
      await video.play();
      // play() resolving does not mean a frame has arrived. The shot can now follow
      // the host's line within a second of this, and drawImage on a video with no
      // frame yet writes a black rectangle that the model then tries to rate.
      if (!video.videoWidth) {
        await new Promise((resolve) => {
          const done = () => resolve();
          video.addEventListener('loadeddata', done, { once: true });
          setTimeout(done, 1500);
        });
      }
      $('camNote').textContent = 'The camera is live — the host will take the shot.';
      // The host looks at the camera panel rather than through the visitor. Small
      // thing; it is what makes the face feel like it is in the room.
      this.face.lookAt(0.55, 0.15);
      this.voiceIn?.arm();
    } catch (error) {
      $('camNote').textContent = 'No camera here — upload a photo instead.';
      $('cam').classList.add('hidden');
      this.toast('Camera unavailable — the upload button still works.');
      this.voiceIn?.arm();
    }
  }

  closeCamera() {
    this.cameraStream?.getTracks().forEach((track) => track.stop());
    this.cameraStream = null;
    $('cam').srcObject = null;
    $('cam').classList.remove('hidden');
  }

  /** Take the picture.
   *
   * There is no 3-2-1 any more. The host says it is taking the shot and then takes it,
   * the way a person with a camera does — counting down turns a conversation back into
   * a procedure, and the visitor spends the last three seconds braced instead of
   * looking like themselves.
   *
   * What stays is the announcement: the host's own line, a lamp on the preview, the
   * shutter sound and the flash. Nobody gets photographed without knowing.
   */
  async takeTheShot() {
    if (!this.cameraStream) return $('fileInput').click();
    $('shootBtn').disabled = true;
    this.voiceIn?.disarm();
    $('countdown').classList.add('cue');
    $('countdown').textContent = 'taking it';
    // Long enough to see the lamp and stop mid-word, short enough that it still reads
    // as part of the conversation rather than a new step.
    await sleep(650);
    $('countdown').textContent = '';
    $('countdown').classList.remove('cue');
    const video = $('cam');
    if (!video.videoWidth) {
      // Nothing to photograph. Better to say so than to send a black frame and have
      // the host confidently rate it.
      $('shootBtn').disabled = false;
      this.toast('The camera has not started — upload a photo instead.', true);
      this.voiceIn?.arm();
      return;
    }
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
    this.shutter();
    $('flash').classList.add('go');
    setTimeout(() => $('flash').classList.remove('go'), 320);
    canvas.toBlob((blob) => {
      this.closeCamera();
      this.analyze(blob);
    }, 'image/jpeg', 0.92);
  }

  useFile(file) {
    // Re-encode through a canvas: phone photos are routinely 4000px and 6MB, and
    // vision._optimize_image would shrink it anyway — better to not upload it twice.
    const image = new Image();
    image.onload = () => {
      const scale = Math.min(1, 1280 / Math.max(image.width, image.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(image.width * scale);
      canvas.height = Math.round(image.height * scale);
      canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(image.src);
      this.shutter();
      canvas.toBlob((blob) => {
        this.closeCamera();
        this.analyze(blob);
      }, 'image/jpeg', 0.92);
    };
    image.onerror = () => this.toast('Could not read that image.', true);
    image.src = URL.createObjectURL(file);
  }

  async analyze(blob) {
    if (!blob) return;
    this.setPanel('none');
    this.voiceIn?.disarm();
    this.startThinking();
    const form = new FormData();
    form.append('image', blob, 'photo.jpg');
    try {
      const data = await this.post('analyze', form, 180000);
      this.stopThinking();
      if (data.error && !data.say) throw new Error(data.error);
      this.stage = data.stage;
      await this.say(data.say);
      this.voiceIn?.arm();
    } catch (error) {
      this.stopThinking();
      this.toast(error.message, true);
      this.setPanel('camera');
      this.openCamera();
    }
  }

  /* --- Sound --------------------------------------------------------------- */

  shutter() {
    const ctx = this.voiceOut.ensureContext();
    for (const [i, hz] of [1400, 900].entries()) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      const t = ctx.currentTime + i * 0.07;
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(hz, t);
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(0.2, t + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.12);
      osc.connect(gain); gain.connect(ctx.destination);
      osc.start(t); osc.stop(t + 0.14);
    }
  }

  /** Drumroll into a fanfare, sized to the rank. Ported from aniwe/sfx.py — same
   *  rule applies: no failure sound, a low score gets the short warm chime. */
  rankSound(letter) {
    const table = {
      S: [[523.25, 659.25, 783.99, 1046.5], 2.6, 0.34],
      A: [[523.25, 659.25, 783.99], 1.8, 0.24],
      B: [[523.25, 659.25], 1.1, 0.16],
      C: [[493.88, 587.33], 0.8, 0.11],
      D: [[440.0, 554.37], 0.7, 0.09],
    };
    const [notes, applauseSeconds, gain] = table[letter] || table.C;
    const ctx = this.voiceOut.ensureContext();
    const t0 = ctx.currentTime + 0.05;
    const roll = 0.7;

    const noise = (seconds) => {
      const length = Math.max(1, Math.floor(ctx.sampleRate * seconds));
      const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
      const data = buffer.getChannelData(0);
      for (let i = 0; i < length; i++) data[i] = Math.random() * 2 - 1;
      return buffer;
    };

    let t = t0, step = 0.055;
    while (t < t0 + roll) {
      const src = ctx.createBufferSource();
      src.buffer = noise(0.05);
      const band = ctx.createBiquadFilter();
      band.type = 'bandpass'; band.frequency.value = 1900; band.Q.value = 0.9;
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.14, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.05);
      src.connect(band); band.connect(g); g.connect(ctx.destination);
      src.start(t); src.stop(t + 0.05);
      t += step; step = Math.max(0.022, step * 0.93);
    }
    notes.forEach((hz, i) => {
      const at = t0 + roll + i * 0.13;
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(hz, at);
      g.gain.setValueAtTime(0.0001, at);
      g.gain.exponentialRampToValueAtTime(0.22, at + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, at + 0.42);
      osc.connect(g); g.connect(ctx.destination);
      osc.start(at); osc.stop(at + 0.45);
    });
    if (applauseSeconds > 0) {
      const start = t0 + roll + 0.1;
      const src = ctx.createBufferSource();
      src.buffer = noise(applauseSeconds);
      const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 900;
      const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 5200;
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, start);
      g.gain.exponentialRampToValueAtTime(gain, start + 0.18);
      g.gain.exponentialRampToValueAtTime(0.0001, start + applauseSeconds);
      src.connect(hp); hp.connect(lp); lp.connect(g); g.connect(ctx.destination);
      src.start(start); src.stop(start + applauseSeconds);
    }
  }

  enableTyping(message) {
    $('typed').classList.add('on');
    $('typedInput').placeholder = message || 'Type to the host';
  }
}

window.addEventListener('DOMContentLoaded', () => {
  window.booth = new Booth();
});
