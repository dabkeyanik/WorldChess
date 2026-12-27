/**
 * Move and capture sounds, synthesised in the browser (no audio files).
 * A short filtered click with a low knock reads as a piece set down on wood.
 */
export type BoardSound = 'move' | 'capture' | 'end' | 'explosion' | 'big-explosion';

const MUTE_KEY = 'worldchess_sound_muted';
let context: AudioContext | null = null;

export const isSoundMuted = () => {
  try { return localStorage.getItem(MUTE_KEY) === '1'; } catch { return false; }
};

export const setSoundMuted = (muted: boolean) => {
  try { localStorage.setItem(MUTE_KEY, muted ? '1' : '0'); } catch { /* private mode */ }
};

function audio(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const Ctor = window.AudioContext ?? (window as any).webkitAudioContext;
  if (!Ctor) return null;
  context ??= new Ctor();
  if (context.state === 'suspended') void context.resume();
  return context;
}

function knock(ctx: AudioContext, at: number, pitch: number, gain: number, length: number, attack = 0) {
  // Body of the sound: a quickly falling low tone.
  const osc = ctx.createOscillator();
  const body = ctx.createGain();
  osc.type = 'triangle';
  osc.frequency.setValueAtTime(pitch, at);
  osc.frequency.exponentialRampToValueAtTime(pitch * 0.55, at + length);
  if (attack > 0) {
    // A short fade-in: a chime, not a knock.
    body.gain.setValueAtTime(0.0001, at);
    body.gain.linearRampToValueAtTime(gain, at + attack);
  } else {
    body.gain.setValueAtTime(gain, at);
  }
  body.gain.exponentialRampToValueAtTime(0.0001, at + length);
  osc.connect(body).connect(ctx.destination);
  osc.start(at);
  osc.stop(at + length + 0.02);

  // Contact: a few milliseconds of band-passed noise.
  const frames = Math.floor(ctx.sampleRate * 0.03);
  const buffer = ctx.createBuffer(1, frames, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < frames; i++) data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / frames, 4);
  const noise = ctx.createBufferSource();
  noise.buffer = buffer;
  const band = ctx.createBiquadFilter();
  band.type = 'bandpass';
  band.frequency.value = pitch * 9;
  band.Q.value = 1.4;
  const click = ctx.createGain();
  click.gain.value = attack > 0 ? gain * 0.3 : gain * 0.9;
  noise.connect(band).connect(click).connect(ctx.destination);
  noise.start(at);
}

/**
 * An explosion: a burst of noise whose brightness falls away (the blast and
 * its rumble), a deep falling thump under it, and a few late crackles.
 * `size` 1 is a 3×3 blast; Jeff's 5×5 one is bigger and longer.
 */
function boom(ctx: AudioContext, at: number, size: number) {
  const length = 0.55 + 0.35 * (size - 1);
  const out = ctx.createDynamicsCompressor();   // keeps the peak in line with the other sounds
  out.threshold.value = -14;
  out.ratio.value = 6;
  out.connect(ctx.destination);

  const frames = Math.floor(ctx.sampleRate * length);
  const buffer = ctx.createBuffer(1, frames, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  let brown = 0;
  for (let i = 0; i < frames; i++) {
    // Mostly brown noise (a rumble) with some white noise (the crack).
    brown = (brown + 0.02 * (Math.random() * 2 - 1)) / 1.02;
    data[i] = (brown * 3.2 + (Math.random() * 2 - 1) * 0.35) * Math.pow(1 - i / frames, 1.6);
  }
  const noise = ctx.createBufferSource();
  noise.buffer = buffer;
  const low = ctx.createBiquadFilter();
  low.type = 'lowpass';
  low.frequency.setValueAtTime(3200, at);
  low.frequency.exponentialRampToValueAtTime(140, at + length);
  const body = ctx.createGain();
  body.gain.setValueAtTime(0.0001, at);
  body.gain.exponentialRampToValueAtTime(0.75 + 0.15 * (size - 1), at + 0.012);
  body.gain.exponentialRampToValueAtTime(0.0001, at + length);
  noise.connect(low).connect(body).connect(out);
  noise.start(at);

  const osc = ctx.createOscillator();
  const thump = ctx.createGain();
  osc.type = 'sine';
  osc.frequency.setValueAtTime(110, at);
  osc.frequency.exponentialRampToValueAtTime(32, at + 0.4 * size);
  thump.gain.setValueAtTime(0.0001, at);
  thump.gain.exponentialRampToValueAtTime(0.6, at + 0.01);
  thump.gain.exponentialRampToValueAtTime(0.0001, at + 0.45 * size);
  osc.connect(thump).connect(out);
  osc.start(at);
  osc.stop(at + 0.5 * size);

  // Debris landing.
  for (let i = 0; i < 3 + 2 * size; i++) {
    knock(ctx, at + 0.12 + Math.random() * 0.3 * size, 380 + Math.random() * 500, 0.05, 0.04);
  }
}

/** Play a board sound, `delaySeconds` from now (to line up with an animation). */
export function playBoardSound(sound: BoardSound, delaySeconds = 0): void {
  if (isSoundMuted()) return;
  const ctx = audio();
  if (!ctx) return;
  const now = ctx.currentTime + 0.005 + delaySeconds;
  if (sound === 'explosion' || sound === 'big-explosion') {
    boom(ctx, now, sound === 'big-explosion' ? 2 : 1);
  } else if (sound === 'move') {
    knock(ctx, now, 190, 0.32, 0.09);
  } else if (sound === 'capture') {
    knock(ctx, now, 150, 0.42, 0.12);
    knock(ctx, now + 0.045, 240, 0.22, 0.07);
  } else {
    // Measured offline: about as loud as a move (it was ~4 dB quieter), no clipping.
    [392, 523, 659].forEach((f, i) => knock(ctx, now + i * 0.11, f, 0.26, 0.35, 0.005));
  }
}
