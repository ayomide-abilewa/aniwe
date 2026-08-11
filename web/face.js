/* The face.
 *
 * An SVG head rebuilt from a spec whenever the host changes, then animated every
 * frame. Nothing here is a CSS animation: eyes track a gaze target, the mouth
 * follows either real audio or a viseme timeline, and expression is a set of values
 * the renderer eases toward. Declarative animation cannot blend those — a blink
 * during a smile while mid-syllable is three things moving the same eyelid.
 *
 * Everything is drawn from a 1000x1000 viewBox so the face scales to any screen
 * without touching the geometry.
 */

const NS = 'http://www.w3.org/2000/svg';

// Mouth shapes as [openness, width, roundness, teeth]. Roundness pulls the corners
// in and the lips forward; it is what separates "oo" from "ee" at a glance.
const VISEME_SHAPES = {
  REST: [0.10, 1.00, 0.15, 0],
  MBP:  [0.02, 0.94, 0.20, 0],
  FV:   [0.16, 0.88, 0.10, 1],
  TH:   [0.22, 0.90, 0.10, 1],
  DD:   [0.26, 0.86, 0.12, 1],
  NN:   [0.20, 0.88, 0.15, 0],
  KK:   [0.34, 0.90, 0.20, 0],
  SS:   [0.16, 1.02, 0.05, 1],
  L:    [0.40, 0.88, 0.15, 1],
  AA:   [0.92, 1.06, 0.10, 0],
  E:    [0.48, 1.10, 0.05, 1],
  I:    [0.30, 1.16, 0.02, 1],
  O:    [0.66, 0.66, 0.85, 0],
  U:    [0.38, 0.54, 1.00, 0],
};

const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);

// Frame-rate independent easing. A fixed per-frame factor makes the face move at
// different speeds on a 60Hz laptop and a 120Hz phone, which shows up as Mochi
// looking alert on better hardware.
const approach = (current, target, rate, dt) => lerp(current, target, 1 - Math.exp(-rate * dt));

export class FaceRenderer {
  constructor(host) {
    this.host = host;
    this.svg = document.createElementNS(NS, 'svg');
    this.svg.setAttribute('viewBox', '0 0 1000 1000');
    this.svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    this.svg.classList.add('face-svg');
    host.appendChild(this.svg);

    this.spec = null;
    this.expressions = null;

    // Everything the face is right now, versus where it is heading. Each frame
    // walks `now` toward `want` — that gap is what makes expression changes read
    // as a face moving rather than a sprite swapping.
    this.now = {
      eye: 1, squint: 0, brow: 0, lift: 0, mouth: 0.16, curve: 0.1,
      glow: 1, tilt: 0, gazeX: 0, gazeY: 0, lid: 1, jaw: 0.1,
      width: 1, round: 0.15, teeth: 0, breathe: 0, bob: 1,
    };
    this.want = { ...this.now };

    this.emotion = 'neutral';
    this.gaze = { x: 0, y: 0 };
    this.nextSaccade = 0;
    this.nextBlink = 1.2;
    this.blinking = 0;
    this.speaking = false;
    this.listening = false;
    this.thinking = false;
    this.amplitude = 0;      // live level from the audio analyser, 0..1
    this.timeline = null;    // viseme fallback when there is no analyser
    this.timelineStart = 0;
    this.timelineLength = 0;
    this.clock = 0;
    this.lastFrame = 0;
    this.glitch = 0;

    this.onFrame = this.onFrame.bind(this);
    requestAnimationFrame(this.onFrame);
  }

  /* --- Building the head ---------------------------------------------------- */

  setFace(spec, expressions) {
    this.spec = spec;
    this.expressions = expressions;
    this.emotion = spec.resting;
    this.nextBlink = this.clock + 0.8;
    this.build();
    this.applyEmotion(spec.resting, true);
  }

  el(tag, attrs = {}, parent = this.root) {
    const node = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    (parent || this.svg).appendChild(node);
    return node;
  }

