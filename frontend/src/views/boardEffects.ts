/**
 * Country rules that change the board away from the move itself, animated so they can
 * be followed by eye: a poisoned piece dying, France's queen leaving after France's
 * 15th move, Russia's nesting doll coming back as a smaller piece, a piece turning into
 * another (promotion, Ndongo's queen becoming the king, El Dorado becoming a queen) and
 * a USA pawn shooting the piece it takes without moving, and a UK pawn knifing the piece
 * straight in front of it.
 *
 * Worked out by comparing the placement before and after one move, so every board
 * (game, Game Review, Learn) can use it. Explosions have their own effect
 * (boardExplosion.ts); the moving piece's slide is boardMotion.ts.
 */
import { GamePiece } from '../models/game';
import { BoardParts, GAME_BOARD, piecesThatTravelled } from './boardMotion';
import './boardEffects.css';

export type BoardEffect =
  | { kind: 'poisoned' | 'retired' | 'vanished'; square: string; piece: GamePiece }
  | { kind: 'spawned' | 'transformed'; square: string; piece: GamePiece }
  | { kind: 'struck'; square: string; target: string; victim: GamePiece }
  | { kind: 'stabbed'; square: string; from: string; victim: GamePiece };

const key = (p: GamePiece) => `${p.color}:${p.type}`;
const enemyOf = (color: string) => (color === 'white' ? 'black' : 'white');

/**
 * What one move did beyond moving a piece and taking what stood on its square.
 * `countries` gives each side's country; `blast` the squares an explosion cleared.
 */
export function effectsOfMove(before: GamePiece[], after: GamePiece[], move: { from?: string; to?: string },
                              countries: { white: string; black: string }, blast: string[] = []): BoardEffect[] {
  const { from, to } = move;
  if (!from || !to) return [];
  const beforeAt = new Map(before.map(p => [p.position, p]));
  const afterAt = new Map(after.map(p => [p.position, p]));
  const mover = beforeAt.get(from);
  if (!mover) return [];
  const effects: BoardEffect[] = [];
  const country = (p: GamePiece) => countries[p.color];
  const stayed = afterAt.get(from);
  const inPlace = stayed !== undefined && key(stayed) === key(mover) && !afterAt.has(to) && beforeAt.has(to);
  // A USA pawn captures where it stands: the pawn lunges at its target and comes back.
  if (inPlace) effects.push({ kind: 'struck', square: from, target: to, victim: beforeAt.get(to)! });
  // A UK pawn takes the piece straight in front of it: with a knife.
  const victim = beforeAt.get(to);
  if (mover.type === 'pawn' && country(mover) === 'UK' && from[0] === to[0] && victim && victim.color !== mover.color
      && afterAt.get(to)?.color === mover.color) {
    effects.push({ kind: 'stabbed', square: to, from, victim });
  }
  // En passant takes a pawn beside the arrival square, on the mover's starting rank.
  const passant = mover.type === 'pawn' && from[0] !== to[0] ? `${to[0]}${from[1]}` : null;
  // Other pieces that moved with it (castling's rook) are not effects either.
  const others = piecesThatTravelled(before.filter(p => p.position !== from), after.filter(p => p.position !== to));
  const accounted = new Set([from, to, ...blast, ...others.flatMap(t => [t.from, t.to])]);
  for (const p of before) {
    if (accounted.has(p.position) || p.position === passant) continue;
    const now = afterAt.get(p.position);
    if (now && key(now) === key(p)) continue;
    if (now && now.color === p.color) {
      effects.push({ kind: 'transformed', square: p.position, piece: now });
    } else if (!now) {
      const poisoned = country({ ...p, color: enemyOf(p.color) } as GamePiece) === 'AUSTRALIA';
      const retired = country(p) === 'FRANCE' && p.type === 'queen';
      effects.push({ kind: retired ? 'retired' : poisoned ? 'poisoned' : 'vanished', square: p.position, piece: p });
    }
  }
  for (const p of after) {
    if (accounted.has(p.position) || beforeAt.has(p.position)) continue;
    effects.push({ kind: 'spawned', square: p.position, piece: p });
  }
  // The moving piece arrived as something else: a promotion, or El Dorado's crowning.
  const arrived = afterAt.get(to);
  if (arrived && !inPlace && arrived.color === mover.color && arrived.type !== mover.type) {
    effects.push({ kind: 'transformed', square: to, piece: arrived });
  }
  return effects;
}

const prefersReducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** A drawing of a piece that is no longer on the board, laid over its square, removed when done. */
function ghost(square: HTMLElement, src: string, flipped: boolean, extra = ''): HTMLImageElement {
  const img = document.createElement('img');
  img.src = src;
  img.alt = '';
  img.className = `board-effect-ghost ${extra}`.trim();
  img.setAttribute('aria-hidden', 'true');
  if (flipped) img.style.rotate = '180deg';
  square.appendChild(img);
  return img;
}

function badge(square: HTMLElement, text: string, cls: string, flipped: boolean) {
  const el = document.createElement('span');
  el.textContent = text;
  el.className = `board-effect-badge ${cls}`;
  el.setAttribute('aria-hidden', 'true');
  if (flipped) el.style.rotate = '180deg';
  square.appendChild(el);
  return el;
}

/**
 * A layer over the whole board for effects that cross squares, and the centre of a square
 * in the board's own coordinates (the flipped game board is rotated half a turn, so
 * screen positions are turned back into its own).
 */
function overlay(board: HTMLElement, flipped: boolean) {
  if (getComputedStyle(board).position === 'static') board.style.position = 'relative';
  const box = board.getBoundingClientRect();
  const W = board.clientWidth, H = board.clientHeight;
  const local = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    const x = r.left + r.width / 2 - box.left - board.clientLeft, y = r.top + r.height / 2 - box.top - board.clientTop;
    return flipped ? { x: W - x, y: H - y } : { x, y };
  };
  const layer = document.createElement('div');
  layer.className = 'board-effect-layer';
  layer.setAttribute('aria-hidden', 'true');
  board.appendChild(layer);
  const place = (el: HTMLElement, x: number, y: number) => Object.assign(el.style, { left: `${x}px`, top: `${y}px` });
  return { layer, local, place };
}

// A pistol drawn pointing right (viewBox 64 x 40); its grip is at (16, 24), its muzzle at (61, 13.5).
const PISTOL = `<svg viewBox="0 0 64 40" xmlns="http://www.w3.org/2000/svg">
  <path d="M10 19h16l-4 18a2.5 2.5 0 0 1-2.5 2H11a2.5 2.5 0 0 1-2.4-3z" fill="#6b4429" stroke="#2a1a10" stroke-width="1.2"/>
  <path d="M13 23h9M12.5 27h9M12 31h9" stroke="#4a2e1b" stroke-width="1"/>
  <path d="M26 19q1.5 9 8 9h2v-9" fill="none" stroke="#262a31" stroke-width="2.6"/>
  <path d="M30.5 19l-1.2 6" stroke="#262a31" stroke-width="2.2" stroke-linecap="round"/>
  <rect x="4" y="8" width="57" height="11" rx="2" fill="#3a414c" stroke="#1d2127" stroke-width="1.2"/>
  <rect x="6" y="9.5" width="52" height="2" rx="1" fill="#a9b4c2" opacity=".55"/>
  <path d="M8 15h48" stroke="#262a31" stroke-width="1"/>
  <rect x="55" y="5.5" width="3" height="3" fill="#3a414c"/>
</svg>`;
const GRIP = { x: 16 / 64, y: 24 / 40 }, MUZZLE = { x: 61 / 64, y: 13.5 / 40 };

// A small knife drawn pointing right (viewBox 48 x 16); its handle's middle is at (8, 8).
const KNIFE = `<svg viewBox="0 0 48 16" xmlns="http://www.w3.org/2000/svg">
  <rect x="1" y="5" width="15" height="6" rx="2.5" fill="#5a3a22" stroke="#2a1a10" stroke-width="1"/>
  <circle cx="5" cy="8" r=".9" fill="#d9c08a"/><circle cx="11" cy="8" r=".9" fill="#d9c08a"/>
  <rect x="15.5" y="3" width="2.6" height="10" rx="1" fill="#8b929c" stroke="#3a3f46" stroke-width=".8"/>
  <path d="M18 5.2h20q7 0 9 2.8q-4 3.2-11 3.2H18z" fill="#dfe5ec" stroke="#59616b" stroke-width=".9"/>
  <path d="M19 6.6h19q4 0 6 1.2" fill="none" stroke="#fff" stroke-width=".9" opacity=".8"/>
</svg>`;
const HANDLE = { x: 8 / 48, y: .5 };

