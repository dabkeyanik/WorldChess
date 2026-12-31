/**
 * Country rules that change the board away from the move itself, animated so they can
 * be followed by eye: a poisoned piece dying, France's queen beheaded after France's
 * 15th move, Russia's nesting doll coming back as a smaller piece, a piece turning into
 * another (promotion, Ndongo's queen becoming the king, El Dorado becoming a queen) and
 * a USA pawn shooting the piece it takes without moving, a UK pawn knifing the piece
 * straight in front of it, a piece poisoned by taking an Australian bishop, El Dorado
 * crowned on its secret square, and the king taken at the end of the game.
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
  | { kind: 'spawned' | 'transformed' | 'mourning'; square: string; piece: GamePiece }
  | { kind: 'struck'; square: string; target: string; victim: GamePiece }
  | { kind: 'stabbed'; square: string; from: string; victim: GamePiece }
  | { kind: 'unnested'; square: string; piece: GamePiece; shell: GamePiece }
  | { kind: 'envenomed' | 'gilded'; square: string; piece: GamePiece }
  | { kind: 'regicide'; square: string; victim: GamePiece };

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
  // Taking an Australian bishop poisons the piece that took it.
  const taker = afterAt.get(to);
  if (victim && victim.type === 'bishop' && country(victim) === 'AUSTRALIA' && taker && taker.color === mover.color) {
    effects.push({ kind: 'envenomed', square: to, piece: taker });
  }
  // Taking the king ends the game. (Shots and stabs show their own capture.)
  if (victim && victim.type === 'king' && victim.color !== mover.color && !inPlace
      && !effects.some(e => e.kind === 'stabbed')) {
    effects.push({ kind: 'regicide', square: to, victim });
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
      // Ndongo's other queen, crowned king when her twin falls, weeps as she takes the crown.
      const mourning = country(p) === 'NDONGO' && p.type === 'queen' && now.type === 'king';
      effects.push({ kind: mourning ? 'mourning' : 'transformed', square: p.position, piece: now });
    } else if (!now) {
      const poisoned = country({ ...p, color: enemyOf(p.color) } as GamePiece) === 'AUSTRALIA';
      const retired = country(p) === 'FRANCE' && p.type === 'queen';
      effects.push({ kind: retired ? 'retired' : poisoned ? 'poisoned' : 'vanished', square: p.position, piece: p });
    }
  }
  for (const p of after) {
    if (accounted.has(p.position) || beforeAt.has(p.position)) continue;
    // Russia's nesting doll: the piece just taken opens up to show the next, smaller one.
    const shell = beforeAt.get(to);
    if (country(p) === 'RUSSIA' && shell && shell.color === p.color) {
      effects.push({ kind: 'unnested', square: p.position, piece: p, shell });
    } else {
      effects.push({ kind: 'spawned', square: p.position, piece: p });
    }
  }
  // The moving piece arrived as something else: a promotion, or El Dorado's crowning.
  const arrived = afterAt.get(to);
  if (arrived && !inPlace && arrived.color === mover.color && arrived.type !== mover.type) {
    // Colombia's El Dorado crowned on its secret square (a pawn reaching the back rank
    // could be either, so it gets the promotion's flash).
    const eldorado = country(mover) === 'COLOMBIA' && arrived.type === 'queen' && mover.type !== 'pawn';
    effects.push({ kind: eldorado ? 'gilded' : 'transformed', square: to, piece: arrived });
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

// A small guillotine (viewBox 100 x 100): two posts, a crossbar, and the stocks at its foot.
const GUILLOTINE = `<svg viewBox="0 0 100 100" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
  <rect x="10" y="2" width="9" height="96" rx="1.5" fill="#7a4a26" stroke="#3b2210" stroke-width="1.5"/>
  <rect x="81" y="2" width="9" height="96" rx="1.5" fill="#7a4a26" stroke="#3b2210" stroke-width="1.5"/>
  <rect x="6" y="0" width="88" height="8" rx="2" fill="#8d5a30" stroke="#3b2210" stroke-width="1.5"/>
  <rect x="12" y="3" width="5" height="93" fill="#a06a3c" opacity=".5"/>
  <rect x="83" y="3" width="5" height="93" fill="#a06a3c" opacity=".5"/>
</svg>`;
const BLADE = `<svg viewBox="0 0 64 30" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">
  <rect x="0" y="0" width="64" height="9" fill="#5b3a1e" stroke="#2c1a0b" stroke-width="1.2"/>
  <path d="M0 9h64v6L0 30z" fill="#c9d2dc" stroke="#59616b" stroke-width="1.2"/>
  <path d="M2 11h58" stroke="#fff" stroke-width="1.4" opacity=".8"/>
</svg>`;

/**
 * France's queen leaves after France's 15th move under a guillotine: it drops in over
 * her square, she trembles, the blade falls, her crowned head tumbles off and her body
 * topples; the guillotine is then lifted away.
 */