  build() {
    const s = this.spec;
    this.svg.textContent = '';

    const defs = this.el('defs', {}, this.svg);
    const grad = this.el('radialGradient', { id: 'chassisGrad', cx: '0.42', cy: '0.32', r: '0.85' }, defs);
    this.el('stop', { offset: '0%', 'stop-color': s.chassis }, grad);
    this.el('stop', { offset: '100%', 'stop-color': s.rim }, grad);

    // The glow is one filter reused by every lit element. Per-element filters are
    // the fastest way to drop a laptop GPU to 20fps.
    const glow = this.el('filter', {
      id: 'glow', x: '-60%', y: '-60%', width: '220%', height: '220%',
    }, defs);
    this.el('feGaussianBlur', { stdDeviation: '14', result: 'b' }, glow);
    const merge = this.el('feMerge', {}, glow);
    this.el('feMergeNode', { in: 'b' }, merge);
    this.el('feMergeNode', { in: 'SourceGraphic' }, merge);

    const soft = this.el('filter', { id: 'soft', x: '-40%', y: '-40%', width: '180%', height: '180%' }, defs);
    this.el('feGaussianBlur', { stdDeviation: '22' }, soft);

    // Clip so the visor's moving pupils cannot escape the visor.
    const clip = this.el('clipPath', { id: 'visorClip' }, defs);
    this.visorClip = this.el('rect', { x: 250, y: 400, width: 500, height: 160, rx: 80 }, clip);

    this.aura = this.el('ellipse', {
      cx: 500, cy: 520, rx: 340, ry: 320,
      fill: s.accent, opacity: 0.16, filter: 'url(#soft)',
    }, this.svg);

    this.root = this.el('g', { transform: 'translate(500 520)' }, this.svg);

    this.buildCrest(s);
    this.buildHead(s);
    this.buildEyes(s);
    this.buildMouth(s);
    this.buildFlourishes(s);
  }

  buildHead(s) {
    // head_round blends a rounded square into an egg by moving the corner radius.
    const w = 560, h = 600;
    const r = lerp(90, 300, s.head_round);
    this.head = this.el('rect', {
      x: -w / 2, y: -h / 2, width: w, height: h, rx: r, ry: r * 1.06,
      fill: 'url(#chassisGrad)', stroke: s.rim, 'stroke-width': 6,
    });
    // A single soft highlight sells "moulded plastic" far better than a gradient
    // alone, and costs one ellipse.
    this.el('ellipse', {
      cx: -110, cy: -160, rx: 130, ry: 90,
      fill: '#ffffff', opacity: 0.20, filter: 'url(#soft)',
    });
    this.cheeks = this.el('g', { opacity: 0 });
    if (s.flourishes.includes('blush')) {
      for (const x of [-190, 190]) {
        this.el('ellipse', { cx: x, cy: 90, rx: 74, ry: 42, fill: '#ff5d8f', opacity: 0.55, filter: 'url(#soft)' }, this.cheeks);
      }
    }
  }

  buildCrest(s) {
    const g = this.el('g', {});
    const stroke = { stroke: s.rim, 'stroke-width': 14, fill: 'none', 'stroke-linecap': 'round' };
    switch (s.crest) {
      case 'antenna':
        this.el('path', { d: 'M0 -300 Q -30 -400 10 -450', ...stroke }, g);
        this.antenna = this.el('circle', { cx: 10, cy: -455, r: 30, fill: s.accent, filter: 'url(#glow)' }, g);
        break;
      case 'ears':
        for (const x of [-1, 1]) {
          this.el('ellipse', { cx: x * 210, cy: -290, rx: 78, ry: 110, fill: s.chassis, stroke: s.rim, 'stroke-width': 6, transform: `rotate(${x * 14} ${x * 210} -290)` }, g);
          this.el('ellipse', { cx: x * 210, cy: -285, rx: 42, ry: 68, fill: s.accent, opacity: 0.4, transform: `rotate(${x * 14} ${x * 210} -285)` }, g);
        }
        break;
      case 'halo':
        this.halo = this.el('ellipse', { cx: 0, cy: -340, rx: 150, ry: 34, fill: 'none', stroke: s.accent, 'stroke-width': 12, filter: 'url(#glow)' }, g);
        break;
      case 'horns':
        for (const x of [-1, 1]) {
          this.el('path', { d: `M${x * 150} -270 Q ${x * 230} -400 ${x * 130} -430 Q ${x * 200} -360 ${x * 110} -285 Z`, fill: s.rim, stroke: s.accent, 'stroke-width': 4 }, g);
        }
        break;
      case 'headphones':
        this.el('path', { d: 'M-250 -180 Q 0 -420 250 -180', ...stroke, 'stroke-width': 26 }, g);
        for (const x of [-1, 1]) {
          this.el('rect', { x: x * 268 - 34, y: -190, width: 68, height: 150, rx: 30, fill: s.chassis, stroke: s.rim, 'stroke-width': 6 }, g);
          this.el('rect', { x: x * 268 - 14, y: -160, width: 28, height: 90, rx: 14, fill: s.accent, filter: 'url(#glow)' }, g);
        }
        break;
      case 'bolt':
        this.el('path', { d: 'M-40 -420 L 60 -420 L 10 -330 L 80 -330 L -60 -190 L -10 -310 L -70 -310 Z', fill: s.accent, stroke: s.rim, 'stroke-width': 6, filter: 'url(#glow)' }, g);
        break;
      case 'fins':
        for (const x of [-1, 1]) {
          this.el('path', { d: `M${x * 240} -240 Q ${x * 400} -300 ${x * 380} -120 Q ${x * 300} -140 ${x * 250} -90 Z`, fill: s.chassis, stroke: s.rim, 'stroke-width': 6 }, g);
        }
        break;
      case 'crown':
        this.el('path', { d: 'M-190 -260 L -190 -390 L -95 -320 L 0 -420 L 95 -320 L 190 -390 L 190 -260 Z', fill: s.accent, stroke: s.rim, 'stroke-width': 8, filter: 'url(#glow)' }, g);
        break;
    }
    this.crest = g;
  }

