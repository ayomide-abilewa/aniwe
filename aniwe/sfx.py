"""Booth sound effects, synthesised in the browser with Web Audio.

Using Web Audio instead of mp3 files means no assets folder, nothing to download,
no licensing to worry about, and it still works with the wifi off.

Note: there's no "wrong answer" buzzer in here, on purpose. Low scores get the
short warm chime. Don't buzz at someone with a queue watching.
"""

import json

import streamlit.components.v1 as components

# rank -> (fanfare notes in Hz, applause seconds, applause gain).
# S is deliberately over the top; we want the queue to look up.
_RANK_SOUNDS: dict[str, tuple[tuple[float, ...], float, float]] = {
    "S": ((523.25, 659.25, 783.99, 1046.50), 2.6, 0.34),
    "A": ((523.25, 659.25, 783.99), 1.8, 0.24),
    "B": ((523.25, 659.25), 1.1, 0.16),
    "C": ((493.88, 587.33), 0.8, 0.11),
    "D": ((440.00, 554.37), 0.7, 0.09),
}

_JS = """
<script>
(function () {
  const CFG = __CFG__;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return;
  const ctx = new AC();
  // Chrome won't start audio before a user gesture. By the score screen they've
  // clicked plenty, but resume() costs nothing.
  if (ctx.state === "suspended") ctx.resume();
  const t0 = ctx.currentTime + 0.05;

  function noiseBuffer(seconds) {
    const len = Math.max(1, Math.floor(ctx.sampleRate * seconds));
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;
    return buf;
  }

  // Snare roll: short noise bursts, getting faster.
  function drumroll(start, seconds) {
    let t = start, step = 0.055;
    while (t < start + seconds) {
      const src = ctx.createBufferSource();
      src.buffer = noiseBuffer(0.05);
      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass"; bp.frequency.value = 1900; bp.Q.value = 0.9;
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.14, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.05);
      src.connect(bp); bp.connect(g); g.connect(ctx.destination);
      src.start(t); src.stop(t + 0.05);
      t += step;
      step = Math.max(0.022, step * 0.93);   // accelerate
    }
  }

  // Applause: filtered noise with a swell so it doesn't just click on.
  function applause(start, seconds, gain) {
    if (seconds <= 0) return;
    const src = ctx.createBufferSource();
    src.buffer = noiseBuffer(seconds);
    const hp = ctx.createBiquadFilter();
    hp.type = "highpass"; hp.frequency.value = 900;
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass"; lp.frequency.value = 5200;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, start);
    g.gain.exponentialRampToValueAtTime(gain, start + 0.18);
    g.gain.exponentialRampToValueAtTime(0.0001, start + seconds);
    src.connect(hp); hp.connect(lp); lp.connect(g); g.connect(ctx.destination);
    src.start(start); src.stop(start + seconds);
  }

  function fanfare(start, notes) {
    notes.forEach(function (hz, i) {
      const t = start + i * 0.13;
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(hz, t);
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.22, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.42);
      osc.connect(g); g.connect(ctx.destination);
      osc.start(t); osc.stop(t + 0.45);
    });
  }

  const roll = CFG.roll;
  if (roll > 0) drumroll(t0, roll);
  fanfare(t0 + roll, CFG.notes);
  applause(t0 + roll + 0.1, CFG.applause, CFG.gain);
})();
</script>
"""


def play_rank(letter: str, roll_seconds: float = 1.1) -> None:
    """Drumroll, then a fanfare sized to the rank."""
    notes, applause_seconds, gain = _RANK_SOUNDS.get(letter, _RANK_SOUNDS["C"])
    config = {
        "notes": list(notes),
        "applause": applause_seconds,
        "gain": gain,
        "roll": roll_seconds,
    }
    components.html(_JS.replace("__CFG__", json.dumps(config)), height=0)


def play_shutter() -> None:
    """Two quick clicks so the capture actually feels like a capture."""
    config = {"notes": [1400.0, 900.0], "applause": 0.0, "gain": 0.0, "roll": 0.0}
    components.html(_JS.replace("__CFG__", json.dumps(config)), height=0)