/**
 * A UK pawn's capture straight ahead: it draws a small knife at its own square, draws
 * back, lunges into the square in front, slashes the piece there and it topples away.
 * Replaces the plain slide for this move.
 */
function stab(board: HTMLElement, from: HTMLElement | null, to: HTMLElement, pawn: HTMLElement | null,
              victimSrc: string, flipped: boolean) {
  if (!from) return;
  const { layer, local, place } = overlay(board, flipped);
  const a = local(from), b = local(to);
  const size = to.getBoundingClientRect().width;
  const ux = (b.x - a.x) / (Math.hypot(b.x - a.x, b.y - a.y) || 1), uy = (b.y - a.y) / (Math.hypot(b.x - a.x, b.y - a.y) || 1);
  const turn = flipped ? ' rotate(180deg)' : '';
  const D = 900;
  // Lunge from its own square if it was sliding there; a pawn already standing on the
  // square (dropped there, or shown before the server answered) strikes from where it is.
  const running = pawn?.getAnimations() ?? [];
  const s0 = running.length ? -1 : 0;
  // Where the pawn is, as an offset from its new square (in squares), through the move.
  const path = [
    { at: 0, d: s0 },          // on its square, knife coming out
    { at: .3, d: s0 },
    { at: .42, d: s0 - .12 },  // draws back
    { at: .56, d: .1 },        // lunges, a little past the middle of the square
    { at: .7, d: 0 },
    { at: 1, d: 0 },
  ];
  const dist = Math.hypot(b.x - a.x, b.y - a.y);
  for (const el of running) el.cancel();
  // While it stands on its old square, the pawn must paint over the squares around it.
  // and, once there, over the piece it is taking (whose drawing stays until it falls).
  const lift = to.style.zIndex, front = pawn ? [pawn.style.zIndex, pawn.style.position] : null;
  to.style.zIndex = '3';
  if (pawn) {
    if (getComputedStyle(pawn).position === 'static') pawn.style.position = 'relative';
    pawn.style.zIndex = '5';
  }
  const settle = () => {
    to.style.zIndex = lift;
    if (pawn && front) [pawn.style.zIndex, pawn.style.position] = front;
  };
  if (!pawn) settle();
  pawn?.animate(path.map(k => ({ offset: k.at, transform: `translate(${ux * dist * k.d}px, ${uy * dist * k.d}px)${turn}` })),
                { duration: D, easing: 'ease-in-out' })
    .finished.then(settle, settle);

  // The knife is held at the pawn's side, pointing ahead, and goes with it.
  const kw = size * .6, kh = kw / 3;
  const side = { x: -uy, y: ux };
  const hand = (d: number) => ({ x: b.x + ux * (dist * d + size * .1) + side.x * size * .22,
                                 y: b.y + uy * (dist * d + size * .1) + side.y * size * .22 });
  const angle = Math.atan2(uy, ux);
  const knife = document.createElement('div');
  knife.className = 'board-effect-knife';
  knife.innerHTML = KNIFE;
  Object.assign(knife.style, { width: `${kw}px`, height: `${kh}px`, transformOrigin: `${HANDLE.x * 100}% 50%` });
  place(knife, -HANDLE.x * kw, -HANDLE.y * kh);
  layer.appendChild(knife);
  const at = (d: number, extra = '') => { const h = hand(d); return `translate(${h.x}px, ${h.y}px) rotate(${angle}rad)${extra}`; };
  knife.animate([
    { offset: 0, transform: at(s0, ' rotate(-70deg) scale(.2)'), opacity: 0 },
    { offset: .2, transform: at(s0, ' rotate(10deg) scale(1.1)'), opacity: 1 },
    { offset: .3, transform: at(s0), opacity: 1 },
    { offset: .42, transform: at(s0 - .12), opacity: 1 },
    { offset: .56, transform: at(.1, ' rotate(-8deg)'), opacity: 1 },
    { offset: .7, transform: at(0, ' rotate(14deg)'), opacity: 1 },
    { offset: .85, transform: at(0), opacity: 1 },
    { offset: 1, transform: at(0, ' scale(.3)'), opacity: 0 },
  ], { duration: D, easing: 'ease-in-out', fill: 'forwards' }).finished.then(() => layer.remove(), () => layer.remove());

  // The slash across the piece as the knife lands.
  const HIT = D * .56;
  const slash = document.createElement('div');
  slash.className = 'board-effect-slash';
  Object.assign(slash.style, { width: `${size * .8}px`, height: `${Math.max(3, size * .06)}px` });
  place(slash, b.x - size * .4, b.y - size * .03);
  layer.appendChild(slash);
  slash.animate([{ opacity: 1, clipPath: 'inset(0 100% 0 0)', transform: 'rotate(-35deg)' },
                 { opacity: 1, clipPath: 'inset(0 0 0 0)', transform: 'rotate(-35deg)', offset: .4 },
                 { opacity: 0, clipPath: 'inset(0 0 0 0)', transform: 'rotate(-35deg) scaleY(.4)' }],
                { duration: 280, delay: HIT, fill: 'both', easing: 'ease-out' });

  // The piece taken stands its ground until the blade lands, then reels and topples.
  const g = ghost(to, victimSrc, flipped);
  const back = `translate(${ux * size * .3}px, ${uy * size * .3}px)`;
  done(g)(g.animate([
    { transform: 'none', filter: 'none', opacity: 1 },
    { transform: 'none', filter: 'none', opacity: 1, offset: (HIT - 20) / (HIT + 520) },
    { transform: `translate(${ux * size * .08}px, ${uy * size * .08}px)`, filter: 'brightness(1.6) sepia(1) hue-rotate(-40deg) saturate(4)', opacity: 1, offset: (HIT + 80) / (HIT + 520) },
    { transform: `${back} rotate(70deg) scale(.75)`, filter: 'none', opacity: 0 },
  ], { duration: HIT + 520, easing: 'ease-in', fill: 'forwards' }));
}