  buildEyes(s) {
    const gap = s.eye_gap * 1000;
    this.eyes = this.el('g', {});

    if (s.eye_shape === 'visor') {
      // One continuous bar rather than two eyes. It reads as a machine, and the
      // narrowing of the whole band carries the expression.
      this.visor = this.el('rect', {
        x: -250, y: -80, width: 500, height: 150, rx: 74,
        fill: '#08060c', stroke: s.rim, 'stroke-width': 8,
      }, this.eyes);
      this.visorLight = this.el('g', { 'clip-path': 'url(#visorClip)' }, this.eyes);
      this.visorGlow = this.el('rect', {
        x: -215, y: -46, width: 430, height: 82, rx: 40,
        fill: s.eye_color, filter: 'url(#glow)', opacity: 0.9,
      }, this.eyes);
      this.eyeNodes = [];
      this.lids = [
        this.el('rect', { x: -252, y: -82, width: 504, height: 0, rx: 40, fill: s.chassis }, this.eyes),
      ];
      return;
    }

    this.eyeNodes = [];
    this.lids = [];
    this.pupils = [];
    for (const side of [-1, 1]) {
      const g = this.el('g', { transform: `translate(${side * gap} -20)` }, this.eyes);
      const size = 100 * s.eye_size;

      // Socket. Gives the glowing eye something to sit in so it reads as inset
      // rather than painted on.
      this.el('ellipse', { cx: 0, cy: 0, rx: size * 1.24, ry: size * 1.30, fill: '#0a0a12', opacity: 0.55 }, g);

      const shape = this.eyeShape(s, size, g);
      const lid = this.el('rect', {
        x: -size * 1.4, y: -size * 1.5, width: size * 2.8, height: 0,
        fill: s.chassis,
      }, g);
      // Lower lid: the squint. Without it every smile is a stare with a curved mouth.
      const lower = this.el('rect', {
        x: -size * 1.4, y: size * 1.5, width: size * 2.8, height: 0,
        fill: s.chassis,
      }, g);

      const brow = this.el('rect', {
        x: -size * 1.1, y: -size * 2.0, width: size * 2.2, height: 22, rx: 11,
        fill: s.rim,
      }, g);

      this.eyeNodes.push({ group: g, shape, lid, lower, brow, side, size });
    }
  }