function behead(square: HTMLElement, src: string, flipped: boolean) {
  const D = 1700, NECK = 36;  // the neck, as % down the queen's drawing
  // One stage, turned upright as a whole on the flipped board, so each part can spin
  // about its own centre.
  const stage = document.createElement('span');
  stage.className = 'board-effect-stage';
  stage.setAttribute('aria-hidden', 'true');
  if (flipped) stage.style.rotate = '180deg';
  square.appendChild(stage);
  const half = (cls: string) => {
    const img = document.createElement('img');
    img.src = src;
    img.alt = '';
    img.className = `queen-part ${cls}`;
    stage.appendChild(img);
    return img;
  };
  const frame = document.createElement('span');
  frame.className = 'board-effect-guillotine';
  frame.innerHTML = `${GUILLOTINE}<span class="blade">${BLADE}</span><span class="chop"></span>`;
  // The guillotine drops in, waits, and is lifted away once it is done.
  steps(frame, [
    { offset: 0, transform: 'translateY(-40%)', opacity: 0, easing: 'cubic-bezier(.3,1.4,.5,1)' },
    { offset: .16, transform: 'translateY(0)', opacity: 1 },
    { offset: .78, transform: 'translateY(0)', opacity: 1, easing: 'ease-in' },
    { offset: 1, transform: 'translateY(-30%)', opacity: 0 },
  ], { duration: D, fill: 'forwards' }).finished.then(() => stage.remove(), () => stage.remove());
  // The blade: raised under the crossbar, falls to the neck at 44%, rises again.
  const blade = frame.querySelector<HTMLElement>('.blade')!;
  steps(blade, [
    { offset: 0, top: '6%' },
    { offset: .34, top: '6%', easing: 'cubic-bezier(.5,0,1,1)' },
    { offset: .44, top: '30%' },
    { offset: .66, top: '30%', easing: 'ease-in-out' },
    { offset: .82, top: '6%' },
    { offset: 1, top: '6%' },
  ], { duration: D, fill: 'forwards' });
  const chop = frame.querySelector<HTMLElement>('.chop')!;
  steps(chop, [{ opacity: 0, transform: 'scaleX(.2)' }, { opacity: 1, transform: 'scaleX(1.1)', offset: .3 }, { opacity: 0, transform: 'scaleX(1.3)' }],
        { duration: 260, delay: D * .44, fill: 'both', easing: 'ease-out' });

  // Her head (with the crown), above the neck: trembles, then flies off and tumbles down.
  const head = half('is-head');
  head.style.clipPath = `inset(0 0 ${100 - NECK}% 0)`;
  head.style.transformOrigin = `50% ${NECK / 2}%`;
  steps(head, [
    { offset: 0, transform: 'none', opacity: 1 },
    ...[.2, .25, .3, .35].map((at, i) => ({ offset: at, transform: `translateX(${i % 2 ? 2 : -2}%)`, opacity: 1 })),
    { offset: .44, transform: 'none', opacity: 1, easing: 'ease-out' },
    { offset: .58, transform: 'translate(26%, -22%) rotate(70deg)', opacity: 1, easing: 'ease-in' },
    { offset: .82, transform: 'translate(50%, 16%) rotate(200deg)', opacity: 1 },
    { offset: 1, transform: 'translate(58%, 20%) rotate(220deg)', opacity: 0 },
  ], { duration: D, fill: 'forwards' });
  // Her body stays upright a moment, then topples over and fades.
  const body = half('is-body');
  body.style.clipPath = `inset(${NECK}% 0 0 0)`;
  body.style.transformOrigin = '50% 92%';
  steps(body, [
    { offset: 0, transform: 'none', opacity: 1 },
    ...[.2, .25, .3, .35].map((at, i) => ({ offset: at, transform: `translateX(${i % 2 ? 2 : -2}%)`, opacity: 1 })),
    { offset: .44, transform: 'none', opacity: 1 },
    { offset: .56, transform: 'translateY(2%)', opacity: 1, easing: 'ease-in' },
    { offset: .8, transform: 'translate(-6%, 2%) rotate(-80deg)', opacity: .8 },
    { offset: 1, transform: 'translate(-7%, 3%) rotate(-88deg)', opacity: 0 },
  ], { duration: D, fill: 'forwards' });
  stage.appendChild(frame);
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
  steps(pawn, path.map(k => ({ offset: k.at, transform: `translate(${ux * dist * k.d}px, ${uy * dist * k.d}px)${turn}` })),
                { duration: D, easing: 'ease-in-out' })
    ?.finished.then(settle, settle);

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
  steps(knife, [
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
  done(g)(steps(g, [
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
  steps(gun, [
    { transform: `rotate(${angle + mirror * 1.2}rad) scaleY(${mirror}) scale(.2)`, opacity: 0 },
    { transform: `${aim} scale(1.08)`, opacity: 1, offset: .2 },
    { transform: aim, opacity: 1, offset: .43 },
    { transform: recoil, opacity: 1, offset: .5 },
    { transform: aim, opacity: 1, offset: .62 },
    { transform: aim, opacity: 1, offset: .85 },
    { transform: `${aim} scale(.3)`, opacity: 0 },
  ], { duration: 1300, easing: 'ease-out', fill: 'forwards' }).finished.then(() => layer.remove(), () => layer.remove());
  steps(pawn, [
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
  done(g)(steps(g, [
    { transform: 'none', filter: 'none', opacity: 1 },
    { transform: 'none', filter: 'none', opacity: 1, offset: HIT / (HIT + 500) },
    { transform: `translate(${kx * .25}px, ${ky * .25}px)`, filter: 'brightness(2.4)', opacity: 1, offset: (HIT + 60) / (HIT + 500) },
    { transform: `translate(${kx}px, ${ky}px) rotate(${spin}deg) scale(.7)`, filter: 'brightness(1)', opacity: 0 },
  ], { duration: HIT + 500, easing: 'ease-out', fill: 'forwards' }));
}

/**
 * A poisoned piece dies as if in acid: it turns green and shudders, then sags and
 * spreads into a bubbling puddle, with drips running down it, and the puddle hisses
 * away. The piece's drawing shrinks toward its base, kept on the base by moving it down
 * (the flipped board turns overlays upright with `rotate`, which shares the origin).
 */
function melt(square: HTMLElement, src: string, flipped: boolean) {
  const D = 1500;
  const green = 'sepia(1) hue-rotate(60deg) saturate(3.2)';
  const g = ghost(square, src, flipped, 'is-poisoned');
  // A point 44% of the drawing's height below its centre (the piece's base) stays put.
  const sag = (sx: number, sy: number) => `translateY(${44 * (1 - sy)}%) scale(${sx}, ${sy})`;
  done(g)(steps(g, [
    { offset: 0, transform: sag(1, 1), filter: 'none', opacity: 1 },
    { offset: .1, transform: `translateX(-3%) ${sag(1.03, 1)}`, filter: `${green} drop-shadow(0 0 6px #39d353)`, opacity: 1 },
    { offset: .17, transform: `translateX(3%) ${sag(1, 1)}`, filter: `${green} drop-shadow(0 0 8px #39d353)`, opacity: 1 },
    { offset: .24, transform: sag(1, 1), filter: `${green} drop-shadow(0 0 8px #39d353)`, opacity: 1 },
    { offset: .45, transform: sag(1.08, .78), filter: `${green} brightness(1.1) drop-shadow(0 0 6px #39d353)`, opacity: 1 },
    { offset: .65, transform: sag(1.3, .42), filter: `${green} brightness(1.2) blur(.5px)`, opacity: .95 },
    { offset: .85, transform: sag(1.55, .12), filter: `${green} brightness(1.3) blur(1px)`, opacity: .6 },
    { offset: 1, transform: sag(1.6, .04), filter: `${green} blur(1.5px)`, opacity: 0 },
  ], { duration: D, easing: 'ease-in', fill: 'forwards' }));

  // Puddle, drips and bubbles are drawn in a layer turned upright with the overlays.
  const acid = document.createElement('span');
  acid.className = 'board-effect-acid';
  acid.setAttribute('aria-hidden', 'true');
  if (flipped) acid.style.rotate = '180deg';
  square.appendChild(acid);
  const add = (cls: string) => { const el = document.createElement('span'); el.className = cls; acid.appendChild(el); return el; };

  const puddle = add('acid-puddle');
  steps(puddle, [
    { offset: 0, transform: 'scale(0, 0)', opacity: 0 },
    { offset: .22, transform: 'scale(.3, .5)', opacity: .9 },
    { offset: .6, transform: 'scale(1, 1)', opacity: 1 },
    { offset: .8, transform: 'scale(1.1, 1)', opacity: .85 },
    { offset: 1, transform: 'scale(1.15, .7)', opacity: 0 },
  ], { duration: D + 400, easing: 'ease-out', fill: 'forwards' }).finished.then(() => acid.remove(), () => acid.remove());

  // Drips run down the body into the puddle while it sags.
  [[-14, 40, .28], [10, 30, .36], [2, 50, .46], [-6, 26, .52]].forEach(([x, top, at]) => {
    const drip = add('acid-drip');
    Object.assign(drip.style, { left: `${50 + x}%`, top: `${top}%` });
    drip.animate([
      { transform: 'translateY(0) scale(.4, .4)', opacity: 0 },
      { transform: 'translateY(0) scale(1, 1)', opacity: 1, offset: .2 },
      { transform: `translateY(${(82 - top) * 2.2}%) scale(.8, 1.6)`, opacity: 1, offset: .85 },
      { transform: `translateY(${(84 - top) * 2.2}%) scale(1.4, .4)`, opacity: 0 },
    ], { duration: 520, delay: D * at, easing: 'ease-in', fill: 'both' });
  });

  // Bubbles rise from the puddle and pop.
  [[-22, .42], [16, .5], [-4, .58], [24, .66], [-14, .74], [6, .82], [-26, .9]].forEach(([x, at], i) => {
    const bubble = add('acid-bubble');
    bubble.style.left = `${50 + x}%`;
    bubble.animate([
      { transform: 'translateY(0) scale(.3)', opacity: 0 },
      { transform: 'translateY(-60%) scale(1)', opacity: 1, offset: .6 },
      { transform: `translateY(-${110 + (i % 3) * 40}%) scale(1.5)`, opacity: 0 },
    ], { duration: 380, delay: D * at, easing: 'ease-out', fill: 'both' });
  });
}

/**
 * Russia's nesting doll: the doll just taken stands on the square where the next one
 * appears, its top half twists, lifts off and tips away, its bottom half sinks, and the
 * smaller doll inside is revealed.
 */
function unnest(square: HTMLElement, piece: HTMLElement | null, shellSrc: string, flipped: boolean) {
  const D = 1300, turn = flipped ? ' rotate(180deg)' : '';
  steps(piece, [
    { offset: 0, opacity: 0, transform: `scale(.85)${turn}` },
    { offset: .38, opacity: 0, transform: `scale(.85)${turn}` },
    { offset: .55, opacity: 1, transform: `scale(1.06)${turn}` },
    { offset: .7, opacity: 1, transform: `scale(1)${turn}` },
    { offset: 1, opacity: 1, transform: `scale(1)${turn}` },
  ], { duration: D, easing: 'ease-out' });
  const top = ghost(square, shellSrc, flipped, 'is-shell');
  top.style.clipPath = 'inset(0 0 50% 0)';
  done(top)(steps(top, [
    { offset: 0, opacity: 0, transform: 'none' },
    { offset: .12, opacity: 1, transform: 'none' },
    { offset: .2, opacity: 1, transform: 'rotate(-6deg)' },
    { offset: .26, opacity: 1, transform: 'rotate(5deg)' },
    { offset: .32, opacity: 1, transform: 'rotate(-3deg)' },
    // Lifted just clear (the doll appears on the back rank, by the board's edge), then set aside.
    { offset: .48, opacity: 1, transform: 'translate(0, -24%) rotate(4deg)' },
    { offset: .62, opacity: 1, transform: 'translate(26%, -26%) rotate(22deg)' },
    { offset: .82, opacity: .8, transform: 'translate(55%, -10%) rotate(50deg)' },
    { offset: 1, opacity: 0, transform: 'translate(70%, 0) rotate(70deg) scale(.9)' },
  ], { duration: D, easing: 'ease-in-out', fill: 'forwards' }));
  const bottom = ghost(square, shellSrc, flipped, 'is-shell');
  bottom.style.clipPath = 'inset(50% 0 0 0)';
  done(bottom)(steps(bottom, [
    { offset: 0, opacity: 0, transform: 'none' },
    { offset: .12, opacity: 1, transform: 'none' },
    { offset: .4, opacity: 1, transform: 'none' },
    { offset: .7, opacity: .5, transform: 'translateY(10%) scale(1.08, .85)' },
    { offset: 1, opacity: 0, transform: 'translateY(16%) scale(1.12, .7)' },
  ], { duration: D, easing: 'ease-in', fill: 'forwards' }));
}

/** A layer over one square, turned upright with the overlays, for an effect's small parts. */
function squareLayer(square: HTMLElement, cls: string, flipped: boolean) {
  const layer = document.createElement('span');
  layer.className = `board-effect-bits ${cls}`;
  layer.setAttribute('aria-hidden', 'true');
  if (flipped) layer.style.rotate = '180deg';
  square.appendChild(layer);
  const add = (name: string) => { const el = document.createElement('span'); el.className = name; layer.appendChild(el); return el; };
  return { layer, add };
}

/**
 * A piece that has just taken an Australian bishop is poisoned: it flushes green twice
 * while a green ring spreads and a few bubbles rise off it. (It then glows green until
 * it is cured or dies.)
 */
function envenom(square: HTMLElement, piece: HTMLElement | null, flipped: boolean) {
  const D = 1100, turn = flipped ? ' rotate(180deg)' : '';
  const green = 'sepia(1) hue-rotate(60deg) saturate(3) drop-shadow(0 0 8px #39d353)';
  steps(piece, [
    { offset: 0, transform: `scale(1)${turn}`, filter: 'none' },
    { offset: .2, transform: `scale(1)${turn}`, filter: 'none' },
    { offset: .32, transform: `scale(1.08)${turn}`, filter: green },
    { offset: .46, transform: `scale(1)${turn}`, filter: 'none' },
    { offset: .6, transform: `scale(1.06)${turn}`, filter: green },
    { offset: .8, transform: `scale(1)${turn}`, filter: 'none' },
    { offset: 1, transform: `scale(1)${turn}`, filter: 'none' },
  ], { duration: D, easing: 'ease-in-out' });
  const { layer, add } = squareLayer(square, 'is-venom', flipped);
  const ring = add('venom-ring');
  steps(ring, [{ opacity: 0, transform: 'scale(.3)' }, { opacity: .9, transform: 'scale(.6)', offset: .3 },
               { opacity: 0, transform: 'scale(1.4)' }], { duration: 800, delay: 200, fill: 'both', easing: 'ease-out' });
  [[-20, 260], [14, 380], [-4, 520], [22, 640], [-14, 760]].forEach(([x, delay]) => {
    const bubble = add('acid-bubble');
    bubble.style.left = `${50 + x}%`;
    bubble.style.bottom = '30%';
    steps(bubble, [{ transform: 'translateY(0) scale(.3)', opacity: 0 },
                   { transform: 'translateY(-120%) scale(1)', opacity: 1, offset: .5 },
                   { transform: 'translateY(-260%) scale(1.4)', opacity: 0 }],
          { duration: 520, delay, fill: 'both', easing: 'ease-out' });
  });
  setTimeout(() => layer.remove(), D + 300);
}

/**
 * Colombia's El Dorado reaches its secret square and is crowned: a burst of golden
 * light behind it, a ring of gold, and coins thrown up that fall away.
 */
function gild(square: HTMLElement, piece: HTMLElement | null, flipped: boolean) {
  const D = 1400, turn = flipped ? ' rotate(180deg)' : '';
  steps(piece, [
    { offset: 0, transform: `scale(1)${turn}`, filter: 'none' },
    { offset: .15, transform: `scale(1.25)${turn}`, filter: 'sepia(.6) saturate(2.5) brightness(1.5) drop-shadow(0 0 12px #ffd54a)', easing: 'ease-out' },
    { offset: .45, transform: `scale(1)${turn}`, filter: 'sepia(.3) saturate(1.6) brightness(1.2) drop-shadow(0 0 8px #ffd54a)' },
    { offset: 1, transform: `scale(1)${turn}`, filter: 'none' },
  ], { duration: D });
  const { layer, add } = squareLayer(square, 'is-gold', flipped);
  const rays = add('gold-rays');
  steps(rays, [{ opacity: 0, transform: 'scale(.4) rotate(0deg)' }, { opacity: 1, transform: 'scale(1.1) rotate(30deg)', offset: .3 },
               { opacity: 0, transform: 'scale(1.5) rotate(80deg)' }], { duration: D, fill: 'both', easing: 'ease-out' });
  const ring = add('gold-ring');
  steps(ring, [{ opacity: 0, transform: 'scale(.3)' }, { opacity: 1, transform: 'scale(.8)', offset: .3 },
               { opacity: 0, transform: 'scale(1.5)' }], { duration: 700, delay: 100, fill: 'both', easing: 'ease-out' });
  for (let i = 0; i < 8; i++) {
    const coin = add('gold-coin');
    const angle = -Math.PI / 2 + (i - 3.5) * .32;
    const dx = Math.cos(angle) * (90 + (i % 3) * 25), dy = Math.sin(angle) * (110 + (i % 2) * 30);
    steps(coin, [
      { transform: 'translate(0, 0) scale(.4) rotateY(0deg)', opacity: 0 },
      { transform: `translate(${dx * .6}%, ${dy * .9}%) scale(1) rotateY(180deg)`, opacity: 1, offset: .35, easing: 'ease-in' },
      { transform: `translate(${dx}%, ${dy * .2 + 160}%) scale(.8) rotateY(540deg)`, opacity: 0 },
    ], { duration: 1000, delay: 120 + i * 35, fill: 'both', easing: 'ease-out' });
  }
  setTimeout(() => layer.remove(), D + 400);
}

/**
 * The king is taken and the game is over: the king is struck, its crown flies off
 * spinning, and it topples over and fades, under a red shock ring.
 */
function regicide(square: HTMLElement, piece: HTMLElement | null, victimSrc: string, flipped: boolean) {
  const D = 1500;
  // The taker stands in front of the falling king.
  const front = piece ? [piece.style.zIndex, piece.style.position] : null;
  if (piece) {
    if (getComputedStyle(piece).position === 'static') piece.style.position = 'relative';
    piece.style.zIndex = '6';
  }
  setTimeout(() => { if (piece && front) [piece.style.zIndex, piece.style.position] = front; }, D);
  const stage = document.createElement('span');
  stage.className = 'board-effect-stage';
  stage.setAttribute('aria-hidden', 'true');
  if (flipped) stage.style.rotate = '180deg';
  square.appendChild(stage);
  const half = (cls: string, clip: string, origin: string) => {
    const img = document.createElement('img');
    img.src = victimSrc;
    img.alt = '';
    img.className = `queen-part ${cls}`;
    img.style.clipPath = clip;
    img.style.transformOrigin = origin;
    stage.appendChild(img);
    return img;
  };
  const CROWN = 28;   // the crown, as % down the king's drawing
  const crown = half('is-crown', `inset(0 0 ${100 - CROWN}% 0)`, `50% ${CROWN / 2}%`);
  const body = half('is-body', `inset(${CROWN}% 0 0 0)`, '50% 92%');
  steps(crown, [
    { offset: 0, transform: 'none', opacity: 1 },
    { offset: .14, transform: 'translateY(-4%)', opacity: 1, easing: 'ease-out' },
    { offset: .45, transform: 'translate(-22%, -55%) rotate(-160deg)', opacity: 1, easing: 'ease-in' },
    { offset: .8, transform: 'translate(-48%, 30%) rotate(-340deg)', opacity: 1 },
    { offset: 1, transform: 'translate(-54%, 40%) rotate(-360deg)', opacity: 0 },
  ], { duration: D, fill: 'forwards' });
  steps(body, [
    { offset: 0, transform: 'none', filter: 'none', opacity: 1 },
    { offset: .1, transform: 'translateX(-4%)', filter: 'brightness(2.2)', opacity: 1 },
    { offset: .3, transform: 'rotate(18deg)', filter: 'none', opacity: 1, easing: 'ease-in' },
    { offset: .6, transform: 'translate(10%, 4%) rotate(88deg)', filter: 'none', opacity: 1 },
    { offset: 1, transform: 'translate(12%, 5%) rotate(90deg)', filter: 'grayscale(1)', opacity: 0 },
  ], { duration: D, fill: 'forwards' }).finished.then(() => stage.remove(), () => stage.remove());
  const ring = document.createElement('span');
  ring.className = 'regicide-ring';
  stage.appendChild(ring);
  steps(ring, [{ opacity: 0, transform: 'scale(.3)' }, { opacity: 1, transform: 'scale(.9)', offset: .25 },
               { opacity: 0, transform: 'scale(2)' }], { duration: 700, fill: 'both', easing: 'ease-out' });
}

/**
 * Ndongo's new king, crowned because the other queen has fallen: a gold flash as she
 * takes the crown, then a few sobs while tears roll down from her eyes and drop.
 */
function weep(square: HTMLElement, piece: HTMLElement | null, flipped: boolean) {
  const turn = flipped ? ' rotate(180deg)' : '';
  steps(piece, [
    { offset: 0, transform: `scale(1.2)${turn}`, filter: 'brightness(2) drop-shadow(0 0 10px #fff3b0)' },
    { offset: .2, transform: `scale(1)${turn}`, filter: 'none' },
    // Sobs: small drops and shrugs.
    ...[.32, .46, .6, .74].flatMap(at => [
      { offset: at, transform: `translateY(2%) scale(1.02, .97)${turn}`, filter: 'none' },
      { offset: at + .07, transform: `translateY(0) scale(1)${turn}`, filter: 'none' },
    ]),
    { offset: 1, transform: `scale(1)${turn}`, filter: 'none' },
  ], { duration: 2000, easing: 'ease-in-out' });

  const layer = document.createElement('span');
  layer.className = 'board-effect-tears';
  layer.setAttribute('aria-hidden', 'true');
  if (flipped) layer.style.rotate = '180deg';
  square.appendChild(layer);
  // Two eyes, a few tears from each, staggered.
  const eyes = [43, 57];
  const tears = [[0, 380], [1, 560], [0, 820], [1, 1000], [0, 1240], [1, 1420]];
  let last: Animation | null = null;
  tears.forEach(([eye, delay], i) => {
    const t = document.createElement('span');
    t.className = 'tear';
    t.style.left = `${eyes[eye] + (eye ? 1 : -1) * (i % 2)}%`;
    layer.appendChild(t);
    last = t.animate([
      { transform: 'translate(0, 0) scale(.2)', opacity: 0 },
      { transform: 'translate(0, 10%) scale(1)', opacity: 1, offset: .2 },
      { transform: `translate(${eye ? 40 : -40}%, 220%) scale(.95, 1.1)`, opacity: 1, offset: .7 },
      { transform: `translate(${eye ? 60 : -60}%, 420%) scale(.7)`, opacity: 0 },
    ], { duration: 650, delay, easing: 'ease-in', fill: 'both' });
  });
  (last as Animation | null)?.finished.then(() => layer.remove(), () => layer.remove());
}

/**
 * Animate through several steps, each eased on its own: an easing given to the whole
 * animation would bend its timeline, so steps would not land when their offsets say.
 */
function steps(el: Element, frames: Keyframe[], timing: KeyframeAnimationOptions): Animation;
function steps(el: Element | null | undefined, frames: Keyframe[], timing: KeyframeAnimationOptions): Animation | undefined;
function steps(el: Element | null | undefined, frames: Keyframe[], timing: KeyframeAnimationOptions) {
  const { easing = 'linear', ...rest } = timing;
  return el?.animate(frames.map(f => ({ easing, ...f })), rest);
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
      melt(square, imageOf(effect.piece), flipped);
    } else if (effect.kind === 'retired') {
      behead(square, imageOf(effect.piece), flipped);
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
    } else if (effect.kind === 'envenomed') {
      envenom(square, pieceAt(effect.square), flipped);
    } else if (effect.kind === 'gilded') {
      gild(square, pieceAt(effect.square), flipped);
    } else if (effect.kind === 'regicide') {
      regicide(square, pieceAt(effect.square), imageOf(effect.victim), flipped);
    } else if (effect.kind === 'unnested') {
      unnest(square, pieceAt(effect.square), imageOf(effect.shell), flipped);
    } else if (effect.kind === 'mourning') {
      weep(square, pieceAt(effect.square), flipped);
    } else if (effect.kind === 'stabbed') {
      stab(board, squareAt(effect.from), square, pieceAt(effect.square), imageOf(effect.victim), flipped);
    }
  }
}
