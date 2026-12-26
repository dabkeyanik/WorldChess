/**
 * Move and capture sounds, synthesised in the browser (no audio files).
 * A short filtered click with a low knock reads as a piece set down on wood.
 */
export type BoardSound = 'move' | 'capture' | 'end';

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

export function playBoardSound(sound: BoardSound): void {
  if (isSoundMuted()) return;
  const ctx = audio();
  if (!ctx) return;
  const now = ctx.currentTime + 0.005;
  if (sound === 'move') {
    knock(ctx, now, 190, 0.32, 0.09);
  } else if (sound === 'capture') {
    knock(ctx, now, 150, 0.42, 0.12);
    knock(ctx, now + 0.045, 240, 0.22, 0.07);
  } else {
    // Measured offline: about as loud as a move (it was ~4 dB quieter), no clipping.
    [392, 523, 659].forEach((f, i) => knock(ctx, now + i * 0.11, f, 0.26, 0.35, 0.005));
  }
}