  eyeShape(s, size, parent) {
    const lit = { fill: s.eye_color, filter: 'url(#glow)' };
    const g = this.el('g', {}, parent);
    let node;
    switch (s.eye_shape) {
      case 'star':
        node = this.el('path', { d: this.starPath(size * 1.35, size * 0.55, 5), ...lit }, g);
        break;
      case 'crescent':
        node = this.el('path', {
          d: `M ${-size} 10 Q 0 ${-size * 1.5} ${size} 10 Q 0 ${-size * 0.35} ${-size} 10 Z`,
          ...lit,
        }, g);
        break;
      case 'square':
        node = this.el('rect', { x: -size, y: -size * 0.9, width: size * 2, height: size * 1.8, rx: size * 0.22, ...lit }, g);
        break;
      case 'diamond':
        node = this.el('path', { d: `M0 ${-size * 1.25} L ${size} 0 L 0 ${size * 1.25} L ${-size} 0 Z`, ...lit }, g);
        break;
      case 'scan':
        // Three stacked bars — a display, not an eye. Pixel is a screen.
        node = this.el('g', lit, g);
        for (let i = -1; i <= 1; i++) {
          this.el('rect', { x: -size, y: i * size * 0.52 - size * 0.16, width: size * 2, height: size * 0.32, rx: size * 0.16, fill: s.eye_color }, node);
        }
        break;
      case 'droop':
        node = this.el('path', {
          d: `M ${-size} ${-size * 0.3} Q 0 ${size * 0.55} ${size} ${-size * 0.3} Q 0 ${size * 1.1} ${-size} ${-size * 0.3} Z`,
          ...lit,
        }, g);
        break;
      default:
        node = this.el('ellipse', { cx: 0, cy: 0, rx: size, ry: size * 1.08, ...lit }, g);
    }

    if (s.pupil !== 'none' && s.eye_shape !== 'scan' && s.eye_shape !== 'droop') {
      const p = this.el('g', {}, g);
      if (s.pupil === 'dot') {
        this.el('circle', { cx: 0, cy: 0, r: size * 0.42, fill: '#0d0d18' }, p);
        this.el('circle', { cx: -size * 0.22, cy: -size * 0.26, r: size * 0.17, fill: '#fff', opacity: 0.92 }, p);
      } else if (s.pupil === 'ring') {
        this.el('circle', { cx: 0, cy: 0, r: size * 0.46, fill: 'none', stroke: '#0d0d18', 'stroke-width': size * 0.2 }, p);
        this.el('circle', { cx: -size * 0.2, cy: -size * 0.28, r: size * 0.14, fill: '#fff', opacity: 0.85 }, p);
      } else if (s.pupil === 'slit') {
        this.el('ellipse', { cx: 0, cy: 0, rx: size * 0.15, ry: size * 0.85, fill: '#0d0d18' }, p);
      } else if (s.pupil === 'cross') {
        this.el('path', { d: `M ${-size * 0.5} 0 H ${size * 0.5} M 0 ${-size * 0.5} V ${size * 0.5}`, stroke: '#0d0d18', 'stroke-width': size * 0.2, 'stroke-linecap': 'round' }, p);
      }
      (this.pupils = this.pupils || []).push(p);
    }
    return g;
  }

  starPath(outer, inner, points) {
    let d = '';
    for (let i = 0; i < points * 2; i++) {
      const r = i % 2 ? inner : outer;
      const a = (Math.PI / points) * i - Math.PI / 2;
      d += `${i ? 'L' : 'M'}${(Math.cos(a) * r).toFixed(1)} ${(Math.sin(a) * r).toFixed(1)} `;
    }
    return d + 'Z';
  }

  buildMouth(s) {
    const g = this.el('g', { transform: 'translate(0 190)' });
    this.mouthGroup = g;
    this.mouthStyle = s.mouth_style;
    if (s.mouth_style === 'none') return;

    if (s.mouth_style === 'grille') {
      this.el('rect', { x: -140, y: -60, width: 280, height: 120, rx: 40, fill: '#0a0a12', opacity: 0.5 }, g);
      this.grilleBars = [];
      for (let i = -3; i <= 3; i++) {
        this.grilleBars.push(this.el('rect', {
          x: i * 34 - 11, y: -20, width: 22, height: 40, rx: 11, fill: s.accent, filter: 'url(#glow)',
        }, g));
      }
      return;
    }
    if (s.mouth_style === 'wave') {
      this.wave = this.el('path', { d: 'M-150 0 H 150', stroke: s.accent, 'stroke-width': 16, fill: 'none', 'stroke-linecap': 'round', filter: 'url(#glow)' }, g);
      return;
    }
    if (s.mouth_style === 'bar') {
      this.bar = this.el('rect', { x: -100, y: -12, width: 200, height: 24, rx: 12, fill: s.accent, filter: 'url(#glow)' }, g);
      return;
    }
    // lips: a filled path redrawn every frame from openness, width and roundness.
    this.mouthDark = this.el('path', { d: '', fill: '#2a0f18' }, g);
    this.teeth = this.el('path', { d: '', fill: '#fff', opacity: 0 }, g);
    this.lips = this.el('path', { d: '', fill: 'none', stroke: s.rim, 'stroke-width': 12, 'stroke-linecap': 'round' }, g);
  }

