/* The face.
 *
 * An SVG head rebuilt from a spec whenever the host changes, then animated every
 * frame. Nothing here is a CSS animation: eyes track a gaze target, the mouth
 * follows either real audio or a viseme timeline, and expression is a set of values
 * the renderer eases toward. Declarative animation cannot blend those — a blink
 * during a smile while mid-syllable is three things moving the same eyelid.
 *
 * Everything is drawn from a 1000x1000 viewBox. The renderer intentionally uses
 * flat shapes and two-tone shadows: at booth distance, a strong anime silhouette
 * reads better (and runs faster) than a pile of tiny details.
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
// different speeds on a 60Hz laptop and a 120Hz phone, which makes hosts inconsistent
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
    const skinGrad = this.el('radialGradient', { id: 'skinGrad', cx: '38%', cy: '25%', r: '78%' }, defs);
    this.el('stop', { offset: '0%', 'stop-color': '#fff8f4' }, skinGrad);
    this.el('stop', { offset: '18%', 'stop-color': s.skin }, skinGrad);
    this.el('stop', { offset: '72%', 'stop-color': s.skin }, skinGrad);
    this.el('stop', { offset: '100%', 'stop-color': s.skin_shade }, skinGrad);
    const hairGrad = this.el('radialGradient', { id: 'hairGrad', cx: '34%', cy: '18%', r: '88%' }, defs);
    this.el('stop', { offset: '0%', 'stop-color': s.accent }, hairGrad);
    this.el('stop', { offset: '38%', 'stop-color': s.hair }, hairGrad);
    this.el('stop', { offset: '100%', 'stop-color': s.hair_shade }, hairGrad);
    const irisGrad = this.el('radialGradient', { id: 'irisGrad', cx: '38%', cy: '30%', r: '70%' }, defs);
    this.el('stop', { offset: '0%', 'stop-color': '#ffffff' }, irisGrad);
    this.el('stop', { offset: '22%', 'stop-color': s.eye_color }, irisGrad);
    this.el('stop', { offset: '78%', 'stop-color': s.eye_color }, irisGrad);
    this.el('stop', { offset: '100%', 'stop-color': s.hair_shade }, irisGrad);
    const mouthGrad = this.el('linearGradient', { id: 'mouthGrad', x1: '0', y1: '0', x2: '0', y2: '1' }, defs);
    this.el('stop', { offset: '0%', 'stop-color': '#12070d' }, mouthGrad);
    this.el('stop', { offset: '65%', 'stop-color': '#3c111f' }, mouthGrad);
    this.el('stop', { offset: '100%', 'stop-color': '#7b2940' }, mouthGrad);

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

    const depth = this.el('filter', { id: 'depth', x: '-35%', y: '-35%', width: '170%', height: '180%' }, defs);
    this.el('feDropShadow', { dx: 0, dy: 18, stdDeviation: 16, 'flood-color': '#000000', 'flood-opacity': .42 }, depth);
    const eyeDepth = this.el('filter', { id: 'eyeDepth', x: '-35%', y: '-35%', width: '170%', height: '170%' }, defs);
    this.el('feDropShadow', { dx: 0, dy: 7, stdDeviation: 7, 'flood-color': s.hair_shade, 'flood-opacity': .48 }, eyeDepth);

    const faceClip = this.el('clipPath', { id: 'faceClip' }, defs);
    this.el('ellipse', { cx: 0, cy: 4, rx: 272, ry: 310 }, faceClip);

    this.aura = this.el('ellipse', {
      cx: 500, cy: 520, rx: 340, ry: 320,
      fill: s.accent, opacity: 0.16, filter: 'url(#soft)',
    }, this.svg);

    this.root = this.el('g', { transform: 'translate(500 520)' }, this.svg);

    this.buildBust(s);
    this.buildBackHair(s);
    this.buildHead(s);
    this.buildFrontHair(s);
    this.buildEyes(s);
    this.buildMouth(s);
    this.buildAccessory(s);
    this.buildFlourishes(s);
  }

  buildHead(s) {
    const jaw = lerp(42, 92, s.head_round);
    this.head = this.el('path', {
      d: `M-270 -175 Q-272 -305 0 -320 Q272 -305 270 -175 L258 72 Q235 236 ${jaw} 296 Q0 332 ${-jaw} 296 Q-235 236 -258 72 Z`,
      fill: 'url(#skinGrad)', stroke: s.skin_shade, 'stroke-width': 4, filter: 'url(#depth)',
    });
    this.el('path', {
      d: 'M-248 76 Q-212 230 -72 286 Q-190 252 -236 140 Z',
      fill: s.skin_shade, opacity: 0.22, 'clip-path': 'url(#faceClip)',
    });
    // Forehead/cheek light and chin bounce turn the flat cel shape into a rounded
    // face without adding expensive animated meshes.
    this.el('ellipse', { cx: -92, cy: -112, rx: 142, ry: 92, fill: '#fff', opacity: .12, filter: 'url(#soft)', 'clip-path': 'url(#faceClip)' });
    this.el('path', { d: 'M-154 224 Q0 314 154 224 Q92 296 0 307 Q-92 296 -154 224 Z', fill: '#fff', opacity: .12, 'clip-path': 'url(#faceClip)' });
    // Ears and a small nose keep the large eyes from floating on a mask.
    for (const side of [-1, 1]) {
      this.el('ellipse', { cx: side * 270, cy: 35, rx: 35, ry: 69, fill: 'url(#skinGrad)', stroke: s.skin_shade, 'stroke-width': 4, filter: 'url(#depth)' });
      this.el('path', { d: `M${side * 275} 10 Q${side * 250} 30 ${side * 274} 62`, fill: 'none', stroke: s.skin_shade, 'stroke-width': 5, 'stroke-linecap': 'round' });
    }
    this.el('path', { d: 'M-6 26 Q-24 92 7 104 Q28 104 35 86', fill: 'none', stroke: s.skin_shade, 'stroke-width': 5, 'stroke-linecap': 'round', opacity: .48 });
    this.el('ellipse', { cx: 12, cy: 98, rx: 30, ry: 12, fill: s.skin_shade, opacity: .13, filter: 'url(#soft)' });
    this.cheeks = this.el('g', { opacity: 0 });
    if (s.flourishes.includes('blush')) {
      for (const x of [-190, 190]) {
        this.el('ellipse', { cx: x, cy: 90, rx: 74, ry: 42, fill: '#ff5d8f', opacity: 0.55, filter: 'url(#soft)' }, this.cheeks);
      }
    }
  }

  buildBust(s) {
    const g = this.el('g', { transform: 'translate(0 330)' });
    // Neck sits behind the jaw; shoulders stop the character reading as a floating
    // sticker and give the breathing animation physical weight.
    this.el('path', { d: 'M-92 -92 L-108 42 Q0 104 108 42 L92 -92 Z', fill: 'url(#skinGrad)', stroke: s.skin_shade, 'stroke-width': 5 }, g);
    this.el('path', { d: 'M-92 -42 Q0 6 92 -42 L108 42 Q0 92 -108 42 Z', fill: s.skin_shade, opacity: .28 }, g);
    this.el('path', { d: 'M-108 28 Q-260 54 -372 184 L372 184 Q260 54 108 28 Q0 118 -108 28 Z', fill: s.hair_shade, stroke: s.accent, 'stroke-width': 8, filter: 'url(#depth)' }, g);
    this.el('path', { d: 'M-108 28 Q0 112 108 28 Q72 138 0 158 Q-72 138 -108 28 Z', fill: s.accent, opacity: .78 }, g);
    this.bust = g;
  }

  buildBackHair(s) {
    const g = this.el('g', {});
    const hair = { fill: 'url(#hairGrad)', stroke: s.hair_shade, 'stroke-width': 6, 'stroke-linejoin': 'round' };
    this.el('ellipse', { cx: 0, cy: -20, rx: 322, ry: 358, ...hair, filter: 'url(#depth)' }, g);
    if (['long', 'wavy'].includes(s.hair_style)) {
      this.el('path', { d: 'M-310 -80 Q-390 180 -318 408 Q-242 344 -205 176 L205 176 Q242 344 318 408 Q390 180 310 -80 Z', ...hair }, g);
    }
    if (s.hair_style === 'twintails') for (const side of [-1, 1]) {
      this.el('path', { d: `M${side * 238} -205 Q${side * 430} -190 ${side * 378} 18 Q${side * 430} 180 ${side * 320} 292 Q${side * 276} 95 ${side * 210} -96 Z`, ...hair }, g);
    }
    if (s.hair_style === 'ponytail') this.el('path', { d: 'M218 -220 Q420 -225 382 24 Q430 188 292 292 Q316 64 196 -112 Z', ...hair }, g);
    if (s.hair_style === 'odango') for (const side of [-1, 1]) this.el('circle', { cx: side * 225, cy: -286, r: 98, ...hair }, g);
    // Broad specular ribbon: follows the volume of the hair and makes every colour
    // read as glossy without turning it into plastic.
    this.el('path', { d: 'M-244 -204 Q0 -340 244 -204 Q156 -250 0 -246 Q-156 -250 -244 -204 Z', fill: '#fff', opacity: .16, filter: 'url(#soft)' }, g);
    this.hairBack = g;
  }

  buildFrontHair(s) {
    const g = this.el('g', {});
    const points = s.hair_style === 'spiky'
      ? 'M-278 -172 L-238 -360 L-150 -300 L-72 -410 L0 -312 L92 -408 L142 -296 L248 -354 L280 -154 L178 -214 L116 -116 L42 -222 L-26 -105 L-104 -214 L-188 -118 Z'
      : s.hair_style === 'undercut'
        ? 'M-282 -160 Q-240 -350 20 -356 Q248 -344 284 -164 L130 -218 L62 58 L-22 -38 L-102 98 L-130 -194 Z'
        : 'M-282 -164 Q-248 -354 0 -366 Q248 -354 282 -164 L210 -214 L156 -98 L80 -210 L18 -76 L-52 -210 L-134 -92 L-178 -218 Z';
    this.el('path', { d: points, fill: 'url(#hairGrad)', stroke: s.hair_shade, 'stroke-width': 6, 'stroke-linejoin': 'round' }, g);
    this.el('path', { d: 'M-216 -230 Q-92 -334 44 -312 Q-54 -284 -146 -172 Z', fill: '#fff', opacity: .13, filter: 'url(#soft)' }, g);
    if (s.hair_style === 'bob') for (const side of [-1, 1]) this.el('path', { d: `M${side * 248} -154 Q${side * 310} 80 ${side * 220} 244 L${side * 176} 112 Z`, fill: s.hair, stroke: s.hair_shade, 'stroke-width': 5 }, g);
    this.hairFront = g;
  }

  buildEyes(s) {
    const gap = s.eye_gap * 1000;
    this.eyes = this.el('g', {});
    this.eyeNodes = [];
    this.lids = [];
    this.pupils = [];
    for (const side of [-1, 1]) {
      const g = this.el('g', { transform: `translate(${side * gap} -20)` }, this.eyes);
      const size = 100 * s.eye_size;

      const shape = this.eyeShape(s, size, g);
      const lid = this.el('rect', {
        x: -size * 1.4, y: -size * 1.5, width: size * 2.8, height: 0,
        fill: s.skin, opacity: 0,
      }, g);
      // Lower lid: the squint. Without it every smile is a stare with a curved mouth.
      const lower = this.el('rect', {
        x: -size * 1.4, y: size * 1.5, width: size * 2.8, height: 0,
        fill: s.skin, opacity: 0,
      }, g);

      const brow = this.el('path', { d: `M${-size * 1.05} ${-size * 1.9} Q0 ${-size * 2.15} ${size * 1.05} ${-size * 1.9}`, fill: 'none', stroke: s.hair_shade, 'stroke-width': s.brow_style === 'thick' ? 20 : 13, 'stroke-linecap': 'round' }, g);

      this.eyeNodes.push({ group: g, shape, lid, lower, brow, side, size });
    }
  }

  eyeShape(s, size, parent) {
    const g = this.el('g', {}, parent);
    const sharp = ['sharp', 'upturned', 'hooded'].includes(s.eye_shape);
    const droop = s.eye_shape === 'droopy' ? size * .26 : 0;
    const node = this.el('path', {
      d: `M${-size * 1.12} ${sharp ? 8 : droop} Q0 ${-size * (sharp ? 1.12 : 1.28)} ${size * 1.12} ${sharp ? -8 : droop} Q0 ${size * 1.18} ${-size * 1.12} ${sharp ? 8 : droop} Z`,
      fill: '#fffdfb', stroke: s.hair_shade, 'stroke-width': 8, filter: 'url(#eyeDepth)',
    }, g);
    const iris = this.el('ellipse', { cx: 0, cy: 5, rx: size * .55, ry: size * .77, fill: 'url(#irisGrad)', stroke: s.hair_shade, 'stroke-width': 5 }, g);
    this.el('ellipse', { cx: 0, cy: 12, rx: size * .24, ry: size * .43, fill: '#15101d' }, g);
    this.el('circle', { cx: -size * .18, cy: -size * .24, r: size * .17, fill: '#fff' }, g);
    this.el('circle', { cx: size * .16, cy: size * .20, r: size * .07, fill: '#fff', opacity: .8 }, g);
    this.el('path', { d: `M${-size * .42} ${size * .55} Q0 ${size * .82} ${size * .42} ${size * .55}`, fill: 'none', stroke: s.accent, 'stroke-width': 5, opacity: .45 }, g);
    if (s.eye_shape === 'sparkle') this.el('path', { d: this.starPath(size * .22, size * .07, 4), fill: '#fff', transform: `translate(${size * .25} ${-size * .24})` }, g);
    if (s.eye_shape === 'digital') {
      this.el('path', { d: `M${-size * .52} 0 H${size * .52}`, stroke: s.accent, 'stroke-width': 8, opacity: .85 }, g);
      iris.setAttribute('filter', 'url(#glow)');
    }
    this.pupils.push(iris);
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
    // Simple cel-shaded lips, redrawn every frame by the existing viseme engine.
    this.mouthDark = this.el('path', { d: '', fill: 'url(#mouthGrad)', filter: 'url(#eyeDepth)' }, g);
    this.teeth = this.el('path', { d: '', fill: '#fff', opacity: 0 }, g);
    const strokeWidth = s.mouth_style === 'wide' ? 10 : s.mouth_style === 'full' ? 9 : 7;
    this.lips = this.el('path', { d: '', fill: 'none', stroke: s.mouth_style === 'full' ? '#b84e63' : s.skin_shade, 'stroke-width': strokeWidth, 'stroke-linecap': 'round' }, g);
  }

  buildAccessory(s) {
    const g = this.el('g', {});
    const line = { stroke: s.accent, 'stroke-width': 12, fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };
    switch (s.accessory) {
      case 'ribbon':
        this.el('path', { d: 'M-228 -250 Q-354 -330 -332 -190 Q-282 -178 -220 -220 Q-142 -310 -162 -176 Q-204 -174 -228 -216 Z', fill: s.accent, stroke: s.hair_shade, 'stroke-width': 6 }, g);
        break;
      case 'headset':
        this.el('path', { d: 'M-264 -150 Q0 -430 264 -150', ...line, stroke: s.hair_shade, 'stroke-width': 22 }, g);
        this.el('rect', { x: 246, y: -158, width: 55, height: 140, rx: 25, fill: s.accent, stroke: s.hair_shade, 'stroke-width': 6 }, g);
        this.el('path', { d: 'M274 -25 Q286 88 174 116', ...line, 'stroke-width': 8 }, g);
        this.el('circle', { cx: 166, cy: 116, r: 15, fill: s.accent }, g);
        break;
      case 'flower':
        for (let i = 0; i < 5; i++) this.el('ellipse', { cx: -228, cy: -235, rx: 27, ry: 58, fill: '#fff2f5', stroke: s.accent, 'stroke-width': 5, transform: `rotate(${i * 72} -228 -235)` }, g);
        this.el('circle', { cx: -228, cy: -235, r: 20, fill: s.accent }, g);
        break;
      case 'eyepatch':
        this.el('path', { d: 'M-300 -118 L214 -6', ...line, stroke: '#17131f', 'stroke-width': 15 }, g);
        this.el('path', { d: 'M-240 -78 Q-118 -152 -30 -54 Q-50 60 -154 58 Q-242 34 -240 -78 Z', fill: '#17131f', stroke: s.accent, 'stroke-width': 5 }, g);
        break;
      case 'hairpin':
        this.el('path', { d: 'M182 -236 L244 -166 M202 -258 L264 -188', ...line, 'stroke-width': 9 }, g);
        break;
      case 'goggles':
        for (const x of [-1, 1]) this.el('circle', { cx: x * 94, cy: -270, r: 57, fill: '#162329', stroke: s.accent, 'stroke-width': 12, opacity: .9 }, g);
        this.el('path', { d: 'M-36 -270 H36', ...line }, g);
        break;
      case 'headband':
        this.el('path', { d: 'M-262 -205 Q0 -292 262 -205', ...line, 'stroke-width': 27 }, g);
        break;
      case 'crown':
        this.el('path', { d: 'M-145 -304 L-170 -430 L-72 -350 L0 -452 L72 -350 L170 -430 L145 -304 Z', fill: s.accent, stroke: s.hair_shade, 'stroke-width': 8 }, g);
        break;
      case 'headphones':
        // Amara: a real segmented metal headband and padded cups that sit around
        // the odango silhouette, rather than two rectangles floating beside it.
        this.el('path', { d: 'M-292 -118 Q-250 -422 0 -438 Q250 -422 292 -118', fill: 'none', stroke: '#100d12', 'stroke-width': 42, 'stroke-linecap': 'round', filter: 'url(#depth)' }, g);
        this.el('path', { d: 'M-292 -118 Q-250 -422 0 -438 Q250 -422 292 -118', fill: 'none', stroke: s.accent, 'stroke-width': 12, 'stroke-linecap': 'round' }, g);
        for (const side of [-1, 1]) {
          this.el('rect', { x: side * 286 - 47, y: -160, width: 94, height: 178, rx: 38, fill: '#17131a', stroke: s.hair_shade, 'stroke-width': 12, filter: 'url(#depth)' }, g);
          this.el('rect', { x: side * 286 - 31, y: -142, width: 62, height: 140, rx: 26, fill: s.accent, opacity: .72 }, g);
          this.el('path', { d: `M${side * 274} -170 L${side * 254} -216`, stroke: s.accent, 'stroke-width': 18, 'stroke-linecap': 'round' }, g);
        }
        this.el('path', { d: 'M286 -6 Q304 96 184 126', ...line, 'stroke-width': 9 }, g);
        this.el('rect', { x: 148, y: 112, width: 48, height: 25, rx: 12, fill: '#17131a', stroke: s.accent, 'stroke-width': 5 }, g);
        break;
      case 'cap':
        // Obi: fitted six-panel crown, seam construction and a brim with thickness.
        this.el('path', { d: 'M-268 -202 Q-220 -398 28 -390 Q218 -380 266 -210 Q70 -252 -268 -202 Z', fill: '#171630', stroke: '#080611', 'stroke-width': 14, filter: 'url(#depth)' }, g);
        this.el('path', { d: 'M24 -386 Q22 -294 18 -228 M-202 -316 Q-104 -282 18 -228 M212 -306 Q126 -274 18 -228', fill: 'none', stroke: s.accent, 'stroke-width': 6, opacity: .68 }, g);
        this.el('path', { d: 'M-76 -224 Q142 -272 330 -188 Q170 -140 -58 -174 Z', fill: '#111027', stroke: '#080611', 'stroke-width': 15, filter: 'url(#depth)' }, g);
        this.el('path', { d: 'M-54 -207 Q142 -246 292 -190 Q142 -178 -48 -181 Z', fill: s.accent, opacity: .22 }, g);
        this.el('path', { d: 'M0 -330 l34 34 l-34 34 l-34 -34 Z', fill: 'none', stroke: s.accent, 'stroke-width': 8 }, g);
        // Presenter headset sits over the cap with visible hinges and boom mic.
        this.el('path', { d: 'M-276 -146 Q-242 -410 18 -430 Q248 -414 286 -146', fill: 'none', stroke: '#111513', 'stroke-width': 30, 'stroke-linecap': 'round' }, g);
        for (const side of [-1, 1]) this.el('rect', { x: side * 285 - 40, y: -158, width: 80, height: 158, rx: 32, fill: '#111513', stroke: s.accent, 'stroke-width': 8 }, g);
        this.el('path', { d: 'M286 -10 Q300 88 184 116', ...line, 'stroke-width': 8 }, g);
        this.el('rect', { x: 151, y: 104, width: 46, height: 24, rx: 12, fill: '#111513', stroke: s.accent, 'stroke-width': 4 }, g);
        break;
    }
    this.accessory = g;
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
    if (f.includes('sweatdrop')) this.fx.sweatdrop = this.el('path', { d: 'M300 -105 Q350 -32 300 12 Q250 -32 300 -105 Z', fill: '#9ddcff', stroke: '#fff', 'stroke-width': 5, opacity: 0 });
    if (f.includes('anger')) this.fx.anger = this.el('path', { d: 'M-330 -148 l42 18 l-20 -42 M-288 -130 l22 40 l34 -22', fill: 'none', stroke: '#ff5555', 'stroke-width': 14, 'stroke-linecap': 'round', opacity: 0 });
    if (f.includes('speedlines')) {
      const g = this.el('g', { opacity: 0 });
      for (const side of [-1, 1]) for (let i = 0; i < 3; i++) this.el('path', { d: `M${side * (330 + i * 30)} ${-180 + i * 120} L${side * (440 + i * 20)} ${-240 + i * 120}`, stroke: s.accent, 'stroke-width': 10 - i * 2, 'stroke-linecap': 'round' }, g);
      this.fx.speedlines = g;
    }
    if (f.includes('petals')) {
      const g = this.el('g', { opacity: 0 });
      this.fx.petalNodes = [0, 1, 2, 3].map((i) => this.el('ellipse', { cx: -350 + i * 230, cy: -250 + (i % 2) * 410, rx: 12, ry: 28, fill: '#ffd4df', transform: `rotate(${i * 40})` }, g));
      this.fx.petals = g;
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
    if (on) {
      this.applyEmotion('thinking');
      this.nextSaccade = 0;
    } else if (this.emotion === 'thinking') {
      this.applyEmotion(this.spec?.resting || 'neutral');
    }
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
    if (this.thinking) {
      // Look up and search from side to side, like the character is working through
      // an answer. This is continuous movement, not a frozen "thinking" expression.
      this.gaze.x = Math.sin(this.clock * 1.7) * 0.48;
      this.gaze.y = -0.42 + Math.sin(this.clock * 0.9) * 0.06;
    }
    if (this.clock >= this.nextSaccade) {
      // Idle eyes wander; a fixed stare is what makes a rendered face uncanny.
      // Restless hosts wander further and more often.
      const drift = this.spec.gaze_drift;
      if (!this.thinking) {
        this.gaze.x = (Math.random() * 2 - 1) * 0.55 * drift;
        this.gaze.y = (Math.random() * 2 - 1) * 0.35 * drift;
      }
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
      let target = this.want[key];
      if (this.thinking) {
        if (key === 'tilt') target += Math.sin(this.clock * 1.4) * 2.5;
        if (key === 'lift') target += (Math.sin(this.clock * 2.2) + 1) * 0.10;
        if (key === 'glow') target += Math.sin(this.clock * 2.8) * 0.08;
      }
      this.now[key] = approach(this.now[key], target, 7, dt);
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

    // Hair and accessories lag a fraction behind the breathing motion, which keeps
    // the portrait from feeling like one rigid SVG plate.
    if (this.hairBack) this.hairBack.setAttribute('transform', `rotate(${(sway * .10).toFixed(2)})`);
    if (this.hairFront) this.hairFront.setAttribute('transform', `translate(0 ${(-bob * .12).toFixed(2)})`);
    if (this.accessory) this.accessory.setAttribute('transform', `translate(0 ${(-bob * .16).toFixed(2)})`);
    if (this.bust) this.bust.setAttribute('transform', `translate(0 330) scale(${(1 + Math.sin(n.breathe) * .006).toFixed(4)} ${(1 + Math.sin(n.breathe) * .012).toFixed(4)})`);
    if (this.cheeks) {
      // Blush follows how warm the expression is, so a host goes pink exactly when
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
      const browBase = -size * 1.9;
      eye.brow.setAttribute('transform', `translate(0 ${(rise - browBase).toFixed(1)}) rotate(${angle.toFixed(2)} 0 ${browBase.toFixed(1)})`);
      eye.brow.setAttribute('opacity', 0.9);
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
      // Corrupted-frame expression band. Only when actually glitching, and rarely —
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
    if (fx.sweatdrop) {
      const show = this.emotion === 'annoyed' || this.emotion === 'surprised';
      fx.sweatdrop.setAttribute('opacity', show ? (0.72 + Math.sin(this.clock * 3) * .18).toFixed(2) : 0);
    }
    if (fx.anger) fx.anger.setAttribute('opacity', this.emotion === 'annoyed' ? (0.7 + Math.sin(this.clock * 7) * .25).toFixed(2) : 0);
    if (fx.speedlines) fx.speedlines.setAttribute('opacity', excited ? (0.45 + Math.sin(this.clock * 8) * .18).toFixed(2) : 0);
    if (fx.petals) {
      const show = this.emotion === 'tender' || this.emotion === 'happy';
      fx.petals.setAttribute('opacity', show ? .75 : 0);
      if (show) fx.petalNodes.forEach((petal, i) => {
        const t = (this.clock * .16 + i * .24) % 1;
        petal.setAttribute('transform', `translate(${Math.sin(t * 8 + i) * 55} ${t * 700 - 350}) rotate(${t * 280 + i * 40})`);
      });
    }
    if (this.visorGlow && excited) {
      this.visorGlow.setAttribute('opacity', (0.7 + Math.sin(this.clock * 9) * 0.25).toFixed(3));
    }
  }
}