/**
 * A USA pawn's in-place capture: the pawn draws a pistol, aims at the piece it takes and
 * fires; a muzzle flash, a tracer, and the piece is blown back off the board.
 * Drawn in a layer over the board, in the board's own coordinates (the flipped game
 * board is rotated half a turn, so screen positions are turned back into its own).
 */
function shoot(board: HTMLElement, from: HTMLElement, target: HTMLElement | null, pawn: HTMLElement | null,
               victimSrc: string, flipped: boolean) {
  if (!target) return;
  const { layer, local, place } = overlay(board, flipped);
  const a = local(from), b = local(target);
  const size = from.getBoundingClientRect().width;
  const angle = Math.atan2(b.y - a.y, b.x - a.x);
  // Keep the grip below the barrel on screen: mirror the gun when it points left there.
  const mirror = (flipped ? -(b.x - a.x) : b.x - a.x) < 0 ? -1 : 1;
  const ux = Math.cos(angle), uy = Math.sin(angle);
  const gw = size * .8, gh = gw * 40 / 64;
  // The grip sits in the pawn's hand: a little toward the target, a little up the square.
  const hand = { x: a.x + ux * size * .28, y: a.y + uy * size * .28 + (flipped ? 1 : -1) * size * .04 };
  const dx = (MUZZLE.x - GRIP.x) * gw, dy = (MUZZLE.y - GRIP.y) * gh * mirror;
  const muzzle = { x: hand.x + dx * ux - dy * uy, y: hand.y + dx * uy + dy * ux };

  const gun = document.createElement('div');
  gun.className = 'board-effect-gun';
  gun.innerHTML = PISTOL;
  Object.assign(gun.style, { width: `${gw}px`, height: `${gh}px`, transformOrigin: `${GRIP.x * 100}% ${GRIP.y * 100}%` });
  place(gun, hand.x - GRIP.x * gw, hand.y - GRIP.y * gh);
  layer.appendChild(gun);
  const aim = `rotate(${angle}rad) scaleY(${mirror})`;
  const recoil = `translate(${-ux * size * .08}px, ${-uy * size * .08}px) rotate(${angle - mirror * .35}rad) scaleY(${mirror})`;
  // Drawn (0-30%), aimed, fired at 45% with a kick, held, put away.
  gun.animate([
    { transform: `rotate(${angle + mirror * 1.2}rad) scaleY(${mirror}) scale(.2)`, opacity: 0 },
    { transform: `${aim} scale(1.08)`, opacity: 1, offset: .2 },
    { transform: aim, opacity: 1, offset: .43 },
    { transform: recoil, opacity: 1, offset: .5 },
    { transform: aim, opacity: 1, offset: .62 },
    { transform: aim, opacity: 1, offset: .85 },
    { transform: `${aim} scale(.3)`, opacity: 0 },
  ], { duration: 1300, easing: 'ease-out', fill: 'forwards' }).finished.then(() => layer.remove(), () => layer.remove());
  pawn?.animate([
    { transform: `${flipped ? 'rotate(180deg)' : 'none'}` },
    { transform: `translate(${-ux * size * .05}px, ${-uy * size * .05}px)${flipped ? ' rotate(180deg)' : ''}`, offset: .5 },
    { transform: `${flipped ? 'rotate(180deg)' : 'none'}` },
  ], { duration: 1300, easing: 'ease-out' });

  const FIRE = 1300 * .45;
  const flash = document.createElement('div');
  flash.className = 'board-effect-flash';
  Object.assign(flash.style, { width: `${size * .55}px`, height: `${size * .55}px` });
  place(flash, muzzle.x - size * .275, muzzle.y - size * .275);
  layer.appendChild(flash);
  flash.animate([{ opacity: 0, transform: 'scale(.2)' }, { opacity: 1, transform: 'scale(1.2)', offset: .3 }, { opacity: 0, transform: 'scale(.8)' }],
                { duration: 160, delay: FIRE, fill: 'both' });

  const length = Math.hypot(b.x - muzzle.x, b.y - muzzle.y);
  const tracer = document.createElement('div');
  tracer.className = 'board-effect-tracer';
  Object.assign(tracer.style, { width: `${length}px`, transform: `rotate(${Math.atan2(b.y - muzzle.y, b.x - muzzle.x)}rad)` });
  place(tracer, muzzle.x, muzzle.y - 1.5);
  layer.appendChild(tracer);
  tracer.animate([{ clipPath: 'inset(0 100% 0 0)', opacity: 1 }, { clipPath: 'inset(0 0 0 0)', opacity: 1, offset: .45 }, { clipPath: 'inset(0 0 0 100%)', opacity: 0 }],
                 { duration: 170, delay: FIRE, fill: 'both', easing: 'linear' });

  const HIT = FIRE + 75;
  const spark = document.createElement('div');
  spark.className = 'board-effect-hit';
  Object.assign(spark.style, { width: `${size * .7}px`, height: `${size * .7}px` });
  place(spark, b.x - size * .35, b.y - size * .35);
  layer.appendChild(spark);
  spark.animate([{ opacity: 0, transform: 'scale(.3)' }, { opacity: 1, transform: 'scale(1)', offset: .25 }, { opacity: 0, transform: 'scale(1.5)' }],
                { duration: 300, delay: HIT, fill: 'both' });

  // The piece that was shot: still there until the bullet lands, then blown back and gone.
  const g = ghost(target, victimSrc, flipped);
  const kx = ux * size * .55, ky = uy * size * .55, spin = (flipped ? -ux : ux) >= 0 ? 80 : -80;
  done(g)(g.animate([
    { transform: 'none', filter: 'none', opacity: 1 },
    { transform: 'none', filter: 'none', opacity: 1, offset: HIT / (HIT + 500) },
    { transform: `translate(${kx * .25}px, ${ky * .25}px)`, filter: 'brightness(2.4)', opacity: 1, offset: (HIT + 60) / (HIT + 500) },
    { transform: `translate(${kx}px, ${ky}px) rotate(${spin}deg) scale(.7)`, filter: 'brightness(1)', opacity: 0 },
  ], { duration: HIT + 500, easing: 'ease-out', fill: 'forwards' }));
}