  buildFlourishes(s) {
    this.fx = {};
    const f = s.flourishes || [];
    if (f.includes('scanlines')) {
      const g = this.el('g', { opacity: 0.18 });
      for (let y = -300; y < 320; y += 14) {
        this.el('rect', { x: -290, y, width: 580, height: 5, fill: s.accent }, g);
      }
      this.fx.scanlines = g;
    }
    if (f.includes('sparkle')) {
      const g = this.el('g', { opacity: 0 });
      this.fx.sparkleNodes = [-1, 1, -1, 1].map((side, i) => this.el('path', {
        d: this.starPath(26, 8, 4),
        fill: s.accent,
        transform: `translate(${side * (300 + i * 34)} ${-220 + i * 150})`,
        filter: 'url(#glow)',
      }, g));
      this.fx.sparkle = g;
    }
    if (f.includes('zzz')) {
      const g = this.el('g', { opacity: 0 });
      this.fx.zzzNodes = [0, 1, 2].map((i) => {
        const t = this.el('text', {
          x: 250 + i * 46, y: -240 - i * 62, fill: s.accent,
          'font-size': 54 + i * 14, 'font-family': 'system-ui, sans-serif', 'font-weight': 700,
        }, g);
        t.textContent = 'z';
        return t;
      });
      this.fx.zzz = g;
    }
    if (f.includes('static')) {
      this.fx.staticBand = this.el('rect', {
        x: -290, y: 0, width: 580, height: 26, fill: s.accent, opacity: 0,
      });
    }
    if (f.includes('tears')) {
      this.fx.tears = [-1, 1].map((side) => this.el('ellipse', {
        cx: side * 200, cy: 40, rx: 16, ry: 26, fill: '#9fd8ff', opacity: 0,
      }));
    }
  }

  /* --- State the booth drives ---------------------------------------------- */

  applyEmotion(name, instant = false) {
    const preset = this.expressions[name] || this.expressions.neutral;
    this.emotion = name;
    Object.assign(this.want, preset);
    if (instant) Object.assign(this.now, preset);
    this.glitch = name === 'glitch' ? 1 : 0;
  }

  setListening(on) {
    this.listening = on;
    if (on && !this.speaking) this.applyEmotion('listening');
  }

  setThinking(on) {
    this.thinking = on;
    if (on) this.applyEmotion('thinking');
  }

  /** Drive the mouth from a viseme timeline. Used when there is no analyser. */
  playTimeline(timeline, seconds) {
    this.timeline = timeline && timeline.length ? timeline : null;
    this.timelineStart = this.clock;
    this.timelineLength = Math.max(0.2, seconds || 1);
  }

  /** Drive the mouth from live audio level. Always preferred when available. */
  setAmplitude(level) {
    this.amplitude = clamp(level, 0, 1);
  }

  setSpeaking(on) {
    this.speaking = on;
    if (!on) {
      this.timeline = null;
      this.amplitude = 0;
    }
  }

  /** Where the eyes point, in -1..1 of the face. Used to follow the camera view. */
  lookAt(x, y) {
    this.gaze.x = clamp(x, -1, 1);
    this.gaze.y = clamp(y, -1, 1);
    this.nextSaccade = this.clock + 1.4;
  }

  /* --- The frame ------------------------------------------------------------ */

  onFrame(timestamp) {
    requestAnimationFrame(this.onFrame);
    if (!this.spec) return;

    const seconds = timestamp / 1000;
    // Cap dt so a backgrounded tab does not resume with the face mid-lurch.
    const dt = Math.min(0.05, this.lastFrame ? seconds - this.lastFrame : 0.016);
    this.lastFrame = seconds;
    this.clock += dt;

    this.stepGaze(dt);
    this.stepBlink(dt);
    this.stepMouth(dt);
    this.stepValues(dt);
    this.draw();
  }

  stepGaze(dt) {
    if (this.clock >= this.nextSaccade) {
      // Idle eyes wander; a fixed stare is what makes a rendered face uncanny.
      // Restless hosts wander further and more often.
      const drift = this.spec.gaze_drift;
      this.gaze.x = (Math.random() * 2 - 1) * 0.55 * drift;
      this.gaze.y = (Math.random() * 2 - 1) * 0.35 * drift;
      if (this.listening) {
        // While listening, keep coming back to the visitor rather than drifting off.
        this.gaze.x *= 0.35;
        this.gaze.y *= 0.35;
      }
      this.nextSaccade = this.clock + 0.7 + Math.random() * (this.listening ? 1.4 : 2.6) / Math.max(0.3, drift);
    }
    // Saccades are fast and then settle — eyes do not glide.
    this.now.gazeX = approach(this.now.gazeX, this.gaze.x, 14, dt);
    this.now.gazeY = approach(this.now.gazeY, this.gaze.y, 14, dt);
  }

