/**
 * Country rules that change the board away from the move itself, animated so they can
 * be followed by eye: a poisoned piece dying, France's queen leaving after France's
 * 15th move, Russia's nesting doll coming back as a smaller piece, a piece turning into
 * another (promotion, Ndongo's queen becoming the king, El Dorado becoming a queen) and
 * a USA pawn taking a piece without moving.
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
  | { kind: 'struck'; square: string; target: string; victim: GamePiece };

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
      // The pawn lunges at its target and returns; the target is knocked away.
      const attacker = pieceAt(effect.square), target = squareAt(effect.target);
      if (attacker && target) {
        const a = square.getBoundingClientRect(), b = target.getBoundingClientRect();
        const sign = flipped ? -1 : 1;
        const dx = sign * (b.left - a.left) * .45, dy = sign * (b.top - a.top) * .45;
        attacker.animate([{ transform: `translate(0,0)${turn}` }, { transform: `translate(${dx}px,${dy}px)${turn}`, offset: .4 },
                          { transform: `translate(0,0)${turn}` }], { duration: 320, easing: 'ease-in-out' });
        const g = ghost(target, imageOf(effect.victim), flipped);
        done(g)(g.animate([{ opacity: 1, transform: 'scale(1)' }, { opacity: 1, transform: 'scale(1)', offset: .35 },
                           { opacity: 0, transform: `translate(${dx * .25}px,${dy * .25}px) scale(.6) rotate(${dx >= 0 ? 25 : -25}deg)` }],
                          { duration: 450, easing: 'ease-in', fill: 'forwards' }));
      }
    }
  }
}