const done = (el: Element) => (anim: Animation) => anim.finished.then(() => el.remove(), () => el.remove());

/**
 * Play `effects` on a board. `imageOf` draws a piece that has left the board; the game
 * board is rotated when flipped, so its overlays are turned back upright.
 */
export function playEffects(board: HTMLElement | null, effects: BoardEffect[], imageOf: (p: GamePiece) => string,
                            flipped = false, parts: BoardParts = GAME_BOARD): void {
  if (!board || effects.length === 0 || prefersReducedMotion()) return;
  const squareAt = (sq: string) => board.querySelector<HTMLElement>(`${parts.square}[data-square="${sq}"]`);
  const pieceAt = (sq: string) => squareAt(sq)?.querySelector<HTMLElement>(parts.piece) ?? null;
  const turn = flipped ? ' rotate(180deg)' : '';
  for (const effect of effects) {
    const square = squareAt(effect.square);
    if (!square || typeof square.animate !== 'function') continue;
    if (effect.kind === 'poisoned') {
      // Turns sickly green, shudders and sinks away, under a skull.
      const g = ghost(square, imageOf(effect.piece), flipped, 'is-poisoned');
      done(g)(g.animate([
        { transform: 'translateY(0) scale(1)', filter: 'none', opacity: 1 },
        { transform: 'translateX(-3%) scale(1.04)', filter: 'sepia(1) hue-rotate(60deg) saturate(3) drop-shadow(0 0 8px #27ae60)', opacity: 1, offset: .3 },
        { transform: 'translateX(3%) scale(1)', filter: 'sepia(1) hue-rotate(60deg) saturate(3) drop-shadow(0 0 10px #27ae60)', opacity: .9, offset: .5 },
        { transform: 'translateY(18%) scale(.55)', filter: 'sepia(1) hue-rotate(60deg) saturate(3) blur(1px)', opacity: 0 },
      ], { duration: 900, easing: 'ease-in', fill: 'forwards' }));
      const b = badge(square, '☠', 'is-poison', flipped);
      done(b)(b.animate([
        { opacity: 0, transform: `translateY(10%) scale(.6)${turn}` },
        { opacity: 1, transform: `translateY(-25%) scale(1.15)${turn}`, offset: .35 },
        { opacity: 0, transform: `translateY(-60%) scale(1)${turn}` },
      ], { duration: 1100, easing: 'ease-out', fill: 'forwards' }));
    } else if (effect.kind === 'retired') {
      // France's queen bows out: she rises in a golden glow and fades.
      const g = ghost(square, imageOf(effect.piece), flipped, 'is-retired');
      done(g)(g.animate([
        { transform: 'translateY(0)', filter: 'drop-shadow(0 0 0 #ffd76a)', opacity: 1 },
        { transform: 'translateY(-8%)', filter: 'drop-shadow(0 0 12px #ffd76a) brightness(1.3)', opacity: 1, offset: .35 },
        { transform: 'translateY(-45%)', filter: 'drop-shadow(0 0 16px #ffd76a) brightness(1.6)', opacity: 0 },
      ], { duration: 1000, easing: 'ease-in', fill: 'forwards' }));
      const b = badge(square, '✦', 'is-retired', flipped);
      done(b)(b.animate([
        { opacity: 0, transform: `scale(.4)${turn}` },
        { opacity: 1, transform: `scale(1.3)${turn}`, offset: .4 },
        { opacity: 0, transform: `scale(1.8)${turn}` },
      ], { duration: 900, easing: 'ease-out', fill: 'forwards' }));
    } else if (effect.kind === 'vanished') {
      const g = ghost(square, imageOf(effect.piece), flipped);
      done(g)(g.animate([{ opacity: 1, transform: 'scale(1)' }, { opacity: 0, transform: 'scale(.6)' }],
                        { duration: 450, easing: 'ease-in', fill: 'forwards' }));
    } else if (effect.kind === 'spawned' || effect.kind === 'transformed') {
      // A new piece pops into place (Russia's nesting doll); a changed one flashes.
      const piece = pieceAt(effect.square);
      if (piece) {
        piece.animate(effect.kind === 'spawned'
          ? [{ transform: `scale(.2)${turn}`, opacity: 0 }, { transform: `scale(1.15)${turn}`, opacity: 1, offset: .6 }, { transform: `scale(1)${turn}`, opacity: 1 }]
          : [{ transform: `scale(1.25)${turn}`, filter: 'brightness(2.2) drop-shadow(0 0 10px #fff3b0)' }, { transform: `scale(1)${turn}`, filter: 'none' }],
          { duration: effect.kind === 'spawned' ? 500 : 600, easing: 'cubic-bezier(.2,.8,.3,1.2)' });
      }
      const ring = document.createElement('span');
      ring.className = `board-effect-ring is-${effect.kind}`;
      ring.setAttribute('aria-hidden', 'true');
      square.appendChild(ring);
      done(ring)(ring.animate([{ opacity: .9, transform: 'scale(.4)' }, { opacity: 0, transform: 'scale(1.35)' }],
                              { duration: 600, easing: 'ease-out', fill: 'forwards' }));
    } else if (effect.kind === 'struck') {
      shoot(board, square, squareAt(effect.target), pieceAt(effect.square), imageOf(effect.victim), flipped);
    } else if (effect.kind === 'stabbed') {
      stab(board, squareAt(effect.from), square, pieceAt(effect.square), imageOf(effect.victim), flipped);
    }
  }
}