  stepBlink(dt) {
    if (this.blinking > 0) {
      this.blinking -= dt;
      // Triangle: down fast, up slightly slower. 0.13s total, which is real.
      const phase = 1 - clamp(this.blinking / 0.13, 0, 1);
      this.now.lid = phase < 0.45 ? phase / 0.45 : 1 - (phase - 0.45) / 0.55;
      if (this.blinking <= 0) this.now.lid = 0;
      return;
    }
    this.now.lid = 0;
    if (this.clock >= this.nextBlink) {
      this.blinking = 0.13;
      const base = this.spec.blink_every;
      // Blink rate is a tell: thinking blinks less, surprised blinks more.
      const scale = this.emotion === 'thinking' ? 1.8 : this.emotion === 'surprised' ? 0.5 : 1;
      // Occasional double blink. Perfectly spaced blinking looks mechanical, which
      // is only correct for the two hosts that are supposed to.
      const double = Math.random() < 0.22 ? 0.22 : base * scale * (0.6 + Math.random() * 0.9);
      this.nextBlink = this.clock + double;
    }
  }

  stepMouth(dt) {
    let shape = VISEME_SHAPES.REST;
    let target = 0;

    if (this.speaking && this.amplitude > 0.001) {
      // Real audio. Level maps to jaw opening; the shape stays neutral-ish and
      // wide, because amplitude alone cannot tell you a vowel.
      target = Math.pow(this.amplitude, 0.62);
      shape = [target, lerp(0.96, 1.08, target), lerp(0.30, 0.10, target), target > 0.4 ? 1 : 0];
    } else if (this.speaking && this.timeline) {
      const elapsed = (this.clock - this.timelineStart) / this.timelineLength;
      if (elapsed <= 1.02) {
        // Linear scan is fine: a line is a few hundred events and this runs once
        // a frame. Binary search here would optimise nothing measurable.
        let current = this.timeline[0];
        for (const event of this.timeline) {
          if (event.t <= elapsed) current = event; else break;
        }
        shape = VISEME_SHAPES[current.v] || VISEME_SHAPES.REST;
        target = shape[0];
      } else {
        this.timeline = null;
      }
    } else {
      const preset = this.expressions[this.emotion] || this.expressions.neutral;
      target = preset.mouth;
      shape = [target, 1, 0.15, 0];
    }

    // The mouth closes faster than it opens. The other way round reads as chewing.
    const rate = target > this.now.jaw ? 34 : 22;
    this.now.jaw = approach(this.now.jaw, target, rate, dt);
    this.now.width = approach(this.now.width, shape[1], 20, dt);
    this.now.round = approach(this.now.round, shape[2], 20, dt);
    this.now.teeth = approach(this.now.teeth, shape[3], 16, dt);
  }

  stepValues(dt) {
    for (const key of ['eye', 'squint', 'brow', 'lift', 'curve', 'glow', 'tilt', 'bob']) {
      this.now[key] = approach(this.now[key], this.want[key], 7, dt);
    }
    this.now.breathe += dt * 1.1 * (this.now.bob || 1);
  }

  draw() {
    const s = this.spec;
    const n = this.now;

    const bob = Math.sin(n.breathe) * 7 * (n.bob || 1);
    const sway = Math.sin(n.breathe * 0.63) * 4;
    // The head leans slightly the way the eyes are looking. Small, but it is the
    // difference between a head with eyes on it and a head that is looking at you.
    const tilt = n.tilt + n.gazeX * 3 + sway * 0.4;
    this.root.setAttribute(
      'transform',
      `translate(${500 + n.gazeX * 14 + sway} ${520 + bob}) rotate(${tilt.toFixed(2)})`,
    );
    this.aura.setAttribute('opacity', (0.10 + n.glow * 0.10).toFixed(3));
    this.aura.setAttribute('rx', (330 + Math.sin(n.breathe) * 12).toFixed(1));

    if (this.crest) this.crest.setAttribute('opacity', clamp(0.6 + n.glow * 0.4, 0, 1).toFixed(3));
    if (this.antenna) this.antenna.setAttribute('r', (26 + n.glow * 8 + Math.sin(this.clock * 4) * 3).toFixed(1));
    if (this.halo) this.halo.setAttribute('cy', (-340 - Math.sin(this.clock * 1.3) * 12).toFixed(1));
    if (this.cheeks) {
      // Blush follows how warm the expression is, so Kaede goes pink exactly when
      // she is denying that she is impressed.
      const warm = this.emotion === 'happy' || this.emotion === 'tender' || this.emotion === 'annoyed';
      this.cheeks.setAttribute('opacity', approach(+this.cheeks.getAttribute('opacity'), warm ? 0.85 : 0.15, 0.08, 1).toFixed(3));
    }

    this.drawEyes(s, n);
    this.drawMouth(s, n);
    this.drawFlourishes(s, n);
  }

  drawEyes(s, n) {
    const open = clamp(n.eye * (1 - n.lid), 0.02, 1.6);

    if (this.visor) {
      const h = 150 * clamp(open * 0.9, 0.05, 1.4);
      this.visor.setAttribute('y', -h / 2);
      this.visor.setAttribute('height', h);
      const gh = Math.max(4, h - 68);
      this.visorGlow.setAttribute('y', -gh / 2);
      this.visorGlow.setAttribute('height', gh);
      this.visorGlow.setAttribute('opacity', (0.55 + n.glow * 0.35).toFixed(3));
      this.visorGlow.setAttribute('x', -215 + n.gazeX * 40);
      return;
    }

    for (const eye of this.eyeNodes) {
      const size = eye.size;
      // Vertical squash for openness, plus a touch of horizontal so a wide-open
      // eye actually gets bigger rather than just taller.
      const sy = clamp(open, 0.04, 1.5);
      const sx = lerp(1, 1.06, clamp(open - 1, 0, 0.5));
      eye.shape.setAttribute('transform', `translate(${n.gazeX * size * 0.30} ${n.gazeY * size * 0.26}) scale(${sx.toFixed(3)} ${sy.toFixed(3)})`);

      const lidH = size * 1.5 * (1 - clamp(open, 0, 1)) + size * 1.5 * (1 - clamp(open, 0, 1));
      eye.lid.setAttribute('height', Math.max(0, lidH).toFixed(1));
      eye.lid.setAttribute('y', -size * 1.5);
      eye.lower.setAttribute('height', (size * 1.2 * n.squint).toFixed(1));
      eye.lower.setAttribute('y', (size * 1.35 - size * 1.2 * n.squint).toFixed(1));

      // Brows: `brow` tilts them, `lift` raises the inner ends. Inner-end lift is
      // what separates worry from anger, and both use the same two rectangles.
      const angle = -n.brow * eye.side * 0.6;
      const rise = -size * (1.9 + n.lift * 0.5 + clamp(n.brow, -20, 20) * 0.02);
      eye.brow.setAttribute('y', rise.toFixed(1));
      eye.brow.setAttribute('transform', `rotate(${angle.toFixed(2)} 0 ${rise.toFixed(1)})`);
      eye.brow.setAttribute('opacity', s.eye_shape === 'scan' ? 0 : 0.9);
    }
  }

  drawMouth(s, n) {
    const jaw = n.jaw;
    if (this.grilleBars) {
      this.grilleBars.forEach((bar, i) => {
        // A speaker grille "speaks" by its bars jumping — a bar equaliser, offset
        // per bar so it never pulses as one block.
        const wobble = 0.55 + 0.45 * Math.sin(this.clock * 13 + i * 1.7);
        const h = 12 + jaw * 78 * wobble;
        bar.setAttribute('height', h.toFixed(1));
        bar.setAttribute('y', (-h / 2).toFixed(1));
        bar.setAttribute('opacity', (0.5 + n.glow * 0.4).toFixed(2));
      });
      return;
    }
    if (this.wave) {
      // Oscilloscope: amplitude is the jaw, and the curve inverts with `curve` so
      // the "mouth" still smiles when it is idle.
      let d = 'M-150 0';
      for (let x = -150; x <= 150; x += 15) {
        const envelope = Math.cos((x / 150) * Math.PI * 0.5);
        const y = -Math.sin((x / 150) * Math.PI * 3 + this.clock * 16) * jaw * 46 * envelope
                  + n.curve * 22 * envelope * (1 - jaw);
        d += ` L${x} ${y.toFixed(1)}`;
      }
      this.wave.setAttribute('d', d);
      return;
    }
    if (this.bar) {
      const w = 200 * lerp(0.8, 1.05, jaw);
      const h = 20 + jaw * 70;
      this.bar.setAttribute('width', w.toFixed(1));
      this.bar.setAttribute('x', (-w / 2).toFixed(1));
      this.bar.setAttribute('height', h.toFixed(1));
      this.bar.setAttribute('y', (-h / 2).toFixed(1));
      this.bar.setAttribute('rx', Math.min(h / 2, 34).toFixed(1));
      return;
    }
    if (!this.lips) return;

    // Lips are drawn as two arcs meeting at the corners. Roundness pulls the
    // corners inward, openness pushes the lower arc down, and curve moves both
    // corners up or down together.
    const half = 118 * n.width * lerp(1, 0.62, n.round);
    const open = jaw * 92;
    const corner = -n.curve * 30;
    const upper = -8 - n.curve * 10 - n.round * 6;
    const lower = open + 10 - n.curve * 4;

    const outline =
      `M ${-half} ${corner} ` +
      `Q ${-half * 0.42} ${upper - open * 0.28} 0 ${upper - open * 0.34} ` +
      `Q ${half * 0.42} ${upper - open * 0.28} ${half} ${corner} ` +
      `Q ${half * 0.46} ${lower} 0 ${lower + open * 0.12} ` +
      `Q ${-half * 0.46} ${lower} ${-half} ${corner} Z`;

    this.mouthDark.setAttribute('d', outline);
    this.lips.setAttribute('d', outline);
    if (this.teeth) {
      this.teeth.setAttribute('opacity', (clamp(n.teeth * jaw * 2.4, 0, 0.95)).toFixed(3));
      this.teeth.setAttribute(
        'd',
        `M ${-half * 0.78} ${upper - open * 0.18} Q 0 ${upper + 10} ${half * 0.78} ${upper - open * 0.18} ` +
        `L ${half * 0.7} ${upper + 18} Q 0 ${upper + 30} ${-half * 0.7} ${upper + 18} Z`,
      );
    }
  }

  drawFlourishes(s, n) {
    const fx = this.fx;
    if (!fx) return;
    const excited = this.emotion === 'excited' || this.emotion === 'surprised';

    if (fx.sparkle) {
      fx.sparkle.setAttribute('opacity', clamp((n.glow - 1) * 2.2, 0, 1).toFixed(3));
      fx.sparkleNodes.forEach((node, i) => {
        const pulse = 0.7 + Math.sin(this.clock * 3.1 + i * 1.9) * 0.5;
        const x = (i % 2 ? 1 : -1) * (300 + (i % 3) * 30);
        const y = -230 + i * 140;
        node.setAttribute('transform', `translate(${x} ${y}) scale(${pulse.toFixed(2)}) rotate(${(this.clock * 40 + i * 60).toFixed(1)})`);
      });
    }
    if (fx.zzz) {
      const sleepy = this.emotion === 'sleepy';
      fx.zzz.setAttribute('opacity', sleepy ? '1' : '0');
      if (sleepy) {
        fx.zzzNodes.forEach((node, i) => {
          const t = (this.clock * 0.5 + i * 0.33) % 1;
          node.setAttribute('opacity', (Math.sin(t * Math.PI)).toFixed(2));
          node.setAttribute('y', (-230 - t * 130 - i * 20).toFixed(1));
        });
      }
    }
    if (fx.scanlines) {
      fx.scanlines.setAttribute('transform', `translate(0 ${((this.clock * 60) % 14).toFixed(1)})`);
      fx.scanlines.setAttribute('opacity', (0.10 + n.glow * 0.10).toFixed(3));
    }
    if (fx.staticBand) {
      // Pixel's corrupted-frame band. Only when actually glitching, and rarely —
      // constant static stops reading as an error and starts reading as texture.
      const on = this.emotion === 'glitch' && Math.random() < 0.06;
      fx.staticBand.setAttribute('opacity', on ? 0.5 : 0);
      if (on) fx.staticBand.setAttribute('y', (Math.random() * 560 - 300).toFixed(0));
    }
    if (fx.tears) {
      const weepy = this.emotion === 'tender' && n.glow < 1.1;
      fx.tears.forEach((tear, i) => {
        tear.setAttribute('opacity', weepy ? (0.5 + Math.sin(this.clock * 2 + i) * 0.3).toFixed(2) : 0);
        tear.setAttribute('cy', (40 + ((this.clock * 40 + i * 30) % 90)).toFixed(1));
      });
    }
    if (this.visorGlow && excited) {
      this.visorGlow.setAttribute('opacity', (0.7 + Math.sin(this.clock * 9) * 0.25).toFixed(3));
    }
  }
}
